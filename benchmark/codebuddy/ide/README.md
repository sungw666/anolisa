# CodeBuddy IDE 测试

本目录只保存 CodeBuddy CN IDE/编辑器插件的测试，不包含 CodeBuddy CLI 数据。

## 已完成实验

| 项目 | 值 |
|---|---|
| 产品 | CodeBuddy CN IDE |
| 版本 | 4.11.0 |
| 日期 | 2026-08-13 |
| 模型 | `Deepseek-V4-Pro-0813` / `deepseek-v4-pro-ioa` |
| 样本 | OFF 3 次、ON 3 次 |
| 测试能力 | `PreToolUse → RTK` |
| 主要结论 | 累计 API Token 中位数下降 39.92%，完成度保持 3/3 |

正式报告：[`results/fixed-deepseek-20260813/FIXED-DEEPSEEK-AB-REPORT.md`](results/fixed-deepseek-20260813/FIXED-DEEPSEEK-AB-REPORT.md)

机器可读证据位于同一结果目录的 `aggregate.json`、`off-*.json` 和 `on-*.json`。
这些 JSON 的 `log` 字段指向
`Library/Application Support/CodeBuddy CN/.../腾讯云代码助手.log`，可以直接证明来源是 IDE
扩展，而不是 `codebuddy` CLI。

## IDE 日志采集

```bash
python3 benchmark/codebuddy/ide/collect_ide_session.py \
  --log /path/to/腾讯云代码助手.log \
  --run-id <AgentReporter-run-id> \
  --ide-version 4.11.0 \
  --output benchmark/codebuddy/ide/results/run.json
```

## 不包含的内容

- CodeBuddy CLI 版本、CLI trace 和 CLI 模型调用；
- MCP 返回的 `updatedToolOutput` 替换；
- Response Compressor、TOON 和 Stash 的 CLI 协议收益。

这些内容统一放在 [`../cli/`](../cli/) 下。
