"""Decipher survey artifact produced from a questionnaire."""

from typing import Literal

from pydantic import BaseModel, Field


class Punch(BaseModel):
    """One questionnaire code and the Decipher row or column label that stores it."""

    code: str
    label: str
    row_label: str


class CoverageItem(BaseModel):
    """How one question was programmed."""

    question_id: str
    label: str
    element: str
    status: Literal["programmed", "partial"]
    warnings: list[str] = Field(default_factory=list)
    punches: list[Punch] = Field(default_factory=list)


class QuotaSheet(BaseModel):
    """One sheet of Decipher's quota.xls, cell by cell ("defines" or a quota sheet)."""

    name: str
    rows: list[list[str | int | None]] = Field(default_factory=list)


class QuotaCall(BaseModel):
    """Where the survey checks one quota sheet."""

    sheet: str
    label: str
    # Question id the quota is checked after; None checks it at the start.
    after: str | None = None
    tables: list[str] = Field(default_factory=list)
    # Who the sheet is checked for; None is everyone. Set for tables that only count, so a
    # respondent who fits none of their cells is not screened out.
    cond: str | None = None


class MediaFile(BaseModel):
    """A file the survey shows, uploaded to its static folder."""

    filename: str
    file_id: str
    kind: str


class DecipherProgram(BaseModel):
    """Importable survey XML plus the coverage report."""

    title: str
    xml: str
    items: list[CoverageItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    validation_status: Literal["passed", "passed_with_warnings", "failed"]
    issues: list[str] = Field(default_factory=list)
    # quota.xls, uploaded next to survey.xml; empty when the survey has no quotas.
    quota_sheets: list[QuotaSheet] = Field(default_factory=list)
    quota_calls: list[QuotaCall] = Field(default_factory=list)
    quota_file_id: str | None = None
    # Images, videos and audio, uploaded to the survey's static folder.
    media_files: list[MediaFile] = Field(default_factory=list)
    # LANGUAGE.xml translation files, uploaded next to survey.xml.
    language_files: dict[str, str] = Field(default_factory=dict)
    # Tab-delimited files the survey reads (autosuggest answer lists, lookup tables).
    data_files: dict[str, str] = Field(default_factory=dict)
    launch: Literal["not_configured", "uploaded", "failed"] = "not_configured"
    launch_message: str | None = None
    # Decipher's error messages from the last rejected upload, for the AI fix.
    launch_errors: list[str] = Field(default_factory=list)
    # What the AI fix said only a person can give (a missing file, a value).
    ai_needs: list[str] = Field(default_factory=list)
    survey_path: str | None = None
    survey_url: str | None = None
    file_id: str | None = None
    questionnaire_artifact_id: str | None = None
    questionnaire_version: int | None = None
    # SHA-256 of the XML as programmed from the questionnaire. A stored XML that no longer
    # matches was changed afterwards (by hand or by an AI fix), so automatic rebuilds keep it.
    programmed_xml_sha256: str | None = None
    # Reason: set when live bot and fraud tracking was added to this XML.
    tracking_survey_id: str | None = None
