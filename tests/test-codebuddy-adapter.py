#!/usr/bin/env python3
"""Protocol tests for the CodeBuddy Tokenless adapter dispatcher."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "adapters/tokenless/codebuddy"
RUNNER = ADAPTER / "hooks/run-hook.py"


class CodeBuddyAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="tokenless-codebuddy-test."))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.hooks = self.tmp / ".local/share/anolisa/adapters/tokenless/common/hooks"
        self.hooks.mkdir(parents=True)

    def run_runner(self, action: str, payload: dict) -> dict:
        env = os.environ.copy()
        env["HOME"] = str(self.tmp)
        env["TOKENLESS_HOOKS_DIR"] = str(self.hooks)
        result = subprocess.run(
            ["python3", str(RUNNER), action],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            env=env,
            check=True,
        )
        return json.loads(result.stdout)

    def write_hook(self, name: str, output: dict) -> None:
        path = self.hooks / name
        interpreter = "python3" if path.suffix == ".py" else "bash"
        if interpreter == "python3":
            path.write_text(
                "#!/usr/bin/env python3\nimport json\nprint(" + repr(json.dumps(output)) + ")\n",
                encoding="utf-8",
            )
        else:
            path.write_text("#!/usr/bin/env bash\nprintf '%s\\n' " + repr(json.dumps(output)) + "\n", encoding="utf-8")

    def test_rewrite_maps_updated_input_to_modified_input(self) -> None:
        self.write_hook(
            "rewrite_hook.py",
            {"hookSpecificOutput": {"updatedInput": {"command": "rtk git status"}}},
        )
        output = self.run_runner("rewrite", {"tool_name": "Bash", "tool_input": {"command": "git status"}})
        self.assertEqual(
            output["hookSpecificOutput"]["modifiedInput"]["command"],
            "rtk git status",
        )

    def test_tool_ready_block_maps_to_codebuddy_deny(self) -> None:
        self.write_hook("tool_ready_hook.sh", {"decision": "block", "reason": "Skip retry"})
        output = self.run_runner("tool-ready", {"tool_name": "Bash", "tool_input": {}})
        specific = output["hookSpecificOutput"]
        self.assertEqual(specific["permissionDecision"], "deny")
        self.assertEqual(specific["permissionDecisionReason"], "Skip retry")

    def test_missing_hook_fails_open(self) -> None:
        self.assertEqual(self.run_runner("rewrite", {"tool_name": "Bash"}), {})

    def test_response_replacement_is_forwarded_without_duplication(self) -> None:
        self.write_hook(
            "compress_response_hook.py",
            {
                "suppressOutput": True,
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "updatedToolOutput": '{"items":[1,2]}',
                },
            },
        )
        output = self.run_runner(
            "compress-response",
            {"tool_name": "WebFetch", "tool_response": {"items": [1, 2]}},
        )
        self.assertTrue(output["suppressOutput"])
        specific = output["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "PostToolUse")
        self.assertEqual(specific["updatedToolOutput"], '{"items":[1,2]}')
        self.assertNotIn("additionalContext", specific)

    def test_response_attribution_only_is_preserved(self) -> None:
        self.write_hook(
            "compress_response_hook.py",
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": "[tokenless:env] missing dependency. Skip retry.",
                }
            },
        )
        output = self.run_runner(
            "compress-response",
            {"tool_name": "WebFetch", "tool_response": {"error": "missing"}},
        )
        specific = output["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "PostToolUse")
        self.assertNotIn("updatedToolOutput", specific)
        self.assertIn("Skip retry", specific["additionalContext"])

    def test_legacy_additive_compressed_copy_is_rejected(self) -> None:
        self.write_hook(
            "compress_response_hook.py",
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": '{"compressed":"legacy duplicate"}',
                }
            },
        )
        output = self.run_runner(
            "compress-response",
            {"tool_name": "WebFetch", "tool_response": {"items": [1, 2]}},
        )
        self.assertEqual(output, {})

    def test_failure_payload_is_normalized_for_environment_attribution(self) -> None:
        path = self.hooks / "compress_response_hook.py"
        path.write_text(
            """#!/usr/bin/env python3
import json, sys
data = json.load(sys.stdin)
assert data["hook_event_name"] == "PostToolUse"
assert data["tool_response"]["error"] == "command not found: demo"
print(json.dumps({
    "hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": "[tokenless:env] dependency missing. Skip retry."
    }
}))
""",
            encoding="utf-8",
        )
        output = self.run_runner(
            "classify-failure",
            {
                "hook_event_name": "PostToolUseFailure",
                "tool_name": "Bash",
                "error": "command not found: demo",
                "tool_error_code": "UNKNOWN",
            },
        )
        specific = output["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "PostToolUseFailure")
        self.assertNotIn("updatedToolOutput", specific)
        self.assertIn("Skip retry", specific["additionalContext"])

    def test_plugin_registers_post_tool_compression(self) -> None:
        with (ADAPTER / "hooks/hooks.json").open(encoding="utf-8") as source:
            hooks = json.load(source)["hooks"]
        self.assertIn("PostToolUse", hooks)
        command = hooks["PostToolUse"][0]["hooks"][0]["command"]
        self.assertIn("compress-response", command)
        self.assertIn("PostToolUseFailure", hooks)


if __name__ == "__main__":
    unittest.main()
