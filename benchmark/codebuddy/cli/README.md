# CodeBuddy CLI 测试

本目录只保存 `/opt/homebrew/bin/codebuddy` CLI 的测试，不包含 CodeBuddy CN IDE 数据。

## 已完成实验

| 项目 | 值 |
|---|---|
| 产品 | CodeBuddy Code CLI |
| 版本 | 2.136.0 |
| 日期 | 2026-08-14 |
| 模型 | `deepseek-v4-pro-ioa` |
| 样本 | 修复前/修复后各 1 次 |
| 模型调用 | 两边均为 2 次 |
| 测试能力 | MCP `PostToolUse.updatedToolOutput`、Response Compressor、TOON |
| 主要结论 | 工具结果字符下降 78.76%，累计总 Token 下降 4.24% |

详细报告：[`results/fixed-deepseek-20260814/CLI-POSTTOOLUSE-REPORT.md`](results/fixed-deepseek-20260814/CLI-POSTTOOLUSE-REPORT.md)

机器可读汇总：[`results/fixed-deepseek-20260814/aggregate.json`](results/fixed-deepseek-20260814/aggregate.json)

## 结论性质

这是一对“协议修复前/修复后”实验，用于确认 CodeBuddy CLI 的 MCP 文本块数组能被
Tokenless 解包、压缩并替换后再送入模型。它不是 Tokenless 全关与全开的正式多任务
产品 A/B，不能与 IDE 的 39.92% 合并。

## CLI 证据来源

- CLI trace：`~/.codebuddy/traces/<pid>/trace_*.json`；
- CLI 调试日志：`~/.codebuddy/logs/<date>/<workspace>_*.log`；
- 模型 ID、调用次数和 Token 来自 trace 的 `modelInfo`；
- Hook 加载和 `compress-response` 执行来自 CLI 调试日志。

## 尚未完成

- Tokenless OFF/ON 各至少 5 次的交替正式实验；
- Bash、MCP、网页/API、测试失败日志等多任务覆盖；
- CLI P90 延迟、失败率、Stash 取回率；
- Tool Schema 压缩，因为 CLI 尚未提供模型调用前修改工具 Schema 的 Hook。
