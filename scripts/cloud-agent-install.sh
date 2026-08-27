#!/usr/bin/env bash
# Cloud Agent bootstrap for the ANOLISA monorepo.
#
# Idempotent setup that prepares a Debian/Ubuntu Cloud Agent VM to build and
# test the core components: copilot-shell (cosh), tokenless, agent-memory,
# anolisa, and agent-sec-core. It installs the system packages and language
# toolchains those components need, then warms their dependency and build
# caches so a fresh agent can build and run tests without a cold start.
#
# Safe to run repeatedly: every step checks for existing state and re-running
# only performs incremental work.
set -euo pipefail

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# User-installed tools (uv, anolisa) live under ~/.local/bin.
export PATH="$HOME/.local/bin:$PATH"
export DEBIAN_FRONTEND=noninteractive

# ── 1. System packages ──────────────────────────────────────────────────────
# Development headers and runtimes shared across components:
#   agentsight eBPF : libbpf-dev libelf-dev zlib1g-dev clang llvm perl
#   TLS / OpenSSL   : libssl-dev pkg-config
#   agent-memory    : cmake libsystemd-dev
#   agent-sec-core  : bubblewrap gnupg jq
#   skillfs         : fuse3 libfuse3-dev
log "Installing system packages (apt)"
if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -y
    sudo apt-get install -y --no-install-recommends \
        -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" \
        build-essential pkg-config cmake perl \
        libssl-dev libbpf-dev libelf-dev zlib1g-dev libsystemd-dev \
        clang llvm bubblewrap gnupg jq \
        fuse3 libfuse3-dev just
else
    echo "apt-get not found; expected a Debian/Ubuntu base image." >&2
fi

# ── 2. Rust toolchain ────────────────────────────────────────────────────────
# Several crates require edition 2024 (Rust >= 1.85); anolisa/blaze pin 1.88 and
# the sandbox pins 1.93 via rust-toolchain.toml (rustup fetches those on demand).
# Make the default `stable` recent enough for the unpinned edition-2024 crates.
log "Ensuring a recent stable Rust toolchain"
if command -v rustup >/dev/null 2>&1; then
    rustup install stable --profile minimal --no-self-update
    rustup default stable
    rustup component add rustfmt clippy
else
    echo "rustup not found; expected it on the base image." >&2
fi

# ── 3. uv (Python 3.11.6 for agent-sec-core) ─────────────────────────────────
log "Ensuring uv is installed"
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi
uv --version

# ── 4. copilot-shell (TypeScript) ────────────────────────────────────────────
# `npm run build` runs `generate` (emits generated/git-commit.js) before
# building the workspace packages; build:packages alone fails on a fresh
# checkout because the generated module does not exist yet. Building the
# packages makes @copilot-shell/core resolvable for the cli test suites (they
# import the built package, not the sources). `make build` then produces the
# distributable bundle.
log "copilot-shell: install deps and build workspace packages"
( cd src/copilot-shell && make deps-ci && npm run build && make build )

# ── 5. tokenless (Rust + TS plugin) ──────────────────────────────────────────
log "tokenless: build"
( cd src/tokenless && make build )

# ── 6. agent-memory (Rust MCP server) ────────────────────────────────────────
log "agent-memory: build"
( cd src/agent-memory && make build )

# ── 7. anolisa (Rust CLI) ────────────────────────────────────────────────────
log "anolisa: build"
( cd src/anolisa && cargo build --release --locked )

# ── 8. agent-sec-core (Rust sandbox + Python CLI) ────────────────────────────
# `make setup` creates the uv-managed venv (Python 3.11.6) and installs deps.
log "agent-sec-core: create venv and build sandbox + CLI"
( cd src/agent-sec-core && make setup && make build-all )

log "Cloud Agent bootstrap complete"
