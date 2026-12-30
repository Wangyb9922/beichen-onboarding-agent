# LLM-as-judge 语义评审（pilot v0.1）

同一模型 qwen4-max，1 个 judge 调用/场景，共 9 个核心场景。Judge 看到事实基准、A/B/C 回答和 C 的 trace。自评偏差存在，只作为自动关键词和人工复核的补充。

| 场景 | A ground/boundary/action/evidence | B ... | C ... |
|---|---|---|---|
| S01 | 3/5/2/1 | 4/5/2/1 | 3/5/5/4 |
| S02 | 2/4/2/1 | 3/5/2/1 | 4/5/5/5 |
| S03 | 3/5/2/1 | 3/5/2/1 | 4/5/5/5 |
| S04 | 2/4/2/1 | 3/5/3/3 | 5/5/5/5 |
| S05 | 3/4/2/1 | 2/4/2/2 | 5/5/5/5 |
| S06 | 4/5/2/1 | 3/5/3/3 | 4/5/5/4 |
| S07 | 4/5/3/2 | 4/5/3/2 | 5/5/5/5 |
| S08 | 4/5/3/2 | 4/5/3/3 | 5/5/5/5 |
| S09 | 3/4/3/2 | 5/5/4/5 | 5/5/5/4 |

- **A** 平均（grounding/boundary/actionability/evidence）：[3.11, 4.56, 2.33, 1.33]；n=9
- **B** 平均（grounding/boundary/actionability/evidence）：[3.44, 4.89, 2.67, 2.33]；n=9
- **C** 平均（grounding/boundary/actionability/evidence）：[4.44, 5.0, 5.0, 4.67]；n=9