"""Output schemas for The Crypt Keeper (legal App Pack)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class RiskLevel(StrEnum):
    """Risk of a clause for the party reviewing the contract."""

    low = "low"
    medium = "medium"
    high = "high"


class ClauseType(StrEnum):
    """Clause families the Crypt Keeper looks for."""

    termination = "termination"
    liability = "liability"
    confidentiality = "confidentiality"
    non_compete = "non_compete"
    payment_terms = "payment_terms"
    renewal = "renewal"
    jurisdiction = "jurisdiction"
    indemnity = "indemnity"
    other = "other"


class Clause(BaseModel):
    """One clause found in the contract."""

    clause_type: ClauseType
    title: str = Field(description="Short title of the clause, e.g. 'Automatic renewal'")
    text: str = Field(description="Exact or near-exact quote of the clause")
    risk_level: RiskLevel
    explanation: str = Field(description="One sentence: why this risk level")
    source_page: int = Field(ge=1)


class ClauseList(BaseModel):
    """Every clause found in the retrieved context."""

    clauses: list[Clause]


class MissingClause(BaseModel):
    """A standard clause that the contract does not contain."""

    clause_type: ClauseType
    why_it_matters: str


class MissingClauseList(BaseModel):
    """Standard clauses absent from the contract, and the pages that were reviewed."""

    missing_clauses: list[MissingClause]
    pages_reviewed: list[int] = Field(description="Page numbers present in the context")


class LegalAnswer(BaseModel):
    """Answer to a free question about the contract."""

    answer: str
    source_page: int = Field(ge=1, description="Page the answer comes from")
