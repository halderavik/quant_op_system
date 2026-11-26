"""A deck built from synthetic respondents says so on the title, approach and chart slides."""

from app.schemas.report_plan import DataFacts, PlanSection, PlanSlide, ReportPlan
from app.services.report_run import _deck


def _plan(synthetic: bool) -> ReportPlan:
    return ReportPlan(
        title="Holiday Study",
        data=DataFacts(raw_n=500, final_n=500, synthetic=synthetic),
        sections=[
            PlanSection(
                id="sec-intro",
                title="Intro",
                slides=[
                    PlanSlide(id="title", kind="title", title="Holiday Study"),
                    PlanSlide(id="approach", kind="text", title="Approach"),
                ],
            ),
            PlanSection(
                id="sec-1",
                title="Spend",
                slides=[PlanSlide(id="s1", kind="distribution", title="Spend")],
            ),
        ],
    )


def _results() -> dict:
    return {"s1": {"chart": {"kind": "bar"}, "base_text": "Base: all respondents (n=500)"}}


def test_a_synthetic_deck_is_labelled_on_every_slide_that_carries_numbers() -> None:
    deck = _deck(_plan(True), _results(), {}, [], [], None)
    title = next(slide for slide in deck["slides"] if slide["type"] == "title")
    approach = next(slide for slide in deck["slides"] if slide["title"] == "Approach")
    chart = next(slide for slide in deck["slides"] if slide["type"] == "chart")
    assert "Synthetic data" in title["subtitle"] and "Synthetic data" in deck["subtitle"]
    assert approach["bullets"][0].startswith("Synthetic data: 500 simulated respondents")
    assert not any(line.startswith("Online survey") for line in approach["bullets"])
    assert chart["base_text"] == "Synthetic data. Base: all respondents (n=500)"


def test_a_real_deck_has_no_synthetic_label() -> None:
    deck = _deck(_plan(False), _results(), {}, [], [], None)
    text = str(deck)
    assert "Synthetic" not in text and "Study findings" in text
    assert "Online survey, 500 respondents" in text
