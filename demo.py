"""Run a synthetic sample through the workflow without a model service."""

import json
from pathlib import Path
from typing import Any

from diagnosis import CheckRequest, CheckResult, Evidence, Knowledge, Sample, Stage, diagnose


SAMPLE = Sample(
    id="synthetic-001",
    symptom="任务超时，结果未被评测采纳。",
    evaluator_note="请求可能在执行阶段失败。",
    facts=(
        Evidence("F1", "操作 op-7 的首次尝试超时。", "synthetic://trace/op-7/attempt-1"),
        Evidence("F2", "该任务的完成期限为启动后 5 秒。", "synthetic://trace/task/deadline"),
        Evidence("F3", "首次取到的摘要无法确认后续尝试的结果。", "synthetic://summary/op-7", "unknown"),
    ),
    scopes=("op-7",),
)


def demo_model(stage: Stage, context: dict[str, Any]) -> dict[str, Any]:
    if stage == "triage":
        return {
            "report": {
                "findings": [{
                    "id": "f1",
                    "type_id": None,
                    "stage": "执行",
                    "role": "observation",
                    "level": "confirmed",
                    "explanation": "首试超时，后续结果和总时限关系待核实。",
                    "evidence_ids": ["F1", "F2"],
                    "counterevidence_ids": [],
                    "gaps": [{
                        "evidence": "操作 op-7 的完整重试记录",
                        "owner": "执行链路日志提供方",
                        "would_resolve": "区分重试耗尽和重试成功但晚于总时限",
                    }],
                }],
                "primary": None,
            },
            "expand_types": [],
            "requests": [
                {
                    "type_id": "retry-exhausted",
                    "check_id": "retry-outcomes",
                    "scope_id": "op-7",
                    "question": "最后一次尝试有没有成功？",
                },
                {
                    "type_id": "deadline-overrun",
                    "check_id": "retry-outcomes",
                    "scope_id": "op-7",
                    "question": "最后成功时间是否晚于任务截止时间？",
                },
            ],
        }

    return {
        "findings": [{
            "id": "f1",
            "type_id": "deadline-overrun",
            "stage": "执行与超时控制",
            "role": "cause",
            "level": "confirmed",
            "explanation": "第二次尝试在 6.2 秒成功，超过 5 秒时限。记录显示结果因超期被丢弃。",
            "evidence_ids": ["F2", "F4", "F5"],
            "counterevidence_ids": [],
            "gaps": [],
        }],
        "primary": {
            "finding_id": "f1",
            "responsibility": "执行与超时控制",
            "reason": "执行结果到达时已过截止时间，丢弃事件与低分现象一致。",
        },
    }


def demo_investigator(
    sample: Sample, request: CheckRequest, _cards: dict[str, str]
) -> CheckResult:
    if sample.id != SAMPLE.id or request.check_id != "retry-outcomes" or request.scope_id != "op-7":
        return CheckResult(gap="此合成样本只提供操作 op-7 的重试记录。")
    return CheckResult(evidence=(
        Evidence("F4", "op-7 第二次尝试在启动后 6.2 秒成功。", "synthetic://trace/op-7/attempt-2"),
        Evidence("F5", "系统以过期为由丢弃该结果。", "synthetic://trace/task/drop-late-result"),
    ))


if __name__ == "__main__":
    knowledge = Knowledge.load(Path(__file__).parent / "examples" / "knowledge")
    result = diagnose(SAMPLE, knowledge, demo_model, demo_investigator)
    print(json.dumps(result, ensure_ascii=False, indent=2))
