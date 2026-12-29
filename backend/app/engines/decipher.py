"""Compile a questionnaire into importable Forsta Decipher survey XML."""

import re
import xml.etree.ElementTree as ET

from app.engines.decipher_expr import punch_maps, safe_label, skip_hides, translate
from app.engines.decipher_markup import SurveyBuild, _term, add_element, qualified
from app.engines.decipher_questions import emit_loop, emit_question, loop_plan
from app.engines.decipher_quota import QuotaBuild, build_quotas, quota_wiring_issues
from app.engines.flow import reference_table, validate_questionnaire
from app.schemas.choice import ChoiceDesign
from app.schemas.decipher import (
    CoverageItem,
    DecipherProgram,
    MediaFile,
    Punch,
    QuotaCall,
    QuotaSheet,
)
from app.schemas.questionnaire import (
    BlockRotation,
    DerivedValue,
    DerivedVariable,
    Module,
    Questionnaire,
)

_COND_REF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*(?:r\d+|c\d+|ival|val|any|count)\b")
_ROW_NAME = re.compile(r"^(?:r|c|ch)\d+$")
# Reason: Q6.r2 or Q6.r2.c1; the rows and columns a condition or exec reads must exist.
_CELL_REF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)((?:\.(?:r|c|ch)\d\w*)+)\b")
# Reason: row, column, and choice labels are unique inside one question, not across the survey.
_SCOPED_TAGS = {"row", "col", "choice", "looprow", "loopvar", "noanswer", "res"}
_QUESTION_TAGS = {"radio", "checkbox", "number", "float", "text", "textarea", "select"}


def compile_decipher(
    document: Questionnaire, designs: dict[str, ChoiceDesign] | None = None
) -> DecipherProgram:
    """Program every structured question into Decipher XML.

    Args:
        document: Canonical questionnaire. Programmer notes are copied, not executed.
        designs: MaxDiff and conjoint designs by question id; an exercise without one
            is left as a programmer to-do.

    Returns:
        Survey XML and a coverage report. A failed report is not ready to import.
    """
    from app.engines.decipher_lists import with_lists
    from app.engines.decipher_modules import with_lookups
    from app.engines.typing_tool import with_typing_tools

    document = with_typing_tools(with_lookups(with_lists(document)))
    issues = _structure_issues(document)
    if issues:
        return DecipherProgram(
            title=document.title,
            xml="",
            validation_status="failed",
            issues=issues,
        )
    xml, items, warnings, issues, quotas, data_files = _build(document, designs or {})
    issues.extend(_xml_issues(xml, items))
    issues.extend(quota_wiring_issues(xml, quotas.sheets))
    from app.engines.review_standards import standards_findings

    # Reason: the scripting reviewers' standards (hidden questions on their own page,
    # no code reading data it cannot have yet, groups, formatting as markup); what
    # Decipher refuses or shows broken stops the build, the rest is a warning.
    for finding in standards_findings(xml) if xml else []:
        (issues if finding.blocker else warnings).append(f"Standards: {finding.message}")
    language_files = _language_files(document, xml, warnings) if xml else {}
    if issues:
        status = "failed"
    elif warnings or any(item.status == "partial" for item in items):
        status = "passed_with_warnings"
    else:
        status = "passed"
    return DecipherProgram(
        title=document.title,
        xml=xml,
        items=items,
        warnings=warnings,
        validation_status=status,
        issues=issues,
        quota_sheets=quotas.sheets,
        media_files=_media_files(document),
        quota_calls=quotas.calls,
        language_files=language_files,
        data_files=data_files,
    )


def _language_files(document: Questionnaire, xml: str, warnings: list[str]) -> dict[str, str]:
    """Decipher's ``LANGUAGE.xml`` for each other language, warning about untranslated text.

    Args:
        document: Questionnaire with its languages and translations.
        xml: Built survey XML.
        warnings: Build warnings; one is added per language that is not fully translated.

    Returns:
        File name to file text.
    """
    if not document.languages:
        return {}
    from app.engines.decipher_languages import keys_of_xml, language_file, report

    keys = keys_of_xml(xml)
    files: dict[str, str] = {}
    for language in document.languages:
        translations = document.translations.get(language.name, {})
        files[f"{language.name}.xml"] = language_file(keys, translations)
        found = report(keys, translations)
        if found.missing or found.outdated:
            warnings.append(
                f"{language.label or language.name}: {len(found.missing)} texts not translated"
                f" and {len(found.outdated)} outdated; respondents see them in the primary language."
            )
    return files


def _structure_issues(document: Questionnaire) -> list[str]:
    """Reject instruments that cannot be programmed unambiguously.

    Args:
        document: Questionnaire.

    Returns:
        Fatal issues. An empty list means programming can start.
    """
    issues: list[str] = []
    if not document.questions:
        issues.append("A questionnaire needs at least one question before it can be programmed.")
    ids = [question.id for question in document.questions]
    if len(ids) != len(set(ids)):
        issues.append("Question ids must be unique before they can be programmed.")
    known = set(ids)
    for question in document.questions:
        for rule in question.routing:
            if rule.go_to not in known and rule.go_to not in {"END", "TERMINATE"}:
                issues.append(f"{question.id} routes to unknown question {rule.go_to}.")
    # Reason: a punch label or hidden variable is not a question, so programming stops
    # before that name is written into a Decipher condition.
    for issue in validate_questionnaire(document).issues:
        if issue.code == "bad_ref":
            issues.append(issue.message)
    return issues


def _build(
    document: Questionnaire,
    designs: dict[str, ChoiceDesign] | None = None,
) -> tuple[str, list[CoverageItem], list[str], list[str], QuotaBuild, dict[str, str]]:
    """Build the survey element tree.

    Args:
        document: Questionnaire with unique ids and known routes.

    Returns:
        XML text, coverage items, warnings, expression issues, and the quota workbook.
    """
    used: set[str] = set()
    labels = {question.id: safe_label(question.id, used) for question in document.questions}
    for variable in document.derived_variables:
        if variable.values or variable.compute:
            labels[variable.id] = safe_label(variable.id, used)
    rows, cols = punch_maps(document)
    _, questions, _ = reference_table(document)
    issues: list[str] = []
    hides = skip_hides(document, labels, rows, cols, issues)
    build = SurveyBuild(
        questions=questions,
        labels=labels,
        rows=rows,
        cols=cols,
        hides=hides,
        used=used,
        issues=issues,
        terminate_after=document.terminate_after,
        order={question.id: position for position, question in enumerate(document.questions)},
        designs=designs or {},
        variables={variable.id: variable for variable in document.derived_variables},
    )
    survey = _survey_element(
        {
            "name": _survey_name(document.title),
            "alt": document.title,
            "compat": "153",
            # Reason: Decipher rejects compat 151 and higher unless delphi is set.
            "delphi": "1",
            "builderCompatible": "1",
            "state": "testing",
            "secure": "1",
            "setup": "term,decLang,quota,time",
            # Reason: the settings B3's Decipher programmers put on every survey.
            "autosaveKey": "RID,ID,UUID,ppid,uid,uniqueid,uig,SEID,UID,transaction_id,rid",
            "browserDupes": "safe",
            "extraVariables": "ipAddress,source,record,decLang,list,userAgent,w,settings",
            "fir": "on",
            "geoip": "all",
            "html:showNumber": "0",
            "mobile": "compat",
            "mobileDevices": "smartphone,tablet,desktop",
            "ss:disableBackButton": "1",
            "ss:enableNavigation": "0",
            "ss:hideProgressBar": "0",
        }
    )
    _samples(
        survey,
        sorted(
            {
                variable.link_variable
                for variable in document.derived_variables
                if variable.link_variable and variable.values
            }
        ),
        _list_sources(document),
    )
    library = add_element(survey, "exec", GROUP_ROWS, when="init")
    for note in document.sample_notes:
        survey.append(ET.Comment(f" Sample: {note} "))
    for note in document.programming_notes:
        survey.append(ET.Comment(f" Programming: {note} "))
    for note in document.quotas.unresolved if document.quotas else []:
        survey.append(ET.Comment(f" PROGRAMMER TODO: quota: {_comment(note)} "))
        _note_warning(build, f"Quota to-do: {note[:160]}")
    items: list[CoverageItem] = []
    parent = survey
    current: str | None = None
    opened = False
    loops, inside_loop = loop_plan(document.questions)
    loop_owner = {inner.id: owner for owner, body in loops.items() for inner in body}
    rotation_of = _rotation_places(document, build)
    before_question = hidden_places(document, loop_owner, set(rotation_of))
    moved = {variable.id for found in before_question.values() for variable in found}
    derived_after: dict[str | None, list] = {}
    for variable in document.derived_variables:
        if (variable.values or variable.compute) and variable.id not in moved:
            derived_after.setdefault(
                variable.after if variable.after in labels else None, []
            ).append(variable)

    def emit_variables(target: ET.Element, after: str | None) -> None:
        # Reason: a variable can be computed after another derived variable
        # (a brand label after the brand assignment); emit those right behind it.
        for variable in derived_after.pop(after, []):
            items.append(emit_derived(target, variable, build))
            emit_variables(target, variable.id)

    emit_variables(survey, None)
    quotas = build_quotas(document, build, loop_owner)
    calls: dict[str | None, list] = {}
    for call in quotas.calls:
        calls.setdefault(call.after, []).append(call)

    def emit_quotas(target: ET.Element, after: str | None) -> None:
        for call in calls.pop(after, []):
            target.append(ET.Comment(f" Quotas: {', '.join(call.tables)} (quota.xls) "))
            add_element(target, "quota", label=call.label, sheet=call.sheet, cond=call.cond)

    emit_quotas(survey, None)
    rotation: tuple[int, ET.Element] | None = None
    section: tuple[int, ET.Element] | None = None
    for question in document.questions:
        if question.id in inside_loop:
            continue  # emitted inside the loop that starts earlier
        module = _module_for(document, question.id)
        key = module.id if module else None
        if not opened or key != current:
            parent = _block(survey, module, build) if module else survey
            current = key
            opened = True
            rotation = section = None
        # Reason: a helper the plan adds (a brand list for Q21) is computed right before
        # the question that uses it, in questionnaire order, not at the survey's start.
        for variable in before_question.pop(question.id, []):
            items.append(emit_derived(parent, variable, build))
            emit_variables(parent, variable.id)
        target = parent
        place = rotation_of.get(question.id)
        if place is None:
            rotation = section = None
        else:
            which, group = place
            ordered = _section_order(document.rotations[which], build)
            if rotation is None or rotation[0] != which:
                outer = add_element(
                    parent,
                    "block",
                    label=safe_label(f"BLK_Rotate{which + 1}", build.used),
                    randomizeChildren=None if ordered else "1",
                )
                note = document.rotations[which].note
                if note:
                    outer.append(ET.Comment(f" {_comment(note)} "))
                rotation, section = (which, outer), None
                if ordered:
                    build.ordered_sections.append((outer, [], document.rotations[which]))
            if section is None or section[0] != group:
                inner = add_element(
                    rotation[1],
                    "block",
                    label=safe_label(f"BLK_Rotate{which + 1}_{group + 1}", build.used),
                    randomize=None if ordered else "1",
                )
                section = (group, inner)
                if ordered:
                    build.ordered_sections[-1][1].append(inner)
            target = section[1]
        if question.id in loops:
            items.extend(emit_loop(target, question, loops[question.id], build))
            add_element(target, "suspend")
            for inner in loops[question.id]:
                emit_variables(target, inner.id)
            emit_variables(target, question.id)
        else:
            items.append(emit_question(target, question, build))
            add_element(target, "suspend")
            emit_variables(target, question.id)
        if question.id == document.terminate_after and build.deferred_terms:
            parent.append(
                ET.Comment(" Screen-outs flagged during the screener end the interview here. ")
            )
            for label, condition, description in build.deferred_terms:
                add_element(parent, "term", description, label=label, cond=condition)
            build.deferred_terms.clear()
        # Reason: a quota waits for every answer it counts, and for the screener's end;
        # it goes in the section, after any rotation the question sits in.
        emit_quotas(parent, question.id)
    for after in list(calls):
        _note_warning(build, f"Quotas checked after {after} were placed at the end of the survey.")
        emit_quotas(survey, after)
    # Reason: whatever is left waits on something never emitted (a loop of "after"s);
    # put it at the end rather than lose it.
    for after in list(derived_after):
        emit_variables(survey, after)
    for variable in document.derived_variables:
        if not variable.values and not variable.compute:
            survey.append(
                ET.Comment(
                    f" PROGRAMMER TODO: derived variable {variable.id}: "
                    f"{_comment(variable.definition)} "
                )
            )
            _note_warning(
                build,
                f"Derived variable {variable.id} is not programmed: {variable.definition[:120]}",
            )
    finish_row_orders(build)
    order_sections(survey, build)
    if not build.needs_group_rows:
        survey.remove(library)
    quotas = _with_assignments(quotas, build)
    players: list[str] = []
    if document.media:
        from app.engines.decipher_media import place_media

        players = place_media(survey, document, build)
    if document.requests:
        from app.engines.decipher_custom import apply_custom

        for warning in apply_custom(
            survey,
            document.requests,
            build.labels,
            {question.id for question in document.questions},
        ):
            _note_warning(build, warning)
    if any(variable.virtual for variable in document.derived_variables):
        from app.engines.decipher_virtual import apply_virtuals

        for warning in apply_virtuals(survey, document.derived_variables, build.labels):
            _note_warning(build, warning)
    if any(q.programming and q.programming.autosuggest for q in document.questions):
        from app.engines.decipher_modules import apply_autosuggest

        found, lists = apply_autosuggest(survey, document, build.labels)
        for warning in found:
            _note_warning(build, warning)
        build.data_files.update(lists)
    from app.engines.decipher_modules import long_list_hints

    for hint in long_list_hints(document):
        _note_warning(build, hint)
    _report_labels(survey, document, build)
    if document.use_resources:
        from app.engines.decipher_res import apply_resources

        apply_resources(survey)
    if document.languages:
        from app.engines.decipher_languages import apply_languages

        apply_languages(survey, [language.name for language in document.languages])
    ET.indent(survey, space="  ")
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(survey, encoding="unicode")
    if players:
        from app.engines.decipher_media import with_players

        # Reason: Decipher refuses <video>, <audio> and <iframe> as tags but plays them in CDATA.
        xml = with_players(xml, players)
    return xml, items, [*build.warnings, *quotas.warnings], build.issues, quotas, build.data_files


def _report_labels(survey: ET.Element, document: Questionnaire, build: SurveyBuild) -> None:
    """Short reporting labels as Decipher's ``alt``, and SPSS label lengths that need one."""
    from app.engines.decipher_virtual import datamap_issues

    wanted = {
        build.labels[question.id]: question.report_label.strip()
        for question in document.questions
        if question.report_label and question.report_label.strip() and question.id in build.labels
    }
    if wanted:
        for node in survey.iter():
            label = node.get("label")
            if label in wanted and node.tag in _QUESTION_TAGS:
                node.set("alt", wanted[label])
    for issue in datamap_issues(document):
        _note_warning(build, issue)


def _with_assignments(quotas: QuotaBuild, build: SurveyBuild) -> QuotaBuild:
    """Add the least-fill sheets to quota.xls: their markers to ``defines``, each on its own sheet."""
    if not build.assignments:
        return quotas
    sheets = list(quotas.sheets)
    if not sheets or sheets[0].name != "defines":
        sheets.insert(0, QuotaSheet(name="defines", rows=[]))
    defines = sheets[0].model_copy(update={"rows": list(sheets[0].rows)})
    calls = list(quotas.calls)
    for sheet, markers, table in build.assignments:
        defines.rows.extend(markers)
        sheets.append(QuotaSheet(name=sheet, rows=table))
        calls.append(
            QuotaCall(
                sheet=sheet,
                label=f"quota_{sheet}",
                after=None,
                tables=[str(table[0][0]).split("=", 1)[1].strip()],
            )
        )
    sheets[0] = defines
    return QuotaBuild(sheets=sheets, calls=calls, warnings=quotas.warnings)


def _survey_element(attributes: dict[str, str]) -> ET.Element:
    """The survey root with Decipher's prefixed attributes declared."""
    return ET.Element("survey", {qualified(key): value for key, value in attributes.items()})


GROUP_ROWS = """
def shuffle_rows(question, fixed):
    rows = [(row.index, row.label) for row in question.rows]
    movable = [index for index, label in rows if label not in fixed]
    random.shuffle(movable)
    order = []
    for index, label in rows:
        order.append(index if label in fixed else movable.pop(0))
    question.rows.order = order


def group_rows(question, grouped_rows):
    first_item_index = None
    shuffle_order = [row.index for row in question.rows.order]
    for index, row in enumerate(shuffle_order):
        if question.rows[row].label in grouped_rows:
            if first_item_index == None:
                first_item_index = index
            else:
                first_item_index += 1
                shuffle_order.insert(first_item_index, shuffle_order.pop(index))
    question.rows.order = shuffle_order


def shuffle_groups(question, groups, fixed):
    labels = [row.label for row in question.rows]
    indexes = {}
    for row in question.rows:
        indexes[row.label] = row.index
    grouped = []
    units = []
    for group in groups:
        grouped.extend(group)
        moving = [label for label in group if label not in fixed]
        random.shuffle(moving)
        units.append(moving + [label for label in labels if label in group and label in fixed])
    for label in labels:
        if label not in grouped and label not in fixed:
            units.append([label])
    random.shuffle(units)
    queue = []
    for unit in units:
        queue.extend(unit)
    order = []
    for label in labels:
        if label in fixed and label not in grouped:
            order.append(indexes[label])
        else:
            order.append(indexes[queue.pop(0)])
    question.rows.order = order


def first_row(question, label):
    order = [row.index for row in question.rows.order]
    wanted = [row.index for row in question.rows if row.label == label]
    if wanted and wanted[0] in order:
        order.remove(wanted[0])
        order.insert(0, wanted[0])
        question.rows.order = order
"""


def finish_row_orders(build: SurveyBuild) -> None:
    """Start each row-order exec with the row shuffle, now that its question has rows.

    Decipher keeps an order set before the question only when the question shuffles
    rows, and then does not shuffle again; so the exec shuffles first, keeping the
    ``randomize="0"`` rows in place, and the grouping and first-row calls follow.

    Args:
        build: Shared build state with the row-order execs.
    """
    from app.engines.decipher_markup import group_headers

    for node, question in build.group_headers:
        group_headers(node, question, build)
    for order, node in build.row_orders:
        if "rows" not in (node.get("shuffle") or "").split(","):
            continue
        fixed = [row.get("label") for row in node.iter("row") if row.get("randomize") == "0"]
        label = node.get("label")
        lines = [line for line in order.text.split("\n") if line != "pass"]
        if label in build.row_groups:
            first = f"shuffle_groups({label}, {build.row_groups[label]!r}, {fixed!r})"
            grouped = {row for group in build.row_groups[label] for row in group}
            # Reason: Decipher puts randomize="0" rows back where they were written, even
            # after this order (checked live on 261207), so a group's own Other is placed
            # by the exec alone.
            for row in node.iter("row"):
                if row.get("label") in grouped and row.get("randomize") == "0":
                    del row.attrib["randomize"]
        else:
            first = f"shuffle_rows({label}, {fixed!r})"
        order.text = "\n".join([first, *lines])


def emit_derived(parent: ET.Element, variable: DerivedVariable, build: SurveyBuild) -> CoverageItem:
    """Program a derived variable as a hidden question set by an exec.

    Args:
        parent: Survey or block.
        variable: Derived variable with programmed values.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    if variable.compute:
        return _emit_computed(parent, variable, build)
    name = build.labels[variable.id]
    rows = build.rows.get(variable.id, {})
    lines: list[str] = []
    for value in variable.values:
        if variable.link_variable and value.link_values:
            # Reason: the link variable is "" when the link leaves it out; case is ignored
            # so ?country=us and ?country=US both count.
            wanted = ", ".join(repr(item.strip().upper()) for item in value.link_values)
            condition = f"str({variable.link_variable} or '').strip().upper() in ({wanted},)"
        elif value.when is None or variable.assign:
            # Reason: for an assigned variable, a value's condition is who may get it.
            continue
        else:
            condition = translate(
                value.when, build.questions, build.labels, build.rows, build.cols, build.issues
            )
        row = rows[str(value.code)]
        if variable.multiple:
            lines.append(f"{name}.{row}.val = 1 if ({condition}) else 0")
        else:
            keyword = "if" if not lines else "elif"
            lines.append(f"{keyword} {condition}:\n    {name}.val = {name}.{row}.index")
    if variable.lookup is not None:
        lines = _lookup_lines(parent, variable, name, build)
    if variable.typing is not None:
        lines = _typing_lines(variable, name, build)
    if variable.device:
        lines = device_lines(variable, name, rows)
    parent.append(ET.Comment(f" {variable.id}: {_comment(variable.definition)} "))
    if variable.assign and not lines:
        lines = _assignment(parent, variable, name, rows, build)
    # Reason: read from the link at the start, or chosen by the quota system, the exec
    # must sit inside its own hidden question; Decipher rejects a reference to a question
    # it has not reached yet.
    inside = bool(variable.link_variable or variable.device or (variable.assign and lines))
    if not lines:
        parent.append(
            ET.Comment(f" PROGRAMMER TODO: assign {variable.id} ({_comment(variable.definition)}) ")
        )
    node = add_element(
        parent,
        "checkbox" if variable.multiple else "radio",
        label=name,
        optional="1",
        where="execute,survey,report",
    )
    add_element(node, "title", variable.label or variable.id)
    if lines and inside:
        add_element(node, "exec", "\n".join(lines))
    # Reason: Decipher takes only numbers as values and refuses the survey for "PA" or "4a";
    # the values go on every row or on none.
    numbered = not variable.multiple and all(
        str(value.code).lstrip("-").isdigit() for value in variable.values
    )
    for value in variable.values:
        add_element(
            node,
            "row",
            value.label,
            label=rows[str(value.code)],
            value=str(value.code) if numbered else None,
        )
    for note in variable.unresolved:
        node.append(ET.Comment(f" PROGRAMMER TODO: {_comment(note)} "))
    if lines and not inside:
        # Reason: Decipher rejects code that fills a hidden question it has not reached
        # yet (checked live on P#16126), so the code follows the question it fills.
        add_element(parent, "exec", "\n".join(lines))
    for value in variable.values:
        if value.terminate:
            row = rows[str(value.code)]
            _term(
                parent,
                build,
                build.questions[variable.id],
                f"Term_{name}_{row}",
                f"{name}.{row}",
                f"{variable.id}: TERMINATE - {value.label}",
                immediately=True if value.terminate_immediately else None,
            )
    # Reason: a hidden question sits on its own page. On a visible question's page the
    # QA tester sees it unfilled and submits it blank, and that page cannot read it yet.
    add_element(parent, "suspend")
    punches = [
        Punch(code=str(v.code), label=v.label, row_label=rows[str(v.code)]) for v in variable.values
    ]
    return CoverageItem(
        question_id=variable.id,
        label=name,
        element="checkbox" if variable.multiple else "radio",
        status="partial" if variable.unresolved else "programmed",
        warnings=list(variable.unresolved),
        punches=punches,
    )


def _lookup_lines(
    parent: ET.Element, variable: DerivedVariable, name: str, build: SurveyBuild
) -> list[str]:
    """Load the lookup table at the start and read it after its question.

    Returns:
        The exec lines, or none (with a warning) when the lookup cannot be built.
    """
    from app.engines.decipher_modules import (
        lookup_code,
        lookup_data,
        lookup_file_name,
        lookup_problem,
    )

    table = variable.lookup
    assert table is not None
    problem = lookup_problem(table, list(build.questions.values()))
    if problem:
        _note_warning(build, problem)
        return []
    init, lines = lookup_code(table, name, build.labels[table.question])
    add_element(parent, "exec", init, when="init")
    build.data_files[lookup_file_name(name)] = lookup_data(table)
    return [lines]


def _typing_lines(variable: DerivedVariable, name: str, build: SurveyBuild) -> list[str]:
    """Score every segment from the answers the typing tool reads and keep the highest.

    Returns:
        The exec lines, or none (with a warning) when the tool cannot be built.
    """
    from app.engines.typing_tool import respondent_for, typing_code, typing_problem

    tool = variable.typing
    assert tool is not None
    problem = typing_problem(tool, list(build.questions.values()))
    if problem:
        _note_warning(build, problem)
        return []
    for value in tool.values:
        if respondent_for(tool, value.code, build.questions) is None:
            _note_warning(build, f"{tool.id}: no answers put a respondent in {value.label}.")
    return [typing_code(tool, name, build.questions, build.labels, build.rows, build.cols)]


def device_kind(label: str) -> str | None:
    """Which device a value's label names: smartphone, tablet or desktop."""
    text = label.lower()
    if any(word in text for word in ("mobile", "smartphone", "phone", "cell")):
        return "smartphone"
    if "tablet" in text or "ipad" in text:
        return "tablet"
    if any(word in text for word in ("desktop", "computer", "laptop", "pc")):
        return "desktop"
    return None


def device_lines(variable: DerivedVariable, name: str, rows: dict[str, str]) -> list[str]:
    """Set a hidden variable from the respondent's device; anything else counts as desktop."""
    kinds = {device_kind(value.label): value for value in variable.values}
    lines: list[str] = []
    for kind in ("smartphone", "tablet"):
        value = kinds.get(kind)
        if value is not None:
            keyword = "if" if not lines else "elif"
            lines.append(
                f"{keyword} device.{kind}:\n    {name}.val = {name}.{rows[str(value.code)]}.index"
            )
    desktop = kinds.get("desktop")
    if desktop is not None:
        line = f"{name}.val = {name}.{rows[str(desktop.code)]}.index"
        lines.append(f"else:\n    {line}" if lines else line)
    return lines


def _assignment(
    parent: ET.Element,
    variable: DerivedVariable,
    name: str,
    rows: dict[str, str],
    build: SurveyBuild,
) -> list[str]:
    """Code that gives each respondent values: the least-filled ones, or random ones.

    Least fill uses Decipher's quota system, as checked live on P#16126: one unlimited
    cell per value on the variable's own quota sheet (``#cells:N`` when a respondent gets
    N values), each cell open to the respondents its value's condition allows. Decipher
    sets the chosen cells as markers named ``/Sheet/marker`` in ``p.markers`` (which
    ``hasMarker()`` does not see), so a page break follows the quota call and the hidden
    question reads ``p.markers``. A table none of whose cells a respondent can enter
    screens them out, so the call's ``cond`` requires at least one open cell.

    Returns:
        The exec lines; the quota call is appended to ``parent`` first.
    """

    def condition_of(expr: object) -> str:
        return translate(expr, build.questions, build.labels, build.rows, build.cols, build.issues)

    pick = max(1, variable.pick or (1 if not variable.multiple else len(variable.values)))
    who = condition_of(variable.assign_when) if variable.assign_when is not None else None
    eligible = {
        str(value.code): condition_of(value.when) for value in variable.values if value.when
    }
    if variable.assign == "random":
        if variable.multiple:
            options = [
                f"({name}.{rows[str(value.code)]}, {eligible.get(str(value.code), '1')})"
                for value in variable.values
            ]
            lines = [
                f"choices = [row for row, open_ in [{', '.join(options)}] if open_]",
                f"for row in random.sample(choices, min({pick}, len(choices))):",
                "    row.val = 1",
            ]
        elif eligible:
            options = [
                f"({name}.{rows[str(value.code)]}, {eligible.get(str(value.code), '1')})"
                for value in variable.values
            ]
            lines = [
                f"choices = [row for row, open_ in [{', '.join(options)}] if open_]",
                "if choices:",
                f"    {name}.val = random.choice(choices).index",
            ]
        else:
            lines = [f"{name}.val = random.choice({name}.rows).index"]
        if who:
            return [f"if {who}:", *("    " + line for line in lines)]
        return lines
    if any(value.always or value.prefer for value in variable.values):
        return _staged_assignment(parent, variable, name, rows, build, pick, who, eligible)
    sheet = f"Assign_{name}"[:31]
    markers = [(value, f"{name}_{value.code}"[:40]) for value in variable.values]
    head = f"#cells:{pick} = " if variable.multiple and pick > 1 else "# = "
    build.assignments.append(
        (
            sheet,
            [
                [marker, eligible.get(str(value.code), "plus"), value.label]
                for value, marker in markers
            ],
            [
                [f"{head}{variable.label or variable.id}"],
                *[[marker, "inf"] for _, marker in markers],
            ],
        )
    )
    parts = [part for part in [who] if part]
    if eligible and len(eligible) == len(variable.values):
        parts.append("(" + " or ".join(f"({item})" for item in eligible.values()) + ")")
    add_element(
        parent,
        "quota",
        label=safe_label(f"quota_{sheet}", build.used),
        sheet=sheet,
        cond=" and ".join(parts) or None,
    )
    add_element(parent, "suspend")
    lines = []
    for value, marker in markers:
        path = f"/{sheet}/{marker}"
        row = rows[str(value.code)]
        if variable.multiple:
            lines.append(f"{name}.{row}.val = 1 if {path!r} in p.markers else 0")
        else:
            keyword = "if" if not lines else "elif"
            lines.append(f"{keyword} {path!r} in p.markers:\n    {name}.val = {name}.{row}.index")
    return lines


def _staged_assignment(
    parent: ET.Element,
    variable: DerivedVariable,
    name: str,
    rows: dict[str, str],
    build: SurveyBuild,
    pick: int,
    who: str | None,
    eligible: dict[str, str],
) -> list[str]:
    """Least fill where some values always go in, or some are taken before the others.

    "Categories where the respondent buys the brand first, then least fill" and "the client
    brand if aware, plus up to 3 competitors" (P#16126 Q11, Q26, Q27). A quota sheet picks a
    fixed number of cells, so there is one sheet per number of places left, first for the
    preferred values and then for the rest, and each call says when it applies. All of them
    run on one page: the places the first stage uses are known from the answers.

    Returns:
        The exec lines for inside the hidden question.
    """

    def condition_of(expr: object) -> str:
        return translate(expr, build.questions, build.labels, build.rows, build.cols, build.issues)

    def number_of(conditions: list[str]) -> str:
        return "sum([" + ", ".join(f"1 if ({item}) else 0" for item in conditions) + "])"

    fixed = [value for value in variable.values if value.always]
    first: list[tuple[DerivedValue, str]] = []
    rest: list[tuple[DerivedValue, str]] = []
    for value in variable.values:
        if value.always:
            continue
        able = eligible.get(str(value.code), "1")
        if value.prefer is None:
            rest.append((value, able))
            continue
        wanted = condition_of(value.prefer)
        first.append((value, f"({able}) and ({wanted})"))
        rest.append((value, f"({able}) and not ({wanted})"))
    places = str(pick)
    sizes = [pick]
    if fixed and variable.always_counts:
        places = f"{pick} - {number_of([eligible.get(str(v.code), '1') for v in fixed])}"
        sizes = [size for size in range(pick, pick - len(fixed) - 1, -1) if size > 0]
    taken: dict[str, list[str]] = {}

    def stage(letter: str, cells: list[tuple[DerivedValue, str]], left: str, counts: list[int]) -> None:
        if not cells:
            return
        defines = [
            [f"{name}_{letter}{value.code}"[:40], condition, value.label] for value, condition in cells
        ]
        anyone = "(" + " or ".join(f"({condition})" for _, condition in cells) + ")"
        for position, count in enumerate(counts):
            sheet = f"Assign_{name}_{letter}{count}"[:31]
            head = f"#cells:{count} = " if count > 1 else "# = "
            build.assignments.append(
                (
                    sheet,
                    # Reason: every sheet of a stage shares its markers, defined once.
                    defines if position == 0 else [],
                    [[f"{head}{variable.label or variable.id}"], *[[row[0], "inf"] for row in defines]],
                )
            )
            parts = [who, anyone, f"{left} == {count}" if left != str(count) else None]
            add_element(
                parent,
                "quota",
                label=safe_label(f"quota_{sheet}", build.used),
                sheet=sheet,
                cond=" and ".join(part for part in parts if part),
            )
            for (value, _), row in zip(cells, defines, strict=True):
                taken.setdefault(str(value.code), []).append(f"/{sheet}/{row[0]}")

    stage("A", first, places, sizes)
    left = f"{places} - {number_of([condition for _, condition in first])}" if first else places
    stage("B", rest, left, list(range(max(sizes), 0, -1)) if first else sizes)
    add_element(parent, "suspend")
    lines = []
    for value in variable.values:
        row = rows[str(value.code)]
        if value.always:
            able = eligible.get(str(value.code), "1")
            lines.append(f"{name}.{row}.val = 1 if ({able}) else 0")
            continue
        paths = " or ".join(f"{path!r} in p.markers" for path in taken[str(value.code)])
        lines.append(f"{name}.{row}.val = 1 if ({paths}) else 0")
    return lines


def _emit_computed(
    parent: ET.Element, variable: DerivedVariable, build: SurveyBuild
) -> CoverageItem:
    """Program a computed number (a total, a count, a copied answer, or a range midpoint) as a hidden question.

    Args:
        parent: Survey or block.
        variable: Derived variable with ``compute`` set.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    compute = variable.compute
    assert compute is not None
    name = build.labels[variable.id]
    todos = list(variable.unresolved)
    code = ""
    if compute.kind == "sum":
        terms = []
        for source in compute.sources:
            question = build.questions.get(source)
            label = build.labels.get(source)
            if question is None or label is None:
                todos.append(f"{source} is not a question in this survey")
                continue
            rows = build.rows.get(source, {})
            wanted = [rows[str(row)] for row in compute.rows if str(row) in rows] or (
                list(rows.values()) if question.options or question.matrix_items else []
            )
            if wanted and question.type in {"numeric", "allocation"}:
                terms.extend(f"({label}.{row}.val or 0)" for row in wanted)
            else:
                terms.append(f"({label}.val or 0)")
        if terms:
            code = f"{name}.val = " + " + ".join(terms)
    elif compute.kind == "straightline":
        source = compute.sources[0] if compute.sources else ""
        label = build.labels.get(source)
        if label is None:
            todos.append(f"{source or '(no source)'} is not a question in this survey")
        else:
            rows = build.rows.get(source, {})
            wanted = [rows[str(row)] for row in compute.rows if str(row) in rows]
            answers = (
                "[" + ", ".join(f"{label}.{row}.val" for row in wanted) + "]"
                if wanted
                else f"[row.val for row in {label}.rows]"
            )
            code = (
                f"answers = {answers}\n"
                f"{name}.val = 1 if len(answers) gt 1 and None not in answers and len(set(answers)) == 1 else 0"
            )
            if len(compute.sources) > 1:
                todos.append("only the first source is checked for straight-lining")
    elif compute.kind == "first":
        picks = []
        for source in compute.sources:
            question = build.questions.get(source)
            label = build.labels.get(source)
            if question is None or label is None:
                todos.append(f"{source} is not a question in this survey")
            elif question.type == "numeric" and not question.matrix_items:
                picks.append(f"{label}.val")
            elif question.type == "single_select" and not question.matrix_items:
                picks.append(f"(int({label}.selected.value) if {label}.any else None)")
            else:
                todos.append(f"cannot copy the answer of {source} ({question.type})")
        if picks:
            code = (
                f"for answer in [{', '.join(picks)}]:\n"
                f"    if answer is not None:\n"
                f"        {name}.val = answer\n"
                f"        break"
            )
    elif compute.kind == "count":
        terms = []
        for source in compute.sources:
            question = build.questions.get(source)
            label = build.labels.get(source)
            if question is None or label is None:
                todos.append(f"{source} is not a question in this survey")
                continue
            rows = build.rows.get(source, {})
            wanted = [rows[str(row)] for row in compute.rows if str(row) in rows] or list(
                rows.values()
            )
            if question.type in {"numeric", "allocation"}:
                terms.extend(f"(1 if ({label}.{row}.val or 0) > 0 else 0)" for row in wanted)
            elif question.type == "multi_select" and wanted:
                terms.extend(f"(1 if {label}.{row} else 0)" for row in wanted)
            elif question.type == "single_select" and wanted:
                terms.append(
                    "(1 if (" + " or ".join(f"{label}.{row}" for row in wanted) + ") else 0)"
                )
            else:
                todos.append(f"cannot count the answers of {source} ({question.type})")
        if terms:
            code = f"{name}.val = " + " + ".join(terms)
    else:
        source = compute.sources[0] if compute.sources else ""
        question = build.questions.get(source)
        label = build.labels.get(source)
        rows = build.rows.get(source, {})
        pairs = []
        for option in question.options if question else []:
            middle = range_midpoint(option.label)
            row = rows.get(str(option.code))
            if middle is not None and row:
                pairs.append(f"({label}.{row}, {middle:g})")
        if pairs:
            code = (
                f"for answer, middle in [{', '.join(pairs)}]:\n"
                f"    if answer:\n"
                f"        {name}.val = middle"
            )
            _note_warning(
                build,
                f"{variable.id}: check the midpoints worked out from the {source} answer ranges",
            )
        else:
            todos.append(f"no numeric ranges found in the answers of {source}")
    parent.append(ET.Comment(f" {variable.id}: {_comment(variable.definition)} "))
    if not code:
        parent.append(ET.Comment(f" PROGRAMMER TODO: compute {variable.id} "))
    node = add_element(
        parent,
        "float",
        label=name,
        optional="1",
        size="12",
        where="execute,survey,report",
    )
    add_element(node, "title", variable.label or variable.id)
    for note in todos:
        node.append(ET.Comment(f" PROGRAMMER TODO: {_comment(note)} "))
        _note_warning(build, f"{variable.id}: {note}")
    if code:
        add_element(parent, "exec", code)
    add_element(parent, "suspend")
    return CoverageItem(
        question_id=variable.id,
        label=name,
        element="float",
        status="partial" if todos or not code else "programmed",
        warnings=todos,
        punches=[],
    )


_AMOUNT = re.compile(r"\d[\d,]*(?:\.\d+)?\s*[kKmM]?")


# An id the questionnaire itself gives a hidden question: S2a, Q10a, S11, D3.
_QUESTIONNAIRE_ID = re.compile(r"[A-Za-z]{1,3}\d{1,3}[a-z]?")


def hidden_places(
    document: Questionnaire, loop_owner: dict[str, str], pinned: set[str]
) -> dict[str, list[DerivedVariable]]:
    """Hidden variables to compute right before the first question that uses them.

    The questionnaire lists its own hidden questions (S2a CODE AGE after S2), and those
    keep their place (``after``). Helpers the plan adds (a brand list for Q21, a
    least-fill split for a video) were placed at the start of the survey or right
    after their sources; scripters put them where the questionnaire uses them. A
    variable read by a quota, a link or device value, or one the questionnaire names
    is left where it is.

    Args:
        document: Questionnaire.
        loop_owner: Looped question id to the question that starts its loop.
        pinned: Questions that sit in a rotation; nothing is placed before them.

    Returns:
        Question id to the variables to emit before it, in definition order.
    """
    from app.engines.decipher_quota import expr_refs

    order = {question.id: index for index, question in enumerate(document.questions)}
    quota_refs: set[str] = set()
    if document.quotas:
        for marker in document.quotas.markers:
            quota_refs |= expr_refs(marker.when)
    variables = {variable.id: variable for variable in document.derived_variables}

    def mentions(text: str, name: str) -> bool:
        return re.search(rf"(?<![\w.]){re.escape(name)}(?![\w])", text) is not None

    texts = {question.id: question.model_dump_json(exclude_none=True) for question in document.questions}
    var_texts = {
        variable.id: variable.model_dump_json(exclude={"id", "label", "definition"}, exclude_none=True)
        for variable in document.derived_variables
    }

    def movable(variable: DerivedVariable) -> bool:
        return bool(
            (variable.values or variable.compute)
            and not variable.link_variable
            and not variable.device
            # Reason: a screen-out flag must stay inside the screener it ends.
            and not any(value.terminate for value in variable.values)
            and not variable.virtual
            and variable.id not in quota_refs
            and not _QUESTIONNAIRE_ID.fullmatch(variable.id)
        )

    def known_at(variable_id: str, seen: frozenset = frozenset()) -> float | None:
        """Position a variable is computed at when it stays put."""
        variable = variables.get(variable_id)
        if variable is None or variable_id in seen:
            return None
        if variable.after in order:
            return order[variable.after] + 0.5
        if variable.after in variables:
            return known_at(variable.after, seen | {variable_id})
        return -1.0

    def first_use(variable_id: str, seen: frozenset = frozenset()) -> int | None:
        uses: list[int] = []
        for question in document.questions:
            if question.id != variable_id and mentions(texts[question.id], variable_id):
                uses.append(order[loop_owner.get(question.id, question.id)])
        for other in document.derived_variables:
            if other.id == variable_id or other.id in seen or not mentions(var_texts[other.id], variable_id):
                continue
            if movable(other):
                found = first_use(other.id, seen | {variable_id})
                if found is not None:
                    uses.append(found)
            else:
                at = known_at(other.id)
                if at is not None:
                    uses.append(int(at) if at >= 0 else -1)
        return min(uses) if uses else None

    places: dict[str, list[DerivedVariable]] = {}
    for variable in document.derived_variables:
        if not movable(variable):
            continue
        use = first_use(variable.id)
        if use is None or use < 0:
            continue
        computed = known_at(variable.id)
        anchor = document.questions[use].id
        if anchor in pinned or (computed is not None and computed >= use):
            continue
        places.setdefault(anchor, []).append(variable)
    for anchor, moved in places.items():
        # Reason: a variable built from another moved one comes after it.
        ordered: list[DerivedVariable] = []
        pending = list(moved)
        while pending:
            ready = [
                item
                for item in pending
                if not any(
                    other is not item and other not in ordered and mentions(var_texts[item.id], other.id)
                    for other in pending
                )
            ] or pending[:1]
            ordered.extend(item for item in pending if item in ready)
            pending = [item for item in pending if item not in ready]
        places[anchor] = ordered
    return places


def range_midpoint(label: str) -> float | None:
    """The middle of an answer range: "25-34" is 29.5, "$50,000 to $74,999" is 62499.5.

    "Under 25" is half of 25 and "65 or older" is 65; a label without a number has none.

    Args:
        label: Answer wording.

    Returns:
        The midpoint, or None.
    """
    numbers = []
    for found in _AMOUNT.findall(label):
        text = found.replace(",", "").strip()
        scale = {"k": 1_000, "m": 1_000_000}.get(text[-1].lower(), 1)
        numbers.append(float(text.rstrip("kKmM").strip()) * scale)
    if len(numbers) >= 2:
        return (numbers[0] + numbers[1]) / 2
    if len(numbers) == 1:
        if re.search(r"\b(?:under|less than|below|fewer than|up to)\b|<", label, re.I):
            return numbers[0] / 2
        return numbers[0]
    return None


def _section_order(rotation: BlockRotation, build: SurveyBuild) -> str | None:
    """The Decipher label of the variable that orders a rotation's sections, if it can."""
    if not rotation.order_by:
        return None
    variable = build.questions.get(rotation.order_by)
    label = build.labels.get(rotation.order_by)
    rows = build.rows.get(rotation.order_by, {})
    if variable is None or label is None or len(rows) != len(rotation.groups):
        return None
    return label


def order_sections(root: ET.Element, build: SurveyBuild) -> None:
    """Put each ordered rotation's sections in the order its variable gives, with goto.

    Value k of the variable puts section k first and the rest in questionnaire order. As
    proven live on P#16126 (setting a block's order is ignored; goto works both ways): a
    goto at the start jumps to section k; after section k a goto returns to section 1;
    after section k-1 a goto skips section k, already done, to the section after it or
    past the rotation. The variable must be set before the rotation starts.
    """
    parents = {child: parent for parent in root.iter() for child in parent}
    for outer, sections, rotation in build.ordered_sections:
        name = build.labels[rotation.order_by]
        rows = list(build.rows.get(rotation.order_by, {}).values())
        labels = [section.get("label") for section in sections]
        if len(labels) != len(rows) or len(labels) < 2:
            continue
        parent = parents.get(outer)
        siblings = list(parent) if parent is not None else []
        after = next(
            (
                node.get("label")
                for node in siblings[siblings.index(outer) + 1 :]
                if node.get("label") and node.tag not in {"quota", "goto"}
            ),
            None,
        )
        if after is None:
            after = safe_label(f"{outer.get('label')}_end", build.used)
            add_element(outer, "block", label=after)
        for number in range(len(labels) - 1, 0, -1):
            goto = ET.Element("goto", {"target": labels[number], "cond": f"{name}.{rows[number]}"})
            goto.tail = "\n"
            outer.insert(0, goto)
        for number in range(len(sections) - 1, -1, -1):
            place = list(outer).index(sections[number]) + 1
            extra: list[ET.Element] = []
            if number >= 1:
                extra.append(
                    ET.Element("goto", {"target": labels[0], "cond": f"{name}.{rows[number]}"})
                )
            if number + 1 < len(labels) and number + 1 >= 1:
                skip_to = labels[number + 2] if number + 2 < len(labels) else after
                extra.append(
                    ET.Element("goto", {"target": skip_to, "cond": f"{name}.{rows[number + 1]}"})
                )
            for offset, goto in enumerate(extra):
                goto.tail = "\n"
                outer.insert(place + offset, goto)
        outer.insert(
            0,
            ET.Comment(
                f" Sections in the order {name} gives: value k puts section k first "
                "(goto forward and back). "
            ),
        )


def _rotation_places(document: Questionnaire, build: SurveyBuild) -> dict[str, tuple[int, int]]:
    """Map each rotated question to (rotation, section); rotations that cannot be built are dropped.

    A rotation is kept only when its sections are runs of consecutive questions that
    follow each other and sit in one module, so the blocks can wrap them.

    Args:
        document: Questionnaire.
        build: Shared build state, for warnings.

    Returns:
        Question id to (rotation index, section index).
    """
    order = {question.id: position for position, question in enumerate(document.questions)}
    places: dict[str, tuple[int, int]] = {}
    for which, rotation in enumerate(document.rotations):
        groups = [[q for q in group if q in order] for group in rotation.groups]
        groups = [sorted(group, key=order.__getitem__) for group in groups if group]
        flat = sorted((q for group in groups for q in group), key=order.__getitem__)
        positions = [order[q] for q in flat]
        modules = {(_module_for(document, q) or Module(id="", title="")).id for q in flat}
        contiguous = (
            positions == list(range(positions[0], positions[0] + len(positions)))
            if positions
            else False
        )
        sections_whole = all(
            [order[q] for q in group] == list(range(order[group[0]], order[group[0]] + len(group)))
            for group in groups
        )
        if (
            len(groups) < 2
            or not contiguous
            or not sections_whole
            or len(modules) > 1
            or any(q in places for q in flat)
        ):
            _note_warning(
                build,
                f"Section rotation not programmed (sections must be runs of consecutive questions): "
                f"{_comment(rotation.note or str(rotation.groups))[:160]}",
            )
            continue
        for group_index, group in enumerate(sorted(groups, key=lambda g: order[g[0]])):
            for question_id in group:
                places[question_id] = (which, group_index)
    return places


def _comment(text: str) -> str:
    """Text safe inside an XML comment."""
    return " ".join(text.split()).replace("--", "-")


def _note_warning(build: SurveyBuild, message: str) -> None:
    if message not in build.warnings:
        build.warnings.append(message)


def _block(survey: ET.Element, module: Module, build: SurveyBuild) -> ET.Element:
    """Open a Decipher block for one module stretch.

    Args:
        survey: Survey root.
        module: Module being entered.
        build: Shared build state.

    Returns:
        Block element.
    """
    block = add_element(survey, "block", label=safe_label(f"Block_{module.id}", build.used))
    block.append(ET.Comment(f" {module.title} "))
    return block


def _module_for(document: Questionnaire, question_id: str) -> Module | None:
    """Return the first module that lists a question.

    Args:
        document: Questionnaire.
        question_id: Question id.

    Returns:
        Module, or None when the question is unassigned.
    """
    for module in document.modules:
        if question_id in module.question_ids:
            return module
    return None


def _list_sources(document: Questionnaire) -> list[tuple[str, str]]:
    """Sample sources a ``list``-read variable names: (list value, title), without list 0."""
    found: dict[str, str] = {}
    for variable in document.derived_variables:
        if variable.link_variable != "list":
            continue
        for value in variable.values:
            for link in value.link_values:
                text = link.strip()
                if text.isdigit() and text != "0":
                    found.setdefault(text, value.label)
    return sorted(found.items(), key=lambda pair: int(pair[0]))


def _samples(
    survey: ET.Element,
    link_variables: list[str] | None = None,
    lists: list[tuple[str, str]] | None = None,
) -> None:
    """Add the open-link sample source required to test an imported survey.

    Args:
        survey: Survey root.
        link_variables: Variables read from the survey link (?country=US), declared on the
            source so Decipher records them and conditions can use them.
        lists: More sample sources, (list value, title), for a sample-source variable read
            from ``list``; without them Decipher sends ``list=8`` to the first source
            (checked live on selfserve/563/261207).
    """
    sources = add_element(survey, "samplesources", default="0")
    for value, title in [("0", "Open Survey"), *(lists or [])]:
        source = add_element(sources, "samplesource", list=value)
        add_element(source, "title", title)
        for name in link_variables or []:
            # Reason: ``list`` is Decipher's own sample-source variable, always recorded.
            if name != "list":
                add_element(source, "var", name=name)
        add_element(
            source,
            "invalid",
            "You are missing information in the URL. Please verify the URL with the original invite.",
        )
        add_element(source, "completed", "It seems you have already completed this survey.")
        add_element(source, "exit", "Thank you for taking our survey.", cond="terminated")
        add_element(
            source,
            "exit",
            "Thank you for taking our survey. Your efforts are greatly appreciated!",
            cond="qualified",
        )
        add_element(source, "exit", "Thank you for taking our survey.", cond="overquota")


def _survey_name(title: str) -> str:
    """Return a Decipher survey name derived from the title.

    Args:
        title: Questionnaire title.

    Returns:
        A letter-leading name of at most 40 characters.
    """
    cleaned = re.sub(r"[^A-Za-z0-9]", "", title)
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"Survey{cleaned}"
    return cleaned[:40] or "Survey"


def _xml_issues(xml: str, items: list[CoverageItem]) -> list[str]:
    """Check that the programmed XML is well-formed and complete.

    Args:
        xml: Survey document.
        items: Coverage rows that must appear as labels.

    Returns:
        Fatal issues.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        return [f"The survey XML is not well-formed ({exc})."]
    labels = [
        element.get("label")
        for element in root.iter()
        if element.get("label") and element.tag not in _SCOPED_TAGS
    ]
    issues: list[str] = []
    if len(labels) != len(set(labels)):
        issues.append("Decipher labels must be unique.")
    for element in root.iter():
        scoped = [
            child.get("label")
            for child in list(element)
            if child.tag in _SCOPED_TAGS and child.get("label")
        ]
        if len(scoped) != len(set(scoped)):
            parent = element.get("label") or element.tag
            issues.append(f"Labels inside {parent} must be unique.")
    for element in root.iter():
        if element.tag not in _QUESTION_TAGS:
            continue
        for tag in ("row", "col", "choice"):
            group = [child for child in element if child.tag == tag]
            valued = [child for child in group if child.get("value") is not None]
            if valued and len(valued) != len(group):
                # Reason: Decipher rejects a question where only some rows or columns have a value.
                issues.append(
                    f"In {element.get('label')}, some {tag}s have a value and others don't; "
                    "Decipher needs all or none."
                )
    for loop in root.iter("loop"):
        # Reason: Decipher copies a loop's body once per item; a question label without the
        # item in it is then defined several times and the upload is rejected.
        for element in loop.iter():
            if element.tag in _QUESTION_TAGS and "[loopvar:" not in (element.get("label") or ""):
                issues.append(
                    f"{element.get('label')} is inside loop {loop.get('label')}, so its label needs "
                    "[loopvar: label] or Decipher defines it once per item."
                )
    known = set(labels)
    for item in items:
        if item.label not in known:
            issues.append(f"{item.question_id} is missing from the survey XML.")
    for element in root.iter("goto"):
        target = element.get("target")
        if target not in known:
            issues.append(f"Goto target {target} does not exist.")
    seen: set[str] = set()
    for element in root.iter():
        condition = element.get("cond")
        if not condition:
            continue
        for match in _COND_REF.finditer(condition):
            name = match.group(1)
            if _ROW_NAME.match(name) or name in known or name in seen:
                continue
            seen.add(name)
            issues.append(f"Condition refers to unknown question {name}.")
    issues.extend(_cell_issues(root))
    return issues


def _cell_issues(root: ET.Element) -> list[str]:
    """Rows and columns a condition or exec names that the question doesn't have.

    Decipher accepts such a survey, then stops it with "Fatal error when executing
    user-defined code" when a respondent reaches the reference.

    Args:
        root: Parsed survey.

    Returns:
        One issue per missing row or column.
    """
    parts: dict[str, set[str]] = {}
    for element in root.iter():
        if element.tag in _QUESTION_TAGS and element.get("label"):
            parts[element.get("label") or ""] = {
                child.get("label") or "" for child in element if child.tag in _SCOPED_TAGS
            }
    issues: list[str] = []
    seen: set[tuple[str, str]] = set()
    for element in root.iter():
        code = [element.get(name) for name in ("cond", "rowCond", "colCond", "choiceCond")]
        if element.tag in {"exec", "validate"}:
            code.append(element.text)
        for text in filter(None, code):
            for match in _CELL_REF.finditer(text):
                name = match.group(1)
                if name not in parts:
                    continue
                for cell in match.group(2).strip(".").split("."):
                    if cell in parts[name] or (name, cell) in seen:
                        continue
                    seen.add((name, cell))
                    issues.append(
                        f"{name}.{cell} is used in a condition or exec, but {name} has no row or "
                        f"column {cell}; Decipher stops the survey when a respondent reaches it."
                    )
    return issues


def _media_files(document: Questionnaire) -> list[MediaFile]:
    """The files the survey shows, once each, for its static folder."""
    files: dict[str, MediaFile] = {}
    for item in document.media:
        if not item.file_id or not item.filename:
            continue
        files.setdefault(
            item.filename, MediaFile(filename=item.filename, file_id=item.file_id, kind=item.kind)
        )
    return list(files.values())
