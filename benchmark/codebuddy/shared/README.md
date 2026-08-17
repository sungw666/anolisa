# CodeBuddy 共享工具层测试

这里的测试直接比较原生命令输出与 RTK 输出，不启动 CodeBuddy IDE 或 CodeBuddy CLI。
因此结果只说明压缩算法本身，不能当成任一产品面的模型 Token 账单。

运行：

```bash
python3 benchmark/codebuddy/shared/run_tool_ab.py \
  --repo /path/to/tokenLess \
  --output benchmark/codebuddy/shared/results/local
```

记录内容包括输出大小、Token 估算、耗时和证据保留评分。默认门槛定义在
`scorecard.json`，任务定义在 `tasks.json`。

要评估完整 Agent：

- CodeBuddy CN IDE 使用 [`../ide/`](../ide/)；
- CodeBuddy CLI 使用 [`../cli/`](../cli/)。
