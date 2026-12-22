"""Errors worth showing to the user as they are."""
from __future__ import annotations


class AnalysisError(ValueError):
    """A problem worth showing to the user as-is."""


class AIRateLimited(AnalysisError):
    """Groq's quota is used up for now; `wait` says for how long."""

    def __init__(self, message: str, wait: dict):
        super().__init__(message)
        self.wait = wait
