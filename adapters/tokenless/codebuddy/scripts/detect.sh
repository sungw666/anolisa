#!/usr/bin/env bash
# Read-only detection for the CodeBuddy Tokenless adapter.
set -euo pipefail

COMPONENT="${ANOLISA_COMPONENT:-tokenless}"
AGENT="${ANOLISA_TARGET:-codebuddy}"
ADAPTER_DIR="${ANOLISA_ADAPTER_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
CODEBUDDY_HOME="${CODEBUDDY_HOME:-$HOME/.codebuddy}"
PLUGIN_SRC="$ADAPTER_DIR/codebuddy"
SETTINGS="$CODEBUDDY_HOME/settings.json"
KNOWN_MARKETS="$CODEBUDDY_HOME/plugins/known_marketplaces.json"
PLUGIN_ID="${COMPONENT}@anolisa-${COMPONENT}"

line()  { printf '[%s] %s\n' "$COMPONENT" "$*"; }
field() { printf '[%s]   %-26s %s\n' "$COMPONENT" "$1" "$2"; }

missing=0
line "${AGENT} detect"

if [ -d "$CODEBUDDY_HOME" ]; then field "CodeBuddy home" "present ($CODEBUDDY_HOME)"; else field "CodeBuddy home" "missing"; missing=2; fi
if [ -f "$PLUGIN_SRC/.codebuddy-plugin/marketplace.json" ]; then field "marketplace" "present"; else field "marketplace" "missing"; missing=2; fi
if [ -f "$PLUGIN_SRC/.claude-plugin/plugin.json" ]; then field "plugin manifest" "present"; else field "plugin manifest" "missing (run: make stamp-adapter-templates)"; missing=2; fi
if [ -f "$PLUGIN_SRC/hooks/run-hook.py" ]; then field "hook dispatcher" "present"; else field "hook dispatcher" "missing"; missing=2; fi
if command -v python3 >/dev/null 2>&1; then field "python3" "present ($(command -v python3))"; else field "python3" "missing"; missing=2; fi

if [ "$missing" -eq 2 ]; then exit 2; fi

if [ -f "$SETTINGS" ] && [ -f "$KNOWN_MARKETS" ] && python3 - "$SETTINGS" "$KNOWN_MARKETS" "$PLUGIN_ID" "$PLUGIN_SRC" <<'PY'
import json, os, sys
with open(sys.argv[1], encoding="utf-8") as source:
    data = json.load(source)
with open(sys.argv[2], encoding="utf-8") as source:
    registry = json.load(source)
enabled = data.get("enabledPlugins", {}).get(sys.argv[3]) is True
market = data.get("extraKnownMarketplaces", {}).get("anolisa-tokenless", {})
path = market.get("source", {}).get("path")
registered = registry.get("anolisa-tokenless", {})
registered_path = registered.get("installLocation")
expected = os.path.realpath(sys.argv[4])
raise SystemExit(0 if enabled and path and registered_path and os.path.realpath(path) == expected and os.path.realpath(registered_path) == expected else 1)
PY
then
    field "plugin registration" "installed ($PLUGIN_ID)"
    line "${AGENT}: ready"
    exit 0
fi

field "plugin registration" "not installed"
line "${AGENT}: ready to install"
exit 1
