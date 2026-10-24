"""Coverage wording cannot change any evaluation judgment or failure detail."""

import copy

from scripts.langfuse_eval_display import display_output


def test_direct_coverage_only_changes_label_and_declares_unmeasured_graphs():
    original = {
        "ranking": ["fdc:169756"],
        "evaluation": {
            "passed": False,
            "summary": "1 项断言失败",
            "checks": [
                {
                    "id": "flow_semantics",
                    "name": "工具与两图检索结果一致",
                    "passed": True,
                },
                {"id": "excluded", "name": "排除不合格目录项", "passed": False},
            ],
            "failures": [{"id": "excluded", "expected": [], "actual": ["fdc:169756"]}],
            "metrics": {"用例通过率": 0, "检索决策正确率": 1},
        },
    }
    before = copy.deepcopy(original)
    displayed = display_output(original)
    assert original == before
    assert "仅直接入口" in displayed["evaluation"]["checks"][0]["name"]
    assert "未评测" in displayed["coverage"]["agent_graph_consistency"]
    displayed.pop("coverage")
    displayed["evaluation"]["checks"][0]["name"] = original["evaluation"]["checks"][0][
        "name"
    ]
    assert displayed == original
