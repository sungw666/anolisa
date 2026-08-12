# ANOLISA Tokenless 实现与 Agent 适配分析

> 调研对象：[alibaba/anolisa](https://github.com/alibaba/anolisa) 中的 `src/tokenless` 组件
> 源码基线：`main` 分支，commit `a350dc19ba97d52ce8200859500da0b8e6ef0ba5`（2026-08-12）
> 文档目的：解释 Tokenless 如何节省 Token、如何接入不同 Agent，以及我们迁移时应采用的架构与实施边界。

## 1. 结论摘要

Tokenless 不是一种新的模型压缩算法，也不会压缩模型的推理输出或整个对话历史。它是一个位于 **Agent 工具系统与模型上下文之间** 的上下文优化组件，主要处理两类内容：

1. 模型每轮收到的工具定义（Tool Schema）；
2. 工具执行完成后返回给模型的结果（Tool Result）。

它的基本工作方式是：

```text
用户请求
   ↓
Agent 决定调用工具
   ↓
PreToolUse：检查环境、改写 Shell 命令
   ↓
真实工具执行
   ↓
PostToolUse / transform_tool_result / tool_result_persist
   ↓
删除冗余字段、过滤日志、截断过长内容、可选 TOON 编码
   ↓
压缩后的结果写入会话并送给模型
```

其架构可以概括为：

```text
┌───────────────────────────────────────────────┐
│ 各 Agent 的适配层                             │
│ Claude / Qoder / Qwen / Cosh / OpenCode       │
│ OpenClaw / Hermes / Codex                     │
└──────────────────────┬────────────────────────┘
                       │ 统一调用
┌──────────────────────▼────────────────────────┐
│ 公共 Hook 与分类策略                           │
│ rewrite / tool-ready / response / schema       │
└──────────────────────┬────────────────────────┘
                       │ CLI 或库调用
┌──────────────────────▼────────────────────────┐
│ Rust 核心                                      │
│ SchemaCompressor / ResponseCompressor / Stash  │
│ Stats / TOON / MCP Retrieve                    │
└───────────────────────────────────────────────┘
```

关键判断：

- **压缩核心是通用的**，不需要针对每个 Agent 重写。
- **Agent 接入协议不是通用的**，每个 Agent 仍需适配事件名称、输入结构和返回结构。
- 真正节省 Token 的前提是适配层能够在模型看到结果之前 **替换原始工具输出**。
- 如果只能追加压缩摘要而不能替换原文，就不会产生正常意义上的响应 Token 节省。
- 当前 ANOLISA 对 Codex 的 `PostToolUse` 接入属于降级模式：原始输出仍在，压缩内容通过 `additionalContext` 追加。

## 2. 项目代码结构

Tokenless 位于 ANOLISA 仓库的 `src/tokenless`：

```text
src/tokenless/
├── crates/
│   ├── tokenless-schema/       # Schema 与响应压缩算法
│   ├── tokenless-ccr/          # 可恢复截断的 Stash 存储
│   ├── tokenless-stats/        # 压缩统计和 Token 估算
│   └── tokenless-cli/          # tokenless CLI 与 Retrieve MCP Server
├── adapters/tokenless/
│   ├── common/                 # 公共 Hook、工具分类、环境检测
│   ├── claude-code/            # Claude Code Hook 配置
│   ├── qoder/                  # Qoder Hook 配置
│   ├── qwencode/               # Qwen Code 扩展
│   ├── codex/                  # Codex 专用适配器
│   ├── openclaw/               # OpenClaw TypeScript 插件
│   ├── hermes/                 # Hermes Python 插件
│   └── opencode/               # OpenCode JavaScript 桥接器
├── third_party/rtk/            # Shell 命令改写与输出过滤
├── benchmark/                  # L1、L2 基准与质量测试
└── docs/                       # 响应压缩和 Stash 说明
```

代码分为三层：

### 2.1 Rust 核心层

与具体 Agent 无关，负责真正的压缩、存储、检索和统计。

### 2.2 公共 Hook 层

把常见 Agent Hook 请求转换成 `tokenless` CLI 调用，并根据 Agent 运行时输出相应协议。

主要文件：

- `common/hooks/rewrite_hook.py`
- `common/hooks/compress_response_hook.py`
- `common/hooks/compress_schema_hook.py`
- `common/hooks/tool_ready_hook.sh`
- `common/hooks/hook_utils.py`
- `common/hooks/tool_categories.json`

### 2.3 Agent 专用适配层

负责注册生命周期事件、抽取工具参数和结果、调用公共 Hook，并把压缩结果写回该 Agent。

## 3. Tokenless 的五类优化能力

### 3.1 Tool Schema 压缩

核心实现位于：

```text
crates/tokenless-schema/src/schema_compressor.rs
```

Tool Schema 是模型每轮可见的工具定义，例如：

```json
{
  "name": "search_files",
  "description": "Search all files in the repository...",
  "parameters": {
    "type": "object",
    "properties": {
      "query": {
        "type": "string",
        "description": "The complete search query..."
      }
    }
  }
}
```

工具数量多、描述长时，Schema 会在多轮请求中重复占用输入 Token。

`SchemaCompressor` 默认执行：

| 规则 | 默认行为 |
|---|---|
| 函数描述 | 最多保留 256 个 Unicode 字符 |
| 参数描述 | 最多保留 160 个 Unicode 字符 |
| `title` | 删除 |
| `examples` | 删除 |
| Markdown 代码块 | 从描述中删除 |
| 行内代码标记 | 从描述中删除 |
| 连续空白 | 合并为一个空格 |
| 嵌套递归 | 最深处理到 32 层 |

描述截断优先寻找 50%～100% 长度范围内的句子边界，识别 `.、。！？”` 等结束符；找不到句子边界时才硬截断，并使用字符索引保证中文、Emoji 等 UTF-8 内容不会被切坏。

压缩完成后会序列化比较。如果内容没有变化，则返回原始 Schema。

#### Schema 接入点

Schema 压缩要求 Agent 提供类似 `BeforeModel` 或 `tool.definition` 的修改能力：

```text
Agent 准备模型请求
  → 取出 tools 数组
  → tokenless compress-schema --batch
  → 将压缩后的 tools 写回模型请求
```

如果 Agent 不开放模型请求或工具定义的修改点，Schema 压缩就无法从外部插件实现。

### 3.2 Tool Response 压缩

核心实现位于：

```text
crates/tokenless-schema/src/response_compressor.rs
```

`ResponseCompressor` 递归遍历 JSON 值并执行以下规则：

| 规则 | 默认值 | 说明 |
|---|---:|---|
| 删除噪声字段 | 7 个字段 | `debug`、`trace`、`traces`、`stack`、`stacktrace`、`logs`、`logging` |
| 删除 `null` | 开启 | 对象字段和数组项都会过滤 |
| 删除空值 | 开启 | 删除 `""`、`[]`、`{}` |
| 字符串截断 | 4096 字符 | 可追加截断标记 |
| 数组截断 | 32 项 | 保留前 N 项，尾部添加标记 |
| 最大深度 | 8 层 | 超出后用类型化标记替换子树 |
| Bool/Number | 原样保留 | 不改变类型和值 |

示例：

```json
{
  "status": "success",
  "data": {"name": "demo", "count": 42},
  "debug": {"request_id": "abc", "elapsed": 0.05},
  "trace": "GET /api/data 200",
  "metadata": null,
  "tags": [],
  "extra": ""
}
```

压缩为：

```json
{
  "status": "success",
  "data": {"name": "demo", "count": 42}
}
```

需要注意：字段黑名单按 **字段名精确匹配** 删除。如果业务数据中名为 `logs` 或 `trace` 的字段本身有业务语义，默认策略也会删除它，因此生产迁移必须提供按工具覆盖策略。

#### 字符串截断

当字符串超过阈值时，普通模式返回：

```text
保留的字符串内容… (truncated)
```

启用 Stash 时，返回：

```text
保留的字符串内容… (truncated, retrieve with <<tokenless:HASH>>)
```

实现会提前为后缀预留字符预算，保证最终文本不超过配置阈值。

#### 数组截断

例如数组阈值为 3：

```json
[1, 2, 3, 4, 5, 6]
```

普通模式输出：

```json
[1, 2, 3, "<... 3 more items truncated>"]
```

启用 Stash 时输出：

```json
[1, 2, 3, "<... 3 items truncated, retrieve with <<tokenless:HASH>>>"]
```

Stash 保存的是被丢弃项的原始形式，而不是再次压缩后的形式。

#### 深度截断

嵌套层级超过阈值时，子树会变成：

```text
<object truncated at depth 9>
```

启用 Stash 后会附加 Retrieve Marker。

### 3.3 TOON 编码

Tokenless 可以在响应清理完成后，将 JSON 转为 TOON（Token-Oriented Object Notation）。其目标是减少 JSON 的重复字段名、引号、逗号、冒号和花括号开销。

示意：

```json
[
  {"id": 1, "name": "Alice", "active": true},
  {"id": 2, "name": "Bob", "active": false}
]
```

可以编码为更接近表格的紧凑文本。

处理流程：

```text
原始 JSON
  → ResponseCompressor
  → 如果输出仍是有效 JSON
  → compress-toon
  → 只有 TOON 更小时才采用
```

TOON 的优点：

- 对同构对象数组、表格数据通常有效；
- 编码和解码不依赖模型调用；
- 可以与响应清理叠加。

风险：

- 模型对 JSON 的理解稳定性通常高于自定义表示；
- 结构化工具结果被转换成文本后可能破坏宿主 Agent 期待的输出 Schema；
- 仓库基准文档记录了部分混合结构的 TOON Round-trip 限制；
- 对短小或非重复结构，TOON 可能没有收益。

因此公共 Hook 在结构化结果替换时很谨慎：如果 TOON 会改变宿主工具返回类型，就要求必须先获得安全的 JSON 压缩结果，或直接不采用 TOON。

### 3.4 RTK Shell 命令改写

RTK 工作在工具执行之前。它不是把已经生成的 Shell 日志交给 LLM 总结，而是将命令改写为由 RTK 包装的等价命令，从源头过滤输出。

```text
Agent 计划执行：pytest
PreToolUse Hook：rtk rewrite "pytest"
实际执行：RTK 包装后的命令
工具返回：过滤后的错误、摘要和关键结果
```

其优势是原始冗长输出从未进入 Agent 上下文，因此即使 Agent 的 `PostToolUse` 不允许替换工具结果，RTK 仍然能够真实节省 Shell 输出 Token。

公共 `rewrite_hook.py` 的职责包括：

1. 从 Hook 请求读取 `tool_input.command`；
2. 定位 `rtk` 二进制并检查最低版本；
3. 执行 `rtk rewrite <command>`；
4. 根据 RTK 退出码决定改写、跳过或拒绝；
5. 将改写结果放入 Agent 支持的 `updatedInput` 或可变参数对象。

### 3.5 Tool Ready：减少失败重试

Tool Ready 不直接压缩任何文本。它在执行工具前检查：

- 必需二进制是否存在；
- 配置和权限是否就绪；
- 网络或依赖是否满足；
- 是否能够自动修复缺失依赖。

执行失败后，公共 Hook 还会按规则识别：

- `ENV_DEPENDENCY_MISSING`
- `ENV_PERMISSION`
- `ENV_FILE_MISSING`
- `ENV_NETWORK`
- `ENV_PACKAGE_MISSING`

然后向模型注入“不要原样重试，应先修复环境”的提示，以减少无效 Tool Call 和后续推理 Token。

这类机制的价值主要是减少重试成本，而不是压缩单次模型输入。

## 4. 三层工具分类策略

工具分类由：

```text
adapters/tokenless/common/hooks/tool_categories.json
```

统一管理。

### Layer 1：内容读取工具——完全跳过

包括：

- `Read` / `read_file`
- `Glob` / `list_directory`
- `Grep` / `grep_search`
- `Lsp`
- `NotebookRead`

原因是文件内容、搜索结果和诊断定位对 Agent 正确性很敏感，不应随意删除、重排或截断。

### Layer 2：Shell 工具——适度截断

包括：

- `Bash`
- `Shell`
- `exec`
- `terminal`
- `run_shell_command`
- `process`

适配器阈值：

| 参数 | 阈值 |
|---|---:|
| 字符串 | 65,536 字符 |
| 数组 | 128 项 |
| 最大深度 | 8 层 |

这里的主要收益应来自 RTK 输出过滤，响应截断只是极端输出的保护措施。

### Layer 3：API/结构化工具——近似零截断

未落入前两层的工具默认进入 Layer 3：

| 参数 | 阈值 |
|---|---:|
| 字符串 | 1,048,576 字符 |
| 数组 | 65,536 项 |
| 最大深度 | 32 层 |

该层主要删除 `null`、空值和明确噪声字段，尽量不截断业务内容，然后按收益情况尝试 TOON。

## 5. 可恢复压缩：Stash / Retrieve

Tokenless 将其定义为：

> inline lossy, end-to-end lossless

即：内联上下文是有损的，但系统保留按需取回原文的能力。

### 5.1 标记与 Key

被截断的数据使用 BLAKE3 内容哈希，取前 24 个十六进制字符作为 Key：

```text
<<tokenless:0123456789abcdef01234567>>
```

24 位十六进制相当于 96 bit 标识空间。

### 5.2 存储后端

| 后端 | 用途 | 默认 TTL | 默认容量 |
|---|---|---:|---:|
| InMemoryStore | 测试、单进程 | 5 分钟 | 1,000 条 |
| SqliteStore | Hook/生产路径 | 1 小时 | 10,000 条 |

Hook 通常每次启动一个新进程，所以生产使用 SQLite；否则下一次 Retrieve 无法访问上一个进程的内存数据。

SQLite 默认路径为：

```text
~/.tokenless/stash.db
```

实现使用 WAL，并采用 FIFO 容量淘汰。过期数据在读取时不可见，但物理记录要等后续写入触发清理或显式执行清理。

### 5.3 Retrieve MCP 工具

`tokenless-cli/src/mcp.rs` 实现了一个基于 stdio 的轻量 MCP Server，暴露：

```text
tokenless_retrieve
```

参数：

```json
{
  "hash": "24位hash，或包含 <<tokenless:HASH>> 的完整文本"
}
```

Agent 看到 Marker 且需要完整内容时，可以调用 Retrieve 工具取回原始 payload。

### 5.4 安全边界

源码采用以下保护：

- Stash 路径基于系统用户数据库获取的真实 Home，而不盲信可伪造的 `$HOME`；
- 自定义路径必须位于可信 Home 目录内；
- SQL 查询使用参数化语句；
- Hash 格式不合法时直接拒绝；
- Stash 打不开时压缩流程 Fail Open，降级为不可恢复的普通截断标记。

仍需注意：Stash 保存的是原始被删除内容，其中可能包含密钥、个人信息、源码或业务数据。因此生产环境必须在 Stash 之前执行脱敏，设置文件权限、加密、保留期和审计策略。

## 6. 公共 Hook 的实现方式

### 6.1 响应压缩 Hook

`compress_response_hook.py` 的主要流程：

```text
读取 PostToolUse JSON
  → 识别 Agent ID 和运行时
  → 提取模型真正可见的 tool_response
  → 跳过 Skill 文件、读取类工具和过短结果
  → 识别环境错误
  → 按工具分类选择阈值
  → tokenless compress-response
  → 可选 tokenless compress-toon
  → 只保留体积更小的候选结果
  → 按 Agent 协议替换输出或降级追加上下文
```

脚本对异常普遍采用 Fail Open：

- 找不到二进制：透传原结果；
- Hook JSON 无法解析：透传；
- 压缩子进程失败或超时：透传；
- 压缩后没有变小：透传；
- Agent 版本不支持替换：关闭压缩，避免重复注入。

### 6.2 Schema 压缩 Hook

`compress_schema_hook.py`：

1. 从 `llm_request.config.tools` 读取工具数组；
2. 执行 `tokenless compress-schema --batch`；
3. 验证结果仍为 JSON 数组；
4. 写回 `hookSpecificOutput.llm_request.config.tools`。

### 6.3 统计上下文

公共 Hook 会传递：

- `agent_id`
- `session_id`
- `tool_use_id`

用于把每次压缩记录关联到具体 Agent、会话和 Tool Call。

## 7. 不同 Agent 的实际适配

### 7.1 Claude Code

事件：

```text
PreToolUse(Bash) → rewrite_hook.py
PreToolUse(*)    → tool_ready_hook.sh
PostToolUse     → compress_response_hook.py
```

Claude Code 新版本使用：

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PostToolUse",
    "updatedToolOutput": "压缩结果"
  }
}
```

`updatedToolOutput` 会替换模型可见的原始工具输出。公共 Hook 还会探测 Claude Code 版本，低于其设定的最低替换版本或版本未知时关闭响应压缩，防止使用 `additionalContext` 造成原文和压缩文双份进入上下文。

结构化结果替换前，会恢复被删除的空 Schema 字段，例如 Bash 的空 `stderr`、`interrupted`、`isImage`，避免破坏宿主工具返回结构。

### 7.2 Qoder

事件配置与 Claude Code 接近，也大量复用公共 Hook。

主要差异：Qoder 要求 `updatedToolOutput` 为字符串，即使原结果是对象。因此公共 Hook 会将安全压缩后的对象序列化为紧凑 JSON 文本。

### 7.3 Qwen Code / Cosh

除 `PreToolUse` 和 `PostToolUse` 外，还提供 `BeforeModel`，因此支持：

- Shell 命令改写；
- 响应压缩；
- TOON；
- Schema 压缩；
- Tool Ready。

Cosh-NG 的响应替换字段是：

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PostToolUse",
    "updatedToolResponse": "压缩结果"
  }
}
```

其工具响应可能包含 `llmContent` 和 `returnDisplay`。适配器只压缩模型可见内容，避免把仅用于 UI 展示的数据再次送给模型。

### 7.4 OpenCode

OpenCode 使用原生 JavaScript 插件 API：

```text
tool.execute.before
tool.execute.after
tool.definition
```

桥接器仍调用公共 Hook：

```javascript
// 执行前
output.args.command = rewrittenCommand;

// 执行后
output.output = compressedOutput;

// 工具定义
output.description = compressedDescription;
output.parameters = compressedParameters;
```

OpenCode 适配器还为 Schema 压缩结果设置了有界缓存，避免同一个工具定义反复启动压缩子进程。

### 7.5 OpenClaw

OpenClaw 使用 TypeScript 原生插件，核心事件为：

```text
before_tool_call
tool_result_persist
```

`before_tool_call` 返回修改后的参数：

```typescript
return {
  params: {
    ...event.params,
    command: rewritten
  }
};
```

`tool_result_persist` 返回修改后的消息：

```typescript
return { message: finalMessage };
```

OpenClaw 的工具结果包含 `role`、`toolCallId`、`toolName` 和 `content` 等外层结构。插件不能直接用字符串覆盖整个消息，否则下轮会话修复逻辑可能判定工具结果缺失。因此它只替换 `content`，同时保留原消息外壳。

### 7.6 Hermes Agent

Hermes 使用 Python 插件事件：

```text
on_session_start
pre_tool_call
transform_tool_result
```

其中 `transform_tool_result` 允许函数直接返回新字符串替换原结果：

```python
def on_transform_tool_result(..., result):
    compressed = compress_response(result)
    toon = encode_toon(compressed)
    return toon or compressed
```

Hermes 不提供工具 Schema 修改事件，因此其 Tokenless 插件不支持 Schema 压缩。

### 7.7 Codex

Codex 适配器注册：

```text
SessionStart
PreToolUse
PostToolUse
```

`PreToolUse` 可以通过 `updatedInput` 改写 Shell 命令，因此 RTK 路径可以在执行前减少输出。

但当前 ANOLISA 针对的 Codex Hook 协议中，`PostToolUse` 不支持：

- `suppressOutput`；
- `updatedMCPToolOutput`；
- 通用工具结果替换。

所以适配器只能返回：

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PostToolUse",
    "additionalContext": "压缩摘要或压缩内容"
  }
}
```

最终模型会看到：

```text
原始工具结果
+
Tokenless 附加的压缩结果/摘要
```

因此：

- RTK Shell 改写能够真实节省 Token；
- 环境错误归因可能减少重试；
- 响应压缩不能移除原文，通常不会减少上下文 Token；
- 对大结果追加压缩内容甚至可能增加输入 Token。

这是宿主协议能力限制，不是 ResponseCompressor 算法限制。

## 8. 适配工作量来自哪里

Tokenless 并没有为每个 Agent 重新实现一套压缩算法。其复用关系如下：

| 模块 | 复用程度 |
|---|---|
| ResponseCompressor | 完全共用 |
| SchemaCompressor | 完全共用 |
| Stash / Retrieve | 完全共用 |
| TOON | 完全共用 |
| Stats | 完全共用 |
| 公共 Python/Shell Hook | 多个 Agent 共用 |
| 工具分类与阈值 | 多个 Agent 共用 |
| 生命周期注册 | 每个 Agent 适配 |
| 输入字段映射 | 每个 Agent 适配 |
| 输出替换协议 | 每个 Agent 适配 |
| 安装与版本探测 | 每个 Agent 适配 |

新增 Agent 时，通常需要回答六个问题：

1. 是否有工具执行前事件？
2. 执行前事件是否允许修改参数？
3. 是否有工具执行后事件？
4. 执行后事件是否允许替换模型可见结果？
5. 是否有模型请求或 Tool Schema 修改事件？
6. 工具结果是字符串、JSON，还是带外层元数据的消息对象？

如果 Hook 协议与 Claude Code/Qoder 相似，通常只需配置文件和少量分支。如果使用原生插件 API，则需要写一个桥接器。如果不能替换结果，则必须降级或修改 Agent Runtime。

## 9. Token 节省数据应如何理解

ANOLISA README 展示了 Tool Schema、Tool Response 和完整流水线的较高局部压缩率，并报告个别编码任务中节省 40.5%。这些数据不能直接解释为任意 Agent 会话账单下降同样比例。

正确估算公式是：

```text
实际总节省率
= 可压缩内容的压缩率
× 可压缩内容占整次会话 Token 的比例
```

例如：

```text
工具结果压缩率：60%
工具结果占总 Token：20%
实际总节省率约：60% × 20% = 12%
```

仓库基准的主要限制：

- 一部分 L1 压缩率只基于单个合成 fixture；
- 部分测试使用 `bytes ÷ 4` 估算 Token，而非真实模型 tokenizer；
- 成本预测是线性外推；
- RTK 输出过滤的部分数据不是完全自动复现；
- TOON 对所有数据形状并非稳定获益；
- 适配器的生产阈值与核心默认阈值可能不同。

生产验证必须统计真正写入模型请求的 Token，而不是只记录压缩前后字符数。

## 10. 实现中的主要风险

### 10.1 信息丢失

字段黑名单、数组取前 N 项和深度截断都可能删除任务真正需要的数据。Stash 只能提供恢复手段，不能保证模型会主动 Retrieve。

### 10.2 顺序偏差

数组截断默认只保留前 N 项。如果关键错误位于测试列表或搜索结果尾部，模型可能漏掉。

### 10.3 Schema 语义受损

工具描述过度截断可能丢失权限、格式、互斥参数或安全说明，导致 Tool Call 参数错误。

### 10.4 Stash 敏感数据落盘

被删除的原始内容会进入 SQLite。若上游结果含访问令牌、用户数据或私有源码，需要先脱敏，再 Stash。

### 10.5 Token 估算失真

字符数或 `bytes ÷ 4` 无法准确反映不同模型、中文和特殊格式的 Token 数量。

### 10.6 Hook 协议升级

不同 Agent 的输出替换字段会随版本变化。适配器需要版本探测、兼容测试和 Fail Open。

### 10.7 双份上下文

如果 `additionalContext` 是追加而不是替换，压缩内容会与原文同时出现，既增加 Token，又可能让模型面对两份不完全一致的数据。

## 11. 我们迁移时的推荐设计

如果我们维护自己的 Agent Runtime，不建议完全照搬“Python Hook 启动 Rust CLI 子进程”的跨产品兼容架构。更简单、可控的做法是在 Agent 的统一工具循环中增加一个内部中间件。

原始逻辑：

```python
result = await tool.execute(arguments)
messages.append(make_tool_result_message(result))
```

迁移后：

```python
arguments = token_optimizer.before_tool_call(
    tool_name=tool.name,
    arguments=arguments,
)

raw_result = await tool.execute(arguments)

result = token_optimizer.after_tool_call(
    tool_name=tool.name,
    result=raw_result,
    session_id=session.id,
    tool_call_id=call.id,
)

messages.append(make_tool_result_message(result))
```

这里改的是所有工具共享的调用入口，不需要逐个修改工具。

建议内部接口：

```text
beforeToolCall(toolName, arguments, context) → arguments
afterToolCall(toolName, result, context) → result
compressToolSchemas(toolDefinitions, context) → toolDefinitions
retrieve(markerOrHash, context) → originalPayload
```

## 12. 建议实施阶段

### 第一阶段：无损和低风险清理

- 增加统一 `afterToolCall` 中间件；
- 读取、搜索和 LSP 工具默认跳过；
- JSON 删除 `null` 与空值，但允许按工具关闭；
- 噪声字段黑名单改为按工具配置；
- Shell 输出做重复行、进度条和普通成功日志过滤；
- 输出没有变小时保留原结果；
- 使用目标模型真实 tokenizer 记录 before/after；
- 提供全局、会话和单工具开关。

### 第二阶段：可恢复截断

- 增加数组、字符串和深度阈值；
- 增加 Stash；
- 增加 Retrieve Tool；
- Stash 前统一脱敏；
- 按 Session 做 TTL 和容量控制；
- 当模型请求完整内容时验证可恢复链路。

### 第三阶段：Schema 与格式优化

- 对重复 Tool Schema 做缓存压缩；
- 保护参数约束、枚举、必填项和安全说明；
- 对 TOON 做按数据形状、按模型的 A/B 测试；
- 只有真实 Token 下降且正确率无退化时才开启。

## 13. 验证指标

迁移不能只看压缩率，至少需要同时记录：

| 指标 | 说明 |
|---|---|
| Model input tokens | 实际发给模型的输入 Token |
| Tool-result share | 工具结果占会话输入的比例 |
| Compression hit rate | 有多少结果满足压缩条件 |
| Inline savings | 单个结果压缩前后 Token |
| Session savings | 整个任务的 Token 降幅 |
| Retrieve rate | 模型主动取回原文的比例 |
| Task success rate | 任务成功率是否下降 |
| Retry/tool-call count | 是否减少或增加重试 |
| Latency p50/p95 | 压缩增加的端到端时延 |
| False-drop incidents | 被删字段导致的信息缺失 |

推荐做成双轨 A/B：

```text
Control：原始工具结果
Treatment：Tokenless 策略
```

任务集合应覆盖：

- 大型测试输出；
- 编译错误；
- Git diff；
- 大型 JSON API；
- 文件读取与代码搜索；
- 多工具长会话；
- 错误信息位于数组尾部的对抗样例；
- 含敏感字段和同名业务字段的安全样例。

## 14. 最终建议

建议吸收 Tokenless 的以下设计：

1. 在工具结果进入模型上下文之前处理，而不是事后总结；
2. 工具分类，读取类工具默认不压缩；
3. 压缩无收益时透传原文；
4. 所有失败路径 Fail Open；
5. 截断内容通过 Stash 按需恢复；
6. 统计关联 Agent、Session 和 Tool Call；
7. 适配器只做协议转换，压缩核心保持统一。

不建议直接照搬的部分：

1. 在我们自有 Agent 内每次通过 Python Hook 启动 CLI 子进程；
2. 对所有 Agent 使用完全相同的黑名单和阈值；
3. 未做真实 tokenizer 与任务正确率验证就默认启用 TOON；
4. 在不能替换原结果的平台上追加完整压缩副本；
5. 未脱敏就将截断原文写入 Stash。

如果我们的 Agent 存在统一的 `executeTool` 或 Agent Loop，优先在该统一入口增加中间件。这样只需维护一个实现，无需像 ANOLISA 一样为多个第三方 Agent 维护大量安装、版本和协议兼容逻辑。

## 15. 主要源码索引

- 项目入口：<https://github.com/alibaba/anolisa>
- Tokenless README：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/README.md>
- ResponseCompressor：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/crates/tokenless-schema/src/response_compressor.rs>
- SchemaCompressor：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/crates/tokenless-schema/src/schema_compressor.rs>
- Stash 说明：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/docs/stash-reversible-compression.md>
- Retrieve MCP：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/crates/tokenless-cli/src/mcp.rs>
- 公共响应 Hook：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/adapters/tokenless/common/hooks/compress_response_hook.py>
- 公共 Schema Hook：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/adapters/tokenless/common/hooks/compress_schema_hook.py>
- 工具分类：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/adapters/tokenless/common/hooks/tool_categories.json>
- Claude Code Adapter：<https://github.com/alibaba/anolisa/tree/main/src/tokenless/adapters/tokenless/claude-code>
- Qoder Adapter：<https://github.com/alibaba/anolisa/tree/main/src/tokenless/adapters/tokenless/qoder>
- Qwen Code Adapter：<https://github.com/alibaba/anolisa/tree/main/src/tokenless/adapters/tokenless/qwencode>
- OpenCode Adapter：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/adapters/tokenless/opencode/plugin.js>
- OpenClaw Adapter：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/adapters/tokenless/openclaw/index.ts>
- Hermes Adapter：<https://github.com/alibaba/anolisa/blob/main/src/tokenless/adapters/tokenless/hermes/__init__.py>
- Codex Adapter：<https://github.com/alibaba/anolisa/tree/main/src/tokenless/adapters/tokenless/codex>
- L1 Benchmark：<https://github.com/alibaba/anolisa/tree/main/src/tokenless/benchmark/l1-compressor>
- L2 Benchmark：<https://github.com/alibaba/anolisa/tree/main/src/tokenless/benchmark/l2-module>
