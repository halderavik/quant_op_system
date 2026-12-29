"""Shared Decipher element helpers."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from app.engines.decipher_expr import combined_condition, piped_sources, safe_label, translate
from app.engines.decipher_styles import STYLE_NAMESPACES
from app.schemas.decipher import CoverageItem, Punch
from app.schemas.expression import Comparison
from app.schemas.questionnaire import Option, Pipe, ProgrammingSpec, Question

# Reason: Decipher's ss:, html:, and builder: attributes must be declared for the file
# to be well-formed; registering keeps the same prefixes whenever the tree is written.
DECIPHER_NAMESPACES = {
    "ss": "http://decipherinc.com/ss",
    "html": "http://decipherinc.com/html",
    "builder": "http://decipherinc.com/builder",
}
for _prefix, _uri in DECIPHER_NAMESPACES.items():
    ET.register_namespace(_prefix, _uri)


def qualified(name: str) -> str:
    """Turn ``ss:listDisplay`` into ElementTree's ``{uri}listDisplay``."""
    prefix, _, local = name.partition(":")
    if local and prefix in DECIPHER_NAMESPACES:
        return f"{{{DECIPHER_NAMESPACES[prefix]}}}{local}"
    if local and prefix in STYLE_NAMESPACES:
        return f"{{{STYLE_NAMESPACES[prefix]}}}{local}"
    return name


@dataclass
class SurveyBuild:
    """Labels and maps shared while the survey XML is built."""

    questions: dict[str, Question]
    labels: dict[str, str]
    rows: dict[str, dict[str, str]]
    cols: dict[str, dict[str, str]]
    hides: dict[str, list[str]]
    used: set[str]
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Screen-out flags wait until this question, then end the interview together.
    terminate_after: str | None = None
    order: dict[str, int] = field(default_factory=dict)
    deferred_terms: list[tuple[str, str, str]] = field(default_factory=list)
    needs_group_rows: bool = False
    # Row-order execs placed before their question, with the question element.
    row_orders: list = field(default_factory=list)
    # (question element, question) whose category headers are added once it has rows.
    group_headers: list = field(default_factory=list)
    # Row groups shuffled as wholes, by question label: lists of row labels.
    row_groups: dict = field(default_factory=dict)
    # Section rotations ordered by a variable: (outer block, section blocks, rotation).
    ordered_sections: list = field(default_factory=list)
    # MaxDiff and conjoint designs by question id.
    designs: dict = field(default_factory=dict)
    # Least-fill assignments: (sheet, defines rows, table rows) for quota.xls.
    assignments: list = field(default_factory=list)
    # Tab-delimited files the survey reads (lookup tables, autosuggest lists), by name.
    data_files: dict = field(default_factory=dict)
    # Hidden and derived variables by id, for loops over a variable's values.
    variables: dict = field(default_factory=dict)
    # Per-row conditions of piped rows that keep their own codes: question id -> code -> cond.
    row_conds: dict = field(default_factory=dict)


def spec_of(question: Question) -> ProgrammingSpec:
    """The question's programming spec, or the defaults."""
    return question.programming or ProgrammingSpec()


# Respondent-facing elements whose text may carry the questionnaire's formatting.
RICH_TAGS = {"title", "comment", "row", "col", "choice", "noanswer", "html", "group", "loopvar"}
# Inline formatting kept from the questionnaire; anything else stays literal text.
_INLINE = re.compile(r"<(/?)(b|i|u|em|strong|sup|sub|br)\s*(/?)>", re.I)


def plain_text(text: str) -> str:
    """Text without the inline formatting tags ``set_rich_text`` renders."""
    return _INLINE.sub("", text or "")


def set_rich_text(node: ET.Element, text: str) -> None:
    """Set an element's text, rendering <b>, <i>, <u> (and em, strong, sup, sub, br) as markup.

    Questionnaires carry emphasis ("have you <b>seen</b> this brand") and italic
    respondent instructions. Written as plain text, ElementTree escapes the tags and
    respondents see "&lt;b&gt;". Unbalanced tags are dropped rather than guessed at.

    Args:
        node: Element to fill; it must have no children yet.
        text: Text with optional inline tags.
    """
    if not _INLINE.search(text):
        node.text = text
        return
    stack = [node]
    last: ET.Element | None = None
    position = 0
    node.text = ""

    def put(piece: str) -> None:
        if not piece:
            return
        if last is not None and last in list(stack[-1]):
            last.tail = (last.tail or "") + piece
        else:
            stack[-1].text = (stack[-1].text or "") + piece

    for match in _INLINE.finditer(text):
        put(text[position : match.start()])
        position = match.end()
        closing, name, selfclosing = match.group(1), match.group(2).lower(), match.group(3)
        if name == "br" or selfclosing:
            last = ET.SubElement(stack[-1], name)
        elif not closing:
            child = ET.SubElement(stack[-1], name)
            stack.append(child)
            last = None
        elif len(stack) > 1 and stack[-1].tag == name:
            last = stack.pop()
        # Reason: a stray closing tag is dropped.
    put(text[position:])
    if node.text == "":
        node.text = None
    if len(stack) > 1:
        # Reason: an unclosed tag would swallow the rest of the text; flatten it instead.
        node.clear()
        node.text = plain_text(text)


def add_element(
    parent: ET.Element, tag: str, text: str | None = None, **attrs: object
) -> ET.Element:
    """Append an element, omitting empty attributes.

    Args:
        parent: Parent element.
        tag: Decipher tag.
        text: Text content.
        attrs: Attributes. None and empty strings are omitted.

    Returns:
        New element.
    """
    clean = {
        qualified(key): str(value)
        for key, value in attrs.items()
        if value is not None and value != ""
    }
    node = ET.SubElement(parent, tag, clean)
    if text is not None:
        if tag in RICH_TAGS:
            set_rich_text(node, text)
        else:
            node.text = text
    return node


def _question_element(
    parent: ET.Element,
    tag: str,
    question: Question,
    build: SurveyBuild,
    **attrs: object,
) -> ET.Element:
    """Create a question element with its condition, title, and notes.

    Args:
        parent: Parent element.
        tag: Decipher tag.
        question: Question.
        build: Shared build state.
        attrs: Extra attributes such as size.

    Returns:
        Question element.
    """
    _notes(parent, question)
    spec = spec_of(question)
    shuffle = []
    shuffles_rows, shuffle_by, problem = row_order(question, build)
    if problem:
        _warn(build, problem)
    if shuffles_rows:
        shuffle.append("rows")
    if spec.randomize_columns:
        shuffle.append("cols")
    row_cond = None
    if spec.row_condition and spec.row_condition.source in build.labels:
        source = build.labels[spec.row_condition.source]
        column = spec.row_condition.column
        column_label = build.cols.get(spec.row_condition.source, {}).get(str(column))
        if column is not None and column_label:
            source = f"{source}[row].{column_label}"
            row_cond = source if spec.row_condition.mode != "not_selected" else f"not {source}"
        row_cond = (
            row_cond
            or {
                "selected": f"{source}[row]",
                "not_selected": f"not {source}[row]",
                "positive": f"{source}[row].ival gt 0",
            }[spec.row_condition.mode]
        )
        own = _own_rows(question, build.questions.get(spec.row_condition.source), build)
        if own and spec.row_condition.mode != "not_selected":
            # Reason: answers the source list does not have (Not sure, None of these)
            # are always shown; only the copied items follow the earlier answer.
            # Reason: the label comes first. ``Q7[row]`` for a row Q7 does not have stops the
            # survey with a fatal error (checked live on P#16126 Q8).
            row_cond = f"row.label in {own!r} or ({row_cond})"
        per_row = _per_row_conditions(question, column_label if column is not None else None, own, build)
        if per_row is not None:
            # Reason: the rows keep the questionnaire's codes, which differ from the
            # source's, so each row names its source row instead of a rowCond.
            build.row_conds[question.id] = per_row
            row_cond = None
        _check_piped_rows(question, build)
    _autofill(parent, tag, question, build)
    if spec.reverse_when is not None:
        # Reason: Decipher keeps an order set before a question only when it shuffles rows,
        # and then does not shuffle again (checked live on P#16126 Q16).
        name = build.labels[question.id]
        test = translate(
            spec.reverse_when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        add_element(
            parent,
            "exec",
            f"{name}.rows.order = [r.index for r in {name}.rows][::-1 if ({test}) else 1]",
        )
        if "rows" not in shuffle:
            shuffle.insert(0, "rows")
    later = later_refs(question, build)
    # Reason: a condition on a question asked later is never true when this one is reached,
    # so it would hide the question from everyone; ask it and leave the base to the programmer.
    shown = question.model_copy(update={"display_if": None}) if later else question
    node = add_element(
        parent,
        tag,
        label=build.labels[question.id],
        # Reason: optional="0" is Decipher's default; scripters leave it out.
        optional=None if question.required else "1",
        cond="0"
        if spec.hidden
        else _with_item_base(
            _with_piped_base(_condition(shown, build), question, build), question, build
        ),
        shuffle=",".join(shuffle) or None,
        shuffleBy=shuffle_by,
        sortRows="asc,survey" if spec.sort_alphabetically else None,
        rowCond=row_cond,
        **attrs,
    )
    _titles(node, question, build)
    _validations(node, question, build)
    if later:
        note = (
            f"the file asks this only when {', '.join(later)} is answered, but "
            f"{'it comes' if len(later) == 1 else 'they come'} later in the survey. "
            "Asked of everyone until the base is confirmed."
        )
        node.append(ET.Comment(f" PROGRAMMER TODO: {_comment_body(note)} "))
        _warn(build, f"{question.id}: {note}")
    for note in spec.unresolved:
        node.append(ET.Comment(f" PROGRAMMER TODO: {_comment_body(note)} "))
        _warn(build, f"{question.id}: {note}")
    order_lines: list[str] = []
    if spec.keep_together and len(spec.group_names) == len(spec.keep_together):
        build.group_headers.append((node, question))
    if spec.keep_together:
        groups = []
        for group in spec.keep_together:
            labels = [build.rows.get(question.id, {}).get(str(code)) for code in group]
            labels = [label for label in labels if label]
            if len(labels) > 1:
                groups.append(labels)
        if groups and "rows" in shuffle:
            # Reason: groups shuffled as wholes, each with its anchored rows (its "Other")
            # last; finish_row_orders() writes the call, which replaces the plain shuffle.
            build.row_groups[build.labels[question.id]] = groups
            build.needs_group_rows = True
            order_lines.append("pass")
        else:
            order_lines.extend(
                f"group_rows({build.labels[question.id]}, {labels!r})" for labels in groups
            )
    if spec.first_options:
        lines = []
        for item in spec.first_options:
            row = build.rows.get(question.id, {}).get(str(item.code))
            if row is None:
                continue
            condition = translate(
                item.when, build.questions, build.labels, build.rows, build.cols, build.issues
            )
            lines.append(f"if {condition}:\n    first_row({build.labels[question.id]}, {row!r})")
        if lines:
            order_lines.extend(lines)
    if order_lines:
        build.needs_group_rows = True
        # Reason: an exec inside a question runs after its page is shown, so a reorder
        # there never reaches the respondent. It runs before the question instead, and
        # does the row shuffle itself (checked live on P#16126), which needs the rows:
        # finish_row_orders() adds that once the question is complete.
        order = ET.Element("exec")
        order.text = "\n".join(order_lines)
        parent.insert(list(parent).index(node), order)
        build.row_orders.append((order, node))
    return node


def group_headers(node: ET.Element, question: Question, build: "SurveyBuild") -> None:
    """Category headers as Decipher ``<group>`` elements over the rows they hold.

    Decipher refuses a list where some rows have a group and others none, so rows in
    no category (Other, None of these) get a last group of their own that stays last.
    Headers show in their written order unless the groups shuffle too, so a shuffled
    list shuffles ``rows,groups`` (checked live on P#16126, Q17 and Q33).
    """
    groups, names = spec_of(question).keep_together, spec_of(question).group_names
    rows = {row.get("label"): row for row in node.findall("row")}
    if not rows:
        return
    codes = build.rows.get(question.id, {})
    first = next(index for index, child in enumerate(node) if child.tag == "row")
    headers: list[ET.Element] = []
    for number, (codes_in, name) in enumerate(zip(groups, names, strict=True), start=1):
        header = ET.Element("group", label=f"g{number}")
        set_rich_text(header, name)
        headers.append(header)
        for code in codes_in:
            row = rows.get(codes.get(str(code)) or "")
            if row is not None:
                row.set("groups", f"g{number}")
    loose = [row for row in rows.values() if not row.get("groups")]
    if loose:
        header = ET.Element("group", label=f"g{len(groups) + 1}", randomize="0")
        set_rich_text(header, "Other")
        headers.append(header)
        for row in loose:
            row.set("groups", header.get("label") or "")
    for offset, header in enumerate(headers):
        node.insert(first + offset, header)
    if "rows" in (node.get("shuffle") or ""):
        node.set("shuffle", "rows,groups")


def _titles(node: ET.Element, question: Question, build: "SurveyBuild | None" = None) -> None:
    """Add the respondent title and instruction, with piped answers filled in.

    Args:
        node: Question element.
        question: Question.
        build: Shared build state, for piping.
    """
    text, instruction = split_instruction(question.text, question.instruction)
    title = add_element(
        node, "title", _variant_title(_piped(text, question, build), question, build)
    )
    for image in spec_of(question).images:
        name = image_file(image)
        ET.SubElement(title, "br")
        ET.SubElement(title, "img", {"src": f"[rel {name}]", "width": "auto"})
        if build is not None:
            _warn(build, f"{question.id}: upload {name} to the survey's static files ({image})")
    if not instruction and not spec_of(question).hidden and "where" not in node.attrib:
        # Reason: the client standard is an instruction on every question (P#16126 review).
        instruction = standard_instruction(question)
    if instruction:
        add_element(node, "comment", instruction_markup(_piped(instruction, question, build)))


# The house instruction for a question type, used when the questionnaire gives none.
STANDARD_INSTRUCTIONS = {
    "single_select": "Please select one.",
    "screener": "Please select one.",
    "multi_select": "Please select all that apply.",
    "rating": "Please select one.",
    "numeric": "Please enter a number.",
    "text": "Please type your answer.",
    "grid": "Please select one answer per row.",
    "matrix": "Please select one answer per row.",
    "rank": "Please rank the items.",
    "allocation": "Please enter a number for each item.",
    "date": "Please enter a date.",
    "maxdiff": "Please select one most and one least.",
    "conjoint": "Please select one.",
}


def standard_instruction(question: Question) -> str | None:
    """The house instruction for a question with none of its own."""
    if question.type in ("grid", "matrix") and spec_of(question).multiple:
        return "Please select all that apply for each row."
    return STANDARD_INSTRUCTIONS.get(question.type)


_BARE_VERB = re.compile(
    r"^(\s*(?:<[^>]+>\s*)*)(Select|Name|Rank|Enter|Type|Write|Choose|Drag|Click|Tap|Check|Pick|Move|Slide|Use|Answer|Think|Read|Look|Watch|View)\b"
)


def please(text: str) -> str:
    """Start each instruction sentence that opens with a bare verb with "Please".

    Reason: the client standard (P#16126 review) is "Please select one.", not "Select one.".
    """
    parts = re.split(r"(?<=[.!?])(\s+)", text)
    return "".join(_BARE_VERB.sub(lambda m: f"{m.group(1)}Please {m.group(2).lower()}", part) for part in parts)


def instruction_markup(text: str) -> str:
    """A respondent instruction in house style: italic, ending with a full stop.

    Reviewers ask for every instruction ("Please select one.") in italics and with
    the same closing punctuation.

    Args:
        text: Instruction wording, possibly with inline tags.

    Returns:
        The wording wrapped in ``<i>``.
    """
    text = please(text.strip())
    if not text:
        return text
    if re.search(r"[\w)]$", plain_text(text)) and not re.search(r"[.!?:]\s*(?:</\w+>\s*)*$", text):
        text += "."
    return text if re.match(r"\s*<i>", text) else f"<i>{text}</i>"


def _variant_title(text: str, question: Question, build: "SurveyBuild | None") -> str:
    """The wording, or another market's wording when its condition holds.

    The choice is made in the survey with ``${...}``. Wording that already pipes an
    answer keeps one version, with a warning, because a pipe cannot sit inside the choice.
    """
    variants = spec_of(question).text_variants
    if build is None or not variants:
        return text
    if "${" in text or any("[" in variant.text and "]" in variant.text for variant in variants):
        _warn(
            build,
            f"{question.id}: wording that changes by market is kept as one version, because it also pipes an answer.",
        )
        return text
    return _choose_text(text, [(variant.when, variant.text) for variant in variants], build)


def _choose_text(default: str, choices: list, build: "SurveyBuild") -> str:
    """``${"A" if cond1 else "B" if cond2 else "default"}``: the first text whose condition holds."""
    import json

    parts = []
    for when, text in choices:
        condition = translate(
            when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        parts.append(f"{json.dumps(text)} if ({condition}) else ")
    return "${" + "".join(parts) + json.dumps(default) + "}"


# "(Please select one.)", "Select all that apply.", "Please type your answer below."
_TRAILING_INSTRUCTION = re.compile(
    r"\s*(\(\s*(?:please\s+)?(?:select|choose|check|mark|tick|rank|enter|type|write)\b[^()]*\)|"
    r"(?<=[?:])\s*(?:please\s+)?(?:select|choose|check|mark|tick)\s+(?:one|all|up\s+to|only|the|your)\b[^?]*)\s*$",
    re.I,
)


def split_instruction(text: str, instruction: str | None) -> tuple[str, str | None]:
    """Move a respondent instruction at the end of the wording to the instruction line.

    Programmers show "(Please select one.)" or "Select all that apply." under the
    question rather than in it. Nothing moves when the question already has an
    instruction or the wording would be left empty.

    Args:
        text: Question wording.
        instruction: The question's own instruction line.

    Returns:
        Wording and instruction.
    """
    if instruction:
        return text, instruction
    match = _TRAILING_INSTRUCTION.search(text or "")
    if not match or not text[: match.start()].strip():
        return text, instruction
    moved = match.group(1).strip().strip("()").strip()
    return text[: match.start()].rstrip(), moved[:1].upper() + moved[1:]


_IMAGE_FILE = re.compile(r"[\w.-]+\.(?:png|jpe?g|gif|webp|svg|mp4)$", re.I)


def image_file(image: str) -> str:
    """The file name to reference: the name the questionnaire gives, or one made from its description."""
    image = image.strip()
    if _IMAGE_FILE.fullmatch(image):
        return image
    stem = re.sub(r"[^A-Za-z0-9]+", "_", image).strip("_")[:40] or "image"
    return f"{stem}.png"


def _piped(text: str, question: Question, build: "SurveyBuild | None") -> str:
    """Replace each pipe placeholder with the Decipher expression for that answer."""
    if build is None:
        return text
    for pipe in spec_of(question).pipes:
        if pipe.choices and pipe.placeholder in text:
            text = text.replace(pipe.placeholder, _chosen_words(pipe, build))
            continue
        if pipe.placeholder and pipe.placeholder in text and pipe.source in build.labels:
            if pipe.option is not None:
                row = build.rows.get(pipe.source, {}).get(str(pipe.option))
                if row is None:
                    continue
                expression = "${" + f"{build.labels[pipe.source]}.{row}.open" + "}"
            else:
                expression = _pipe_expression(pipe.source, build)
            # Reason: B3 scripters show piped text in bold so it reads as inserted.
            text = text.replace(pipe.placeholder, f"<b>{expression}</b>")
    return text


def _chosen_words(pipe: Pipe, build: "SurveyBuild") -> str:
    """Fixed words by condition, else the piped answer (or the last words, with no source)."""
    choices = list(pipe.choices)
    if pipe.source in build.labels:
        otherwise = _pipe_expression(pipe.source, build)[2:-1]
        otherwise = f"({otherwise})"
    else:
        otherwise = _quoted(choices.pop().text)
    parts = [
        f"{_quoted(choice.text)} if ("
        + translate(
            choice.when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        + ") else "
        for choice in choices
    ]
    return "<b>${" + "".join(parts) + otherwise + "}</b>"


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def listed_condition(entries: list, code: object, build: SurveyBuild) -> str | None:
    """When a row or column with ``ListCondition`` entries shows, or None for always."""
    from app.engines.decipher_questions import _loop_label

    every: list[str] = []
    parts: list[str] = []
    for entry in entries:
        if str(entry.code) != str(code):
            continue
        if entry.when is None:
            every += [_loop_label(item) for item in entry.items]
            continue
        test = translate(
            entry.when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        # Reason: the item is compared inside a tuple; "'[loopvar: label]' in '12'" would
        # match text, so item 1 would also match 12.
        names = "".join(f"{_loop_label(item)!r}, " for item in entry.items).strip()
        parts.append(f"('[loopvar: label]' in ({names}) and {test})" if names else test)
    if every:
        names = "".join(f"{name!r}, " for name in dict.fromkeys(every)).strip()
        parts.insert(0, f"'[loopvar: label]' in ({names})")
    return " or ".join(parts) or None


def column_condition(question: Question, option: Option, build: SurveyBuild) -> str | None:
    """When a grid column shows: its planned condition, and the list it belongs to."""
    spec = spec_of(question)
    parts = [
        translate(item.when, build.questions, build.labels, build.rows, build.cols, build.issues)
        for item in spec.option_conditions
        if str(item.code) == str(option.code)
    ]
    listed = listed_condition(spec.item_columns, option.code, build)
    if listed:
        parts.append(listed)
    return parts[0] if len(parts) == 1 else " and ".join(f"({part})" for part in parts) or None


def _with_item_base(cond: str | None, question: Question, build: SurveyBuild) -> str | None:
    """Ask a question whose columns are picked per respondent only when some were picked."""
    base = listed_condition(spec_of(question).item_base, "", build)
    if not base:
        return cond
    return f"({cond}) and ({base})" if cond else f"({base})"


def block_cells(node: ET.Element, question: Question, build: SurveyBuild) -> None:
    """Refuse answers in the cells the questionnaire's table leaves unticked, and hide them.

    Decipher has no per-cell condition, so a ``<validate>`` refuses such an answer and a
    script hides the box (checked live on P#16126 Q8).
    """
    cells = spec_of(question).blocked_cells
    if not cells:
        return
    name = build.labels[question.id]
    rows = build.rows.get(question.id, {})
    cols = build.cols.get(question.id, {})
    blocked = {
        rows.get(str(cell.row), f"r{cell.row}"): [cols.get(str(c), f"c{c}") for c in cell.columns]
        for cell in cells
    }
    add_element(
        node,
        "validate",
        f"blocked = {blocked!r}\n"
        f"for r in {name}.rows:\n"
        f"    for c in {name}.cols:\n"
        f"        if c.label in blocked.get(r.label, []) and {name}[r][c]:\n"
        '            error("That answer is not available for this column.", row=r, col=c)',
    )
    # Reason: inputs are named by the row's and column's position in the XML. The positions
    # are written out, since Decipher ends ``${...}`` at the first ``}`` and a dict inside
    # it stopped the survey with a fatal error (checked live on P#16126 Q8).
    row_at = {row.get("label"): index for index, row in enumerate(node.findall("row"))}
    col_at = {col.get("label"): index for index, col in enumerate(node.findall("col"))}
    pairs = [
        [col_at[col], row_at[row]]
        for row, columns in blocked.items()
        for col in columns
        if row in row_at and col in col_at
    ]
    add_element(node, "style", _HIDE_CELLS.replace("PAIRS", repr(pairs)), name="question.after")


_HIDE_CELLS = """
<script>
(function () {
  var off = PAIRS;
  document.querySelectorAll('input[type=checkbox], input[type=radio]').forEach(function (box) {
    var at = box.name.match(/^ans\\d+\\.(\\d+)\\.(\\d+)$/);
    if (!at) return;
    off.forEach(function (cell) {
      if (cell[0] === +at[1] && cell[1] === +at[2]) {
        box.disabled = true;
        var td = box.closest('td');
        if (td) td.style.visibility = 'hidden';
      }
    });
  });
})();
</script>
"""


def _row_text(option: Option, question: Question, build: "SurveyBuild | None") -> str:
    """An answer's text: typed specify text, another market's wording, or the label."""
    labelled = _open_label(option, question, build)
    if build is None or labelled != option.label:
        return labelled
    choices = [
        (item.when, item.label)
        for item in spec_of(question).option_texts
        if str(item.code) == str(option.code)
    ]
    return _choose_text(option.label, choices, build) if choices else option.label


def _open_label(option: Option, question: Question, build: "SurveyBuild | None") -> str:
    """The option's label, or the text typed at another question's specify box when there is any."""
    if build is None:
        return option.label
    for item in spec_of(question).open_labels:
        if str(item.code) != str(option.code) or item.source not in build.labels:
            continue
        row = build.rows.get(item.source, {}).get(str(item.source_code))
        if row is None:
            return option.label
        typed = f"{build.labels[item.source]}.{row}.open"
        written = option.label.replace("\\", "\\\\").replace('"', '\\"')
        return "${" + f'{typed} if {typed} else "{written}"' + "}"
    return option.label


def _pipe_expression(source: str, build: "SurveyBuild") -> str:
    """${...} that prints an earlier answer: the selected text, the number, or the typed text."""
    name = build.labels[source]
    question = build.questions.get(source)
    kind = question.type if question else "single_select"
    if kind == "multi_select":
        return '${", ".join(row.text for row in ' + name + ".rows if row)}"
    if kind in {"numeric", "allocation"}:
        return "${" + name + ".ival}"
    if kind in {"text", "date"}:
        return "${" + name + ".val}"
    return "${" + name + ".selected.text if " + name + '.selected else ""}'


def _autofill(parent: ET.Element, tag: str, question: Question, build: "SurveyBuild") -> None:
    """Answer the question in code before it is reached ("autopunch 0 and do not show")."""
    fill = spec_of(question).autofill
    if fill is None:
        return
    name = build.labels[question.id]
    if fill.mode != "code":
        action = _copied_fill(fill, tag, question, build)
        if not action:
            return
        if fill.when is not None:
            condition = translate(
                fill.when, build.questions, build.labels, build.rows, build.cols, build.issues
            )
            action = f"if {condition}:\n" + "\n".join(f"    {line}" for line in action.split("\n"))
        add_element(parent, "exec", action)
        return
    row = build.rows.get(question.id, {}).get(str(fill.code))
    if tag == "checkbox" and row:
        action = f"{name}.{row}.val = 1"
    elif tag in {"radio", "select"} and row:
        action = f"{name}.val = {name}.{row}.index"
    else:
        action = (
            f"{name}.val = {fill.code!r}"
            if not str(fill.code).lstrip("-").isdigit()
            else f"{name}.val = {fill.code}"
        )
    if fill.when is not None:
        condition = translate(
            fill.when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        action = f"if {condition}:\n    {action}"
    add_element(parent, "exec", action)


def _copied_fill(fill, tag: str, question: Question, build: "SurveyBuild") -> str:
    """Code for an autopunch that copies from another question, matched by answer code.

    Returns:
        Exec code, or "" (with a warning) when the source is unknown or shares no codes.
    """
    if fill.mode == "zero_unselected" and question.type == "rank":
        return ""  # Reason: the rank writes a hidden list with 0 for unranked items.
    source = fill.source or ""
    src = build.labels.get(source)
    if src is None:
        _warn(
            build,
            f"{question.id}: autopunch source {source or '(none)'} is not a question in this survey",
        )
        return ""
    name = build.labels[question.id]
    if fill.mode == "zero_unselected" and (src == name or tag == "select"):
        # Reason: the exec runs before the question, so filling from the question itself
        # answers every row before the respondent sees it; on a drop-down ``.val = 0`` is
        # the first choice (rank 1), not a 0. Unranked rows stay blank in Decipher's data.
        _warn(
            build,
            f"{question.id}: unchosen rows cannot be coded 0 in the survey; they stay blank "
            "in the data, so code them 0 when the data is processed",
        )
        return ""
    mine = build.rows.get(question.id, {})
    theirs = build.rows.get(source, {})
    shared = [(code, mine[code], theirs[code]) for code in mine if code in theirs]
    if not shared:
        _warn(
            build,
            f"{question.id}: no answer codes are shared with {source}, so nothing can be autopunched",
        )
        return ""
    lines: list[str] = []
    for _code, row, other in shared:
        if fill.mode == "zero_unselected":
            lines.append(f"if not {src}.{other}:\n    {name}.{row}.val = 0")
        elif fill.mode == "rank_one":
            lines.append(
                f"if {src}.count == 1 and {src}.{other}:\n    {name}.{row}.val = {name}.ch1.index"
            )
        elif tag == "checkbox":
            lines.append(f"if {src}.count == 1 and {src}.{other}:\n    {name}.{row}.val = 1")
        else:
            lines.append(
                f"if {src}.count == 1 and {src}.{other}:\n    {name}.val = {name}.{row}.index"
            )
    return "\n".join(lines)


def _validations(node: ET.Element, question: Question, build: "SurveyBuild") -> None:
    """Checks that stop the page with a message, and one-time prompts before an answer is accepted."""
    spec = spec_of(question)
    name = build.labels[question.id]
    lines: list[str] = []
    for check in spec.validations:
        condition = translate(
            check.error_when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        lines.append(f"if {condition}:\n    error({check.message!r})")
    rows = build.rows.get(question.id, {})
    chosen = [f"{name}.{rows[str(code)]}" for code in spec.confirm_codes if str(code) in rows]
    if chosen and spec.confirm_message:
        flag = f"{name}_confirm_asked"
        lines.append(
            f"if ({' or '.join(chosen)}) and not p.get({flag!r}):\n"
            f"    p.{flag} = 1\n"
            f"    error({spec.confirm_message!r})"
        )
    if lines:
        add_element(node, "validate", "\n".join(lines) + "\n")


def _notes(parent: ET.Element, question: Question) -> None:
    """Copy programmer notes into comments placed before the question.

    Decipher rejects a ``note`` element inside ``radio``, ``checkbox``, and
    ``textarea``. Comments stay in the file and are not shown to respondents.

    Args:
        parent: Survey or block that will contain the question.
        question: Question.
    """
    for note in question.programmer_notes:
        parent.append(ET.Comment(f" {question.id}: {_comment_body(note)} "))


def _comment_body(note: str) -> str:
    """Return note text that can sit inside an XML comment.

    Args:
        note: Programmer note.

    Returns:
        One line, with a double hyphen removed so the comment stays well formed.
    """
    return " ".join(note.split()).replace("--", "-")


def _option_rows(
    node: ET.Element,
    question: Question,
    build: "SurveyBuild | None" = None,
    values: bool = False,
) -> list[Punch]:
    """Add one row per option, labelled by its punch code.

    Args:
        node: Question element.
        question: Question.
        build: Shared build state, for row labels and option conditions.
        values: Write ``value`` with the punch code (single-choice questions).

    Returns:
        Punches in option order. No-answer codes become ``noanswer`` elements.
    """
    punches: list[Punch] = []
    spec = spec_of(question)
    labels = build.rows.get(question.id, {}) if build else {}
    conditions = {str(item.code): item.when for item in spec.option_conditions}
    noanswer = {str(code) for code in spec.noanswer_codes}
    taken: set[str] = set()
    trailing = _trailing_extras(question.options)
    # Reason: values go on every row or none; Decipher rejects a mix.
    values = values and all(
        str(option.code).lstrip("-").isdigit()
        for option in question.options
        if str(option.code) not in {str(code) for code in spec.noanswer_codes}
    )
    for index, option in enumerate(question.options, start=1):
        row_label = labels.get(str(option.code), f"r{index}")
        if row_label in taken:
            # Reason: a questionnaire can repeat a code by mistake; Decipher needs unique rows.
            if build:
                _warn(
                    build,
                    f"{question.id} uses code {option.code} more than once; check the questionnaire.",
                )
            suffix = 2
            while f"{row_label}_{suffix}" in taken:
                suffix += 1
            row_label = f"{row_label}_{suffix}"
        taken.add(row_label)
        if str(option.code) in noanswer:
            add_element(node, "noanswer", option.label, label=row_label)
            punches.append(Punch(code=str(option.code), label=option.label, row_label=row_label))
            continue
        attrs: dict[str, str] = {}
        if values and str(option.code).lstrip("-").isdigit():
            attrs["value"] = str(option.code)
        if build and str(option.code) in conditions:
            attrs["cond"] = translate(
                conditions[str(option.code)],
                build.questions,
                build.labels,
                build.rows,
                build.cols,
                build.issues,
            )
        listed = listed_condition(spec.item_rows, option.code, build) if build else None
        if listed:
            attrs["cond"] = f"({listed}) and ({attrs['cond']})" if attrs.get("cond") else listed
        piped = build.row_conds.get(question.id, {}).get(str(option.code)) if build else None
        if piped:
            attrs["cond"] = f"({piped}) and ({attrs['cond']})" if attrs.get("cond") else piped
        # Reason: exclusive only means something where several answers are allowed.
        if _exclusive(option, question) and question.type == "multi_select":
            attrs["exclusive"] = "1"
        if option.open_text:
            attrs["open"] = "1"
            attrs["openSize"] = "25"
            if str(option.code) in {str(code) for code in spec.open_optional}:
                attrs["openOptional"] = "1"
        # Reason: a question can shuffle because it follows another's order, so the
        # element's own shuffle (or A-Z sort) decides whether anchored rows must stay put.
        reordered = "rows" in (node.get("shuffle") or "") or bool(node.get("sortRows"))
        if spec.reverse_when is not None:
            reordered = False  # a pinned row would stay put while the others turn round
        if reordered and (
            option.anchor
            or option.open_text
            or _exclusive(option, question)
            or str(option.code) in trailing
        ):
            attrs["randomize"] = "0"
        add_element(node, "row", _row_text(option, question, build), label=row_label, **attrs)
        punches.append(Punch(code=str(option.code), label=option.label, row_label=row_label))
    return punches


_TAIL_ANSWER = re.compile(
    r"^\W*(?:other\b|none\b|not sure|unsure|don.?t (?:know|remember)|i don.?t|prefer not)", re.I
)


def _trailing_extras(options: list[Option]) -> set[str]:
    """Codes of the Other / None / Not sure answers that close a list.

    Questionnaires often leave [ANCHOR] off "Other Private Label/Store Brand" or
    "Other (Specify)" at the end of a brand list; reviewers expect them to stay last.
    """
    codes: set[str] = set()
    for option in reversed(options):
        if not _TAIL_ANSWER.search(plain_text(option.label)):
            break
        codes.add(str(option.code))
    return codes if len(codes) < len(options) else set()


def _exclusive(option: Option, question: Question) -> bool:
    """Return whether an option is mutually exclusive.

    Args:
        option: Response option.
        question: Question that owns the option.

    Returns:
        True when the flag or the exclusive code list says so.
    """
    return option.exclusive or str(option.code) in {str(code) for code in question.exclusive_codes}


def _terms_and_gotos(
    parent: ET.Element,
    question: Question,
    build: SurveyBuild,
    punches: list[Punch],
) -> None:
    """Append terminate elements and backward jumps after a question.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.
        punches: Rows just programmed, used for option terminates.
    """
    by_code = {punch.code: punch.row_label for punch in punches}
    spec = spec_of(question)
    name = build.labels[question.id]
    for option in question.options:
        if not option.terminate:
            continue
        row_label = by_code.get(str(option.code))
        if row_label is None:
            continue
        _term(
            parent,
            build,
            question,
            f"Term_{name}_{row_label}",
            f"{name}.{row_label}",
            f"{question.id}: TERMINATE - {option.label}",
        )
    if spec.terminate_when is not None:
        condition = translate(
            spec.terminate_when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        _term(parent, build, question, f"Term_{name}", condition, f"{question.id}: TERMINATE")
    for number, rule in enumerate(spec.terminate_rules, start=1):
        condition = translate(
            rule.when, build.questions, build.labels, build.rows, build.cols, build.issues
        )
        description = f"{question.id}: TERMINATE" + (f" - {rule.label}" if rule.label else "")
        _term(
            parent,
            build,
            question,
            f"Term_{name}_{number}",
            condition,
            description,
            rule.immediately,
        )
    ids = list(build.questions)
    start = ids.index(question.id) if question.id in ids else -1
    for rule in question.routing:
        if rule.go_to == "TERMINATE":
            condition = (
                translate(
                    rule.when, build.questions, build.labels, build.rows, build.cols, build.issues
                )
                if rule.when is not None
                else "1"
            )
            label = safe_label(f"Term_{build.labels[question.id]}", build.used)
            add_element(parent, "term", "Thank you for your time.", label=label, cond=condition)
        elif rule.go_to in build.labels and start >= 0 and ids.index(rule.go_to) < start:
            condition = (
                translate(
                    rule.when, build.questions, build.labels, build.rows, build.cols, build.issues
                )
                if rule.when is not None
                else "1"
            )
            add_element(parent, "goto", target=build.labels[rule.go_to], cond=condition)


def _term(
    parent: ET.Element,
    build: SurveyBuild,
    question: Question,
    label: str,
    condition: str,
    description: str,
    immediately: bool | None = None,
) -> None:
    """Add a terminate now, or hold it until the end of the screener when terminates are flags.

    Args:
        parent: Parent element.
        build: Shared build state.
        question: Question that screens out.
        label: Proposed term label.
        condition: Decipher condition.
        description: Term text, shown in Decipher's reports.
    """
    label = safe_label(label, build.used)
    after = build.terminate_after
    deferred = (
        after is not None
        and not (spec_of(question).terminate_immediately if immediately is None else immediately)
        and build.order.get(question.id, 0) < build.order.get(after, -1)
    )
    if deferred:
        build.deferred_terms.append((label, condition, description))
        return
    add_element(parent, "term", description, label=label, cond=condition)


def later_refs(question: Question, build: SurveyBuild) -> list[str]:
    """Questions the show-if condition names that are asked after this one."""
    here = build.order.get(question.id)
    if here is None or question.display_if is None:
        return []
    found: list[str] = []
    pending = [question.display_if]
    while pending:
        expr = pending.pop()
        if isinstance(expr, Comparison):
            for ref in (expr.ref, expr.value_ref):
                if ref and build.order.get(ref, -1) > here and ref not in found:
                    found.append(ref)
        else:
            pending.extend(expr.args)
    return sorted(found, key=lambda ref: build.order[ref])


def _condition(question: Question, build: SurveyBuild) -> str | None:
    """Return the show-if condition for a question.

    Args:
        question: Question.
        build: Shared build state.

    Returns:
        Decipher condition, or None when the question is always shown.
    """
    return combined_condition(
        question,
        build.hides.get(question.id, []),
        build.questions,
        build.labels,
        build.rows,
        build.cols,
        build.issues,
    )


def _own_rows(question: Question, source: Question | None, build: "SurveyBuild") -> list[str]:
    """Row labels of extra answers the piping source does not list: Not sure, None of these, Other."""
    if source is None or source.type in {"grid", "matrix"} or not question.options:
        return []
    # Reason: an Other copied from the source follows it; None and Don't know never do.
    listed = {
        _plain_words(option.label)
        for option in source.options
        if not _NO_ITEM_ANSWER.search(option.label or "")
    }
    labels = build.rows.get(question.id, {})
    if question.type in {"grid", "matrix"}:
        # Reason: a grid's piped answers are its rows ("ALWAYS SHOW PRIVATE LABEL").
        return [
            labels.get(str(index), f"r{index}")
            for index, item in enumerate(question.matrix_items, start=1)
            if _plain_words(item) not in listed and _EXTRA_ANSWER.search(item)
        ]
    return [
        labels.get(str(option.code), f"r{option.code}")
        for option in question.options
        if _plain_words(option.label) not in listed and _EXTRA_ANSWER.search(option.label or "")
    ]


_NO_ITEM_ANSWER = re.compile(
    r"\b(?:none|nothing|not sure|unsure|don.?t know|do not know|prefer not|n/?a|not applicable)\b",
    re.I,
)
_EXTRA_ANSWER = re.compile(
    r"\b(?:none|nothing|not sure|unsure|don.?t know|do not know|prefer not|other|n/?a|not applicable)\b",
    re.I,
)


def _plain_words(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _per_row_conditions(
    question: Question, column_label: str | None, own: list[str], build: SurveyBuild
) -> dict[str, str] | None:
    """Row conditions for a piped list whose codes differ from its source's, or None.

    Args:
        question: List question with a ``row_condition``.
        column_label: The source grid column the rows follow, if any.
        own: Row labels always shown (Not sure, None of these).
        build: Shared build state.

    Returns:
        Code to condition; None when the codes line up and ``rowCond`` works.
    """
    if question.type in {"grid", "matrix"}:
        return None
    piped = spec_of(question).row_condition
    mapping = piped_sources(question, build.questions)
    labels = build.rows.get(question.id, {})
    if not mapping or all(
        found in (None, labels.get(code)) or labels.get(code) in own
        for code, found in mapping.items()
    ):
        return None
    source = build.labels[piped.source]
    conditions: dict[str, str] = {}
    for code, found in mapping.items():
        if found is None or labels.get(code) in own:
            continue
        ref = f"{source}.{found}" + (f".{column_label}" if column_label else "")
        conditions[code] = {
            "selected": ref,
            "not_selected": f"not {ref}",
            "positive": ref if column_label else f"{ref}.ival gt 0",
        }[piped.mode]
    return conditions


def _check_piped_rows(question: Question, build: SurveyBuild) -> None:
    """Warn about piped rows the source question does not have; rowCond cannot show them."""
    piped = spec_of(question).row_condition
    if piped is None or piped.column is not None:
        return
    source_rows = set(build.rows.get(piped.source, {}).values())
    if not source_rows:
        return
    own = build.rows.get(question.id, {})
    always = set(_own_rows(question, build.questions.get(piped.source), build))
    if question.id in build.row_conds:
        mapping = piped_sources(question, build.questions)
        missing = [
            o.label
            for o in question.options
            if mapping.get(str(o.code)) is None and own.get(str(o.code)) not in always
        ]
    else:
        if question.type in {"grid", "matrix"}:
            named = [(own.get(str(i)), item) for i, item in enumerate(question.matrix_items, start=1)]
        else:
            named = [(own.get(str(o.code)), o.label) for o in question.options]
        missing = [
            text for label, text in named if label and label not in source_rows and label not in always
        ]
    if missing:
        listed = "; ".join(f'"{text[:40]}"' for text in missing[:5])
        more = f" and {len(missing) - 5} more" if len(missing) > 5 else ""
        _warn(
            build,
            f"{question.id} shows rows picked at {piped.source}, but {piped.source} has no row "
            f"worded like {listed}{more}. Check the wording or the rowCond for these rows.",
        )


def _with_piped_base(cond: str | None, question: Question, build: SurveyBuild) -> str | None:
    """Add "something was selected at the source" to a question whose rows are piped from it.

    "ONLY SHOW BRANDS AWARE OF AT Q5" is also the question's base: with nothing chosen
    at Q5 there is nothing to ask. Programmers write ``Q5.any`` on the question so the
    base is explicit in the XML and in the data map.
    """
    piped = spec_of(question).row_condition
    source = build.questions.get(piped.source) if piped else None
    if (
        piped is None
        or source is None
        or piped.mode != "selected"
        or piped.column is not None
        or source.type != "multi_select"
        or piped.source not in build.labels
    ):
        return cond
    if not _own_rows(question, source, build):
        # Reason: Decipher skips a question whose rows are all hidden, so a base that
        # repeats the row filter is cond and rowCond together, which scripters avoid.
        return cond
    base = f"{build.labels[piped.source]}.any"
    if not cond:
        return base
    if base in cond:
        return cond
    return f"({cond}) and {base}"


def _item(
    question: Question,
    build: SurveyBuild,
    element: str,
    status: str,
    warnings: list[str],
    punches: list[Punch],
) -> CoverageItem:
    """Build a coverage row.

    Args:
        question: Question.
        build: Shared build state.
        element: Decipher tag.
        status: ``programmed`` or ``partial``.
        warnings: Warnings for this question.
        punches: Code map.

    Returns:
        Coverage item.
    """
    return CoverageItem(
        question_id=question.id,
        label=build.labels[question.id],
        element=element,
        status="partial" if status == "partial" else "programmed",
        warnings=warnings,
        punches=punches,
    )


def _shufflable(question: Question) -> bool:
    """Whether the question has at least two rows to put in random order.

    A number or text entry whose only "row" is a no-answer box has nothing to shuffle.
    """
    noanswer = {str(code) for code in spec_of(question).noanswer_codes}
    rows = question.matrix_items or [o for o in question.options if str(o.code) not in noanswer]
    return len(rows) > 1


def _row_set(question: Question, build: SurveyBuild) -> list[str]:
    """The row labels Decipher compares for shuffleBy, without no-answer boxes."""
    noanswer = {str(code) for code in spec_of(question).noanswer_codes}
    return sorted(
        label for code, label in build.rows.get(question.id, {}).items() if code not in noanswer
    )


def row_order(
    question: Question, build: SurveyBuild, seen: frozenset[str] = frozenset()
) -> tuple[bool, str | None, str | None]:
    """How a question's rows are ordered: shuffled, following another question, or fixed.

    Decipher accepts ``shuffleBy`` only on a question whose rows shuffle, following a
    question that shuffles with the same rows. "Same order as" a question in a fixed
    order needs nothing, and one whose answer list differs cannot share its order.

    Args:
        question: Question being built.
        build: Shared build state.
        seen: Questions already on this "same order as" chain, to stop a loop.

    Returns:
        Whether the rows shuffle, the ``shuffleBy`` label or None, and a warning or None.
    """
    if not _shufflable(question):
        return False, None, None
    own = question.randomize_options
    leader_id = spec_of(question).same_order_as or ""
    leader = build.questions.get(leader_id)
    label = build.labels.get(leader_id)
    if leader is None or label is None or leader_id == question.id or leader_id in seen:
        return own, None, None
    leader_shuffles, _, _ = row_order(leader, build, seen | {question.id})
    if not leader_shuffles:
        return own, None, None
    if _row_set(question, build) != _row_set(leader, build):
        return (
            True,
            None,
            f"{question.id} should keep the same order as {leader_id}, but their answer lists "
            "differ, so Decipher cannot share the order. It is shuffled on its own; check "
            "whether the order should match.",
        )
    return True, label, None


def _warn(build: SurveyBuild, message: str) -> None:
    """Record a programming warning once.

    Args:
        build: Shared build state.
        message: Warning text.
    """
    if message not in build.warnings:
        build.warnings.append(message)
