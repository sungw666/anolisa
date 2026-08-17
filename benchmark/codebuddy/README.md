# CodeBuddy Tokenless 测试总索引

CodeBuddy IDE 与 CodeBuddy CLI 是两个不同运行面，版本、日志格式、工具封装和 Hook
执行路径都可能不同。两边的结果必须分别统计，禁止合并计算节省率。

| 测试面 | 已验证版本 | 已验证能力 | 当前结果 | 入口 |
|---|---|---|---|---|
| CodeBuddy CN IDE | 4.11.0 | `PreToolUse → RTK` | 固定 DeepSeek 3+3，累计 API Token 中位数下降 39.92% | [`ide/README.md`](ide/README.md) |
| CodeBuddy CLI | 2.136.0 | `PostToolUse → Response/TOON` MCP 返回替换 | 单对协议验证，总 Token 下降 4.24% | [`cli/README.md`](cli/README.md) |
| 共享工具层 | 不依赖 IDE/CLI | 原生命令与 RTK 的确定性输出 A/B | 只衡量工具输出，不代表模型账单 | [`shared/README.md`](shared/README.md) |

## 阅读顺序

1. 测 IDE 效果，只看 `ide/`；
2. 测 CLI 效果，只看 `cli/`；
3. 只想验证 RTK 压缩算法，看 `shared/`；
4. 不要把 IDE 的 39.92% 与 CLI 的 4.24% 放在同一组求平均或中位数。

## 当前结论边界

- IDE 的 39.92% 来自 2026-08-13 的固定仓库分析任务，主要收益是 RTK 让 Agent
  少执行一次恢复模型步骤。
- CLI 的 4.24% 来自 2026-08-14 的 MCP 文本块协议修复前后单对验证，主要用于证明
  `updatedToolOutput` 真正覆盖了模型可见结果，不是正式多任务 ON/OFF 结论。
- 两套实验虽然使用同一模型 ID `deepseek-v4-pro-ioa`，运行产品和测试目标不同，仍然
  不能合并。
