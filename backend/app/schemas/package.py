"""Supporting files uploaded with a questionnaire: the quota file and the clarification log."""

from typing import Literal

from pydantic import BaseModel, Field


class QuotaDefine(BaseModel):
    """One row of a quota file's ``defines`` sheet: a marker and who belongs to it."""

    name: str
    # Decipher condition as written in the file ("S1.r1", "plus", "Q1a.r1 and not(H.r1)").
    condition: str = ""
    label: str = ""


class QuotaFileRow(BaseModel):
    """One row of a quota table: its marker(s) and one limit per column."""

    markers: list[str]
    # As written: a whole number, "inf", or a percentage share.
    limits: list[str] = Field(default_factory=list)


class QuotaFileTable(BaseModel):
    """One quota table as the file lays it out."""

    sheet: str
    title: str
    # ``#cells:N=``: Decipher picks the N least-filled cells the respondent qualifies for.
    pick: int | None = None
    # ``# 1000 =``: limits are shares of this many completes.
    scale: int | None = None
    # Column markers of a cross table, in order; empty for a one-way table.
    columns: list[str] = Field(default_factory=list)
    rows: list[QuotaFileRow] = Field(default_factory=list)


class SelectionCell(BaseModel):
    """One cell of a least-fill selection table."""

    marker: str
    label: str = ""
    condition: str = ""
    limit: str = "inf"


class QuotaSelection(BaseModel):
    """A table the questionnaire alone cannot program: least fill, or counts by a hidden variable.

    Examples: which two categories a respondent is asked about, which block comes first,
    which video is shown. The pattern library programs these; until then they are listed.
    """

    table: str
    sheet: str
    # choose: least fill assigns the respondent cells (which categories, which block);
    # count: counts by a hidden variable the questionnaire lacks (sample source, device).
    purpose: Literal["choose", "count"] = "choose"
    # How many cells are chosen: ``#cells:N``, or 1 for a plain table.
    pick: int = 1
    cells: list[SelectionCell] = Field(default_factory=list)
    # Question ids the cells' conditions read that the questionnaire has (the eligible set).
    reads: list[str] = Field(default_factory=list)
    # The hidden variable that programs this table, once the survey has one.
    variable: str | None = None


class MarkerMapping(BaseModel):
    """How one marker of the file was matched to the questionnaire."""

    marker: str
    condition: str
    # The answers it was matched to, in words ("S1 = 4 Prefer to self-describe").
    mapped_to: str = ""
    # Why the file's own row differs from the plan's code, when it does.
    note: str = ""


class QuotaFile(BaseModel):
    """An uploaded quota file, read and matched to the questionnaire."""

    filename: str
    defines: list[QuotaDefine] = Field(default_factory=list)
    tables: list[QuotaFileTable] = Field(default_factory=list)
    # Overall completes, from a table whose only marker is everyone ("Total | 1200").
    total: int | None = None
    mappings: list[MarkerMapping] = Field(default_factory=list)
    # Markers or tables only the researcher can settle; never guessed.
    confirm: list[str] = Field(default_factory=list)
    # Tables or cells left out, each with the reason.
    left_out: list[str] = Field(default_factory=list)
    selections: list[QuotaSelection] = Field(default_factory=list)


ClarificationStatus = Literal["proposed", "accepted", "rejected", "applied", "failed", "info"]


class Clarification(BaseModel):
    """One row of a clarification log, as a proposed change to the survey."""

    id: str
    # The question column as written ("Q11", "General").
    topic: str
    # Question ids in the questionnaire the row is about.
    question_ids: list[str] = Field(default_factory=list)
    item: str
    # The agreed answer: client follow-up, resolution and later notes, in order.
    resolution: str = ""
    # The change to make, in one plain sentence: the item as settled by the resolution.
    change: str = ""
    # info: a note for the record that changes nothing (an FYI with no question to change).
    status: ClarificationStatus = "proposed"
    request_id: str | None = None
    note: str = ""


class PackageFile(BaseModel):
    """What one uploaded file was recognised as, and what was done with it."""

    filename: str
    kind: Literal[
        "questionnaire", "quota", "clarifications", "media", "lookup", "instructions", "unknown"
    ]
    summary: str = ""
    file_id: str | None = None
