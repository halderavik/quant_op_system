"""Check a look-and-feel request on the uploaded Decipher survey, in a headless browser.

The survey must already be uploaded with the request's code in it (the upload keeps
its own click). For each style check the page of the named question is opened (or
the first page), at desktop or phone size, and the computed style of the selector is
compared with what the request asked for. A screenshot of each page is kept in the
project's files, so a person can see what respondents will see.

Opening the survey in test mode starts a test respondent in Decipher; nothing is
answered or submitted.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse

from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.programming_request import CheckResult, StyleCheck
from app.services.storage import Storage

_SIZES = {
    "desktop": {"width": 1366, "height": 900},
    "phone": {"width": 390, "height": 844},
}
_PHONE_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
_HEX = re.compile(r"#([0-9a-f]{6}|[0-9a-f]{3})\b", re.I)
_LOAD_MS = 30_000


async def check_live(
    db: Session, storage: Storage, settings: Settings, project_id: str, request_id: str
) -> dict[str, Any]:
    """Run one request's checks on the live test survey and keep the results.

    Look-and-feel checks read computed styles; logic checks take each scripted
    respondent through the survey from the first page (``services/live_respondent.py``).

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        request_id: Request id.

    Returns:
        The request with its live results, and the screenshot file ids.
    """
    from app.services.live_respondent import data_reader, labels_from_content, run_live_checks
    from app.services.programming_requests import _latest, save_live_results

    document = _latest(db, project_id)
    request = next((item for item in document.requests if item.id == request_id), None)
    if request is None:
        raise AppError("That request is not on this survey.", "not_found", 404)
    if not request.style_checks and not request.checks:
        raise AppError("This request has no checks to run live.", "bad_request", 400)
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey is not None else {}
    url = content.get("survey_url") or ""
    xml = content.get("xml") or ""
    has_code = f"({request.id})" in xml or f"/* {request.id}:" in xml
    if not url or (request.custom and not has_code):
        raise AppError(
            "Upload the survey to Decipher with this request in it first, then run the live check.",
            "not_uploaded",
            400,
        )
    if urlparse(url).scheme != "https":
        raise AppError("The survey link is not an https address.", "bad_request", 400)
    db.commit()
    results: list[CheckResult] = []
    shots: list[tuple[str, bytes]] = []
    if request.style_checks:
        results, shots = await run_style_checks(url, request.style_checks, _labels(content))
    live_checks: list[CheckResult] | None = None
    if request.checks:
        live_checks, more = await run_live_checks(
            url,
            xml,
            request.checks,
            labels_from_content(document, content),
            files=content.get("data_files") or {},
            read_rows=data_reader(settings, url),
        )
        shots.extend(more)
    from app.services.stored_files import _write_export

    files = [
        _write_export(db, storage, project_id, name, data, "image/png") for name, data in shots
    ]
    updated = save_live_results(db, storage, settings, project_id, request_id, results, live_checks)
    return {"request": updated.model_dump(mode="json"), "screenshots": files}


def _labels(content: dict) -> dict[str, str]:
    return {
        item.get("question_id"): item.get("label")
        for item in content.get("items") or []
        if item.get("question_id") and item.get("label")
    }


def page_url(url: str, label: str | None) -> str:
    """The survey link, opened at one question's page in test mode when a label is given."""
    if not label:
        return url
    parts = urlparse(url)
    query = f"{parts.query}&" if parts.query else ""
    return urlunparse(parts._replace(query=query + urlencode({"start-at": label})))


def expected_matches(prop: str, expected: str, actual: str) -> bool:
    """Whether a computed style value is what the request asked for.

    Colours written as #rrggbb are compared with the browser's rgb() form; other values
    must appear in the computed value, ignoring case and quotes.
    """
    if prop == "exists":
        return True
    wanted = expected.strip().lower()
    found = actual.strip().lower().replace('"', "").replace("'", "")
    colour = _HEX.fullmatch(wanted)
    if colour:
        digits = colour.group(1)
        if len(digits) == 3:
            digits = "".join(ch * 2 for ch in digits)
        red, green, blue = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
        return f"rgb({red}, {green}, {blue})" in found or f"rgba({red}, {green}, {blue}, 1)" in (
            found
        )
    return wanted.replace('"', "").replace("'", "") in found


async def run_style_checks(
    url: str, checks: list[StyleCheck], labels: dict[str, str]
) -> tuple[list[CheckResult], list[tuple[str, bytes]]]:
    """Open each page once per screen size and read the checked styles.

    Args:
        url: Survey link.
        checks: Style checks.
        labels: Question id to XML label.

    Returns:
        One result per check, and screenshots as (file name, PNG bytes).
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise AppError(
            "The browser for live checks is not installed on this server.",
            "browser_missing",
            503,
        ) from exc

    results: dict[str, CheckResult] = {}
    shots: list[tuple[str, bytes]] = []
    pages: dict[tuple[str, str], list[StyleCheck]] = {}
    for check in checks:
        pages.setdefault((check.device, check.question), []).append(check)
    async with async_playwright() as browser_kit:
        browser = await browser_kit.chromium.launch()
        try:
            for (device, question), group in pages.items():
                context = await browser.new_context(
                    viewport=_SIZES[device],
                    user_agent=_PHONE_AGENT if device == "phone" else None,
                    is_mobile=device == "phone",
                )
                page = await context.new_page()
                target = page_url(url, labels.get(question, question) if question else None)
                try:
                    await page.goto(target, wait_until="networkidle", timeout=_LOAD_MS)
                except Exception as exc:  # noqa: BLE001 - any browser failure fails the group
                    for check in group:
                        results[check.name] = CheckResult(
                            name=check.name,
                            status="failed",
                            detail=f"The survey page did not open ({exc.__class__.__name__}).",
                        )
                    await context.close()
                    continue
                shots.append(
                    (
                        f"live-check-{device}-{question or 'first-page'}.png",
                        await page.screenshot(full_page=True),
                    )
                )
                label = labels.get(question, question) if question else ""
                # Reason: Decipher skips a question opened directly when its base or rows
                # depend on earlier answers (checked live), and shows the next page instead.
                if label and not await page.query_selector(f"#question_{label}"):
                    for check in group:
                        results[check.name] = CheckResult(
                            name=check.name,
                            status="not_simulated",
                            detail=(
                                f"Decipher skipped {question} when it was opened directly; its base "
                                "or rows depend on earlier answers. Check it by taking the survey."
                            ),
                        )
                    await context.close()
                    continue
                for check in group:
                    results[check.name] = await _read(page, check)
                await context.close()
        finally:
            await browser.close()
    return [results[check.name] for check in checks], shots


async def _read(page: Any, check: StyleCheck) -> CheckResult:
    try:
        actual = await page.evaluate(
            """([selector, prop]) => {
                const element = document.querySelector(selector);
                if (!element) return null;
                if (prop === "exists") return "exists";
                return getComputedStyle(element).getPropertyValue(prop);
            }""",
            [check.selector, check.property],
        )
    except Exception as exc:  # noqa: BLE001 - a bad selector is a failed check
        return CheckResult(
            name=check.name,
            status="failed",
            detail=f"The selector failed: {exc.__class__.__name__}",
        )
    if actual is None:
        return CheckResult(
            name=check.name,
            status="failed",
            detail=f"Nothing on the page matches {check.selector}.",
        )
    if expected_matches(check.property, check.expected, str(actual)):
        return CheckResult(name=check.name, status="passed", detail=f"{check.property}: {actual}")
    return CheckResult(
        name=check.name,
        status="failed",
        detail=f"{check.selector} has {check.property} {actual}, not {check.expected}.",
    )


__all__ = ["check_live", "expected_matches", "page_url", "run_style_checks"]
