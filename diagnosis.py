"""Orchestrate one sample diagnosis using injectable model and evidence adapters."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from typing import Any, Callable, Literal


@dataclass(frozen=True)
class Evidence:
    id: str
    summary: str
    source: str
    state: Literal["observed", "absent", "unknown"] = "observed"


@dataclass(frozen=True)
class Sample:
    id: str
    symptom: str
    evaluator_note: str
    facts: tuple[Evidence, ...]
    scopes: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckRequest:
    check_id: str
    scope_id: str | None
    type_ids: tuple[str, ...]
    questions: tuple[str, ...]


@dataclass(frozen=True)
class CheckResult:
    evidence: tuple[Evidence, ...] = ()
    gap: str = ""


Stage = Literal["triage", "finalize"]
Model = Callable[[Stage, dict[str, Any]], dict[str, Any]]
Investigator = Callable[[Sample, CheckRequest, dict[str, str]], CheckResult]


@dataclass(frozen=True)
class Knowledge:
    directory: Path
    version: str
    principles: str
    types: dict[str, dict[str, Any]]
    checks: dict[str, str]

    @classmethod
    def load(cls, directory: Path) -> "Knowledge":
        catalog = json.loads((directory / "catalog.json").read_text(encoding="utf-8"))
        types = {}
        checks = catalog["checks"]
        for entry in catalog["types"]:
            type_id = entry["id"]
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", type_id):
                raise ValueError(f"Invalid error type ID: {type_id!r}")
            if type_id in types:
                raise ValueError(f"Duplicate error type ID: {type_id}")
            for check_id in entry["checks"]:
                if check_id not in checks:
                    raise ValueError(f"Unknown check {check_id!r} in error type {type_id!r}")
            types[type_id] = entry
        return cls(
            directory,
            catalog["version"],
            (directory / "principles.md").read_text(encoding="utf-8"),
            types,
            checks,
        )

    def load_card(self, type_id: str) -> str:
        return (self.directory / "cards" / f"{type_id}.md").read_text(encoding="utf-8")


def _record_evidence(known: dict[str, Evidence], evidence: Evidence) -> None:
    if not evidence.id.strip() or not evidence.source.strip() or not evidence.summary.strip():
        raise ValueError("Evidence requires an ID, source, and summary")
    if evidence.state not in {"observed", "absent", "unknown"}:
        raise ValueError(f"Unknown evidence state: {evidence.state!r}")
    if evidence.id in known and known[evidence.id] != evidence:
        raise ValueError(f"Conflicting evidence with the same ID: {evidence.id}")
    known[evidence.id] = evidence


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _array(parent: dict[str, Any], key: str) -> list[Any]:
    value = parent.get(key)
    if not isinstance(value, list):
        raise ValueError(f"{key} must be an array")
    return value


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _references(
    finding: dict[str, Any], field: str, known: dict[str, Evidence]
) -> list[Evidence]:
    references = []
    for value in _array(finding, field):
        ref = _text(value, "evidence ID")
        if ref not in known:
            raise ValueError(f"Finding {finding['id']} cites evidence it has not received: {ref}")
        references.append(known[ref])
    return references


def _validate_report(
    value: Any, knowledge: Knowledge, known: dict[str, Evidence]
) -> dict[str, Any]:
    report = _object(value, "report")
    by_id = {}
    for item in _array(report, "findings"):
        finding = _object(item, "finding")
        finding_id = _text(finding.get("id"), "finding.id")
        if finding_id in by_id:
            raise ValueError(f"Duplicate finding ID: {finding_id}")
        by_id[finding_id] = finding
        type_id = finding.get("type_id")
        if "type_id" not in finding or (
            type_id is not None and _text(type_id, "finding.type_id") not in knowledge.types
        ):
            raise ValueError(f"Unknown or missing finding type: {type_id!r}")
        if "stage" not in finding:
            raise ValueError("finding.stage must be present and may be null")
        if finding["stage"] is not None:
            _text(finding["stage"], "finding.stage")
        role = _text(finding.get("role"), "finding.role")
        level = _text(finding.get("level"), "finding.level")
        if role not in {"cause", "consequence", "observation"}:
            raise ValueError(f"Invalid finding role: {role}")
        if level not in {"confirmed", "inferred", "pending"}:
            raise ValueError(f"Invalid finding level: {level}")
        _text(finding.get("explanation"), "finding.explanation")
        references = _references(finding, "evidence_ids", known)
        _references(finding, "counterevidence_ids", known)
        gaps = _array(finding, "gaps")
        for gap in gaps:
            gap = _object(gap, "gap")
            for field in ("evidence", "owner", "would_resolve"):
                _text(gap.get(field), f"gap.{field}")
        if level == "pending" and not gaps:
            raise ValueError(f"Pending finding {finding_id} must say how to resolve it")
        if level != "pending" and not any(ref.state != "unknown" for ref in references):
            raise ValueError(f"Finding {finding_id} requires at least one observed or checked reference")

    if "primary" not in report:
        raise ValueError("report.primary must be present and may be null")
    if report["primary"] is not None:
        primary = _object(report["primary"], "primary")
        finding_id = _text(primary.get("finding_id"), "primary.finding_id")
        finding = by_id.get(finding_id)
        if finding is None or finding["role"] != "cause" or finding["level"] == "pending":
            raise ValueError("Primary attribution must reference a supported cause in the report")
        _text(primary.get("responsibility"), "primary.responsibility")
        _text(primary.get("reason"), "primary.reason")
    return report


def _investigation_plan(
    response: dict[str, Any], knowledge: Knowledge, scopes: tuple[str, ...]
) -> tuple[list[str], list[CheckRequest]]:
    type_ids = []
    for raw_id in _array(response, "expand_types"):
        type_id = _text(raw_id, "expanded error type ID")
        if type_id not in knowledge.types:
            raise ValueError(f"Unknown card: {type_id}")
        if type_id not in type_ids:
            type_ids.append(type_id)

    checks_by_scope: dict[tuple[str, str | None], list[tuple[str, str]]] = {}
    for item in _array(response, "requests"):
        request = _object(item, "request")
        type_id = _text(request.get("type_id"), "request.type_id")
        check_id = _text(request.get("check_id"), "request.check_id")
        question = _text(request.get("question"), "request.question")
        scope_id = request.get("scope_id")
        if scope_id is not None and _text(scope_id, "request.scope_id") not in scopes:
            raise ValueError(f"Unknown scope: {scope_id}")
        entry = knowledge.types.get(type_id)
        if entry is None or check_id not in entry["checks"]:
            raise ValueError(f"Check {check_id!r} is not configured for error type {type_id!r}")
        checks_by_scope.setdefault((check_id, scope_id), []).append((type_id, question))

    requests = [
        CheckRequest(
            check_id,
            scope_id,
            tuple(dict.fromkeys(type_id for type_id, _ in items)),
            tuple(dict.fromkeys(question for _, question in items)),
        )
        for (check_id, scope_id), items in checks_by_scope.items()
    ]
    return type_ids, requests


def diagnose(
    sample: Sample,
    knowledge: Knowledge,
    model: Model,
    investigate: Investigator,
    *,
    max_checks: int = 4,
) -> dict[str, Any]:
    """Run triage, one optional investigation batch, and final attribution."""
    if max_checks < 0:
        raise ValueError("max_checks must be non-negative")
    known: dict[str, Evidence] = {}
    for fact in sample.facts:
        _record_evidence(known, fact)
    base = {
        "sample_id": sample.id,
        "symptom": sample.symptom,
        "evaluator_note": sample.evaluator_note,
        "principles": knowledge.principles,
        "catalog": list(knowledge.types.values()),
        "available_checks": knowledge.checks,
        "facts": [asdict(fact) for fact in sample.facts],
        "scopes": list(sample.scopes),
    }
    triage = _object(model("triage", base), "triage response")
    report = _validate_report(triage.get("report"), knowledge, known)
    explicit_cards, requests = _investigation_plan(triage, knowledge, sample.scopes)
    selected = requests[:max_checks]
    deferred = [asdict(request) for request in requests[max_checks:]]
    expanded = dict.fromkeys(explicit_cards)
    for request in selected:
        for type_id in request.type_ids:
            expanded.setdefault(type_id)
    cards = {type_id: knowledge.load_card(type_id) for type_id in expanded}

    investigations = []
    for request in selected:
        relevant_cards = {type_id: cards[type_id] for type_id in request.type_ids}
        result = investigate(sample, request, relevant_cards)
        if not result.evidence and not result.gap.strip():
            raise ValueError(f"Check {request.check_id} returned neither evidence nor a gap")
        for evidence in result.evidence:
            _record_evidence(known, evidence)
        investigations.append({"request": asdict(request), "result": asdict(result)})

    if cards or investigations:
        final_context = {
            **base,
            "triage_report": report,
            "cards": cards,
            "investigations": investigations,
            "deferred_checks": deferred,
        }
        report = _validate_report(model("finalize", final_context), knowledge, known)

    return {
        "sample_id": sample.id,
        "knowledge_version": knowledge.version,
        "model_calls": 2 if cards or investigations else 1,
        "expanded_types": list(cards),
        "evidence": [asdict(evidence) for evidence in known.values()],
        "investigations": investigations,
        "deferred_checks": deferred,
        "report": report,
    }
