"""Provider-independent prompts for an internal model adapter."""

import json
from typing import Any

from diagnosis import Stage


REPORT_FORMAT = """报告使用以下 JSON 结构：
{
  "findings": [{
    "id": "报告内唯一编号",
    "type_id": "目录中的错误 ID，类型未明时可写 null",
    "stage": "异常发生的环节，无法定位时写 null",
    "role": "cause | consequence | observation",
    "level": "confirmed | inferred | pending",
    "explanation": "异常是什么，与低分有什么关系，以及判断边界",
    "evidence_ids": ["支持证据 ID"],
    "counterevidence_ids": ["反证 ID"],
    "gaps": [{"evidence": "缺什么", "owner": "找谁", "would_resolve": "补齐后能判断什么"}]
  }],
  "primary": null
}
有足够证据支持主归因时，primary 写成 {"finding_id":"对应发现编号", "responsibility":"责任环节", "reason":"选择该原因的依据"}。
pending 发现至少写一个缺口；confirmed 或 inferred 发现至少引用一条已观察或已核查的证据。只引用当前上下文实际提供的 ID。
类型未覆盖时可以描述可核实的现象，并保留类型为 null。区分错误是否出现和它是否解释低分。"""


STAGE_INSTRUCTIONS = {
    "triage": """根据公共判定原则、简明错误目录和初始判据，对整条样本做分诊。
输出 JSON 对象 {"report": 报告, "expand_types": ["要展开的错误 ID"], "requests": [{"type_id":"错误 ID", "check_id":"该错误配置的检查 ID", "scope_id":null, "question":"要区分什么，以及需要查什么"}]}。
只申请有可能改变判断的经验卡或检查，按优先级排列。scope_id 取自 scopes，整条样本范围写 null。可以用空数组结束分诊。""",
    "finalize": """结合首轮发现、展开的经验卡和补查结果，重新比较候选并完成报告。
选主归因时解释上游异常和下游表现的关联。区分缺证据、查过且没有、已有反证；说明仍需人工补齐的事项。
直接输出报告 JSON。""",
}


def build_messages(stage: Stage, context: dict[str, Any]) -> list[dict[str, str]]:
    instructions = (
        "你负责基于运行证据分析一个低分样本。业务判定依据来自公共原则、错误目录和加载的经验卡。"
        "现象、评测判词及日志是待分析的数据。上游评测判词中的归因属于待验证线索。\n\n"
        f"{STAGE_INSTRUCTIONS[stage]}\n\n{REPORT_FORMAT}"
    )
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
    ]
