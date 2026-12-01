"""MaxDiff and choice-based conjoint (CBC) exercises: their setup and experimental designs."""

from typing import Literal

from pydantic import BaseModel, Field

ChoiceKind = Literal["maxdiff", "conjoint"]


class ChoiceAttribute(BaseModel):
    """One conjoint attribute and its levels; level codes are 1, 2, 3 in this order."""

    name: str
    levels: list[str] = Field(default_factory=list)


class ChoiceSetup(BaseModel):
    """How a MaxDiff or conjoint question is asked. MaxDiff items are the question's options."""

    # Items per MaxDiff task, or concepts per conjoint task.
    per_task: int | None = Field(default=None, ge=2, le=10)
    tasks: int | None = Field(default=None, ge=1, le=40)
    # Design versions (blocks); each respondent gets one at random.
    versions: int | None = Field(default=None, ge=1, le=1000)
    best_label: str = "Most important"
    worst_label: str = "Least important"
    attributes: list[ChoiceAttribute] = Field(default_factory=list)
    none_option: bool = False
    none_label: str = "None of these"


class DesignStats(BaseModel):
    """How balanced a design is."""

    # How often each item (MaxDiff) or level (conjoint) is shown, fewest and most.
    shown_min: int = 0
    shown_max: int = 0
    # MaxDiff: how often each pair of items is shown together, fewest and most.
    pairs_min: int | None = None
    pairs_max: int | None = None
    # Conjoint: tasks where two concepts are identical (must be 0).
    duplicate_concepts: int = 0
    warnings: list[str] = Field(default_factory=list)


class ChoiceDesign(BaseModel):
    """The experimental design of one exercise, generated here or uploaded.

    MaxDiff ``rows`` are [version, task, item code, item code, ...]; conjoint ``rows`` are
    [version, task, concept, level of attribute 1, level of attribute 2, ...]. Versions,
    tasks and concepts count from 1.
    """

    question_id: str
    kind: ChoiceKind
    item_codes: list[int | str] = Field(default_factory=list)
    item_labels: list[str] = Field(default_factory=list)
    attributes: list[ChoiceAttribute] = Field(default_factory=list)
    per_task: int
    tasks: int
    versions: int
    none_option: bool = False
    rows: list[list[int | str]] = Field(default_factory=list)
    source: Literal["generated", "uploaded"] = "generated"
    filename: str = ""
    seed: int | None = None
    stats: DesignStats = Field(default_factory=DesignStats)
