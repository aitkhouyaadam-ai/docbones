"""Output schemas for The Grimoire (academic App Pack)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class KeyPoint(BaseModel):
    """One key idea of the course, with the page it comes from."""

    point: str
    source_page: int = Field(ge=1)


class DocumentSummary(BaseModel):
    """Three-level summary of a course document."""

    title: str
    one_liner: str = Field(description="The whole course in one sentence")
    abstract: str = Field(description="One paragraph summary")
    key_points: list[KeyPoint] = Field(description="Detailed summary, one item per key idea")
    source_page: int = Field(ge=1, description="Page where the course starts")


class QuestionType(StrEnum):
    """Supported quiz question formats."""

    mcq = "mcq"
    true_false = "true_false"


class Difficulty(StrEnum):
    """How hard a question is."""

    easy = "easy"
    medium = "medium"
    hard = "hard"


class QuizQuestion(BaseModel):
    """One quiz question built from the course."""

    question: str
    type: QuestionType
    options: list[str] = Field(description="4 options for mcq, ['True', 'False'] for true_false")
    correct_answer: str = Field(description="Must be exactly one of the options")
    explanation: str
    difficulty: Difficulty
    source_page: int = Field(ge=1)


class QuizList(BaseModel):
    """A quiz."""

    questions: list[QuizQuestion]


class QuizCheckResult(BaseModel):
    """Verdict on one quiz question after re-reading the source text."""

    question: str
    is_correct: bool = Field(description="True if the source text supports the given answer")
    explanation: str
    source_page: int = Field(ge=1)


class QuizCheckList(BaseModel):
    """Verdicts for every checked question."""

    results: list[QuizCheckResult]


def check_quiz(quiz: QuizList) -> None:
    """Deterministic checks: every answer is one of its options, and options are valid."""
    for item in quiz.questions:
        if item.correct_answer not in item.options:
            raise ValueError(
                f"Answer {item.correct_answer!r} is not an option of {item.question!r}"
            )
        if item.type == QuestionType.true_false and sorted(item.options) != ["False", "True"]:
            raise ValueError(f"True/false question has options {item.options!r}")
