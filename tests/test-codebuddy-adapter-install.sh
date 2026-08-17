#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SANDBOX="$(mktemp -d -t tokenless-codebuddy-install.XXXXXX)"
trap 'rm -rf "$SANDBOX"' EXIT

export HOME="$SANDBOX/home"
export CODEBUDDY_HOME="$HOME/.codebuddy"
export ANOLISA_ADAPTER_DIR="$SANDBOX/adapters/tokenless"
mkdir -p "$CODEBUDDY_HOME/plugins" "$ANOLISA_ADAPTER_DIR"
cp -R "$ROOT/adapters/tokenless/codebuddy" "$ANOLISA_ADAPTER_DIR/"
sed 's/@VERSION@/0.0.0-test/g' \
  "$ANOLISA_ADAPTER_DIR/codebuddy/.claude-plugin/plugin.json.in" \
  > "$ANOLISA_ADAPTER_DIR/codebuddy/.claude-plugin/plugin.json"

cat > "$CODEBUDDY_HOME/settings.json" <<'JSON'
{
  "enabledPlugins": {"foreign@example": true},
  "customSetting": "preserve-me"
}
JSON
cat > "$CODEBUDDY_HOME/plugins/known_marketplaces.json" <<'JSON'
{
  "foreign-market": {
    "type": "directory",
    "installLocation": "/tmp/foreign-market"
  }
}
JSON

bash "$ANOLISA_ADAPTER_DIR/codebuddy/scripts/install.sh" >/dev/null
bash "$ANOLISA_ADAPTER_DIR/codebuddy/scripts/install.sh" >/dev/null
python3 - "$CODEBUDDY_HOME/settings.json" "$ANOLISA_ADAPTER_DIR/codebuddy" <<'PY'
import json, os, sys
with open(sys.argv[1], encoding="utf-8") as source:
    data = json.load(source)
assert data["customSetting"] == "preserve-me"
assert data["enabledPlugins"]["foreign@example"] is True
assert data["enabledPlugins"]["tokenless@anolisa-tokenless"] is True
path = data["extraKnownMarketplaces"]["anolisa-tokenless"]["source"]["path"]
assert os.path.realpath(path) == os.path.realpath(sys.argv[2])
PY
python3 - "$CODEBUDDY_HOME/plugins/known_marketplaces.json" "$ANOLISA_ADAPTER_DIR/codebuddy" <<'PY'
import json, os, sys
with open(sys.argv[1], encoding="utf-8") as source:
    data = json.load(source)
assert data["foreign-market"]["installLocation"] == "/tmp/foreign-market"
entry = data["anolisa-tokenless"]
assert entry["type"] == "directory"
assert os.path.realpath(entry["installLocation"]) == os.path.realpath(sys.argv[2])
PY

bash "$ANOLISA_ADAPTER_DIR/codebuddy/scripts/detect.sh" >/dev/null
bash "$ANOLISA_ADAPTER_DIR/codebuddy/scripts/uninstall.sh" >/dev/null
bash "$ANOLISA_ADAPTER_DIR/codebuddy/scripts/uninstall.sh" >/dev/null
python3 - "$CODEBUDDY_HOME/settings.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as source:
    data = json.load(source)
assert data["customSetting"] == "preserve-me"
assert data["enabledPlugins"] == {"foreign@example": True}
assert "extraKnownMarketplaces" not in data
PY
python3 - "$CODEBUDDY_HOME/plugins/known_marketplaces.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as source:
    data = json.load(source)
assert list(data) == ["foreign-market"]
PY

echo "CodeBuddy adapter install tests: passed"
