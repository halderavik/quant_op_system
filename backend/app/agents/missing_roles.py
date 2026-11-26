"""Explain, in plain words, which part of a request couldn't be matched to the data."""

import re
from typing import Any

ROLE_WORDS = {
    "row_variable": "the question to show in the table rows",
    "banner_variable": "the question to split the table by",
    "dependent": "the outcome to explain (the dependent variable)",
    "predictors": "the predictors",
    "weight_variable": "the weight",
}
_WORD = re.compile(r"[a-z]{4,}")
_STOP = {"crosstab", "table", "tables", "show", "with", "from", "that", "this", "each", "please", "split", "versus"}


def missing_message(
    missing: list[str],
    request: str,
    dataset_names: list[str],
    questions: list[dict[str, Any]],
) -> str:
    """A reply naming what couldn't be matched and, when it can tell, why.

    The commonest reason is a question asked once per item in a loop: the data
    holds ``Q10_1``, ``Q10_2``... and no ``Q10``, so the reply names those columns.

    Args:
        missing: Roles the request still needs, such as ``row_variable``.
        request: The person's request.
        dataset_names: Variable names in the active dataset.
        questions: Questionnaire questions (``id`` and ``text``).

    Returns:
        The reply.
    """
    if "dataset" in missing:
        others = [ROLE_WORDS.get(role, role.replace("_", " ")) for role in missing if role != "dataset"]
        message = (
            "There's no dataset in this project yet. Upload the survey data (.sav), pull it on the "
            "Fieldwork tab, or ask for synthetic data."
        )
        return message + (f" Then tell me {' and '.join(others)}." if others else "")
    wanted = " and ".join(ROLE_WORDS.get(role, role.replace("_", " ")) for role in missing)
    message = f"I couldn't match {wanted} to a variable in the data."
    names = set(dataset_names)
    question = _best_question(request, questions, names)
    if question is not None:
        qid, text = question["id"], _short(question.get("text") or "")
        per_item = sorted(
            (name for name in dataset_names if re.fullmatch(rf"{re.escape(qid)}_\w+?", name)),
            key=_natural,
        )
        if per_item:
            listed = f"{per_item[0]} to {per_item[-1]}" if len(per_item) > 2 else " and ".join(per_item)
            message += (
                f' The closest question is {qid} ("{text}"), which is asked once per item in a loop, '
                f"so the data holds {listed}, one per item. Ask for one of them, for example "
                f'"{per_item[0]} by gender".'
            )
        else:
            message += f' The closest question is {qid} ("{text}"), but it has no data in the active dataset.'
    else:
        message += " Name the question by its id, such as Q10, or by its wording."
    return message


def _best_question(
    request: str, questions: list[dict[str, Any]], names: set[str]
) -> dict[str, Any] | None:
    """The questionnaire question whose wording shares most words with the request, if it has no column."""
    words = {word[:6] for word in _WORD.findall(request.lower()) if word not in _STOP}
    best, score = None, 0
    for question in questions:
        qid = str(question.get("id") or "")
        if not qid or qid in names:
            continue
        # Reason: stems, so "likelihood" meets "likely" and "recommendation" meets "recommend".
        text = str(question.get("text") or "").lower()
        shared = len(words & {word[:6] for word in _WORD.findall(text)})
        if shared > score:
            best, score = question, shared
    return best


def _short(text: str, limit: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _natural(name: str) -> list:
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]
