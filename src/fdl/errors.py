"""Common exception types for FDL CLI."""

from __future__ import annotations


class FdlError(Exception):
    """User-facing operational error."""


class HttpStatusError(FdlError):
    """Typed HTTP error for non-success responses (excluding 404).

    Always carries a query-stripped URL.
    """

    def __init__(self, status: int, url: str) -> None:
        self.status = status
        self.url = url
        super().__init__(f"HTTP {status} reading {url}")
