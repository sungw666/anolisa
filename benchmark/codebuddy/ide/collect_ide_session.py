#!/usr/bin/env python3
"""Extract one CodeBuddy CN IDE Agent run from its extension log."""

from __future__ import annotations

import argparse
import json
import pathlib
import re


STEP_RE = re.compile(
    r"^(?P<timestamp>\S+ \S+) .*?\[(?P<run_id>[0-9a-f]+)\] "
    r"Step execution metrics: step=(?P<step>\d+), duration=(?P<duration>\d+)ms, "
    r"usage=(?P<usage>\{.*?\})$"
)
COMMAND_RE = re.compile(r"^(?P<timestamp>\S+ \S+) .*?\[StandaloneTerminal\] Running command: (?P<command>.*)$")
START_RE = re.compile(
    r"^(?P<timestamp>\S+ \S+) .*?\[(?P<run_id>[0-9a-f]+)\] onAgentStart:"
)
MODEL_RE = re.compile(
    r"^\S+ \S+ .*?\[(?P<run_id>[0-9a-f]+)\] Preparing model: "
    r"(?P<label>.+?) \((?P<model_id>[^)]+)\)$"
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", type=pathlib.Path, required=True)
    parser.add_argument("--run-id", required=True, help="AgentReporter run id in square brackets")
    parser.add_argument("--ide-version", help="CodeBuddy CN IDE version for result attribution")
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()

    lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
    steps = []
    for line in lines:
        match = STEP_RE.match(line)
        if match and match.group("run_id") == args.run_id:
            steps.append({
                "step": int(match.group("step")),
                "timestamp": match.group("timestamp"),
                "duration_ms": int(match.group("duration")),
                "usage": json.loads(match.group("usage")),
            })
    if not steps:
        raise SystemExit(f"no step metrics found for run id {args.run_id}")

    starts = [
        match.group("timestamp")
        for line in lines
        if (match := START_RE.match(line)) and match.group("run_id") == args.run_id
    ]
    first_timestamp = starts[-1] if starts else steps[0]["timestamp"]
    last_timestamp = steps[-1]["timestamp"]
    commands = []
    for line in lines:
        match = COMMAND_RE.match(line)
        if match and first_timestamp <= match.group("timestamp") <= last_timestamp:
            commands.append(match.group("command"))

    models = [
        {
            "label": match.group("label"),
            "id": match.group("model_id"),
        }
        for line in lines
        if (match := MODEL_RE.match(line)) and match.group("run_id") == args.run_id
    ]

    result = {
        "surface": "codebuddy-ide",
        "runtime": {
            "name": "CodeBuddy CN IDE",
            "version": args.ide_version,
        },
        "run_id": args.run_id,
        "log": str(args.log),
        "model": models[-1] if models else None,
        "steps": steps,
        "commands": commands,
        "summary": {
            "step_count": len(steps),
            "model_duration_ms": sum(item["duration_ms"] for item in steps),
            "tool_call_count": len(commands),
            "input_tokens": sum(item["usage"]["inputTokens"] for item in steps),
            "output_tokens": sum(item["usage"]["outputTokens"] for item in steps),
            "total_api_tokens": sum(item["usage"]["totalTokens"] for item in steps),
            "cache_tokens": sum(item["usage"]["cacheTokens"] for item in steps),
            "cache_miss_tokens": sum(item["usage"]["cachedMissTokens"] for item in steps),
            "fresh_plus_output_tokens": sum(
                item["usage"]["cachedMissTokens"] + item["usage"]["outputTokens"] for item in steps
            ),
            "final_context_tokens": steps[-1]["usage"]["lastTokens"],
            "credit": sum(item["usage"]["credit"] for item in steps),
        },
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
