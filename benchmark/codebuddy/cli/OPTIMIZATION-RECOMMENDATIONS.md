# CodeBuddy CLI Tokenless 优化建议

## 已确认

- CodeBuddy CLI 2.136.0 能加载 Tokenless 的 10 个 Hook 条目；
- MCP `PostToolUse` 支持 `updatedToolOutput` 原结果替换；
- CodeBuddy MCP 结果可能使用 `[{"type":"text","text":"<JSON>"}]` 文本块数组，适配器必须先解包内层 JSON；
- 一对固定模型协议实验中，模型可见工具结果字符下降 78.76%，累计总 Token 下降
  4.24%；
- CodeBuddy CLI 会在 PostToolUse 前自行外置超大 Bash 输出，因此 Bash 大输出不能直接
  用来证明 Tokenless Response Compressor 生效。

## 下一步优先级

| 优先级 | 工作 | 验收 |
|---|---|---|
| P0 | 建立 CLI trace 自动采集器 | 自动区分原始工具 span、Hook 后结果和下一模型输入 |
| P0 | 做真正的 Tokenless OFF/ON 交替实验 | 每类任务至少 5 对，固定模型和提示 |
| P1 | 扩展 MCP、API、网页、测试日志样本 | 同时报告压缩率、完成度和总 Token |
| P1 | 统计 Stash 触发与取回 | 取回成功且不增加重复工具调用 |
| P2 | 合并两个 PreToolUse 子进程 | 不改变协议结果，降低 Hook 延迟 |

## 解释 4.24%

本次工具结果从 8,117 字符缩小到 1,724 字符，但完整会话包含约 48k 的系统提示、工具
定义和其他固定上下文，因此总 Token 只下降 4.24%。这个结果证明返回替换有效，不代表
所有 CLI 任务只能节省 4.24%；正式收益取决于工具结果占完整会话的比例和是否减少后续
恢复步骤。
