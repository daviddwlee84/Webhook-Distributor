"""Deployment helpers wrapping systemd / az / aws command-line tools."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Mapping, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = Path(__file__).resolve().parents[1]
STATE_DIR = Path(".wd")

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class DeployError(RuntimeError):
    pass


class Runner:
    """Runs (or, with dry_run, only prints) external commands."""

    def __init__(self, dry_run: bool = False, secrets: Sequence[str] = ()):
        self.dry_run = dry_run
        self.secrets = [s for s in secrets if s]

    def _show(self, cmd: Sequence[str]) -> str:
        text = shlex.join(cmd)
        for s in self.secrets:
            text = text.replace(s, "***")
        return text

    def run(self, cmd: Sequence[str], *, check: bool = True, capture: bool = False, quiet: bool = False) -> str:
        prefix = "[dry-run] $ " if self.dry_run else "$ "
        if not quiet or self.dry_run:
            print(prefix + self._show(cmd), file=sys.stderr)
        if self.dry_run:
            return ""
        if shutil.which(cmd[0]) is None:
            raise DeployError(f"`{cmd[0]}` not found on PATH")
        res = subprocess.run(list(cmd), check=False, text=True, capture_output=capture)
        if check and res.returncode != 0:
            err = (res.stderr or "").strip() if capture else ""
            raise DeployError(f"command failed ({res.returncode}): {self._show(cmd)}\n{err}")
        return (res.stdout or "").strip() if capture else ""

    def ok(self, cmd: Sequence[str]) -> bool:
        """Return True if the command succeeds (used for existence checks)."""
        if self.dry_run:
            print("[dry-run] $ " + self._show(cmd) + "   # existence check, assumed missing", file=sys.stderr)
            return False
        if shutil.which(cmd[0]) is None:
            raise DeployError(f"`{cmd[0]}` not found on PATH")
        return subprocess.run(list(cmd), capture_output=True).returncode == 0


def referenced_env(toml_text: str, env: Mapping[str, str]) -> dict[str, str]:
    """Resolve every ``${VAR}`` referenced by a config so it can be pushed as app settings."""
    names = sorted(set(_ENV_REF.findall(toml_text)))
    missing = [n for n in names if n not in env]
    if missing:
        raise DeployError(
            "config references environment variables that are not set locally: "
            + ", ".join(missing)
            + " (export them before pushing)"
        )
    return {n: env[n] for n in names}


def load_state(platform: str) -> dict:
    p = STATE_DIR / f"{platform}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(platform: str, data: dict) -> None:
    STATE_DIR.mkdir(exist_ok=True)
    (STATE_DIR / f"{platform}.json").write_text(json.dumps(data, indent=2) + "\n")


def runtime_requirements() -> list[str]:
    """Runtime deps for serverless bundles (no Flask/tyro needed there)."""
    return ["requests>=2.32", "loguru>=0.7", "limits[redis]>=4"]


def copy_package(dest: Path) -> None:
    shutil.copytree(
        PACKAGE_DIR,
        dest / PACKAGE_DIR.name,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        dirs_exist_ok=True,
    )
