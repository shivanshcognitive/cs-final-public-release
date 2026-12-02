"""Standard-library contracts separating predictions, evidence, and assumptions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from math import isfinite
from typing import Any, Literal


def _required(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


def _probability(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    if not isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be finite and between zero and one")


@dataclass(frozen=True)
class ShipmentRisk:
    order_id: str
    probability: float
    model_version: str
    prediction_cutoff: str
    target: str = "Late_delivery_risk"
    dataset_revision: str = ""
    explanation: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("order_id", "model_version", "prediction_cutoff", "target"):
            _required(getattr(self, name), name)
        _probability(self.probability, "probability")


@dataclass(frozen=True)
class Classification:
    task: str
    model_version: str
    label: str | None
    score: float | None
    status: Literal["predicted", "review_required", "unsupported"]
    supported_labels: tuple[str, ...]
    reason: str = ""

    def __post_init__(self) -> None:
        _required(self.task, "task")
        _required(self.model_version, "model_version")
        if self.status not in ("predicted", "review_required", "unsupported"):
            raise ValueError("Unknown classification status")
        if self.score is not None:
            _probability(self.score, "score")
        if self.label is not None and self.label not in self.supported_labels:
            raise ValueError("label must belong to this task's supported labels")
        if self.status == "predicted" and (self.label is None or self.score is None):
            raise ValueError("Predicted classifications require a label and score")
        if self.status != "predicted" and not self.reason.strip():
            raise ValueError("Abstention or review requires an explicit reason")
        if self.status == "unsupported" and self.label is not None:
            raise ValueError("Unsupported inputs must not receive a task label")


@dataclass(frozen=True)
class IncidentAnalysis:
    incident_id: str
    screening: Classification | None = None
    disaster_type: Classification | None = None
    information_category: Classification | None = None
    verification_status: Literal["unverified_report"] = "unverified_report"
    shipment_exposure: Literal["unknown"] = "unknown"
    review_needed: bool = True

    def __post_init__(self) -> None:
        _required(self.incident_id, "incident_id")
        if self.verification_status != "unverified_report" or self.shipment_exposure != "unknown":
            raise ValueError("Text classification does not verify reports or shipment exposure")


@dataclass(frozen=True)
class Evidence:
    document_id: str
    chunk_id: str
    text: str
    source: str
    document_version: str = ""
    locator: str = ""
    retrieval_score: float | None = None

    def __post_init__(self) -> None:
        for name in ("document_id", "chunk_id", "text", "source"):
            _required(getattr(self, name), name)
        if self.retrieval_score is not None and (
            isinstance(self.retrieval_score, bool)
            or not isinstance(self.retrieval_score, (int, float))
            or not isfinite(self.retrieval_score)
        ):
            raise ValueError("retrieval_score must be a finite number")


@dataclass(frozen=True)
class ScenarioAssumptions:
    budget_inr: float
    approvals: tuple[str, ...] = ()
    available_contacts: tuple[str, ...] = ()
    hypothetical: bool = True

    def __post_init__(self) -> None:
        if (
            isinstance(self.budget_inr, bool)
            or not isinstance(self.budget_inr, (int, float))
            or not isfinite(self.budget_inr)
            or self.budget_inr < 0
        ):
            raise ValueError("budget_inr must be finite and non-negative")
        if self.hypothetical is not True:
            raise ValueError("Scenario inputs must be marked hypothetical")


@dataclass(frozen=True)
class ScenarioResult:
    action_id: str
    assumed_cost_inr: float
    permitted: bool
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.action_id, "action_id")
        if (
            isinstance(self.assumed_cost_inr, bool)
            or not isinstance(self.assumed_cost_inr, (int, float))
            or not isfinite(self.assumed_cost_inr)
            or self.assumed_cost_inr < 0
        ):
            raise ValueError("assumed_cost_inr must be finite and non-negative")
        if not isinstance(self.permitted, bool):
            raise ValueError("permitted must be boolean")
        if not self.reasons or any(not isinstance(r, str) or not r.strip() for r in self.reasons):
            raise ValueError("Each action requires explicit decision reasons")


@dataclass(frozen=True)
class ValidationResult:
    passed: bool
    errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.passed, bool):
            raise ValueError("passed must be boolean")
        if self.passed and self.errors:
            raise ValueError("Passed validation cannot contain errors")
        if not self.passed and not self.errors:
            raise ValueError("Failed validation requires errors")


@dataclass(frozen=True)
class InvestigationReport:
    request_id: str
    validation: ValidationResult
    shipment_risk: ShipmentRisk | None = None
    incident_analysis: IncidentAnalysis | None = None
    evidence: tuple[Evidence, ...] = ()
    assumptions: ScenarioAssumptions | None = None
    scenario_results: tuple[ScenarioResult, ...] = ()
    recommendations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    execution_trace: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        _required(self.request_id, "request_id")
        if self.recommendations and not self.validation.passed:
            raise ValueError("Recommendations require passed validation")
        if self.scenario_results and self.assumptions is None:
            raise ValueError("Scenario results require declared assumptions")

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-serializable fields for downstream report writers."""
        return asdict(self)
