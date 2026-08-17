# 其他 Agent 接入 Tokenless 行动指南

> 适用对象：目标 Agent 自己、目标 Agent 的开发团队，以及负责审核 Tokenless 适配器的维护者。
> 基于仓库：`sungw666/anolisa` 的 `tokenless-only` 分支。
> 目标：从“判断能不能接”到“安装、开发、验收、上线”形成一套可执行流程。

## 0. 本指南的正确使用方式

这份指南首先是交给**目标 Agent 自己执行**的，而不要求 Tokenless 维护者提前了解所有 Agent。

例如要适配 CodeBuddy，应让能够访问 CodeBuddy 代码、插件文档和运行环境的 CodeBuddy Agent 或其开发团队主导实施。它最清楚自己的：

- 工具执行链路；
- 插件加载方式；
- Hook 生命周期；
- 工具参数和结果的数据结构；
- 会话与 tool-call ID；
- 配置目录、安装命令和版本兼容规则。

Tokenless 维护者不需要从外部猜测这些内部细节，只需要提供：

- Tokenless 原仓库及本指南；
- 共用 Hook 协议和可复用实现；
- 原仓库的 adapter 目录、Manifest 和安装规范；
- 测试与验收标准；
- 最终代码审查。

目标 Agent 需要完成的是“最后一公里适配”，不是开发自己的 Tokenless 分叉。正确协作方式是：

```text
Tokenless 维护者提供原仓库和接入规范
                    ↓
目标 Agent 检查自己的源码、SDK、插件和 Hook
                    ↓
目标 Agent 给出真实能力矩阵和字段映射
                    ↓
目标 Agent 在 Tokenless 原仓库规范下实现薄适配器
                    ↓
目标 Agent 在自己的真实运行环境中安装和测试
                    ↓
Tokenless 维护者审核复用边界、安全性和验收结果
```

因此，本指南中出现的“确认 Agent 是否支持某事件”“找到插件目录”“映射字段”等动作，默认都由**了解并能检查目标 Agent 内部结构的 Agent/开发团队**执行，不能凭产品名称或外部猜测填写。

## 1. 先说结论

Tokenless 不是一个能被所有 Agent 自动识别的通用 Hook。它的结构是：

```text
Agent 生命周期事件
        ↓
该 Agent 的薄适配器（协议翻译）
        ↓
Tokenless 共用 Hook / CLI
        ↓
tokenless + rtk + toon
```

其中：

- `tokenless` 负责工具 Schema、工具响应和 TOON 编码压缩，并记录节省量；
- `rtk` 负责把常见 Shell 命令改写成输出更短的等价命令；
- `toon` 是结构化 JSON 的紧凑编码辅助工具；
- Agent 适配器只负责监听 Agent 事件、转换输入输出格式、注册插件；
- 压缩算法通常不需要为每个 Agent 重写，真正需要单独适配的是 Agent 的插件或 Hook 协议。

所以，接入一个新 Agent 时，不要修改 Tokenless 压缩内核。优先新增一个薄适配器，把该 Agent 的事件翻译为 Tokenless 已有的统一 Hook 输入，再把 Hook 输出映射回 Agent。

## 2. 接入前的准入检查

先确认目标 Agent 是否提供以下扩展点：

| 能力 | Agent 需要提供的事件或接口 | Tokenless 功能 | 优先级 |
|---|---|---|---|
| 工具结果替换 | 工具执行后、进入模型上下文前，可修改或替换结果 | 响应压缩、TOON | P0 |
| 工具参数修改 | 工具执行前，可修改 Shell 命令参数 | RTK 命令重写 | P1 |
| 工具 Schema 修改 | LLM 请求发出前，可修改 tools 定义 | Schema 压缩 | P1 |
| 工具执行前拦截 | 工具调用前可阻止执行并返回原因 | Tool Ready | P1 |
| 会话标识 | 可取得稳定的 session ID、tool-call ID | 分会话统计、问题追踪 | P1 |
| 插件安装机制 | 插件目录、扩展清单、Hook 配置或 SDK | 自动安装、升级、卸载 | P1 |

判断规则：

1. **能替换工具结果**：可以做出真正有效的 Tokenless 响应压缩，建议接入。
2. **只能追加 additional context**：原始结果仍进入上下文，追加压缩摘要可能反而增加 Token。除非 Agent 本身特殊处理该字段，否则不能把它视为真正的响应压缩。
3. **只有模型 API 代理、看不到工具执行生命周期**：不适合直接复用现有 Hook；应把接入点下沉到 Agent 的工具执行器或上下文组装器。
4. **完全没有插件或 Hook，但 Agent 源码可改**：在工具结果写入会话历史之前增加适配层，改造面仍然很小，不需要重构每个工具。
5. **Agent 既不能替换结果，也不能修改工具执行器**：暂时只接 RTK 命令改写或 Tool Ready，不做响应压缩。

## 3. 推荐的分阶段目标

不要第一次就接入所有能力。建议按收益和风险分三期实施。

### 第一阶段：响应压缩 MVP

只做工具执行后的结果替换：

```text
tool completed
  → 构造统一 PostToolUse 输入
  → compress_response_hook.py
  → 取得 updatedToolOutput
  → 替换 Agent 原始工具结果
  → 将替换后的结果写入模型上下文
```

这是最重要的一步，因为网页、API、数据库和长命令输出通常是上下文 Token 的主要来源。

### 第二阶段：命令重写和 Tool Ready

- 在 Shell 工具执行前调用 `rewrite_hook.py`，用返回的命令替换原命令；
- 对所有工具调用执行 `tool_ready_hook.sh`；
- 若返回 `decision: block`，阻止当前调用并把缺失依赖原因告诉 Agent；
- 不要由适配器直接执行重写后的命令，命令仍应交给 Agent 原有的权限和沙箱系统执行。

### 第三阶段：Schema 压缩和可逆取回

- 在每次模型请求发出前，通过 `compress_schema_hook.py` 压缩工具声明；
- 为被截断内容保留 `<<tokenless:KEY>>` 标记；
- 给 Agent 注册 `tokenless retrieve` 或 Tokenless MCP 的取回工具，使模型需要细节时能恢复原文。

## 4. 安装 Tokenless 运行时

### 4.1 使用 ANOLISA 发布包

适用于正式用户环境：

```bash
curl -fsSL https://get.agentic-os.sh | bash
export PATH="$HOME/.local/bin:$PATH"

anolisa --version
anolisa install tokenless
tokenless --version
rtk --version
toon --version
```

当前公开包支持 Linux x86_64、Linux aarch64 和 macOS Apple Silicon。Intel macOS 当前没有公开包。

### 4.2 从 `tokenless-only` 分支构建

适用于适配器开发和内部验证：

```bash
git clone --branch tokenless-only https://github.com/sungw666/anolisa.git tokenless
cd tokenless

# 构建并安装运行时、辅助程序和适配器资源到 ~/.local
make install
export PATH="$HOME/.local/bin:$PATH"

tokenless --version
rtk --version
toon --version
```

`make install` 默认安装到：

```text
~/.local/bin/tokenless
~/.local/bin/rtk
~/.local/bin/toon
~/.local/share/anolisa/adapters/tokenless/
```

不要把 `make setup` 作为新 Agent 适配开发的默认命令，因为它会尝试安装仓库内全部已有 Agent 适配器。开发新适配器时，`make install` 足够。

## 5. 已支持 Agent 的安装方式

如果目标 Agent 已在 Tokenless 清单中，优先使用现成适配器，不要重新开发。

### 5.1 ANOLISA 管理安装

```bash
anolisa adapter scan
anolisa adapter enable tokenless <agent-name>
anolisa adapter status tokenless
```

当前清单中的目标包括：

```text
cosh
openclaw
hermes
qoder
claude-code
codex
opencode
qwencode
```

例如：

```bash
anolisa adapter enable tokenless openclaw
```

### 5.2 源码开发安装

先执行 `make install`，再只安装需要的适配器：

```bash
make openclaw-install
make hermes-install
make qoder-install
make claude-code-install
make codex-install
make opencode-install
make qwencode-install
```

安装完成后重启目标 Agent。不要执行全部目标，除非当前机器确实同时使用所有 Agent。

## 6. 新 Agent 的标准适配架构

建议在以下目录新增适配器：

```text
adapters/tokenless/<new-agent>/
├── plugin 或 hooks 配置
├── adapter.ts / adapter.js / adapter.py
└── scripts/
    ├── detect.sh
    ├── install.sh
    └── uninstall.sh
```

适配器的职责应严格限制为五件事：

1. 从 Agent 事件中取得工具名、参数、结果和会话标识；
2. 转换成 Tokenless 共用 Hook 的 JSON；
3. 调用共用 Hook；
4. 将 Hook 结果映射回 Agent 原生事件对象；
5. 任何异常都 fail-open，返回原始参数或原始结果。

不要在适配器内复制压缩算法、工具分类表或错误识别规则。共用实现位于：

```text
adapters/tokenless/common/hooks/
├── run-hook.sh
├── hook_utils.py
├── tool_ready_hook.sh
├── rewrite_hook.py
├── compress_response_hook.py
└── compress_schema_hook.py
```

## 7. Tokenless 共用 Hook 协议

### 7.1 工具执行前

统一输入示例：

```json
{
  "session_id": "session-123",
  "tool_use_id": "call-456",
  "tool_call_id": "call-456",
  "tool_name": "Bash",
  "tool_input": {
    "command": "git log --oneline --all"
  }
}
```

调用命令重写：

```bash
TOKENLESS_AGENT_ID=my-agent \
  bash ~/.local/share/anolisa/adapters/tokenless/common/hooks/run-hook.sh \
  rewrite_hook.py
```

成功时主要读取：

```json
{
  "hookSpecificOutput": {
    "updatedInput": {
      "command": "..."
    }
  }
}
```

不同运行时可能使用 `tool_input.command` 或 `updatedInput.command`，自研适配器应兼容两者。

### 7.2 工具执行后

统一输入示例：

```json
{
  "session_id": "session-123",
  "tool_use_id": "call-456",
  "tool_call_id": "call-456",
  "tool_name": "github_list_issues",
  "tool_input": {
    "repo": "org/repo"
  },
  "tool_response": {
    "items": []
  }
}
```

调用响应压缩：

```bash
TOKENLESS_AGENT_ID=my-agent \
  bash ~/.local/share/anolisa/adapters/tokenless/common/hooks/run-hook.sh \
  compress_response_hook.py
```

优先读取：

```json
{
  "hookSpecificOutput": {
    "updatedToolOutput": "压缩后的结果",
    "additionalContext": "可选的环境诊断信息"
  }
}
```

映射规则：

- `updatedToolOutput` 必须替换原始模型可见输出；
- `additionalContext` 只用于真正需要追加的诊断信息；
- 不要把压缩结果追加到原结果后面；
- Hook 返回空对象、无字段、非零退出或超时时，保留原始结果。

### 7.3 模型请求发出前

Schema Hook 的输入必须把工具列表放到规范位置：

```json
{
  "session_id": "session-123",
  "llm_request": {
    "config": {
      "tools": []
    }
  }
}
```

调用：

```bash
TOKENLESS_AGENT_ID=my-agent \
  bash ~/.local/share/anolisa/adapters/tokenless/common/hooks/run-hook.sh \
  compress_schema_hook.py
```

读取返回的：

```text
hookSpecificOutput.llm_request.config.tools
```

用它替换本次请求中的工具列表。不要修改 Agent 全局注册表中的原始 Schema，以免压缩结果在后续请求中被重复压缩。

## 8. 一个通用适配器的伪代码

下面代码表达的是适配逻辑，不是可直接复制到所有 Agent 的 SDK 代码：

```ts
const AGENT_ID = "my-agent";

async function runTokenlessHook(hookName, payload) {
  // 以 stdin 发送 JSON；stdout 只接收 JSON；日志走 stderr。
  // 设置 10~15 秒超时和最大 1 MiB stdout。
  // 任意错误、超时或非法 JSON 均返回 null。
}

agent.onBeforeTool(async event => {
  const payload = {
    session_id: event.sessionId,
    tool_use_id: event.callId,
    tool_call_id: event.callId,
    tool_name: event.toolName,
    tool_input: event.args,
  };

  const ready = await runTokenlessHook("tool_ready_hook.sh", payload);
  if (ready?.decision === "block") {
    return event.block(ready.reason);
  }

  if (isShellTool(event.toolName)) {
    const rewritten = await runTokenlessHook("rewrite_hook.py", payload);
    const args = rewritten?.hookSpecificOutput?.updatedInput;
    if (args) event.args = args;
  }
});

agent.onAfterTool(async event => {
  const compressed = await runTokenlessHook("compress_response_hook.py", {
    session_id: event.sessionId,
    tool_use_id: event.callId,
    tool_call_id: event.callId,
    tool_name: event.toolName,
    tool_input: event.args,
    tool_response: event.result,
  });

  const output = compressed?.hookSpecificOutput?.updatedToolOutput;
  if (output !== undefined) event.result = output;
});
```

如果 Agent 的插件 API 允许直接修改事件对象，参考 OpenCode 的适配方式；如果只支持声明式 Hook 配置，参考 Claude Code、Qoder 或 Qwen Code；如果只有框架内的 Python 事件，参考 Hermes；如果需要维护会话 ID 映射，参考 OpenClaw。

## 9. 输出替换能力不足时怎么处理

这是新 Agent 适配中最容易踩坑的地方。

### 情况 A：PostToolUse 可以替换结果

直接使用 `updatedToolOutput` 替换，属于最佳路径。

### 情况 B：PostToolUse 只能追加上下文

不要同时发送“原始输出 + 压缩输出”。建议按以下顺序处理：

1. 查找 Agent 是否有更底层的 `tool_result_persist`、message transform、context assembler 事件；
2. 在工具执行器返回、消息写入历史之前做替换；
3. 如果 Agent 源码可控，在统一 ToolExecutor 中增加一次拦截；
4. 如果都不可用，关闭响应压缩，只启用命令重写、Tool Ready 或 Schema 压缩。

Codex 当前适配器使用 `additionalContext` 注入摘要，但原始输出仍可见，因此它不具备其他“可替换结果”Agent 那样的完整响应 Token 节省效果。设计新的适配器时不要默认复制这个受限方案。

### 情况 C：只能阻止调用，不能修改参数

可以像 Hermes 一样阻止原 Shell 调用，并建议 Agent 使用重写后的命令重新调用，但会增加一次 Agent 循环。只有在无法修改参数时才采用这种方案。

## 10. 数据安全和稳定性要求

新适配器必须满足：

- **Fail-open**：Tokenless 不可用时原流程继续，不能阻断 Agent；
- **超时**：命令重写建议 5~10 秒，响应和 Schema 压缩建议 10~15 秒；
- **输出限制**：对子进程 stdout 设置上限，现有 OpenCode 适配器使用 1 MiB；
- **stderr 隔离**：Hook 日志不得混入 stdout JSON；
- **绝对路径或可信查找**：兼容 `~/.local/bin` 不在 Agent PATH 中的情况；
- **不通过 Shell 拼接用户内容**：使用固定可执行文件和参数数组启动子进程；
- **稳定 ID**：每个会话和工具调用使用稳定、唯一的 ID；
- **不重复压缩**：RTK 已压缩的 Shell 结果不要再次激进压缩；
- **保留技能文件**：带 YAML frontmatter 的 Agent skill 文档不能截断；
- **只替换模型可见内容**：UI 展示字段、二进制附件和图片数据应按 Agent 协议单独保留；
- **权限检查**：用户目录中的共享 Hook 不应由其他用户拥有，也不能 world-writable。

## 11. 工具分类不要自己发明

Tokenless 已有三层策略，配置位于：

```text
adapters/tokenless/common/hooks/tool_categories.json
```

默认原则：

- Layer 1：`Read`、`Glob`、`Grep` 等内容检索工具，跳过压缩，保证内容完整；
- Layer 2：`Bash`、`Shell`、`exec` 等命令工具，允许适度截断；
- Layer 3：API 和结构化工具，清理空值、调试字段，并尽量保持零截断。

目标 Agent 的工具名称不一致时，应更新统一分类映射或在适配器入口归一化名称。不要在多个适配器里维护不同的硬编码列表。

## 12. 在 ANOLISA 中登记新适配器

适配器功能完成后，还需要把它纳入安装管理：

1. 在 `adapters/tokenless/manifest.json.in` 的 `targets` 中增加目标；
2. 声明兼容版本和实际支持的 capabilities；
3. 提供 `detect.sh`、`install.sh`、`uninstall.sh`；
4. 在 `Makefile` 增加 `<agent>-install` 和 `<agent>-uninstall`；
5. 把模板生成文件加入 `stamp-adapter-templates`（如有模板）；
6. 增加安装、卸载和运行时协议测试；
7. 更新 README 的支持矩阵。

能力声明必须反映真实能力。例如 Agent 没有 Schema 事件，就不要宣称支持 `compress-schema`。

## 13. 测试与验收清单

### 13.1 运行时冒烟测试

```bash
tokenless --version
rtk --version
toon --version

echo '{"items":[{"id":1,"debug":null}]}' | tokenless compress-response
echo '{"name":"Alice","age":30}' | tokenless compress-toon
rtk rewrite 'git log --oneline --all'
```

### 13.2 适配器功能测试

- 短响应不应为了压缩而变长；
- 长结构化响应应在模型上下文中替换原文；
- `Read/Glob/Grep` 等内容工具不应被破坏；
- Shell 命令只改写参数，不绕过 Agent 原有审批和沙箱；
- Tokenless 二进制不存在时，工具调用仍正常完成；
- Hook 超时、退出非零、输出非法 JSON 时，原结果正常透传；
- 同一工具结果不能同时出现原文和压缩副本；
- 多并发会话的 session ID、tool-call ID 不串线；
- Agent 重启后插件仍被正确加载；
- 卸载后不残留无效 Hook 配置或断链符号链接。

### 13.3 Token 节省验收

建议用同一任务做 A/B 测试：

```bash
# 基线运行
TOKENLESS_COMPRESSION_ENABLED=0 <启动 Agent 的命令>

# Tokenless 运行
TOKENLESS_COMPRESSION_ENABLED=1 <启动 Agent 的命令>
```

查看统计：

```bash
tokenless stats status
tokenless stats diff --session <session-id>
tokenless stats diff --session <session-id> --tool-use-id <tool-use-id>
```

验收至少关注：

- 输入模型的工具结果 Token 是否真实下降；
- 任务成功率和关键信息保留率是否下降；
- Hook P50/P95 延迟；
- Fail-open 次数和失败原因；
- Stash 取回是否可用；
- 同一结果是否发生重复注入。

不能只看 Tokenless CLI 的“压缩前后字符数”。最终判定应以 Agent 实际发送给模型的上下文为准。

## 14. 推荐的上线流程

1. 选 20～50 个典型任务建立基线；
2. 先只开启响应压缩，完成离线回放；
3. 在内部测试账号灰度，保持 fail-open；
4. 观察任务成功率、Token、延迟和错误归因；
5. 再开启 RTK 和 Tool Ready；
6. Schema 压缩最后上线，并重点验证工具选择准确率；
7. 为每项能力设置独立开关，发现异常可单独回退；
8. 验证稳定后再加入默认安装和 ANOLISA manifest。

## 15. 新 Agent 适配任务拆分模板

可以把一次适配拆成下面的研发任务：

```text
[ ] 调研 Agent 插件 SDK 和生命周期事件
[ ] 确认 PostToolUse 是否能替换模型可见结果
[ ] 确认 PreToolUse 是否能修改工具参数
[ ] 确认是否能修改模型请求中的 tools Schema
[ ] 定义 Agent 事件到 Tokenless JSON 的字段映射
[ ] 实现 Hook runner（超时、限流、fail-open）
[ ] 接入响应压缩
[ ] 接入命令重写
[ ] 接入 Tool Ready
[ ] 接入 Schema 压缩（如支持）
[ ] 传递 agent/session/tool-call ID
[ ] 实现 detect/install/uninstall
[ ] 增加协议和安装测试
[ ] 完成 A/B Token 与任务质量验收
[ ] 更新 manifest、Makefile 和支持矩阵
```

## 16. 适配方案评审时必须回答的五个问题

1. 压缩结果是否真正替换了模型可见的原始工具结果？
2. Tokenless 故障时，Agent 是否仍能按原逻辑工作？
3. 命令重写是否仍经过 Agent 原有权限审批和沙箱？
4. 截断内容是否可通过 Stash 标记恢复？
5. 统计里的 agent ID、session ID、tool-call ID 是否能准确关联一次真实调用？

只要第一个问题答不上来，就不能宣称该 Agent 已完成“响应 Token 节省”适配；最多只能算安装了部分 Tokenless 能力。

## 17. 最终建议

对多 Agent 场景，建议维护一个 Tokenless 核心版本，加多个薄适配器，而不是 fork 多份压缩实现：

```text
tokenless core / shared hooks
├── adapter: Agent A
├── adapter: Agent B
├── adapter: Agent C
└── adapter: internal Agent platform
```

新增 Agent 的标准动作应是：先确认“结果替换”能力，再实现协议翻译层，然后登记安装脚本和 manifest，最后通过真实上下文 A/B 测试验收。这样既能复用阿里的压缩能力，也能把每个 Agent 的改造控制在插件层或统一工具执行边界内。

## 18. 可直接交给目标 Agent 的适配任务书

把下面的任务书连同 Tokenless 仓库一起交给 CodeBuddy 或其他目标 Agent。目标 Agent 必须能够读取自己的源码、插件 SDK 或官方开发文档；如果没有这些访问条件，它只能做初步调研，不能宣称完成适配。

```text
任务：为你自己所运行或维护的 Agent 实现 ANOLISA Tokenless 适配器。

你比外部维护者更了解本 Agent 的内部结构。请先检查本 Agent 当前版本的
源码、插件 SDK、Hook 文档、工具执行链路、上下文组装流程和安装机制，
不要根据名称猜测接口，也不要先写代码再寻找挂载点。

实现必须遵循当前 Tokenless 原仓库规范：

1. 不复制、不重写 tokenless、rtk、toon 的核心算法。
2. 优先复用 adapters/tokenless/common/hooks 下的共用 Hook。
3. 在 adapters/tokenless/<agent-id>/ 下新增薄适配器。
4. 适配器只负责事件监听、字段转换、调用共用 Hook、结果回写和安装注册。
5. 提供 detect.sh、install.sh、uninstall.sh，并保证重复安装和卸载安全。
6. 在 adapters/tokenless/manifest.json.in 中登记真实兼容版本和 capabilities。
7. 修改 Makefile，增加独立 install/uninstall 目标。
8. 更新 README、README_zh 和支持矩阵。
9. 增加字段映射测试、运行时 Hook 测试、安装与卸载测试。
10. Tokenless 缺失、超时、退出失败或输出非法时必须 fail-open。

在编码前，先提交一份能力调查报告，明确回答：

- 工具执行前的事件是什么？能否修改参数、能否阻止调用？
- 工具执行后的事件是什么？能否在模型看到前替换原始结果？
- 模型请求发出前能否修改 tools Schema？
- session ID 和 tool-call ID 分别从哪里取得？
- 插件如何安装、启用、重启、升级和卸载？
- 支持哪些操作系统和 Agent 最低版本？
- 哪些能力受框架限制，为什么？

然后给出事件字段映射表：

本 Agent 字段 → Tokenless 字段
会话 ID       → session_id
调用 ID       → tool_use_id / tool_call_id
工具名称      → tool_name
工具参数      → tool_input
工具结果      → tool_response

按以下优先级实施：

P0：PostToolUse 工具结果替换和响应压缩；
P1：PreToolUse 命令重写、Tool Ready、会话统计；
P2：BeforeModel Schema 压缩和 Stash 取回。

如果本 Agent 的 PostToolUse 只能追加上下文、不能替换原结果，请继续检查
tool result persistence、message transform、context assembler 或统一
ToolExecutor 等更底层挂载点。没有找到真正的替换点时，不得宣称已实现完整
响应 Token 节省，也不得把压缩副本追加到原结果后面。

最终交付：

- Agent 能力调查报告；
- adapters/tokenless/<agent-id>/ 完整适配器；
- manifest 和 Makefile 变更；
- 自动安装、卸载和回滚方案；
- 自动化测试；
- TOKENLESS_COMPRESSION_ENABLED=0/1 的 A/B 结果；
- 实际发送给模型的上下文对比；
- 已知限制和最低兼容版本。

完成后请只提交 Tokenless 规范内的必要变更，不创建独立压缩内核或 Agent 专属
Tokenless 分叉。
```

### 目标 Agent 的实施顺序

目标 Agent 收到任务书后应按以下顺序行动：

1. 先在自己的仓库和官方文档中查证接口；
2. 输出能力矩阵，明确哪些能力能做、哪些受限；
3. 对照现有适配器选择最接近的参考实现；
4. 编写最薄的协议转换层；
5. 在自己真实的工具执行链路中验证输出替换；
6. 补齐原仓库要求的安装、清单、测试和文档；
7. 把实现和证据交给 Tokenless 维护者审核。

参考实现选择建议：

| 目标 Agent 的扩展方式 | 优先参考 |
|---|---|
| JavaScript 插件，事件对象可直接修改 | OpenCode |
| 声明式 PreToolUse/PostToolUse Hook | Claude Code、Qoder、Qwen Code |
| Python 原生插件事件 | Hermes |
| 有结果持久化事件并需维护会话映射 | OpenClaw |
| Hook 不能隐藏原始工具输出 | Codex，仅作为受限案例参考 |

适配器由目标 Agent 负责实现，但接口规范、公共 Hook、核心二进制和验收口径仍由 Tokenless 原仓库统一维护。
