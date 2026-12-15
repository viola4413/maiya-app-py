"""Shared user-facing error type."""
from __future__ import annotations


class PlainError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.plain = True
