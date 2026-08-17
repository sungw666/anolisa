# CodeBuddy CLI Tokenless 效果测试计划

## 目标

只评估 `codebuddy` CLI 进程内的 Hook 链路和完整 Agent Token，不读取或混入 IDE
扩展日志。

## 固定变量

- 明确记录 CodeBuddy CLI 版本；
- 使用具体模型 ID，禁止 Auto；
- 固定提示词、工作目录、仓库 HEAD、工具结果和最大轮数；
- 每次使用新会话并保存 CLI trace；
- OFF/ON 交替运行，每类任务至少 5 对。

## 测试层次

1. Hook 协议：检查 `SessionStart`、`PreToolUse`、`PostToolUse` 和
   `PostToolUseFailure` 是否加载并执行。
2. 返回替换：原结果中的哨兵必须在工具执行 span 中存在，在下一模型输入中消失；
   压缩后的 TOON/JSON 必须出现。
3. 完整 Agent A/B：比较累计输入、输出、总 Token、模型调用次数、工具调用次数和完成度。
4. 恢复能力：触发 Stash 后验证可按标记取回，且 Agent 不盲目重跑原工具。

## 当前进度

2026-08-14 已完成一对固定 `deepseek-v4-pro-ioa` 的 MCP 返回协议验证。结果证明
`updatedToolOutput` 替换生效，但样本不足以形成 CLI 默认启用结论。正式测试仍需扩展为
每类至少 5 对的 Tokenless OFF/ON 交替实验。

## 验收门槛

- 任务完成度不下降；
- 模型可见工具结果确实被替换，而不是通过 `additionalContext` 重复追加；
- 累计总 Token 中位数至少下降 15%，或能解释未达标的工具结果占比；
- 模型调用次数和恢复调用数中位数不增加；
- Hook 缺失、超时或输出非法时 fail-open；
- 报告不得引用 CodeBuddy CN IDE 的 Token 数据。
