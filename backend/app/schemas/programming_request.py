"""Special cases a person asks the survey programmer for, how they were built, and their checks.

A request is the researcher's own words ("If they pick more than three brands at Q12,
show an error unless Other is one of them"). The programmer agent writes checks from
the request first: scripted respondents and what must happen to each. It then builds
the request, with the planner's fields where they fit and with custom Decipher code
(``CustomCode``) where they don't, and runs the checks against the built XML. A request
is kept with the questionnaire, so every rebuild keeps its code and runs its checks again.
"""

from typing import Literal

from pydantic import BaseModel, Field

CodeKind = Literal["exec", "validate", "attrs", "pipe", "style", "script"]


class Attribute(BaseModel):
    """One XML attribute to set ("ss:questionClassNames" = "cards")."""

    name: str
    value: str


class CustomCode(BaseModel):
    """A piece of Decipher programming the planner's fields cannot express.

    ``kind``:

    * ``exec``: Python run in Decipher. ``target`` "survey" with ``when`` "init"
      defines helpers for the whole survey; on a question, ``position`` says whether it
      runs just before the question is shown ("inside"), or as its own step before or
      after the question.
    * ``validate``: Python checked when the question is submitted; ``error("...")`` stops
      the page with that message.
    * ``attrs``: attributes set on the question element, or on the survey element.
    * ``pipe``: ``replace`` is the exact placeholder in the question's wording ("[INSERT
      BRAND]"); ``code`` is the Python expression shown in its place, as ``${code}``.
    * ``style``: CSS for the respondent's page, for the whole survey.
    * ``script``: JavaScript on the question's page; only when the person asked for
      behaviour CSS cannot give (a carousel, tap-to-rank), and always flagged for review.
    """

    kind: CodeKind
    # A question id, or "survey".
    target: str = "survey"
    code: str = ""
    attrs: list[Attribute] = Field(default_factory=list)
    # For a pipe: the placeholder text in the wording that the value replaces.
    replace: str = ""
    position: Literal["inside", "before", "after"] = "inside"
    when: Literal["init", "started"] | None = None
    # One plain sentence: what this code does for the request.
    note: str = ""


class Cell(BaseModel):
    """One row of a grid or number list: the row's answer code and its column code or number."""

    row: str
    value: str
    # A write-in grid's box (its column code or label); None elsewhere.
    col: str | None = None


class OpenText(BaseModel):
    """Text typed into the specify box of one answer code."""

    code: str
    text: str


class ScriptedAnswer(BaseModel):
    """What a scripted respondent answers at one question, written with the questionnaire's codes."""

    question: str
    # Chosen answer codes (one for a single choice).
    codes: list[str] = Field(default_factory=list)
    # A typed number or text.
    value: str | None = None
    cells: list[Cell] = Field(default_factory=list)
    open: list[OpenText] = Field(default_factory=list)


ExpectKind = Literal[
    "asked",
    "not_asked",
    "error",
    "no_error",
    "terminated",
    "completed",
    "value",
    "text",
    "rows_shown",
    "rows_hidden",
    "order_first",
    "order_last",
    "order_together",
]


class Expectation(BaseModel):
    """What must happen to a scripted respondent.

    * ``asked`` / ``not_asked``: the question is shown, or skipped.
    * ``error`` / ``no_error``: submitting the answers at the question shows an error
      (whose text contains ``value``, when given), or doesn't.
    * ``terminated`` / ``completed``: the respondent is screened out (at ``question``,
      when given), or reaches the end.
    * ``value``: the hidden question or derived variable ``question`` holds ``value``
      (an answer code or a number).
    * ``text``: the wording shown at the question contains ``value`` (piped text).
    * ``rows_shown`` / ``rows_hidden``: these answer ``codes`` are shown, or hidden.
    * ``order_first`` / ``order_last``: the first ``codes`` are shown first (or last), in
      that order, for every shuffle; ``order_together``: the ``codes`` are always shown
      next to each other in that order.
    """

    kind: ExpectKind
    question: str = ""
    value: str = ""
    codes: list[str] = Field(default_factory=list)


class RequestCheck(BaseModel):
    """One scripted respondent and what must happen to them."""

    name: str
    answers: list[ScriptedAnswer] = Field(default_factory=list)
    expect: list[Expectation] = Field(default_factory=list)
    # Values the survey link carries (``list`` for the sample source, ``country``...).
    link: dict[str, str] = Field(default_factory=dict)


class StyleCheck(BaseModel):
    """A look-and-feel check read from the live survey page in a browser.

    ``selector`` is a CSS selector on Decipher's page; ``property`` a computed style such as
    ``background-color`` or ``font-family``; ``expected`` the value it must contain (colours
    are compared as rgb). ``property`` "exists" only asks that the element is there. ``device``
    picks the screen size; ``question`` opens the page of that question (the first page
    otherwise).
    """

    name: str
    selector: str
    property: str = "exists"
    expected: str = ""
    device: Literal["desktop", "phone"] = "desktop"
    question: str = ""


class CheckResult(BaseModel):
    """The outcome of one check against the latest build."""

    name: str
    status: Literal["passed", "failed", "not_simulated"]
    detail: str = ""


RequestStatus = Literal["passed", "failed", "needs_input", "check_live", "building"]


class ProgrammingRequest(BaseModel):
    """A special case the person asked the programmer for, with its build and its checks."""

    id: str
    text: str
    source: Literal["chat", "todo", "panel", "note", "clarification"] = "panel"
    created_at: str = ""
    # The questions the request is about; empty for a survey-wide request.
    questions: list[str] = Field(default_factory=list)
    # A look-and-feel request: checked on the live survey in a browser.
    look: bool = False
    checks: list[RequestCheck] = Field(default_factory=list)
    style_checks: list[StyleCheck] = Field(default_factory=list)
    custom: list[CustomCode] = Field(default_factory=list)
    status: RequestStatus = "building"
    results: list[CheckResult] = Field(default_factory=list)
    live_results: list[CheckResult] = Field(default_factory=list)
    # The checks' scripted respondents taken through the uploaded survey (live respondent
    # runner); a live pass settles a check the offline walk could not simulate.
    live_checks: list[CheckResult] = Field(default_factory=list)
    # What only the person can give (a file, a definition); the request waits for it.
    needs: list[str] = Field(default_factory=list)
    summary: str = ""
    # Uses JavaScript, which a person should look at before launch.
    review: bool = False
