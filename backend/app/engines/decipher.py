"""Compile a questionnaire into importable Forsta Decipher survey XML."""

import re
import xml.etree.ElementTree as ET

from app.engines.decipher_expr import punch_maps, safe_label, skip_hides, translate
from app.engines.decipher_markup import SurveyBuild, _term, add_element, qualified
from app.engines.decipher_questions import emit_loop, emit_question, loop_plan
from app.engines.decipher_quota import QuotaBuild, build_quotas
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
from app.schemas.questionnaire import DerivedVariable, Module, Questionnaire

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
    from app.engines.decipher_modules import with_lookups

    document = with_lookups(document)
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
    derived_after: dict[str | None, list] = {}
    for variable in document.derived_variables:
        if variable.values or variable.compute:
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
    loops, inside_loop = loop_plan(document.questions)
    loop_owner = {inner.id: owner for owner, body in loops.items() for inner in body}
    quotas = build_quotas(document, build, loop_owner)
    calls: dict[str | None, list] = {}
    for call in quotas.calls:
        calls.setdefault(call.after, []).append(call)

    def emit_quotas(target: ET.Element, after: str | None) -> None:
        for call in calls.pop(after, []):
            target.append(ET.Comment(f" Quotas: {', '.join(call.tables)} (quota.xls) "))
            add_element(target, "quota", label=call.label, sheet=call.sheet)

    emit_quotas(survey, None)
    rotation_of = _rotation_places(document, build)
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
        target = parent
        place = rotation_of.get(question.id)
        if place is None:
            rotation = section = None
        else:
            which, group = place
            if rotation is None or rotation[0] != which:
                outer = add_element(
                    parent,
                    "block",
                    label=safe_label(f"BLK_Rotate{which + 1}", build.used),
                    randomizeChildren="1",
                )
                note = document.rotations[which].note
                if note:
                    outer.append(ET.Comment(f" {_comment(note)} "))
                rotation, section = (which, outer), None
            if section is None or section[0] != group:
                inner = add_element(
                    rotation[1],
                    "block",
                    label=safe_label(f"BLK_Rotate{which + 1}_{group + 1}", build.used),
                    randomize="1",
                )
                section = (group, inner)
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
                sheet=sheet, label=f"quota_{sheet}", after=None, tables=[str(table[0][0])[4:]]
            )
        )
    sheets[0] = defines
    return QuotaBuild(sheets=sheets, calls=calls, warnings=quotas.warnings)


def _survey_element(attributes: dict[str, str]) -> ET.Element:
    """The survey root with Decipher's prefixed attributes declared."""
    return ET.Element("survey", {qualified(key): value for key, value in attributes.items()})


GROUP_ROWS = """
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


def first_row(question, label):
    order = [row.index for row in question.rows.order]
    wanted = [row.index for row in question.rows if row.label == label]
    if wanted and wanted[0] in order:
        order.remove(wanted[0])
        order.insert(0, wanted[0])
        question.rows.order = order
"""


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
        elif value.when is None:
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
    parent.append(ET.Comment(f" {variable.id}: {_comment(variable.definition)} "))
    if variable.assign and not variable.multiple and not lines:
        lines = _assignment(parent, variable, name, rows, build)
    # Reason: read from the link at the start, or chosen by the quota system, the exec
    # must sit inside its own hidden question; Decipher rejects a reference to a question
    # it has not reached yet.
    inside = bool(variable.link_variable or (variable.assign and lines))
    if lines and not inside:
        add_element(parent, "exec", "\n".join(lines))
    elif not lines:
        parent.append(
            ET.Comment(f" PROGRAMMER TODO: assign {variable.id} ({_comment(variable.definition)}) ")
        )
    node = add_element(
        parent,
        "checkbox" if variable.multiple else "radio",
        label=name,
        optional="1",
        where="execute,survey,report",
        **({"atleast": "0"} if variable.multiple else {}),
    )
    add_element(node, "title", variable.label or variable.id)
    if lines and inside:
        add_element(node, "exec", "\n".join(lines))
    for value in variable.values:
        add_element(
            node,
            "row",
            value.label,
            label=rows[str(value.code)],
            value=None if variable.multiple else str(value.code),
        )
    for note in variable.unresolved:
        node.append(ET.Comment(f" PROGRAMMER TODO: {_comment(note)} "))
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
    if inside:
        # Reason: questions on the same page cannot read it until the page is submitted.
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


def _assignment(
    parent: ET.Element,
    variable: DerivedVariable,
    name: str,
    rows: dict[str, str],
    build: SurveyBuild,
) -> list[str]:
    """Code that gives each respondent one value: the least-filled one, or one at random.

    Least fill uses Decipher's quota system: one unlimited cell per value on its own quota
    sheet, so Decipher gives each respondent the value with the fewest completes so far,
    and the hidden question reads which marker was set.

    Returns:
        The exec lines; the quota call is appended to ``parent`` first.
    """
    condition = (
        translate(
            variable.assign_when,
            build.questions,
            build.labels,
            build.rows,
            build.cols,
            build.issues,
        )
        if variable.assign_when is not None
        else None
    )
    if variable.assign == "random":
        line = f"{name}.val = random.choice({name}.rows).index"
        return [f"if {condition}:\n    {line}" if condition else line]
    sheet = f"Assign_{name}"[:31]
    markers = [(value, f"{name}_{value.code}"[:40]) for value in variable.values]
    build.assignments.append(
        (
            sheet,
            [[marker, "plus", value.label] for value, marker in markers],
            [[f"# = {variable.label or variable.id}"], *[[marker, "inf"] for _, marker in markers]],
        )
    )
    add_element(
        parent, "quota", label=safe_label(f"quota_{sheet}", build.used), sheet=sheet, cond=condition
    )
    lines = []
    for value, marker in markers:
        keyword = "if" if not lines else "elif"
        lines.append(
            f"{keyword} hasMarker({marker!r}):\n    {name}.val = {name}.{rows[str(value.code)]}.index"
        )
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
    if code:
        add_element(parent, "exec", code)
    else:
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
    return CoverageItem(
        question_id=variable.id,
        label=name,
        element="float",
        status="partial" if todos or not code else "programmed",
        warnings=todos,
        punches=[],
    )


_AMOUNT = re.compile(r"\d[\d,]*(?:\.\d+)?\s*[kKmM]?")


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


def _samples(survey: ET.Element, link_variables: list[str] | None = None) -> None:
    """Add the open-link sample source required to test an imported survey.

    Args:
        survey: Survey root.
        link_variables: Variables read from the survey link (?country=US), declared on the
            source so Decipher records them and conditions can use them.
    """
    sources = add_element(survey, "samplesources", default="0")
    source = add_element(sources, "samplesource", list="0")
    add_element(source, "title", "Open Survey")
    for name in link_variables or []:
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
