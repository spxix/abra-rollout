# 通用评测 v2 独立仓验收

**AbraLite 全套 11 项已完成判分、封存和资源核销。** 2,679 题各作答一次，未决为零。 [结果页](../../../general-rollout/runs/abralite-gateway-ds-v2/summary.html) · [机器汇总](../../../general-rollout/runs/abralite-gateway-ds-v2/report.json) · [运行版本](plan.md) · [核销回执](../../../general-rollout/runs/abralite-gateway-ds-v2/retirement.json)

## AbraLite 在线结果

DeepSeek V4.1 Flash 1214 通过 Simplex 网关作答，按 general_eval_v2 固定题集、工具边界和裁判计分。AA-Omniscience 采用每百题净分，正确 108 题减错误 120 题，部分正确 16 题与未尝试 56 题计零。各项分母含全部失分，跨项不合并。

| 基准 | 固定分母 | 主指标 | 失分与补充指标 |
|---|---:|---:|---|
| deepswe_v1_1 | 113 | 80.53% | 21 题测试失败，1 题测试超时 |
| officeqa_pro_v1 | 133 | 71.43% | 38 题错误，精确匹配率 57.89% |
| browsecomp_plus | 150 | 76.00% | 28 题达步数上限，7 题错误，1 题空答 |
| automationbench_v1_0_6 | 120 | 57.50% | 3 题达步数上限，48 题错误 |
| apex_2025 | 12 | 100.00% | 全部正确 |
| arxivmath | 151 | 76.16% | 36 题错误 |
| hle_diamond | 1000 | 34.40% | 656 题未通过 |
| mmmu_pro_vision_only | 300 | 78.67% | 64 题错误 |
| ifbench | 300 | 80.33% | 59 题未通过，严格通过率 76.00% |
| aa_lcr_v1_1 | 100 | 82.00% | 18 题错误 |
| aa_omniscience_public_v1_1 | 300 | -4.00 | 每百题净分 |

## 原件与运行核对

[判分封存](../../../general-rollout/runs/abralite-gateway-ds-v2/decisions.sha256)与本地文件摘要一致，2,679 条归档校验与判分重放通过，逐条核对样本摘要和[分数](../../../general-rollout/runs/abralite-gateway-ds-v2/report-samples.json)一致。DeepSWE 113 份独立验证均已归档。4 次提交未被接收，按原账本重试，无补采。1,213 个作答 Run 和 89 个验证 Run 已核销，云端删除调用为零。

作答、裁判和验证保留槽位峰值分别为 400、16 和 16，沙盒合计峰值 416。轨迹可见会话峰值 386。按[快照](../../../general-rollout/runs/abralite-gateway-ds-v2/events.jsonl)统计，尾段空闲约 69.96 万槽秒，队列状态缺测约 4,182 秒，不据此推算实际运行峰值。输出共 71,900,544 token，无缺失，平均 26,839，中位数 14,013，P95 为 92,166。

<details><summary>分项抽查定位，case 与 sample 使用 SHA-256 前 16 位</summary>

| 基准 | case | sample | Session ID | Task ID |
|---|---|---|---|---|
| deepswe_v1_1 | 9d5817912e6cf633 | b4b1957881d113a3 | ses_01MB63RW12G7QXKWY73ANNTMT2 | run_01MB63S09PDSAN5REV6S2CMSRP |
| officeqa_pro_v1 | b385d123c77deac8 | cf52d73bcec4cc37 | ses_01MB63RXF2782P8M71NHBH1X5J | run_01MB63S1R268CXVYP557X3DZA9 |
| browsecomp_plus | de0023e398111d43 | 9cdf29df452ad20f | ses_01MB63S3DZWRHR2GWNCPDVA5A5 | run_01MB63S7R2XK3DDP2K9K6886T2 |
| automationbench_v1_0_6 | ac3c65e1fb5499ac | 70130672e7b13bf7 | ses_01MB63RGEBA3ASXZGEJZHEST3X | run_01MB63RMT2T73XWYKAX4Y4MS9Y |
| apex_2025 | 6b86b273ff34fce1 | ffb66d56912a36b8 | ses_01MB644NTG7MVYD6GWZXBRSWTH | run_01MB645HG17Z83SXQ0Z8XQKDED |
| arxivmath | 6894265b69ee6460 | b53d9e3ad5ebe363 | ses_01MB645J82VYJPKTWTTJS5WDA8 | run_01MB646E8FX9CRSFS8AQNPK401 |
| hle_diamond | cfcf91d0cb31c784 | 9ec6bd937e14d671 | ses_01MB64K03Q0PY8CE5AJAG9QZPZ | run_01MB64KYAC78J6S7T31A6FXWCZ |
| mmmu_pro_vision_only | 590b6128dcec96c4 | bad5c29db14faf38 | ses_01MB66YAGAVKJWRT8BMETR5ZNV | run_01MB66YES565BRE9J94A08QTBR |
| ifbench | 6eed8b12bf7371db | 354b2880edf18550 | ses_01MB67A8DSTMQ1GEKZVHNKXYTY | run_01MB67AD1AB64NXDPE1WCWT4R0 |
| aa_lcr_v1_1 | bc83e31b29c3718d | a34b0a098e9776a1 | ses_01MB67J3TPMKRR08AKHZN4SA2Y | run_01MB67J8D1T2VYDQ7M0DBB8DEA |
| aa_omniscience_public_v1_1 | 8fdb23cfd8da3d06 | 4d16087eadc6cdba | ses_01MB67M4GZF5C200HDRM6Q5B3M | run_01MB67M90CX04Y2A5J15SY94FX |

</details>

## AbraNext 历史批次

**网关 DeepSeek V4.1 Flash 1214 在 eval-pre 完成 11 项、2,679 题，逐题复核一致，未决 0 题。** 1,381 个 Run 全部核销。见[分项成绩和长度](../../../general-rollout/runs/gateway-ds-v2/summary.html)、[机器汇总](../../../general-rollout/runs/gateway-ds-v2/report.json)、[核销回执](../../../general-rollout/runs/gateway-ds-v2/retirement.json)及[版本和安装验收](plan.md)。

本次使用 400 路作答，两道题因断流且无有效答案各补采一次，合计 2,681 次作答。4 份长输入和 21 份中断重试的工具轨迹按原件复核。有有效答案的样本均沿用首次结果。使用空缓存从原始轨迹重放全部 2,679 题，分数和标签逐题一致。从 GitHub 公开分支独立检出后重建了报告，未新增模型请求。

| 基准 | 固定分母 | 主指标 | 计数 |
|---|---:|---:|---:|
| DeepSWE | 113 | 80.53% | 91 |
| OfficeQA Pro（1% 容差） | 133 | 69.92% | 93 |
| BrowseComp-Plus | 150 | 69.33% | 104 |
| AutomationBench | 120 | 57.50% | 69 |
| Apex 2025 | 12 | 100.00% | 12 |
| ArXivMath | 151 | 77.48% | 117 |
| HLE-Diamond | 1,000 | 33.30% | 333 |
| MMMU-Pro（仅图片） | 300 | 81.67% | 245 |
| IFBench（宽松） | 300 | 76.33% | 229 |
| AA-LCR | 100 | 83.00% | 83 |
| AA-Omniscience（净分率） | 300 | -2.00% | -6 |

OfficeQA 精确 80/133，IFBench 严格 213/300。AA 对 114、错 120、部分正确 11、未尝试 55，净分 −6。11 项独立计分。38 题达到步数限制，11 题超时，2 题截断，均按协议计零。网关 DeepSeek 的 21,004 轮有效 `completion_tokens` 共 70,380,813 个，覆盖 2,677 题。另 2 题超时且无用量，长度缺测。

[逐题裁决](../../../general-rollout/runs/gateway-ds-v2/decisions.json)与[逐题分数](../../../general-rollout/runs/gateway-ds-v2/report-samples.json)按样本摘要关联。下表列出抽查样本，均为第 1 次采样。

| 抽查列 | Case | Session ID | Task ID |
|---|---|---|---|
| 工具验证 | `abs-module-cache-flags` | `ses_01MB3WDJZHXBQAKCD9PMBAFP2R` | `run_01MB3WDQ4W9Q8BB6MNXBN7NFY5` |
| 容差与精确 | `office-5` | `ses_01MB3WDQWQQ6BJC5N4KGYGXGBZ` | `run_01MB3WDVZY3V1KHH12ZQKD4K16` |
| 宽松与严格 | `if-075` | `ses_01MB44DFGMYW283ZSDNS70K9PW` | `run_01MB44DKV5Z9WYDWYPGCDM968V` |
| 净分 | `aa-0001` | `ses_01MB452P4SNJ7HWRA5QGAR6ZA0` | `run_01MB452T9R6P6GKEAY7YJRZ7YZ` |
