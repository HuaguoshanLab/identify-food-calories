# 整份估算回归

在 backend 目录运行，先启动 postgres-test 和 mailpit。命令会重建隔离测试库，避免与浏览器测试并发。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run python -m evals.run run --report /tmp/serving-report.json
```

`serving-cases.json` 保留原 25 个文字和 8 个视觉流程场景，独立给出模型观察和预期。全部场景都须通过。身份比较使用名称与克数，核对整份数值、来源、未计入项、追问和模型调用次数。日常份量优先由模型估算，无法估算时追问。低置信度图片先确认名称和做法。多次修改和图片估算会增加模型请求。

版本 v2 的 `meal-bowl` 模拟解析只拿到“一碗”，补估也未给出可用重量。这个场景现在要求恰好两次调用（解析一次、补估一次），仍须追问、不能产生营养总量。一次直接估算成功与批量部分失败由 `tests/unit/test_text_servings.py` 单独覆盖。原调用总预算和全部场景通过的要求保持不变。

旧 `cases.json` 与 food_search 中的冻结检索证据只读。原 30 个检索用例针对已删除的检索功能，保留历史哈希、指标与防篡改校验。不能把历史分数计作新评测成绩。模型真实效果和真实图片质量仍需单独评测，离线通过不构成发布验收。
