"""Questionnaire document schema."""

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.schemas.choice import ChoiceSetup
from app.schemas.expression import Expr
from app.schemas.package import Clarification, QuotaFile
from app.schemas.programming_request import ProgrammingRequest

QuestionType = Literal[
    "single_select",
    "multi_select",
    "rating",
    "numeric",
    "text",
    "matrix",
    "rank",
    "allocation",
    "date",
    "grid",
    "loop",
    "screener",
    "terminate",
    "display",
    # A best-worst exercise over the options, asked over several tasks.
    "maxdiff",
    # A choice-based conjoint exercise: pick one of several product concepts per task.
    "conjoint",
]


class Option(BaseModel):
    """One response option."""

    code: int | str
    label: str
    exclusive: bool = False
    open_text: bool = False
    terminate: bool = False
    anchor: bool = False


class RoutingRule(BaseModel):
    """A conditional jump. ``go_to`` is a question id, END, or TERMINATE."""

    when: Expr | None = None
    go_to: str


class ReportingHint(BaseModel):
    """Suggested statistics. These do not compute numbers."""

    stats: list[str] = Field(default_factory=list)


class RowCondition(BaseModel):
    """Show only the rows answered (or not answered) at an earlier question with the same codes."""

    source: str
    # "positive" keeps the rows given a number above zero at a numeric source question.
    mode: Literal["selected", "not_selected", "positive"] = "selected"
    # For a grid source: the scale code a row must have, such as 1 for "Yes" (qAID[row].c1).
    column: int | str | None = None


class OptionCondition(BaseModel):
    """Show one option or row only when a condition holds, such as a country-specific brand."""

    code: int | str
    when: Expr


class ListCondition(BaseModel):
    """An answer, grid row or column shown for some passes of a loop, under a condition, or both.

    Several entries for one code are alternatives. ``items`` are the loop items' codes;
    empty means every pass.
    """

    code: int | str
    items: list[str] = Field(default_factory=list)
    when: Expr | None = None


class BlockedCells(BaseModel):
    """Columns not offered in one grid row: the cells a questionnaire's table leaves unticked."""

    row: int
    columns: list[str]


class TerminateRule(BaseModel):
    """One screen-out. ``immediately`` ends the interview at once; otherwise it waits for the flags."""

    when: Expr
    immediately: bool = False
    label: str = ""


class AutoFill(BaseModel):
    """Answer the question in code ("autopunch 0 and do not show") when ``when`` holds, or always.

    ``mode`` picks what is filled in:

    * ``code``: the fixed ``code``.
    * ``only_selected``: when exactly one answer was chosen at ``source``, that same
      code ("if only one brand is selected at CAT2, autopunch it at CAT3").
    * ``zero_unselected``: 0 in every row whose code was not chosen at ``source``
      ("autopunch 0 for items not selected").
    * ``rank_one``: when exactly one answer was chosen at ``source``, rank that row 1.
    """

    code: int | str = 0
    when: Expr | None = None
    mode: Literal["code", "only_selected", "zero_unselected", "rank_one"] = "code"
    source: str | None = None


class LoopSpec(BaseModel):
    """A block of questions asked once per item ("1 category per screen", "for each brand").

    The loop starts at the question that carries it and also holds ``questions``.
    Items come from ``items``, or from ``source``'s answer list, shown only for the
    answers chosen there.
    """

    questions: list[str] = Field(default_factory=list)
    items: list[Option] = Field(default_factory=list)
    source: str | None = None
    # Text in the wording or answers replaced by the current item, such as "[INSERT CATEGORY]".
    placeholder: str = ""
    randomize: bool = False


class PipeChoice(BaseModel):
    """Fixed wording inserted when a condition holds."""

    when: Expr
    text: str


class Pipe(BaseModel):
    """Text in the wording replaced by an earlier answer, such as [INSERT S11].

    ``choices`` (filled by the build, from "IF Q34=96, INSERT ...") are fixed words shown
    instead when their condition holds; without a ``source`` the last one is the default.
    """

    placeholder: str
    source: str
    # The text typed into this option's specify box ([OTHER BRAND] from Q3 code 98),
    # instead of the answer itself.
    option: int | str | None = None
    choices: SkipJsonSchema[list[PipeChoice]] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _specify_in_source(cls, data: object) -> object:
        """Read "Q3r98oe" (the specify box of Q3 code 98), as programmers write it."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        source = data.get("source")
        match = (
            re.fullmatch(r"([A-Za-z_]\w*?)r(\d+)oe", source) if isinstance(source, str) else None
        )
        if match and data.get("option") is None:
            data["source"], data["option"] = match.group(1), int(match.group(2))
        return data


class OpenLabel(BaseModel):
    """An option labelled with what the respondent typed in another question's specify box."""

    code: int | str
    source: str
    source_code: int | str


class OptionText(BaseModel):
    """An answer worded differently when a condition holds (another market's wording)."""

    code: int | str
    when: Expr
    label: str


class TextVariant(BaseModel):
    """The question worded differently when a condition holds (another market's wording)."""

    when: Expr
    text: str


class FirstOption(BaseModel):
    """An answer shown first, whatever the shuffle, when a condition holds ("English first in the US")."""

    code: int | str
    when: Expr


class Validation(BaseModel):
    """An error shown when ``error_when`` holds ("C2 cannot exceed C1")."""

    error_when: Expr
    message: str


class QuestionStyle(BaseModel):
    """How a question looks to the respondent (a Decipher dynamic question); data is unchanged.

    buttons: answers as clickable buttons (choices and grids); slider: a slider over a
    rating or a number range; stars: a star rating; card_sort: a grid shown one row (card)
    at a time, sorted into the columns.
    """

    model_config = {"extra": "forbid"}

    kind: Literal["buttons", "slider", "stars", "card_sort"]
    # Buttons only: buttons per row, tiled.
    columns: int | None = Field(default=None, ge=1, le=6)


class ProgrammingSpec(BaseModel):
    """How a question is programmed, worked out from its written instructions.

    Every field is optional; unset means the Decipher default. ``unresolved`` keeps
    instructions the structure cannot express, so the programmer sees them.
    """

    hidden: bool = False
    min_value: float | None = None
    max_value: float | None = None
    total: float | None = None
    min_chars: int | None = None
    min_choices: int | None = None
    max_choices: int | None = None
    # Most rows the notes allow on one screen ("maximum 10 rows").
    max_rows: int | None = Field(default=None, ge=1)
    # A date question: how it is typed, and its range (YYYY-MM-DD, or today / -12m / -2y).
    date_format: Literal["YYYY-MM-DD", "MM/DD/YYYY", "DD/MM/YYYY", "MM/YYYY"] | None = None
    date_min: str | None = None
    date_max: str | None = None
    noanswer_codes: list[int | str] = Field(default_factory=list)
    single_line: bool = False
    row_condition: RowCondition | None = None
    option_conditions: list[OptionCondition] = Field(default_factory=list)
    randomize_columns: bool = False
    # A grid where each row takes several answers ("select all that apply" per row).
    multiple: bool = False
    keep_together: list[list[int | str]] = Field(default_factory=list)
    # The heading the questionnaire shows above each keep_together group ("Grocery",
    # "Club"), in the same order; shown to respondents as Decipher <group> headers.
    group_names: list[str] = Field(default_factory=list)
    same_order_as: str | None = None
    # "LIST ALPHABETICALLY": answers sorted A-Z for each respondent; anchored ones stay put.
    sort_alphabetically: bool = False
    # Images or other stimulus shown with the question: file names, or what the file describes.
    images: list[str] = Field(default_factory=list)
    terminate_when: Expr | None = None
    terminate_immediately: bool = False
    # More screen-outs on this question, each with its own timing (under 18 now, 55+ as a flag).
    terminate_rules: list[TerminateRule] = Field(default_factory=list)
    autofill: AutoFill | None = None
    pipes: list[Pipe] = Field(default_factory=list)
    # Codes whose Other (specify) box may be left empty.
    open_optional: list[int | str] = Field(default_factory=list)
    # Options shown with the text typed at another question's specify box, when there is any.
    open_labels: list[OpenLabel] = Field(default_factory=list)
    # Wording that changes with a condition, usually the market.
    option_texts: list[OptionText] = Field(default_factory=list)
    text_variants: list[TextVariant] = Field(default_factory=list)
    first_options: list[FirstOption] = Field(default_factory=list)
    validations: list[Validation] = Field(default_factory=list)
    # Codes that get a one-time prompt before they are accepted ("Prefer not to answer":
    # "Sorry! We need your exact age..."). The respondent can keep the answer on the second try.
    confirm_codes: list[int | str] = Field(default_factory=list)
    confirm_message: str = ""
    # Number of separate entry boxes for a text or number question with no listed rows; on
    # a text question with listed items, boxes per item ("3 OPEN-END BOXES PER CATEGORY"),
    # filled in order.
    boxes: int | None = None
    # What each box is headed in a write-in grid: "Brand" gives Brand 1, Brand 2, ...
    box_label: str = ""
    # A grid whose rows are pairs of opposite statements ("Statement A" and "Statement B",
    # one per line in the row text), each answered on a slider between them.
    bipolar: bool = False
    # Bipolar only: each pair's sides are swapped at random, and a hidden number stores the
    # answer so the top of the scale always means Statement A.
    random_sides: bool = False
    dropdown: bool = False
    # Respondent-facing style (buttons, slider, stars, card sort); None is the plain layout.
    style: QuestionStyle | None = None
    # A long list typed into a box with suggestions (Decipher autosuggest) instead of shown
    # in full. The data then holds the answer's code and the text typed. None: not decided.
    autosuggest: bool | None = None
    # Rank only the top N items ("rank your top 3", "RANK 1,2,3").
    rank_positions: int | None = None
    # Text entry checks.
    max_chars: int | None = None
    text_format: Literal["zip5", "digits", "email"] | None = None
    digits: int | None = None
    # A number entry that allows this many decimal places ("allow 0.5").
    decimals: int | None = None
    loop: LoopSpec | None = None
    # MaxDiff or conjoint: items per task, tasks, versions, labels, and conjoint attributes.
    choice: ChoiceSetup | None = None
    # Filled by the build from the questionnaire's tables and notes (decipher_lists), not
    # planned: rows/answers and grid columns limited to loop items or to a brand picked for
    # the respondent, when there is anything to ask, unticked cells, and reversed answers.
    item_rows: SkipJsonSchema[list[ListCondition]] = Field(default_factory=list)
    item_columns: SkipJsonSchema[list[ListCondition]] = Field(default_factory=list)
    item_base: SkipJsonSchema[list[ListCondition]] = Field(default_factory=list)
    blocked_cells: SkipJsonSchema[list[BlockedCells]] = Field(default_factory=list)
    reverse_when: SkipJsonSchema[Expr | None] = None
    unresolved: list[str] = Field(default_factory=list)
    # To-dos a person marked done (handled in Decipher or not needed); kept for the record.
    done_todos: list[str] = Field(default_factory=list)
    # Changes a person asked for with Fix with AI; they count as instructions from then on.
    requested: list[str] = Field(default_factory=list)


class Question(BaseModel):
    """One instrument item."""

    id: str
    type: QuestionType
    text: str
    instruction: str | None = None
    programmer_notes: list[str] = Field(default_factory=list)
    options: list[Option] = Field(default_factory=list)
    required: bool = True
    display_if: Expr | None = None
    routing: list[RoutingRule] = Field(default_factory=list)
    randomize_options: bool = False
    exclusive_codes: list[int | str] = Field(default_factory=list)
    variable_names: list[str] = Field(default_factory=list)
    # Short label for reports and the SPSS file (Decipher's alt); respondents see text.
    report_label: str | None = None
    reporting: ReportingHint = Field(default_factory=ReportingHint)
    notes: list[str] = Field(default_factory=list)
    matrix_items: list[str] = Field(default_factory=list)
    unsupported: bool = False
    programming: ProgrammingSpec | None = None
    # False when the file gives no punch codes and they were numbered in order on import.
    codes_from_file: bool | None = None
    # The part of the uploaded file this question was read from, for side-by-side review.
    source_excerpt: str | None = None


class Objective(BaseModel):
    """A research objective and the questions that measure it."""

    id: str
    description: str
    question_ids: list[str] = Field(default_factory=list)


class Module(BaseModel):
    """A named block of question ids."""

    id: str
    title: str
    question_ids: list[str] = Field(default_factory=list)


class DerivedValue(BaseModel):
    """One value of a derived variable and when a respondent gets it."""

    code: int | str
    label: str
    # None when the value is assigned rather than computed (least fill, random, panel).
    when: Expr | None = None
    # The file marks this group TERMINATE (an age band outside the target, for example).
    terminate: bool = False
    # Screen out as soon as this group is known, not at the end of the screener.
    terminate_immediately: bool = False
    # For a variable read from the survey link: the link values that mean this group
    # ("US"; "DE" and "AT" for one German-speaking market).
    link_values: list[str] = Field(default_factory=list)
    # Assigned variables: given whenever ``when`` holds, outside least fill; or, in least
    # fill, taken before the others when ``prefer`` holds.
    always: SkipJsonSchema[bool] = False
    prefer: SkipJsonSchema[Expr | None] = None


class Computation(BaseModel):
    """A number worked out from answers rather than a group of respondents."""

    # sum: add the answers; midpoint: the middle of the chosen answer's range ("25-34" is 29.5);
    # count: how many rows were chosen (or given a number above zero) across the sources;
    # straightline: 1 when every row of a grid or number list got the same answer, else 0;
    # first: the answer of the first source the respondent answered ("age from S1, T1 or B1").
    kind: Literal["sum", "midpoint", "count", "straightline", "first"]
    sources: list[str] = Field(default_factory=list)
    # For a sum or count over one list: only these rows (all rows when empty).
    rows: list[int | str] = Field(default_factory=list)


class BlockRotation(BaseModel):
    """Runs of consecutive questions shown in random order ("ROTATE SECTIONS A, B, C")."""

    # Each inner list is one section, in questionnaire order; sections are shuffled as wholes.
    groups: list[list[str]]
    note: str = ""
    # A derived variable whose value k puts section k first (least fill, from the quota
    # file); the other sections follow in questionnaire order. None shuffles at random.
    order_by: str | None = None


class LookupTable(BaseModel):
    """A hidden variable looked up from an answer, such as the region of a ZIP code.

    ``table`` maps the typed key (a ZIP code) to a value's code; Decipher reads it from a
    tab-delimited file with ``File()``, so quotas and conditions can use the value at once.
    """

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,30}$")
    label: str = ""
    # The text question whose answer is looked up (a ZIP or postcode question).
    question: str
    # Keep only the first N characters of the answer (5 for a ZIP+4 typed in full).
    digits: int | None = Field(default=None, ge=1, le=20)
    values: list[DerivedValue] = Field(default_factory=list)
    table: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _normal_keys(self) -> "LookupTable":
        # Reason: keys are compared as the survey compares the typed answer: no spaces,
        # upper case, first ``digits`` characters (Decipher's exec does the same).
        normal: dict[str, str] = {}
        for key, code in self.table.items():
            cut = "".join(str(key).split()).upper()
            cut = cut[: self.digits] if self.digits else cut
            if cut:
                normal.setdefault(cut, str(code))
        self.table = normal
        return self


class TypingInput(BaseModel):
    """One answer a typing tool scores, as a number.

    A choice question gives the chosen answer's code; a grid row (``row`` set, a matrix
    item's number) the code of the column chosen in it; a multiple choice answer (``row``
    set, an answer code) 1 when ticked and 0 when not; a number question the number.
    """

    # The name the weights use: a data column (Q5r1) or the client sheet's row name.
    name: str
    question: str
    row: str | None = None


class TypingTool(BaseModel):
    """Puts each respondent in a segment from a few answers while they take the survey.

    Every segment scores ``intercepts[code] + sum(weights[code][input] * answer)`` and the
    highest score wins (the first segment listed on a tie). That is a multinomial logistic
    regression, or a discriminant analysis's classification functions, on raw answers.
    """

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,30}$")
    label: str = ""
    inputs: list[TypingInput] = Field(default_factory=list)
    # The segments, in tie order: code and name.
    values: list[DerivedValue] = Field(default_factory=list)
    intercepts: dict[str, float] = Field(default_factory=dict)
    # Segment code -> input name -> weight.
    weights: dict[str, dict[str, float]] = Field(default_factory=dict)
    # Set after this question; the last input question in survey order when None.
    after: str | None = None
    # Where the weights came from, in plain words ("Segments: 4-segment solution").
    source: str = ""
    # Share of held-out respondents the weights classify correctly, when known.
    accuracy: float | None = None


class DerivedVariable(BaseModel):
    """A hidden or classification variable the questionnaire defines, such as a reader segment.

    ``definition`` is the file's wording. ``values`` and ``after`` are the programmed
    form: the variable is computed after question ``after``.
    """

    id: str
    label: str = ""
    definition: str
    multiple: bool = False
    after: str | None = None
    values: list[DerivedValue] = Field(default_factory=list)
    # Set for a computed number (a total, an income midpoint); values stay empty then.
    compute: Computation | None = None
    # Set when the value comes from the survey link rather than from answers, such as the
    # market in ?country=US. Each value's link_values say which link values mean it.
    link_variable: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_]{0,30}$")
    # Set when each respondent is given one value: least_fill (the value with the fewest
    # completes so far, through Decipher's quota system) or random. assign_when limits it
    # to some respondents ("IF hTYPE = 3, LEASTFILL INTO ONE OF 20 CREATIVES").
    assign: Literal["least_fill", "random"] | None = None
    assign_when: Expr | None = None
    # With multiple, how many values each respondent is given ("assign two categories");
    # each value's ``when`` then says who may get it.
    pick: int | None = Field(default=None, ge=1)
    # Whether the values given ``always`` use up one of the ``pick`` places.
    always_counts: SkipJsonSchema[bool] = False
    # Set from the respondent's device (Decipher's device.smartphone / device.tablet);
    # each value's label says which device it is.
    device: SkipJsonSchema[bool] = False
    unresolved: list[str] = Field(default_factory=list)
    done_todos: list[str] = Field(default_factory=list)
    # Computed for reports only (a Decipher virtual question) when nothing in the survey
    # uses it: it can be added or fixed after fielding.
    virtual: bool = False
    # Set when the value is looked up from an answer in a table (the build adds these
    # from Questionnaire.lookups).
    lookup: SkipJsonSchema[LookupTable | None] = None
    # Set when the value is a segment scored from answers (the build adds these from
    # Questionnaire.typing_tools).
    typing: SkipJsonSchema[TypingTool | None] = None


class QuotaMarker(BaseModel):
    """A group of respondents a quota counts ("Male", "18-34"), with who belongs to it."""

    # Short name Decipher shows in marker paths: letters, digits, _ and -.
    id: str
    label: str = ""
    # None: everyone qualifies (a Decipher "plus" marker, such as the overall count).
    when: Expr | None = None


class QuotaCell(BaseModel):
    """One quota cell: the markers a respondent must all have, and how many may complete."""

    # One marker for a simple quota; one per dimension for a nested cell (Male, 18-34).
    markers: list[str]
    # Completes allowed; None counts the cell without a limit.
    limit: int | None = None
    # Share of the table's total instead of a count (50 for "50% male").
    percent: float | None = None


class QuotaTable(BaseModel):
    """One quota table ("Gender", "Age x Gender"), checked as soon as its answers are known."""

    id: str
    title: str = ""
    cells: list[QuotaCell] = Field(default_factory=list)
    # Completes the percentages are taken of; the plan's total when unset.
    total: int | None = None
    # The questionnaire's wording for this quota.
    note: str = ""


class QuotaPlan(BaseModel):
    """The survey's quotas, programmed as Decipher quota markers and tables."""

    # Qualified completes overall; None leaves the overall count without a limit.
    total: int | None = None
    markers: list[QuotaMarker] = Field(default_factory=list)
    tables: list[QuotaTable] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)
    done_todos: list[str] = Field(default_factory=list)


class QuestionnaireSource(BaseModel):
    """Where an imported questionnaire came from."""

    mode: Literal["exact", "reference"]
    filename: str
    checked_items: int = 0


# Files Decipher's static folder accepts (checked on a live survey: WebP, WAV, OGG, M4A
# and every video format are refused). Video comes from a link instead.
MEDIA_KINDS = {
    "image": {"png", "jpg", "jpeg", "gif", "svg"},
    "audio": {"mp3"},
}


class QuestionMedia(BaseModel):
    """An image, video or audio shown to respondents in one place of a question.

    A file is kept in the project's files and uploaded to the Decipher survey's static
    folder, where the survey refers to it as ``[rel filename]``. A link (``url``) is shown
    from where it is hosted: an MP4 or WebM video, YouTube or Vimeo, an image or MP3.
    """

    id: str
    question_id: str
    # A file: its project file id and its name in the survey's static folder.
    file_id: str | None = None
    filename: str = ""
    # A link: an https address, shown from where it is hosted.
    url: str | None = None
    kind: Literal["image", "video", "audio"]
    # question: under the wording; instruction: in the instruction line; answer / column:
    # beside one answer row or column, chosen by its code; loop_item: the creative of one
    # item of the loop this question starts (``code`` is the item's code), kept on screen
    # in every question asked for that item.
    place: Literal["question", "instruction", "answer", "column", "loop_item"] = "question"
    code: str | None = None
    position: Literal["after", "before"] = "after"
    alt: str = ""
    # Largest width in pixels; the media never grow beyond the respondent's screen.
    width: int | None = Field(default=None, ge=16, le=2000)

    @model_validator(mode="after")
    def _file_or_link(self) -> "QuestionMedia":
        """Exactly one source: a stored file, or a link."""
        if bool(self.url) == bool(self.file_id and self.filename):
            raise ValueError("A media item needs either a file or a link, not both.")
        return self

    @property
    def name(self) -> str:
        """What to call it: the file name, or the link."""
        return self.filename or self.url or ""


class SurveyLanguage(BaseModel):
    """A language the survey also runs in, by its Decipher name."""

    name: str
    label: str = ""


class Translation(BaseModel):
    """One translated text and the original wording it was made from."""

    text: str
    original: str
    source: Literal["human", "machine"] = "human"


class Questionnaire(BaseModel):
    """Canonical questionnaire document."""

    id: str
    title: str
    objectives: list[Objective] = Field(default_factory=list)
    modules: list[Module] = Field(default_factory=list)
    questions: list[Question]
    sample_notes: list[str] = Field(default_factory=list)
    programming_notes: list[str] = Field(default_factory=list)
    estimated_minutes: float | None = None
    estimated_minutes_note: str = "Heuristic length only. This is not a verified timing study."
    derived_variables: list[DerivedVariable] = Field(default_factory=list)
    source: QuestionnaireSource | None = None
    rotations: list[BlockRotation] = Field(default_factory=list)
    # Screen-out flags fire after this question unless a terminate is immediate.
    terminate_after: str | None = None
    # Reason: the programming step plans quotas from the sample notes; drafting and
    # revision answers leave them out of their schema and the caller carries them over.
    quotas: SkipJsonSchema[QuotaPlan | None] = None
    # Reason: media are added in the Decipher panel, not drafted; saves that leave them
    # out (editors, AI revisions) keep the earlier list (``save_questionnaire``).
    media: SkipJsonSchema[list[QuestionMedia]] = Field(default_factory=list)
    # Reason: special cases asked of the programmer agent, with their custom code and checks;
    # kept like media when a save leaves them out (``save_questionnaire``).
    requests: SkipJsonSchema[list[ProgrammingRequest]] = Field(default_factory=list)
    # Repeated error messages and answer labels written once as Decipher <res> resources.
    # A programmer setting: saves that leave it out keep the earlier value.
    use_resources: SkipJsonSchema[bool] = True
    # Other languages the survey runs in (Decipher names such as ``spanish``) and their
    # translations by language and resource id. Programmer settings, kept like the above.
    languages: SkipJsonSchema[list[SurveyLanguage]] = Field(default_factory=list)
    translations: SkipJsonSchema[dict[str, dict[str, Translation]]] = Field(default_factory=dict)
    # Lookup tables (ZIP to region and the like), each compiled to a hidden variable.
    lookups: SkipJsonSchema[list[LookupTable]] = Field(default_factory=list)
    # Segment typing tools, each compiled to a hidden segment variable.
    typing_tools: SkipJsonSchema[list[TypingTool]] = Field(default_factory=list)
    # The uploaded quota file, matched to the questions; programs instead of planned quotas.
    quota_file: SkipJsonSchema[QuotaFile | None] = None
    # Rows of the uploaded clarification log, each a change the researcher accepts or rejects.
    clarifications: SkipJsonSchema[list[Clarification]] = Field(default_factory=list)
    # What the survey still needs from the client (a video link, an ad), in plain words.
    missing_inputs: SkipJsonSchema[list[str]] = Field(default_factory=list)
    schema_version: str = "questionnaire/1"


class FlowIssue(BaseModel):
    """One routing or structure problem."""

    severity: Literal["error", "warning", "info"]
    code: str
    message: str
    question_id: str | None = None


class FlowReport(BaseModel):
    """Result of the flow-graph validator."""

    status: Literal["passed", "passed_with_warnings", "failed"]
    issues: list[FlowIssue] = Field(default_factory=list)
    reachable: list[str] = Field(default_factory=list)
    unreachable: list[str] = Field(default_factory=list)


class StudyBrief(BaseModel):
    """Text extracted from a statement of work."""

    source_name: str
    text: str
    objectives: list[str] = Field(default_factory=list)
    audience: str | None = None
    method_notes: list[str] = Field(default_factory=list)


class RespondentPreview(BaseModel):
    """Questions a respondent would see for one answer path."""

    path: list[str]
    terminated: bool = False
    answers: dict[str, Any] = Field(default_factory=dict)
