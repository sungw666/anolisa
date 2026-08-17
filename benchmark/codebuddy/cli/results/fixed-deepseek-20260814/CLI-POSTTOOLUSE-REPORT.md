# CodeBuddy CLI 固定 DeepSeek PostToolUse 协议报告

> 测试面：CodeBuddy Code CLI 2.136.0。本文不是 CodeBuddy CN IDE 报告，也不使用
> IDE 扩展日志。

## 1. 测试目的

确认 CodeBuddy CLI 的 MCP 工具结果经过 Tokenless `PostToolUse` 后，压缩结果会通过
`updatedToolOutput` 替换原内容，再进入第二次模型调用。

本实验比较的是适配器修复前后，不是 Tokenless 全局 OFF/ON：

- 修复前：MCP 返回为文本块数组，Tokenless 未解包内层 JSON，结果原样进入模型；
- 修复后：解包文本块数组，删除 `debug`/空字段，使用 TOON 编码并替换原结果。

## 2. 控制变量

| 项目 | 固定值 |
|---|---|
| CodeBuddy | CLI 2.136.0 |
| 模型 | `deepseek-v4-pro-ioa` |
| 模型调用 | 两边均为 2 次 |
| 工具 | 临时本地 MCP `emit_structured_rows` |
| 原始数据 | 100 行 JSON，每行包含 `MCP_SECRET_SENTINEL` 调试字段 |
| 提示词 | 两边相同 |
| 工作区 | 相同 tokenLess 仓库 |
| 会话 | 每次新会话，不持久化 |

## 3. 结果

| 指标 | 修复前 | 修复后 | 变化 |
|---|---:|---:|---:|
| 工具结果字符 | 8,117 | 1,724 | -78.76% |
| 累计输入 Token | 51,416 | 49,226 | -4.26% |
| 累计输出 Token | 93 | 101 | +8 |
| 累计总 Token | 51,509 | 49,327 | -4.24% |
| 工具结果中的哨兵 | 100 | 0 | 全部删除 |
| 模型判断哨兵可见 | `yes` | `no` | 符合预期 |

修复后的 trace 中，工具 span 已从 8,117 字符降到 1,724 字符，哨兵计数为 0；第二次
模型输入包含 TOON 标记 `rows[100]{id,name}`，不再包含工具结果中的 100 个调试标记。

## 4. 结论

本实验能够证明：CodeBuddy CLI 的 MCP 文本块数组已经被 Tokenless 正确解包，Response
Compressor 与 TOON 已生效，`updatedToolOutput` 也确实替换了模型可见结果。

它不能证明：

- CLI 的生产中位节省率是 4.24%；
- 所有 CLI 工具都有 78.76% 压缩率；
- IDE 可以获得相同结果；
- Tokenless 全开相对全关在多任务上的稳定收益。

正式 CLI 结论需要至少 5 对交替 OFF/ON，并覆盖多种工具结果。

## 5. 本机证据

- 修复前 trace：`~/.codebuddy/traces/38986/trace_057ba42f3cae4c8687a80cda02adf3bd.json`；
- 修复后 trace：`~/.codebuddy/traces/43198/trace_6e6b5fb813af4496a743e03942927905.json`；
- Hook 加载和执行日志：`~/.codebuddy/logs/2026-08-14/tokenLess__8c6f29abecda2b5f4fe4cae5f5f8de31.log`。
