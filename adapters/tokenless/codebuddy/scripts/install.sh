#!/usr/bin/env bash
# Register the local Tokenless marketplace in CodeBuddy user settings.
set -euo pipefail

COMPONENT="${ANOLISA_COMPONENT:-tokenless}"
ADAPTER_DIR="${ANOLISA_ADAPTER_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
CODEBUDDY_HOME="${CODEBUDDY_HOME:-$HOME/.codebuddy}"
PLUGIN_SRC="$ADAPTER_DIR/codebuddy"
SETTINGS="$CODEBUDDY_HOME/settings.json"
KNOWN_MARKETS="$CODEBUDDY_HOME/plugins/known_marketplaces.json"
PLUGIN_ID="${COMPONENT}@anolisa-${COMPONENT}"

[ -f "$PLUGIN_SRC/.codebuddy-plugin/marketplace.json" ] || { echo "[$COMPONENT] marketplace.json missing" >&2; exit 1; }
[ -f "$PLUGIN_SRC/.claude-plugin/plugin.json" ] || { echo "[$COMPONENT] plugin.json missing; run make stamp-adapter-templates" >&2; exit 1; }
[ -f "$PLUGIN_SRC/hooks/hooks.json" ] || { echo "[$COMPONENT] hooks.json missing" >&2; exit 1; }
[ -f "$PLUGIN_SRC/hooks/run-hook.py" ] || { echo "[$COMPONENT] hook dispatcher missing" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "[$COMPONENT] python3 is required" >&2; exit 1; }

mkdir -p "$CODEBUDDY_HOME/plugins"
python3 - "$SETTINGS" "$KNOWN_MARKETS" "$PLUGIN_ID" "$PLUGIN_SRC" <<'PY'
import json, os, pathlib, stat, sys, tempfile

settings = pathlib.Path(sys.argv[1])
known_markets = pathlib.Path(sys.argv[2])
plugin_id = sys.argv[3]
plugin_src = str(pathlib.Path(sys.argv[4]).resolve())

def load_object(path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as source:
        value = json.load(source)
    if not isinstance(value, dict):
        raise SystemExit(f"{path} root must be an object")
    return value

def write_atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(value, target, ensure_ascii=False, indent=2)
            target.write("\n")
        os.chmod(tmp_name, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)

data = load_object(settings)
enabled = data.setdefault("enabledPlugins", {})
markets = data.setdefault("extraKnownMarketplaces", {})
if not isinstance(enabled, dict) or not isinstance(markets, dict):
    raise SystemExit("enabledPlugins and extraKnownMarketplaces must be objects")
existing = markets.get("anolisa-tokenless")
if existing:
    old = existing.get("source", {}).get("path") if isinstance(existing, dict) else None
    if old and os.path.realpath(old) != plugin_src:
        raise SystemExit(f"refusing to replace unmanaged anolisa-tokenless marketplace: {old}")
markets["anolisa-tokenless"] = {
    "source": {"source": "directory", "path": plugin_src}
}
enabled[plugin_id] = True
registry = load_object(known_markets)
existing_registry = registry.get("anolisa-tokenless")
if existing_registry:
    old = existing_registry.get("installLocation") if isinstance(existing_registry, dict) else None
    if old and os.path.realpath(old) != plugin_src:
        raise SystemExit(f"refusing to replace unmanaged anolisa-tokenless registry entry: {old}")
registry["anolisa-tokenless"] = {
    "type": "directory",
    "source": {"source": "directory", "path": plugin_src},
    "installLocation": plugin_src,
    "description": "ANOLISA Tokenless local adapter",
    "isBuiltIn": False,
}
write_atomic(settings, data)
write_atomic(known_markets, registry)
PY

echo "[$COMPONENT] CodeBuddy plugin registered: $PLUGIN_ID"
echo "[$COMPONENT] Run /reload-plugins in CodeBuddy, or restart CodeBuddy."
