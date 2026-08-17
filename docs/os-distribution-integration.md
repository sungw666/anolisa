# Tokenless / RTK 集成系统发行版设计思考

## 1. 文档目的

本文讨论如何把 Tokenless / RTK 的 Token 优化能力作为系统发行版的原生能力交付，而不是要求每个 Agent 独立安装并实现一套压缩插件。

需要回答四个问题：

1. Tokenless / RTK 在代码中究竟如何减少 Token；
2. 压缩过程是否依赖大模型或 Agent 智能；
3. 能力应该集成到命令、Shell、Agent，还是操作系统的统一执行层；
4. 如何兼容系统自研 Agent 和无法控制内部实现的第三方 Agent。

本文结论是：

> 压缩引擎可以完整下沉到操作系统，并且不依赖模型；但仅预装二进制不能让所有 Agent 自动节省 Token。发行版还需要提供统一的 Agent 命令执行网关。对于没有使用系统网关的第三方 Agent，保留一个只负责协议转换的轻量适配器。

## 2. 代码调查结论

### 2.1 RTK 不是通过模型总结输出

RTK 是一个本地命令代理。Agent 原本准备执行：

```bash
git diff HEAD
```

经过命令改写后执行：

```bash
rtk git diff HEAD
```

RTK 调用真正的 `git`，捕获标准输出和标准错误，再由对应命令的专用过滤器进行解析、过滤和格式化。其主要方法包括：

- 删除进度、样板文字和无关头部；
- 按目录、文件、错误类型等维度分组；
- 合并重复日志并保留计数；
- 截断超长行和重复上下文；
- 测试和构建命令优先保留失败信息；
- 未识别或不安全的命令原样透传；
- 保留底层命令的退出码。

RTK 的命令改写和输出过滤是 Rust、正则表达式、JSON/NDJSON 解析和状态机等确定性逻辑，不调用 LLM。项目构建文件当前固定获取 RTK `v0.43.0`，再应用 Tokenless 的统计和 pytest 补丁，参见 `Justfile`。

### 2.2 Hook 只负责接入，不负责压缩

公共 `PreToolUse` Hook 的主要工作是：

1. 从 Agent Hook 请求中读取 Shell 命令；
2. 调用 `rtk rewrite <command>`；
3. 将改写后的命令返回给 Agent；
4. 不能安全改写时 fail-open，允许原命令继续执行。

真正的输出压缩发生在改写后的 RTK 进程中。CodeBuddy 适配器只是把公共 Hook 的 `updatedInput` 翻译为 CodeBuddy 接受的 `modifiedInput`，没有复制 RTK 的过滤算法。

相关实现：

- `adapters/tokenless/common/hooks/rewrite_hook.py`
- `adapters/tokenless/codebuddy/hooks/run-hook.py`

### 2.3 Tokenless Response Compressor 也是确定性算法

`ResponseCompressor` 递归处理 JSON 工具响应，默认策略包括：

- 删除 `debug`、`trace`、`traces`、`stack`、`stacktrace`、`logs`、`logging` 字段；
- 删除 `null`、空字符串、空数组和空对象；
- 字符串默认超过 4096 个字符时截断；
- 数组默认超过 32 项时截断；
- 嵌套深度默认超过 8 层时截断；
- 如果启用 Stash，将被截断的原文保存到本地，并返回 `<<tokenless:KEY>>` 恢复标记。

实现位于 `crates/tokenless-schema/src/response_compressor.rs`。这一过程不需要模型。

### 2.4 Schema Compressor 与 TOON

`SchemaCompressor` 用于压缩模型每轮携带的工具定义：

- 删除 `title` 和 `examples`；
- 清理 Markdown 和连续空白；
- 函数描述默认限制为 256 个字符；
- 参数描述默认限制为 160 个字符；
- 对嵌套 JSON Schema 递归处理。

实现位于 `crates/tokenless-schema/src/schema_compressor.rs`。

TOON 则把重复字段较多的 JSON 编码为更紧凑的 Token-Oriented Object Notation。Hook 仅在 TOON 结果确实比输入更小时采用它。两者同样是确定性本地处理。

### 2.5 哪些部分需要 Agent 能力

| 能力 | 压缩算法是否依赖模型 | 是否需要 Agent 接口 |
|---|---:|---:|
| RTK Shell 输出过滤 | 否 | 自动使用时需要命令改写入口 |
| JSON Response 压缩 | 否 | 需要替换模型可见工具结果 |
| TOON 编码 | 否 | 需要替换模型可见工具结果 |
| Schema 压缩 | 否 | 需要在模型调用前修改 Tool Schema |
| Stash 保存和读取 | 否 | Agent 需要能够按标记请求原文 |
| 判断何时恢复原始细节 | 通常需要 | 是 |
| 历史上下文总结 | 通常需要 | 是，且可能需要模型能力 |

因此，压缩算法可以下沉到系统；Agent 适配解决的是生命周期和协议问题，而不是重新开发压缩算法。

## 3. 发行版集成目标和非目标

### 3.1 目标

- 默认提供本地、低延迟、无需联网的 Token 优化能力；
- 一个公共压缩内核服务多个 Agent；
- 不要求每个 Agent 维护各自的命令过滤规则；
- 保持退出码、关键错误和命令语义；
- 支持原始输出恢复、关闭压缩和问题诊断；
- 能够分别度量工具输出压缩率和 Agent 总 Token 变化；
- 不影响传统用户、脚本、管道和自动化任务。

### 3.2 非目标

- 不承诺所有命令都能压缩；
- 不把命令输出压缩率等同于模型账单下降比例；
- 不默认修改普通终端用户看到的输出；
- 不在第一阶段处理 Agent 历史总结和模型侧上下文裁剪；
- 不在每个系统命令中重复实现一套 Agent 输出模式。

## 4. 可选方案评估

| 方案 | 自动覆盖 | 兼容性 | 改造成本 | 结论 |
|---|---:|---:|---:|---|
| 只预装 `rtk`/`tokenless` | 低 | 高 | 低 | 只能作为基础能力，Agent 不使用就没有收益 |
| 给所有命令增加 `--agent` | 中 | 低 | 极高 | 不建议 |
| Hook Bash/libc `write()` | 高 | 极低 | 极高 | 不建议，容易破坏管道、重定向和二进制输出 |
| PATH 中放置同名命令 Shim | 高 | 低 | 中 | 不建议作为系统默认，行为隐蔽且易冲突 |
| Agent 各自维护完整插件 | 中 | 中 | 高 | 会造成算法和规则分叉 |
| 系统 Agent Exec Gateway + 薄适配器 | 高 | 高 | 中 | 推荐 |

### 4.1 为什么不修改所有命令

为 Git、Coreutils、Python、Node、容器工具和所有第三方命令统一增加 `--agent` 参数，需要长期维护大量上游分叉，还可能与已有参数冲突。新安装的软件仍然无法覆盖。统一代理比修改每个命令更符合系统抽象边界。

### 4.2 为什么不在 Bash `write()` 层拦截

Bash 的 `PROMPT_COMMAND`、`DEBUG trap` 等机制可以观察命令或退出状态，但不能可靠获得所有子进程的完整输出。子进程会直接写入继承的文件描述符，输出目的地可能是：

- 人类终端；
- Agent 工具结果；
- 文件重定向；
- 另一个管道进程；
- Socket、PTY 或二进制数据流。

在 `write()` 层统一压缩无法判断数据最终是给模型阅读还是给程序消费，可能破坏：

```bash
find . -type f | xargs ...
git diff > change.patch
command | jq ...
tar ... > archive.tar
```

正确边界不是“所有 Shell 输出”，而是“准备作为工具结果交给 Agent 的文本输出”。

## 5. 推荐架构：系统 Agent Exec Gateway

### 5.1 总体数据流

```text
Agent
  │ execute_command
  ▼
Agent 适配器或系统内置 Shell Tool
  │ 标准执行请求
  ▼
系统 Agent Exec Gateway
  ├─ 识别 Agent 请求和输出模式
  ├─ 解析 argv、管道、重定向和环境变量
  ├─ 查询命令过滤器注册表
  ├─ 执行原生命令
  ├─ 只压缩返回给 Agent 的 stdout/stderr
  ├─ 保存必要的原始内容
  ├─ 保留退出码和错误分类
  └─ 记录压缩和恢复指标
  ▼
紧凑工具结果进入模型上下文
```

### 5.2 建议命令接口

可以在 RTK 之上提供发行版统一入口：

```bash
agent-exec --output=compact -- git diff HEAD
agent-exec --output=compact -- pytest
agent-exec --output=raw -- git diff HEAD
```

也可以提供结构化本地 API：

```json
{
  "argv": ["git", "diff", "HEAD"],
  "output_mode": "agent-compact",
  "stash": true,
  "session_id": "...",
  "tool_call_id": "..."
}
```

建议返回统一信封：

```json
{
  "exit_code": 0,
  "stdout": "精简后的输出",
  "stderr": "",
  "filter": "git-diff",
  "original_chars": 58231,
  "output_chars": 7362,
  "truncated": true,
  "retrieval_id": "..."
}
```

Agent 可以只把 `stdout`、`stderr` 和必要元数据交给模型，完整度量留在系统侧。

### 5.3 网关路由规则

网关应采用白名单和保守匹配：

1. 只有已验证的命令和子命令进入对应过滤器；
2. 不认识的命令原样透传；
3. 解析失败时原样透传；
4. 过滤失败时原样透传；
5. 管道和重定向默认保持原始语义；
6. 只有最终结果明确返回给 Agent 时才能压缩；
7. 短输出只有在结果确实更小时才使用压缩版本；
8. 始终保留底层退出码和关键 stderr；
9. 支持按命令、会话和全局关闭。

### 5.4 原文恢复

截断必须区分可丢弃噪音和可能需要的证据：

- 已知样板、进度信息可以直接丢弃；
- 超长数组、日志和深层结构优先写入 Stash；
- 紧凑输出携带 `<<tokenless:KEY>>` 或结构化 `retrieval_id`；
- Agent 判断确有需要时再读取原文；
- 系统记录恢复率，用它判断规则是否过于激进。

## 6. Agent 接入方式

### 6.1 发行版能够控制的 Agent

系统自研 Agent 或系统预装 Agent 应统一使用发行版提供的 Shell Tool。该工具直接调用 Agent Exec Gateway，不需要每个 Agent 安装独立 Tokenless 插件：

```text
系统 Agent A ┐
系统 Agent B ├─→ 统一 Shell Tool → Agent Exec Gateway
系统 Agent C ┘
```

这样可以实现真正的系统级默认能力。

### 6.2 无法控制内部实现的第三方 Agent

第三方 Agent 如果使用自己的 Shell Tool，仍需一个轻量适配器。适配器只完成：

- 读取 Agent 的 Hook 请求；
- 提取工具名、命令、会话 ID 和调用 ID；
- 将命令改写到系统网关；
- 把网关输出映射回 Agent 协议；
- 失败时 fail-open。

不同 Agent 的差异应限制在协议层，例如：

| Agent | 可能的接入点 | 适配器职责 |
|---|---|---|
| CodeBuddy | `PreToolUse.modifiedInput`、`PostToolUse.updatedToolOutput` | 修改 Shell 命令并替换模型可见工具结果 |
| Claude Code | `PreToolUse.updatedInput` | 修改 Bash 命令 |
| OpenCode | `tool.execute.before` | 修改工具参数 |
| 自研 Agent | 统一 Shell Tool | 直接调用系统网关 |

命令规则、过滤算法、Stash 和统计都留在系统公共层，禁止在适配器内复制。

### 6.3 Response 和 Schema 压缩的边界

Shell 网关只能解决命令行输出。网页、数据库、MCP、搜索 API 等非 Shell 工具需要 Agent 提供结果替换接口：

```text
PostToolUse 原始响应
  → 系统 tokenless SDK/CLI
  → Response Compressor
  → 可选 TOON
  → 用压缩结果替换模型可见原文
```

如果 Agent 只能追加上下文而不能替换原结果，则不能把压缩副本追加进去，否则模型会同时看到原文和副本，Token 反而增加。

Schema 压缩则必须发生在模型请求组装阶段。发行版可以提供公共库，但必须由 Agent Runtime 调用。

## 7. 发行版组件和目录建议

建议发行版至少交付：

```text
/usr/bin/agent-exec
/usr/bin/tokenless
/usr/bin/rtk
/usr/bin/toon
/usr/libexec/anolisa/tokenless/
/usr/share/anolisa/adapters/tokenless/
/etc/anolisa/tokenless/config.json
```

其中：

- `agent-exec`：发行版稳定入口和策略层；
- `rtk`：命令专用输出过滤引擎；
- `tokenless`：Schema、Response、Stash、环境检查和统计；
- `toon`：结构化数据紧凑编码；
- `adapters`：第三方 Agent 的薄协议适配；
- 系统配置：白名单、阈值、禁用规则和数据保留策略。

用户级 Stash 和统计数据不建议默认写入系统共享目录，应按用户隔离，并限制权限，避免不同用户或 Agent 会话互相读取原始内容。

## 8. 安全与兼容性要求

### 8.1 必须满足

- 不修改普通用户命令的默认输出；
- 只有明确的 Agent 执行请求启用紧凑模式；
- 未识别命令和异常情况 fail-open；
- 保留真实退出码；
- 不把 stdout 摘要写入原本的文件或管道；
- 提供 `--raw`、禁用环境变量和命令排除表；
- Stash 数据按用户隔离、设置权限和过期策略；
- 日志默认不记录命令原文、密钥和工具完整响应；
- 每个过滤器都有语义保持测试和回归样本；
- 版本升级支持灰度、回滚和规则级关闭。

### 8.2 需要特别测试的场景

- 引号、转义、环境变量和复合命令；
- `&&`、`||`、`;`、管道和 `|&`；
- 文件重定向和文件描述符重定向；
- 超大 stdout/stderr；
- 非 UTF-8 和二进制输出；
- 交互式命令和 PTY；
- 命令被信号中断或超时；
- 原命令失败时错误信息是否仍足以诊断；
- 过滤器结果是否导致 Agent 增加恢复调用。

## 9. 分阶段落地建议

### 阶段 0：建立基线

- 固定模型、任务、仓库快照和 Agent 版本；
- 同时统计工具输出 Token、模型累计输入/输出 Token、步骤数和完成度；
- 建立 Git、搜索、文件树、测试、构建五类任务集；
- 记录误压缩和恢复调用。

### 阶段 1：发行版预装公共引擎

- 打包 `rtk`、`tokenless`、`toon`；
- 固定版本和补丁来源；
- 提供离线安装、升级、卸载和完整性校验；
- 默认不改变普通 Shell 行为。

### 阶段 2：实现 Agent Exec Gateway

- 建立稳定 CLI/API；
- 复用 RTK 白名单和过滤器注册表；
- 处理超时、输出上限、退出码、管道和重定向；
- 接入 Stash、统计和原文恢复；
- 提供 raw/compact 双模式。

### 阶段 3：接入系统 Agent 和第三方 Agent

- 系统 Agent 的 Shell Tool 直接使用网关；
- 第三方 Agent 仅实现薄协议适配；
- 建立统一 detect/install/uninstall/status 规范；
- 适配器不得分叉公共过滤规则。

### 阶段 4：扩展非 Shell 工具

- 提供 Response/Schema 压缩 SDK；
- 接入支持原始结果替换的 Agent；
- 为网页、数据库、MCP 和 API 响应建立专用策略；
- 只有压缩结果更小时才替换；
- 验证 TOON 对模型完成度的影响。

## 10. 效果度量与验收

不能只看“压缩输出少了多少字符”。至少需要四层指标：

| 层级 | 指标 |
|---|---|
| 工具层 | 原始/压缩字符数、估算 Token、压缩率、过滤耗时 |
| Agent 层 | 工具调用数、模型步骤数、恢复调用率、失败重试率 |
| 模型层 | 累计输入 Token、输出 Token、最终上下文、缓存命中 |
| 质量层 | 任务完成度、事实保留、错误诊断能力、文件修改正确性 |

建议首阶段门槛：

- 典型高输出命令的工具输出 Token 中位数下降不少于 30%；
- 固定模型 Agent 任务的累计 API Token 中位数下降不少于 15%；
- 任务完成度不下降；
- 模型步骤和工具调用数不能系统性增加；
- 原始结果恢复率保持在可接受范围；
- 管道、重定向和自动化脚本零语义破坏；
- P95 网关额外延迟符合交互要求。

已有 CodeBuddy CN IDE 4.11.0 固定 DeepSeek 的 3+3 次实验表明：在 Git、文件树和搜索任务中，RTK 不仅缩小了第二步上下文，还避免了关闭组发生的额外补查，使累计 API Token 中位数下降 39.92%。该数据只属于 IDE 的 `PreToolUse → RTK` 实验，不包含 CodeBuddy CLI 的 Response/TOON 测试。这个结果证明方向有效，但样本量和任务类型仍不足以作为发行版全量默认开启的依据。

## 11. 最终建议

不建议采用以下两条路线：

```text
修改发行版中所有命令，为每个命令增加 Agent 参数
在 Bash/libc write 层无差别压缩全部输出
```

推荐路线是：

```text
发行版内置确定性 Token 压缩引擎
              +
系统提供统一 Agent Exec Gateway
              +
系统 Agent 直接走网关
              +
第三方 Agent 使用薄协议适配器
              +
非 Shell 工具通过公共 SDK 在 Agent 生命周期内接入
```

这能把最复杂、最需要长期维护的命令过滤规则下沉到操作系统公共层，同时把每个 Agent 的适配范围收敛到协议映射。发行版由此提供的是一项真正可复用的 Agent 基础设施能力，而不只是预装一个不会被自动使用的命令行程序。
