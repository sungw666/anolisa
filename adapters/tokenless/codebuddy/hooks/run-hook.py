#!/usr/bin/env python3
"""Translate CodeBuddy hook events to the shared Tokenless hook protocol.

CodeBuddy Code CLI 2.135.0 supports ``updatedToolOutput`` on PostToolUse. The
dispatcher therefore exposes the shared response-compression/TOON pipeline in
addition to Tool Ready and command rewriting.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

AGENT_ID = "codebuddy"
MAX_INPUT_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024


def emit(value: dict | None = None) -> None:
    print(json.dumps(value or {}, ensure_ascii=False))


def shared_hook(name: str) -> Path | None:
    here = Path(__file__).resolve().parent
    home = Path.home()
    override = os.environ.get("TOKENLESS_HOOKS_DIR", "")
    candidates = (
        Path(override) / name if override and os.path.isabs(override) else Path("/__tokenless_no_override__"),
        here.parent.parent / "common" / "hooks" / name,
        home / ".local/share/anolisa/adapters/tokenless/common/hooks" / name,
        Path("/usr/local/share/anolisa/adapters/tokenless/common/hooks") / name,
        Path("/usr/share/anolisa/adapters/tokenless/common/hooks") / name,
    )
    for candidate in candidates:
        try:
            if candidate.is_file() and name in {
                "rewrite_hook.py",
                "tool_ready_hook.sh",
                "compress_response_hook.py",
            }:
                return candidate
        except OSError:
            continue
    return None


def read_payload() -> tuple[bytes, dict] | None:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        return None
    try:
        value = json.loads(raw or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return raw, value if isinstance(value, dict) else {}


def run_shared(name: str, raw: bytes) -> dict | None:
    script = shared_hook(name)
    if script is None:
        return None
    command = [sys.executable, str(script)] if script.suffix == ".py" else ["bash", str(script)]
    env = os.environ.copy()
    env["TOKENLESS_AGENT_ID"] = AGENT_ID
    try:
        result = subprocess.run(
            command,
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=12,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or len(result.stdout) > MAX_OUTPUT_BYTES:
        return None
    try:
        value = json.loads(result.stdout or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def translate_rewrite(result: dict | None) -> dict:
    if not result:
        return {}
    specific = result.get("hookSpecificOutput")
    if not isinstance(specific, dict):
        return {}
    modified = specific.get("updatedInput")
    if not isinstance(modified, dict):
        modified = specific.get("tool_input")
    if not isinstance(modified, dict) or not modified:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "modifiedInput": modified,
        }
    }


def translate_ready(result: dict | None) -> dict:
    if not result:
        return {}
    reason = result.get("reason")
    if result.get("decision") == "block":
        message = reason if isinstance(reason, str) and reason else "Tokenless reports that the tool is not ready."
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": message,
            }
        }
    system_message = result.get("systemMessage")
    return {"systemMessage": system_message} if isinstance(system_message, str) else {}


def translate_response(result: dict | None) -> dict:
    """Return only CodeBuddy's supported PostToolUse replacement fields."""
    if not result:
        return {}
    specific = result.get("hookSpecificOutput")
    if not isinstance(specific, dict) or "updatedToolOutput" not in specific:
        # Attribution-only context is genuinely additive. Compressed content
        # must never be routed through this branch beside the original result.
        additional = specific.get("additionalContext") if isinstance(specific, dict) else None
        if isinstance(additional, str) and additional.startswith("[tokenless:env]"):
            return {
                "suppressOutput": True,
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": additional,
                },
            }
        return {}

    output = {
        "hookEventName": "PostToolUse",
        "updatedToolOutput": specific["updatedToolOutput"],
    }
    additional = specific.get("additionalContext")
    if isinstance(additional, str) and additional:
        output["additionalContext"] = additional
    return {"suppressOutput": True, "hookSpecificOutput": output}


def normalize_failure_payload(input_data: dict) -> bytes:
    """Map CodeBuddy PostToolUseFailure input to shared response analysis."""
    error = input_data.get("error", "")
    response = {
        "error": error if isinstance(error, str) else str(error),
        "tool_error_code": input_data.get("tool_error_code"),
        "tool_error_name": input_data.get("tool_error_name"),
    }
    normalized = dict(input_data)
    normalized["hook_event_name"] = "PostToolUse"
    normalized["tool_response"] = response
    return json.dumps(normalized, ensure_ascii=False).encode("utf-8")


def translate_failure_attribution(result: dict | None) -> dict:
    """Map shared environment attribution to PostToolUseFailure contract."""
    translated = translate_response(result)
    specific = translated.get("hookSpecificOutput")
    if not isinstance(specific, dict) or "updatedToolOutput" in specific:
        return {}
    if not isinstance(specific.get("additionalContext"), str):
        return {}
    specific["hookEventName"] = "PostToolUseFailure"
    return translated


def check_runtime() -> dict:
    def available(name: str) -> bool:
        resolved = shutil.which(name)
        if resolved:
            return True
        home = Path.home()
        candidates = [home / ".local/bin" / name, Path("/usr/local/bin") / name, Path("/usr/bin") / name]
        if name == "rtk":
            candidates.extend(
                [
                    home / ".local/lib/anolisa/libexec/tokenless/rtk",
                    home / ".local/libexec/anolisa/tokenless/rtk",
                    Path("/usr/local/libexec/anolisa/tokenless/rtk"),
                    Path("/usr/libexec/anolisa/tokenless/rtk"),
                ]
            )
        return any(path.is_file() and os.access(path, os.X_OK) for path in candidates)

    missing = [name for name in ("tokenless", "rtk") if not available(name)]
    if not missing:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": (
                "[tokenless] CodeBuddy adapter is installed but the following runtime "
                f"binaries are unavailable: {', '.join(missing)}. Hooks will fail open."
            ),
        }
    }


def main() -> None:
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action == "check":
        emit(check_runtime())
        return
    payload = read_payload()
    if payload is None:
        emit()
        return
    raw, input_data = payload
    if action == "rewrite":
        emit(translate_rewrite(run_shared("rewrite_hook.py", raw)))
    elif action == "tool-ready":
        emit(translate_ready(run_shared("tool_ready_hook.sh", raw)))
    elif action == "compress-response":
        emit(translate_response(run_shared("compress_response_hook.py", raw)))
    elif action == "classify-failure":
        emit(
            translate_failure_attribution(
                run_shared(
                    "compress_response_hook.py",
                    normalize_failure_payload(input_data),
                )
            )
        )
    else:
        emit()


if __name__ == "__main__":
    main()
