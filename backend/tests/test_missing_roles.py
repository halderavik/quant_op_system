"""Plain replies when a request can't be matched to a variable."""

from app.agents.missing_roles import missing_message

QUESTIONS = [
    {"id": "S6", "text": "How do you describe your gender?"},
    {"id": "Q10", "text": "How likely are you to recommend [BRAND] home coffee machines to a friend?"},
]


def test_a_looped_question_names_its_per_item_columns() -> None:
    message = missing_message(
        ["row_variable"],
        "Run a crosstab of likelihood to recommend BrewCo by gender",
        ["S6", "Q10_1", "Q10_2", "Q10_10", "Q10_3"],
        QUESTIONS,
    )
    assert message.startswith("I couldn't match the question to show in the table rows")
    assert "Q10" in message and "Q10_1 to Q10_10" in message and '"Q10_1 by gender"' in message
    assert "row_variable" not in message


def test_a_question_with_no_data_says_so() -> None:
    message = missing_message(["row_variable"], "recommend to a friend by gender", ["S6"], QUESTIONS)
    assert "Q10" in message and "no data in the active dataset" in message


def test_nothing_close_asks_for_the_id() -> None:
    message = missing_message(["banner_variable"], "split by planet", ["S6"], QUESTIONS)
    assert "the question to split the table by" in message and "by its id" in message
