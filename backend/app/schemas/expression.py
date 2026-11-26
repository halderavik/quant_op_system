"""Whitelist boolean expression tree. Never evaluated as Python source."""

from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

_REF = r"^[A-Za-z_][A-Za-z0-9_]*$"
_Scalar = str | int | float | bool


class Comparison(BaseModel):
    """A comparison against one named variable or question id."""

    kind: Literal["cmp"] = "cmp"
    op: Literal["eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "answered", "not_answered"]
    ref: str
    # Reason: OpenAI structured output rejects Any, which emits a schema with no type.
    value: _Scalar | list[_Scalar] | None = None
    # One row of a grid, a numeric list, or a multi-select: a grid row number, or an option code.
    row: int | str | None = None
    # "count" compares how many rows were selected instead of the answer itself.
    aggregate: Literal["count"] | None = None
    # Compare with another numeric answer instead of a fixed value ("C2 must not exceed C1").
    value_ref: str | None = None
    value_row: int | str | None = None

    @model_validator(mode="before")
    @classmethod
    def _row_in_ref(cls, data: object) -> object:
        """Read "Q2.2" or "Q2.r2" (question Q2, row 2), as questionnaires write it, as ref and row.

        Args:
            data: Raw comparison.

        Returns:
            The comparison with the row moved out of the reference.
        """
        import re

        if not isinstance(data, dict):
            return data
        data = dict(data)
        for ref_key, row_key in (("ref", "row"), ("value_ref", "value_row")):
            ref = data.get(ref_key)
            match = (
                re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\.r?(\d+)", ref)
                if isinstance(ref, str)
                else None
            )
            if match and data.get(row_key) is None:
                data[ref_key], data[row_key] = match.group(1), int(match.group(2))
        return data

    @field_validator("ref", "value_ref")
    @classmethod
    def _safe_ref(cls, value: str | None) -> str | None:
        """Reject references that are not plain identifiers.

        Args:
            value: Proposed variable or question id.

        Returns:
            The identifier when it matches the allowlist pattern.
        """
        import re

        if value is None:
            return value
        if "__" in value or not re.match(_REF, value):
            raise ValueError("Expression references must be plain identifiers")
        return value


class BoolExpr(BaseModel):
    """A boolean combination of comparisons or nested expressions."""

    kind: Literal["bool"] = "bool"
    op: Literal["and", "or", "not"]
    args: list["Expr"]


# Reason: a discriminator keyword is not valid in a strict response schema.
# The kind literal still selects the variant during validation.
Expr = Comparison | BoolExpr
BoolExpr.model_rebuild()
