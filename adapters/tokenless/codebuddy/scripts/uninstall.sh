#!/usr/bin/env bash
# Remove only the Tokenless CodeBuddy registration; preserve all other settings.
set -euo pipefail

COMPONENT="${ANOLISA_COMPONENT:-tokenless}"
CODEBUDDY_HOME="${CODEBUDDY_HOME:-$HOME/.codebuddy}"
SETTINGS="$CODEBUDDY_HOME/settings.json"
KNOWN_MARKETS="$CODEBUDDY_HOME/plugins/known_marketplaces.json"
PLUGIN_ID="${COMPONENT}@anolisa-${COMPONENT}"

[ -f "$SETTINGS" ] || [ -f "$KNOWN_MARKETS" ] || { echo "[$COMPONENT] CodeBuddy registration not found; already uninstalled"; exit 0; }
python3 - "$SETTINGS" "$KNOWN_MARKETS" "$PLUGIN_ID" <<'PY'
import json, os, pathlib, stat, sys, tempfile

settings = pathlib.Path(sys.argv[1])
known_markets = pathlib.Path(sys.argv[2])
plugin_id = sys.argv[3]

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
enabled = data.get("enabledPlugins")
if isinstance(enabled, dict):
    enabled.pop(plugin_id, None)
    if not enabled:
        data.pop("enabledPlugins", None)
markets = data.get("extraKnownMarketplaces")
if isinstance(markets, dict):
    markets.pop("anolisa-tokenless", None)
    if not markets:
        data.pop("extraKnownMarketplaces", None)
registry = load_object(known_markets)
entry = registry.get("anolisa-tokenless")
if isinstance(entry, dict) and entry.get("type") == "directory":
    registry.pop("anolisa-tokenless", None)
if settings.exists() or data:
    write_atomic(settings, data)
if known_markets.exists() or registry:
    write_atomic(known_markets, registry)
PY

echo "[$COMPONENT] CodeBuddy plugin registration removed."
echo "[$COMPONENT] Run /reload-plugins in CodeBuddy, or restart CodeBuddy."
