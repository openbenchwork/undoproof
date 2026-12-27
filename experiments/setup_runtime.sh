#!/usr/bin/env bash
# Download and pin the real agent CLIs used by undoproof into ignored .runtime/.
# Usage: experiments/setup_runtime.sh [--current-only]
# Requires: curl, tar, xz, npm (bundled with Node), git.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RT="$ROOT/.runtime"
CURRENT_ONLY=0
if [[ "${1:-}" == "--current-only" ]]; then CURRENT_ONLY=1; fi
mkdir -p "$RT/dl" "$RT/tools" "$RT/npm-cache"

# Node v24.24.0 LTS
if [[ ! -x "$RT/node/bin/node" ]]; then
  curl -fsSL -o "$RT/dl/node-v24.24.0-linux-x64.tar.xz" https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.xz
  tar -xJf "$RT/dl/node-v24.24.0-linux-x64.tar.xz" -C "$RT"
  rm -rf "$RT/node"
  mv "$RT/node-v24.24.0-linux-x64" "$RT/node"
fi
export PATH="$RT/node/bin:$PATH"

# OpenCode v2.6.7 (linux x64)
if [[ ! -x "$RT/opencode2/opencode" ]]; then
  curl -fsSL -o "$RT/dl/opencode2.tar.gz" https://github.com/anomalyco/opencode/releases/download/v2.6.7/opencode-linux-x64.tar.gz
  mkdir -p "$RT/opencode2"
  tar -xzf "$RT/dl/opencode2.tar.gz" -C "$RT/opencode2"
fi
if [[ "$CURRENT_ONLY" != "1" && ! -x "$RT/opencode1/opencode" ]]; then
  curl -fsSL -o "$RT/dl/opencode1.tar.gz" https://github.com/anomalyco/opencode/releases/download/v1.19.6/opencode-linux-x64.tar.gz
  mkdir -p "$RT/opencode1"
  tar -xzf "$RT/dl/opencode1.tar.gz" -C "$RT/opencode1"
fi

# Current pinned npm CLIs: gemini-cli 0.74.1, cline 3.0.77
if [[ ! -x "$RT/tools/node_modules/.bin/gemini" || ! -x "$RT/tools/node_modules/.bin/cline" ]]; then
  npm install --prefix "$RT/tools" --cache "$RT/npm-cache" --no-audit --no-fund @google/gemini-cli@0.74.1 cline@3.0.77
fi
if [[ "$CURRENT_ONLY" != "1" ]]; then
  # Historical pinned versions used by repro cases
  if [[ ! -x "$RT/tools_g062/node_modules/.bin/gemini" ]]; then
    npm install --prefix "$RT/tools_g062" --cache "$RT/npm-cache" --no-audit --no-fund @google/gemini-cli@0.62.0
  fi
  if [[ ! -x "$RT/tools_c49/node_modules/.bin/cline" ]]; then
    npm install --prefix "$RT/tools_c49" --cache "$RT/npm-cache" --no-audit --no-fund cline@3.0.49
  fi
fi
echo "Pinned runtimes ready under $RT"
