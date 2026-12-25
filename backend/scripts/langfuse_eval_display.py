"""Clarify direct-only coverage in verified real-retrieval exports, without re-scoring.

This presentation-only adapter has a separate content hash. Captured model evidence,
evaluator source hashes, expected labels, assertion IDs and judgments stay immutable.
"""

from __future__ import annotations

import copy



VERSION = "direct-retrieval-coverage.zh.v1"


def display_output(output):
    value = copy.deepcopy(output)
    for check in value["evaluation"]["checks"]:
        if check["id"] == "flow_semantics":
            check["name"] = "已执行入口的投影一致性（仅直接入口）"
    value["coverage"] = {
        "executed_entrypoints": ["direct"],
        "agent_graph_consistency": "未评测；本轮不证明餐食图与规划图的一致性",
    }
    return value
