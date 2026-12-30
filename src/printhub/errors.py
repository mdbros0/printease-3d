"""API errors with a stable machine-readable `code` next to the human `detail` text.
The text may be reworded or translated; clients branch on the code."""

from __future__ import annotations

from fastapi import HTTPException

STATUS_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
                409: "conflict", 410: "gone", 413: "too_large", 415: "unsupported_type", 422: "invalid",
                429: "rate_limited", 500: "server_error", 502: "printer_error", 503: "unavailable", 504: "printer_timeout"}


class ApiError(HTTPException):
    def __init__(self, status_code: int, detail: str, code: str | None = None, headers: dict | None = None) -> None:
        super().__init__(status_code, detail, headers)
        self.code = code


def error_code(exc: HTTPException) -> str:
    return getattr(exc, "code", None) or STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}")
