"""Isolated NALAR fusion spike. Not production API or legal determination."""
from __future__ import annotations

from dataclasses import dataclass
from math import prod
from typing import Any

RULE_VERSION = "fusion-spike-v1"


@dataclass(frozen=True)
class FusionResult:
    classification_heuristic_score: float | None
    evidence_heuristic_score: float
    relationship_heuristic_score: float
    source_reliability: float
    data_freshness: float
    score_semantics: str
    official_verification: str
    human_review_status: str
    independent_families: int
    duplicate_evidence_ids: list[str]
    conflicting_evidence_ids: list[str]
    uncertainty: list[str]
    abstain: bool
    human_review_required: bool
    explanation: dict[str, Any]


def _unit(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric in [0, 1]")
    number = float(value)
    if not 0 <= number <= 1:
        raise ValueError(f"{name} must be numeric in [0, 1]")
    return number


def fuse(observations: list[dict[str, Any]], *,
         classification_heuristic_score: float | None = None) -> FusionResult:
    """Combine distinct evidence families; never turn absent review into a verdict."""
    if classification_heuristic_score is not None:
        classification_heuristic_score = _unit(classification_heuristic_score,
                                                "classification_heuristic_score")

    by_evidence: dict[str, dict[str, Any]] = {}
    duplicate_ids: set[str] = set()
    conflicting_ids: set[str] = set()
    for item in observations:
        if not isinstance(item, dict):
            raise ValueError("each observation must be an object")
        evidence_id = item.get("evidence_id")
        source_id = item.get("source_id")
        family = item.get("source_family")
        if not all(isinstance(v, str) and v.strip()
                   for v in (evidence_id, source_id, family)):
            raise ValueError("evidence_id, source_id, source_family must be non-empty")
        row = {
            "evidence_id": evidence_id,
            "source_id": source_id,
            "source_family": family,
            "source_reference": str(item.get("source_reference") or ""),
            "observed_at": str(item.get("observed_at") or ""),
            "content_hash": str(item.get("content_hash") or ""),
            "relationship": _unit(item.get("relationship"), "relationship"),
            "source_reliability": _unit(item.get("source_reliability"),
                                         "source_reliability"),
            "freshness": _unit(item.get("freshness"), "freshness"),
        }
        previous = by_evidence.get(evidence_id)
        if previous is None:
            by_evidence[evidence_id] = row
        elif previous == row:
            duplicate_ids.add(evidence_id)
        else:
            conflicting_ids.add(evidence_id)

    for evidence_id in conflicting_ids:
        by_evidence.pop(evidence_id, None)
    duplicate_ids.difference_update(conflicting_ids)

    families: dict[str, list[dict[str, Any]]] = {}
    for row in by_evidence.values():
        families.setdefault(row["source_family"], []).append(row)

    # Family grouping limits repeat influence; it does not prove independence.
    family_values = []
    for family in sorted(families):
        rows = families[family]
        family_values.append({
            "source_family": family,
            "relationship": max(r["relationship"] for r in rows),
            "source_reliability": max(r["source_reliability"] for r in rows),
            "freshness": max(r["freshness"] for r in rows),
        })

    effective = [r["relationship"] * r["source_reliability"] * r["freshness"]
                 for r in family_values]
    relationship = 1.0 - prod(1.0 - score for score in effective) if effective else 0.0
    reliability = (sum(r["source_reliability"] for r in family_values)
                   / len(family_values)) if family_values else 0.0
    freshness = (sum(r["freshness"] for r in family_values)
                 / len(family_values)) if family_values else 0.0
    evidence = (sum(r["source_reliability"] * r["freshness"]
                    for r in family_values) / len(family_values)) if family_values else 0.0
    abstain = len(family_values) < 2 or not by_evidence
    uncertainty = []
    if conflicting_ids:
        uncertainty.append("conflicting evidence excluded")
    if len(family_values) < 2:
        uncertainty.append("independence not established across two source families")
    return FusionResult(
        classification_heuristic_score=classification_heuristic_score,
        evidence_heuristic_score=round(evidence, 4),
        relationship_heuristic_score=round(relationship, 4),
        source_reliability=round(reliability, 4),
        data_freshness=round(freshness, 4),
        score_semantics="heuristic_not_calibrated_probability",
        official_verification="unknown",
        human_review_status="unknown",
        independent_families=len(family_values),
        duplicate_evidence_ids=sorted(duplicate_ids),
        conflicting_evidence_ids=sorted(conflicting_ids),
        uncertainty=uncertainty,
        abstain=abstain,
        human_review_required=abstain or relationship >= 0.35,
        explanation={
            "rule_version": RULE_VERSION,
            "formula": "1 - product(1 - relationship * reliability * freshness) per source_family",
            "supporting_evidence_ids": sorted(by_evidence),
            "source_ids": sorted({r["source_id"] for r in by_evidence.values()}),
            "provenance": [
                {"evidence_id": evidence_id, "source_id": row["source_id"],
                 "source_family": row["source_family"],
                 "source_reference": row["source_reference"],
                 "observed_at": row["observed_at"],
                 "content_hash": row["content_hash"]}
                for evidence_id, row in sorted(by_evidence.items())
            ],
            "source_families": sorted(families),
            "duplicate_evidence_ids": sorted(duplicate_ids),
            "conflicting_evidence_ids": sorted(conflicting_ids),
            "unknown": ["official_verification", "human_review_status"],
            "reasons": uncertainty + (["independent source families fewer than 2; abstain"]
                                       if abstain else ["relationship is heuristic; human review required"]),
        },
    )
