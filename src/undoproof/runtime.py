"""Paths and environment helpers for pinned local agent runtimes."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = PROJECT_ROOT / ".runtime"
HELPERS_DIR = Path(__file__).resolve().parent / "helpers"

NODE_BIN_DIR = RUNTIME_DIR / "node" / "bin"
NODE = NODE_BIN_DIR / "node"

OPENCODE_V2_BIN = RUNTIME_DIR / "opencode2" / "opencode"
OPENCODE_V2_VERSION = "2.6.7"
OPENCODE_V1_BIN = RUNTIME_DIR / "opencode1" / "opencode"
OPENCODE_V1_VERSION = "1.19.6"

GEMINI_074_BIN = RUNTIME_DIR / "tools" / "node_modules" / ".bin" / "gemini"
GEMINI_074_VERSION = "0.74.1"
GEMINI_062_BIN = RUNTIME_DIR / "tools_g062" / "node_modules" / ".bin" / "gemini"
GEMINI_062_VERSION = "0.62.0"

CLINE_077_BIN = RUNTIME_DIR / "tools" / "node_modules" / ".bin" / "cline"
CLINE_077_CORE = RUNTIME_DIR / "tools" / "node_modules" / "@cline" / "core" / "dist" / "index.js"
CLINE_077_VERSION = "3.0.77"
CLINE_049_BIN = RUNTIME_DIR / "tools_c49" / "node_modules" / ".bin" / "cline"
CLINE_049_CORE = RUNTIME_DIR / "tools_c49" / "node_modules" / "@cline" / "core" / "dist" / "index.js"
CLINE_049_VERSION = "3.0.49"


@dataclass(frozen=True)
class RuntimePaths:
    node_bin: Path
    agent_bin: Path
    agent_version: str
    extra: dict[str, Path]

    def env(self, base: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(base or os.environ)
        env["PATH"] = f"{NODE_BIN_DIR}:{self.agent_bin.parent}:{env.get('PATH', '')}"
        return env


def runtime_available(name: str) -> bool:
    mapping = {
        "opencode": OPENCODE_V2_BIN,
        "opencode2": OPENCODE_V2_BIN,
        "opencode1": OPENCODE_V1_BIN,
        "gemini": GEMINI_074_BIN,
        "gemini062": GEMINI_062_BIN,
        "cline": CLINE_077_BIN,
        "cline049": CLINE_049_BIN,
    }
    p = mapping.get(name)
    return bool(p and p.exists())


def git_available() -> bool:
    return shutil.which("git") is not None
