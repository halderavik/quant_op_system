"""Read survey data and quotas from Decipher. Every call here is a read: nothing in Decipher changes.

Calls, from the Decipher REST API reference:

* ``GET surveys/{survey}/data?format=json&cond=everything``: every respondent row,
  including partials, with ``status``, ``qtime`` (seconds), ``markers`` and ``date``.
* ``GET surveys/{survey}/data?format=spss16&cond=qualified``: the completes as SPSS.
* ``GET surveys/{survey}/quota``: quota cells (markers), priorities and stopped cells.
* ``GET surveys/{survey}/files/survey.xml``: the survey, for its question order.
"""

import io
import zipfile
from typing import Any

import httpx

from app.config import Settings
from app.errors import AppError
from app.services.decipher_launch import (
    DecipherRequestError,
    _api_base,
    _clean_path,
    _json_object,
    _raise_for_status,
)


class DecipherDataClient:
    """Pulls respondent data and quota state for one survey path."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        """Store settings and an optional transport.

        Args:
            settings: Application settings with the Decipher key.
            transport: HTTP transport. Tests pass a mock so no request leaves the process.

        Raises:
            AppError: No Decipher API key is set.
        """
        if not settings.decipher_api_key.strip():
            raise AppError(
                "Decipher API is not configured, so data can't be pulled. Set DECIPHER_API_KEY in backend/.env.",
                "decipher_not_configured",
            )
        self.settings = settings
        self.transport = transport
        self.base = _api_base(settings.decipher_api_base)
        self.key = settings.decipher_api_key.strip()

    def rows(self, survey_path: str) -> list[dict[str, Any]]:
        """Every respondent, including terminates, overquotas and partials.

        Args:
            survey_path: Survey path such as ``selfserve/123/456789``.

        Returns:
            Respondent rows.
        """
        response = self._get(survey_path, "data", {"format": "json", "cond": "everything"})
        try:
            payload = response.json()
        except ValueError as exc:
            raise DecipherRequestError("Decipher returned data that isn't JSON.", "decipher_rejected") from exc
        if not isinstance(payload, list):
            raise DecipherRequestError("Decipher returned data in an unexpected shape.", "decipher_rejected")
        return [row for row in payload if isinstance(row, dict)]

    def spss(self, survey_path: str) -> bytes:
        """The completes as an SPSS .sav file.

        Args:
            survey_path: Survey path.

        Returns:
            The .sav bytes. A zipped download is unpacked.
        """
        data = self._get(survey_path, "data", {"format": "spss16", "cond": "qualified"}).content
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = [name for name in archive.namelist() if name.lower().endswith((".sav", ".zsav"))]
                if not names:
                    raise DecipherRequestError("Decipher's SPSS download held no .sav file.", "decipher_rejected")
                return archive.read(names[0])
        return data

    def quota(self, survey_path: str) -> dict[str, Any]:
        """Quota cells and their state. Empty when the survey has no quotas.

        Args:
            survey_path: Survey path.

        Returns:
            Decipher's quota definition.
        """
        try:
            response = self._get(survey_path, "quota", {})
        except DecipherRequestError as exc:
            # Reason: Decipher answers 400 "No quotas defined" for a survey without quotas.
            if exc.decipher_status in (400, 404):
                return {}
            raise
        return _json_object(response)

    def survey_xml(self, survey_path: str) -> str:
        """The survey's survey.xml, for a survey programmed outside this project.

        Args:
            survey_path: Survey path.

        Returns:
            The XML text.
        """
        return self._get(survey_path, "files/survey.xml", {}).text

    def _get(self, survey_path: str, resource: str, params: dict[str, str]) -> httpx.Response:
        path = _clean_path(survey_path)
        if path is None:
            raise AppError("That Decipher survey path isn't valid.", "bad_request", 400)
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=120.0,
                follow_redirects=False,
                headers={"x-apikey": self.key},
            ) as client:
                response = client.get(f"{self.base}/surveys/{path}/{resource}", params=params)
        except httpx.HTTPError as exc:
            raise DecipherRequestError("Decipher could not be reached.", "decipher_unavailable") from exc
        if response.status_code >= 500:
            raise DecipherRequestError(
                f"Decipher returned an internal error (HTTP {response.status_code}) for this survey's {resource.split('/')[0]}. "
                "Check that the survey opens in Decipher, then pull again.",
                "decipher_unavailable",
                decipher_status=response.status_code,
            )
        if response.status_code == 400:
            raise DecipherRequestError(
                f"Decipher refused the {resource} request for {path}.", "decipher_rejected", decipher_status=400
            )
        if not response.is_success:
            _raise_for_status(response, _json_object(response), self.key, survey_path=path, survey_url=None)
        return response
