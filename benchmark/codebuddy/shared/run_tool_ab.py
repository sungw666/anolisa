#!/usr/bin/env python3
"""Run deterministic raw-vs-RTK tool-output benchmarks and write JSON/Markdown."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time


HERE = pathlib.Path(__file__).resolve().parent


def run(command: list[str], cwd: pathlib.Path, env: dict[str, str]) -> dict:
    started = time.monotonic()
    completed = subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True)
    elapsed_ms = round((time.monotonic() - started) * 1000)
    output = completed.stdout + completed.stderr
    return {
        "command": command,
        "exit_code": completed.returncode,
        "duration_ms": elapsed_ms,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "output": output,
        "bytes": len(output.encode("utf-8")),
        "lines": len(output.splitlines()),
    }


def commit_hashes(text: str) -> list[str]:
    return re.findall(r"(?m)^([0-9a-f]{7,40})\s", text)


def raw_diff_files(text: str) -> list[str]:
    return re.findall(r"(?m)^diff --git a/(.+?) b/", text)


def score_quality(kind: str, raw: dict, compact: dict) -> tuple[int, list[str]]:
    reasons: list[str] = []
    if raw["exit_code"] != 0 or compact["exit_code"] != 0 or not compact["output"].strip():
        return 0, ["command failed or compact output was empty"]

    if kind == "recent_commits":
        expected = commit_hashes(raw["output"])[:5]
        actual = set(commit_hashes(compact["output"]))
        missing = [item for item in expected if item not in actual]
        if not missing and len(expected) == 5:
            return 3, ["the five most recent commit hashes were preserved"]
        return (2 if len(missing) <= 1 else 1), [f"missing recent hashes: {missing}"]

    if kind == "changed_files":
        expected = raw_diff_files(raw["output"])
        missing = [item for item in expected if item not in compact["output"]]
        if not missing:
            return 3, [f"all {len(expected)} tracked changed-file paths were preserved"]
        return (2 if len(missing) == 1 else 1), [f"missing changed files: {missing}"]

    if kind == "repository_map":
        checks = {
            "adapter tree": "adapters/tokenless/" in compact["output"],
            "Rust file count": "ext: .rs(" in compact["output"],
            "shell file count": ".sh(" in compact["output"],
        }
        passed = sum(checks.values())
        reasons = [f"{name}: {'yes' if ok else 'no'}" for name, ok in checks.items()]
        return passed, reasons

    if kind == "exact_output":
        if raw["output"] == compact["output"]:
            return 3, ["RTK passed through the complete search result unchanged"]
        raw_lines = set(raw["output"].splitlines())
        compact_lines = set(compact["output"].splitlines())
        if raw_lines == compact_lines:
            return 3, ["all search-result lines were preserved; only ordering changed"]
        ratio = len(raw_lines & compact_lines) / max(len(raw_lines), 1)
        return (2 if ratio >= 0.95 else 1), [f"preserved line ratio: {ratio:.1%}"]

    return 0, [f"unknown quality check: {kind}"]


def read_rtk_rows(db_path: pathlib.Path) -> list[dict]:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute("SELECT * FROM commands ORDER BY id")]
    finally:
        connection.close()


def markdown_report(result: dict) -> str:
    rows = []
    for task in result["tasks"]:
        rows.append(
            f"| {task['id']} | {task['quality_score']}/3 | "
            f"{task['tokens']['raw']} | {task['tokens']['rtk']} | "
            f"{task['tokens']['saved']} | {task['tokens']['savings_pct']:.1f}% | "
            f"{task['raw']['duration_ms']} / {task['compact']['duration_ms']} |"
        )
    summary = result["summary"]
    return f"""# CodeBuddy Tokenless 共享工具层 A/B 测试报告

- 时间：{result['created_at']}
- 仓库：`{result['repository']}`
- RTK：`{result['rtk_version']}`
- 测试范围：原生命令与 RTK 的确定性输出对比；不依赖 CodeBuddy IDE 或 CLI

| 任务 | 完成度 | 原始 Token | RTK Token | 节省 Token | 节省率 | 耗时 ms（原始 / RTK） |
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

## 汇总

- 工具输出 Token：{summary['raw_tokens']} → {summary['rtk_tokens']}
- 节省：{summary['saved_tokens']} Token（{summary['savings_pct']:.1f}%）
- 平均完成度：{summary['average_quality']:.2f}/3
- 失败任务：{summary['failed_tasks']}
- 结论：{summary['verdict']}

## 口径说明

这里的 Token 数来自 RTK 对命令原始输出和压缩输出的同一套估算，适合做 A/B 对比；它不是 CodeBuddy 供应商账单值，也不能直接归入 IDE 或 CLI 的整轮 Agent 节省率。
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=pathlib.Path, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--rtk", default=shutil.which("rtk") or str(pathlib.Path.home() / ".local/bin/rtk"))
    args = parser.parse_args()

    repo = args.repo.resolve()
    output = args.output.resolve()
    tasks = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    scorecard = json.loads((HERE / "scorecard.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="tokenless-codebuddy-bench-") as temp_name:
        db_path = pathlib.Path(temp_name) / "rtk.db"
        env = dict(os.environ)
        env["RTK_DB_PATH"] = str(db_path)
        observed = []
        for task in tasks:
            raw = run(task["raw"], repo, env)
            compact_command = [args.rtk if value == "rtk" else value for value in task["rtk"]]
            compact = run(compact_command, repo, env)
            quality, reasons = score_quality(task["quality_check"], raw, compact)
            observed.append({
                "id": task["id"],
                "intent": task["intent"],
                "quality_score": quality,
                "quality_reasons": reasons,
                "raw": {key: value for key, value in raw.items() if key not in {"stdout", "stderr", "output"}},
                "compact": {key: value for key, value in compact.items() if key not in {"stdout", "stderr", "output"}},
            })
            (output / f"{task['id']}.raw.txt").write_text(raw["output"], encoding="utf-8")
            (output / f"{task['id']}.rtk.txt").write_text(compact["output"], encoding="utf-8")

        rows = read_rtk_rows(db_path)
        if len(rows) != len(observed):
            raise SystemExit(f"expected {len(observed)} RTK stats rows, found {len(rows)}")
        for task, row in zip(observed, rows):
            task["tokens"] = {
                "raw": row["input_tokens"],
                "rtk": row["output_tokens"],
                "saved": row["saved_tokens"],
                "savings_pct": row["savings_pct"],
            }

    raw_tokens = sum(task["tokens"]["raw"] for task in observed)
    rtk_tokens = sum(task["tokens"]["rtk"] for task in observed)
    saved_tokens = raw_tokens - rtk_tokens
    average_quality = sum(task["quality_score"] for task in observed) / len(observed)
    failed_tasks = sum(task["quality_score"] == 0 for task in observed)
    acceptance = scorecard["acceptance"]
    savings_pct = saved_tokens / raw_tokens * 100 if raw_tokens else 0
    passed = (
        average_quality >= acceptance["minimum_average_quality"]
        and savings_pct >= acceptance["minimum_tool_token_savings_pct"]
        and failed_tasks <= acceptance["maximum_failed_tasks"]
    )
    result = {
        "suite": "codebuddy-tokenless-tool-ab",
        "created_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "repository": str(repo),
        "rtk_version": subprocess.check_output([args.rtk, "--version"], text=True).strip(),
        "tasks": observed,
        "summary": {
            "raw_tokens": raw_tokens,
            "rtk_tokens": rtk_tokens,
            "saved_tokens": saved_tokens,
            "savings_pct": savings_pct,
            "average_quality": average_quality,
            "failed_tasks": failed_tasks,
            "verdict": "通过预设门槛" if passed else "未通过预设门槛",
        },
    }
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "REPORT.md").write_text(markdown_report(result), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
