"""Tell a questionnaire edit apart from a note or another specialist request."""

import re

_EDIT_VERB = re.compile(
    r"\b(add|insert|include|remove|delete|drop|change|update|edit|revise|rewrite|move|replace|rename)\b"
)
_EDIT_TARGET = re.compile(
    r"\b(question|questions|option|options|bracket|brackets|choice|choices|screener|wording|scale)\b|\b[sq]\d+\b"
)
_OTHER_WORK = (
    "codeframe",
    "crosstab",
    "cross-tab",
    "tab spec",
    "tabspec",
    "chart",
)
_ANALYSIS_CONTEXT = re.compile(
    r"\b(features?|profiling|segments?|segmentation|clusters?|clustering|"
    r"eligible subgroup|run the task|imput\w*|top[- ]?2|top box|bottom box)\b",
    re.I,
)


def is_question_edit(text: str) -> bool:
    """Return whether the message asks to add, change, or remove survey content.

    Args:
        text: Lower-cased user text.

    Returns:
        True for a question, option, or bracket edit that is not another specialist task.
        A reply about features, profiling variables, or running the analysis is not an edit.
    """
    if any(token in text for token in _OTHER_WORK) or _ANALYSIS_CONTEXT.search(text):
        return False
    # Reason: method phrases such as "chi-square" belong to analysis even if they
    # mention a question. Importing here avoids a cycle with the intent module.
    from app.agents.intent import _method

    if _method(text):
        return False
    return bool(_EDIT_VERB.search(text) and _EDIT_TARGET.search(text))


def is_project_note(text: str) -> bool:
    """Return whether the message is a stored note rather than an instrument edit.

    Args:
        text: Lower-cased user text.

    Returns:
        True for codename memory and explicit notes.
    """
    return "codename" in text or "save a note" in text or text.startswith("note:")


def assistant_published_questionnaire(text: str) -> bool:
    """Return whether an assistant message saved or updated a questionnaire.

    Args:
        text: Assistant message.

    Returns:
        True when the previous turn published an instrument.
    """
    lowered = text.lower()
    if "saved your note" in lowered:
        return False
    if lowered.startswith("saved ") and "question" in lowered:
        return True
    return "updated the questionnaire" in lowered


# Reason: a special case for the survey programmer names how the survey behaves or looks,
# not what a question says: errors, shuffles, piping, screen-outs, layout, colours.
_PROGRAMMING_CUE = re.compile(
    r"\b(?:error|validat\w*|random\w*|rotat\w*|shuffl\w*|pip(?:e|ed|ing)|exec|custom|"
    r"special case|layout|look and feel|look|colou?rs?|fonts?|logo|buttons?|progress bar|"
    r"mobile|cards?|carousel|drag|hide|skip|anchor\w*|terminat\w*|screen(?:s|ed)? out|"
    r"styles?|css|javascript|theme|background|always show|never show|show only|only show|"
    r"at most|at least|no more than|up to \d+|limit|in the same order|per page|"
    r"auto-?advance|autopunch|least[- ]?fill)\b",
    re.I,
)
_PROGRAMMING_PLACE = re.compile(r"\b(?:decipher|programm\w*|survey|xml)\b|\b[sq]\d+[a-z]?\b", re.I)
# Wording and option edits stay questionnaire revisions.
_WORDING_EDIT = re.compile(
    r"\b(?:text|wording|word|reword|rename|label|translate|typo|spelling|title)\b", re.I
)
_UPLOAD_ONLY = re.compile(r"^\s*(?:yes[,.!]?\s*)?(?:please\s+)?(?:go ahead and\s+)?upload\b", re.I)


def is_programming_request(text: str) -> bool:
    """Return whether the message asks the survey programmer for a special case.

    Args:
        text: User message.

    Returns:
        True for "On Q12, show an error if they pick more than 3 brands" or "make the
        survey buttons dark blue"; False for wording edits, uploads, and "program the survey".
    """
    stripped = text.strip()
    if not stripped or len(stripped) > 4000 or _UPLOAD_ONLY.search(stripped):
        return False
    if _WORDING_EDIT.search(stripped) and not _PROGRAMMING_CUE.search(
        _WORDING_EDIT.sub(" ", stripped)
    ):
        return False
    return bool(_PROGRAMMING_CUE.search(stripped) and _PROGRAMMING_PLACE.search(stripped))
