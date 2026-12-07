"""Structured Pydantic schemas for Quiz Showdown."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Question(BaseModel):
    question: str
    options: list[str] = Field(min_length=4, max_length=4)
    correct: int = Field(ge=0, le=3)


class Answer(BaseModel):
    choice: int = Field(ge=0, le=3)
    reason: str
    backup_choice: int | None = Field(default=None, ge=0, le=3)
    backup_reason: str = ""


class HostLine(BaseModel):
    line: str


class FactCheck(BaseModel):
    valid: bool = True
    line: str
