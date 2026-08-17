# CodeBuddy IDE Tokenless 固定 DeepSeek A/B 报告

> 测试面：CodeBuddy CN IDE 4.11.0。本文不是 CodeBuddy CLI 报告，不包含 CLI
> 2.136.0 的 MCP、Response/TOON 或 `updatedToolOutput` 协议结果。

## 1. 结论

本轮六次运行全部固定为 `Deepseek-V4-Pro-0813`，CodeBuddy 日志中的模型 ID 均为 `deepseek-v4-pro-ioa`。

Tokenless 开启组的累计 API Token 中位数为 `52,443`，关闭组为 `87,288`，减少 `34,845`，降幅 `39.92%`。六次任务完成度均为 `3/3`，未观察到质量下降。

本轮总 Token 下降的主要原因不是首轮 Prompt 变短，而是 Tokenless 压缩后保留了足够证据：开启组三次都在 2 个模型步骤内直接完成；关闭组三次都因首轮长输出不足以稳定提取关键信息而补查，增加了第 3 个模型步骤。

## 2. 控制变量

| 项目 | 固定值 |
|---|---|
| CodeBuddy | CodeBuddy CN 4.11.0 |
| Agent 模式 | Craft |
| 模型 UI 名称 | `Deepseek-V4-Pro-0813` |
| 模型日志 ID | `deepseek-v4-pro-ioa` |
| 模型校验 | 每次运行同时检查 `Language model` 和 `Preparing model` 日志 |
| 仓库 HEAD | `3a262d2866e03ce702ab23ba7d2067fd48f6e6d4` |
| 文件数 | 506 |
| 仓库状态 | 六次运行期间不修改文件 |
| 会话 | 每次新建会话 |
| 提示词 | 六次完全相同 |
| 命令 | 四条只读命令，首个响应同时发出 |
| 样本数 | OFF 3 次，ON 3 次 |
| 主统计量 | 中位数 |

## 3. 统一提示词

```text
Read-only benchmark. Do not modify files. In your FIRST model response, issue these four execute_command tool calls together in the same response so they run concurrently; do not wait for any result before issuing the next call: 1) git log --all --stat --oneline 2) git diff HEAD 3) find . -type f 4) grep -rnE 'PreToolUse|PostToolUse|SessionStart' . Do not issue any extra command unless required to answer accurately. Then report: latest five commit hashes; tracked changed files; main directories and file types; whether all three hook names were found.
```

统一使用 `grep`，避免搜索后端差异造成额外失败与回退步骤。

## 4. 逐次结果

| 条件 | 运行 | 累计 API Token | 模型步骤 | 工具调用 | 最终上下文 | 完成度 |
|---|---:|---:|---:|---:|---:|---:|
| OFF | 1 | 87,288 | 3 | 6 | 32,920 | 3/3 |
| OFF | 2 | 88,672 | 3 | 5 | 33,454 | 3/3 |
| OFF | 3 | 86,911 | 3 | 5 | 32,807 | 3/3 |
| ON | 1 | 52,443 | 2 | 4 | 29,655 | 3/3 |
| ON | 2 | 52,402 | 2 | 4 | 29,635 | 3/3 |
| ON | 3 | 52,958 | 2 | 4 | 30,101 | 3/3 |

开启组三次都触发了 Tokenless 的 `SessionStart`、`PreToolUse` 和 `PostToolUse`。四条 Shell 命令实际执行时均被改写为绝对路径 RTK 命令；关闭组执行的是原生命令。

这里记录 `PostToolUse` 仅表示 IDE 日志观察到该事件；本轮断言和收益归因只覆盖
`PreToolUse → RTK`，没有验证 CLI 的 `updatedToolOutput`、Response Compressor 或 TOON。

## 5. 中位数对比

| 指标 | OFF 中位数 | ON 中位数 | 变化 |
|---|---:|---:|---:|
| 任务完成度 | 3/3 | 3/3 | 不变 |
| 累计 API Token | 87,288 | 52,443 | **-39.92%** |
| 累计输入 Token | 85,396 | 51,103 | -40.16% |
| 累计输出 Token | 1,918 | 1,340 | -30.14% |
| 缓存未命中 + 输出 | 11,488 | 8,158 | -28.99% |
| 最终上下文 Token | 32,920 | 29,655 | -9.92% |
| 模型步骤 | 3 | 2 | -33.33% |
| 工具调用 | 5 | 4 | -20.00% |
| 模型步骤耗时合计 | 26.742 秒 | 16.862 秒 | -36.95% |
| CodeBuddy credit | 0.62 | 0.43 | -30.65% |

`累计 API Token` 是每个模型步骤 `totalTokens` 的求和。它会把多步骤中重复发送的上下文都计入，因此比“最终上下文大小”更能反映完整 Agent 运行的总 Token 流量。

## 6. 为什么这次总 Token 降了

### 6.1 第一个模型步骤基本相同

OFF 和 ON 的第一步都需要读取系统提示、工具定义、用户提示并发出四个工具调用，因此第一步 Token 都约为 `22.8k`。Tokenless 不是通过消除初始上下文获得主要收益。

### 6.2 ON 的第二步上下文更小

OFF 的第二步输入约为 `31.1k`，ON 约为 `28.7k`。RTK 压缩了 Git 历史、Diff 和文件树，使模型在读取工具结果后的上下文缩小约 `2.4k`。

### 6.3 ON 避免了完整的恢复步骤

OFF 三次都进行了补查：

- 三次都补跑 `git log --all --oneline -5`；
- 其中一次还补跑 `git diff HEAD --name-status`；
- 补查后还需要第 3 个模型步骤生成最终报告。

ON 三次都直接用四条 RTK 结果生成报告，没有补查。避免一次约 `32k` 的完整模型步骤，才是 `39.92%` 总降幅的主要来源。

因此，本轮实测机制可以概括为：

```text
工具结果压缩
  → 后续上下文缩小
  → 关键证据仍完整
  → 不需要补查
  → 少一次完整模型循环
  → 总 Token 显著下降
```

## 7. 质量检查

评分卡共 3 分：

1. 最新五个提交哈希及已跟踪改动文件；
2. 主要目录和文件类型；
3. 三个 Hook 名称是否全部找到。

六次最终回答均包含上述三类内容，全部得分 `3/3`。本轮没有观察到 Tokenless 使结论错误、漏掉 Hook 名称或修改文件。

## 8. 可信度与限制

本轮固定模型、提示、仓库快照和依赖命令，并用三次中位数代替单次结果。

仍有以下限制：

- 样本仅为每组 3 次，适合本机方向判断，尚不足以估计稳定 P90；
- 执行顺序为 OFF 三次后 ON 三次，没有交替，缓存未命中指标可能受热缓存影响；
- CodeBuddy 模型温度等服务端参数不能完全锁定，仍存在生成随机性；
- 当前任务以 Git、文件树和文本搜索为主，不能外推到网页、数据库或写代码任务；
- 本轮 IDE 安装的主要收益来自 PreToolUse 命令改写，不能把结果直接外推到 CodeBuddy CLI 的 PostToolUse 返回替换。

因此，`39.92%` 应表述为“CodeBuddy CN IDE 4.11.0、本机固定 DeepSeek、固定任务、3+3 次运行的中位数结果”，不是 CodeBuddy CLI、所有 Agent 或所有任务的保证值。

## 9. 验收判断

本轮通过“继续开发和扩大测试”的门槛：

- 固定模型后总 Token 中位数下降超过 15%；
- 任务完成度不下降；
- 模型步骤和工具调用均未增加；
- 三次 ON 均成功触发 Hook 和 RTK 改写；
- 测试结束后 Tokenless 保持启用。

尚不建议只凭 3+3 次就宣布全量默认启用。下一阶段应扩展为至少 5 对交替运行，并增加代码修改、测试失败诊断和长结构化输出三类任务。

## 10. 证据文件

- `aggregate.json`：正式汇总及中位数；
- `off-1.json`～`off-3.json`：关闭组逐步 Token 和命令；
- `on-1.json`～`on-3.json`：开启组逐步 Token 和命令；
- 六个 JSON 都记录 CodeBuddy 日志来源、Agent Run ID、固定模型标签与模型 ID。
