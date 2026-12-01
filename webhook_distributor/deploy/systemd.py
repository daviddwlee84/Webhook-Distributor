"""systemd *user* service management (replaces the logic of setup-systemd.sh)."""

from __future__ import annotations

import getpass
import shutil
import sys
from pathlib import Path

from . import PROJECT_ROOT, DeployError, Runner

SERVICE = "webhook-distributor"
CONFIG_DIR = Path.home() / ".config" / SERVICE
UNIT_DIR = Path.home() / ".config" / "systemd" / "user"
UNIT_FILE = UNIT_DIR / f"{SERVICE}.service"
ENV_FILE = CONFIG_DIR / f"{SERVICE}.env"
CONFIG_FILE = CONFIG_DIR / "config.toml"

ENV_TEMPLATE = """\
# Secrets for Webhook Distributor, referenced from config.toml as ${VAR}.
# Edit then: wd systemd restart
# WD_TOKEN=...            # generate with: wd token new
# DISCORD_ALERTS_URL=https://discord.com/api/webhooks/<id>/<token>
"""


def unit_text(python: Path, config: Path, host: str | None, port: int | None, log_file: str) -> str:
    args = [str(python), "-m", "webhook_distributor", "serve", "--config", str(config), "--log-file", log_file]
    if host:
        args += ["--host", host]
    if port:
        args += ["--port", str(port)]
    # NOTE: no WatchdogSec — the app does not speak sd_notify, so a watchdog
    # would kill a healthy process every interval.
    return f"""\
[Unit]
Description=Webhook Distributor - webhook fan-out proxy
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory={PROJECT_ROOT}
EnvironmentFile=-{ENV_FILE}
ExecStart={" ".join(args)}
Restart=on-failure
RestartSec=5
StartLimitIntervalSec=300
StartLimitBurst=5
NoNewPrivileges=true

[Install]
WantedBy=default.target
"""


def legacy_env_values() -> dict[str, str]:
    """Read WEBHOOK_HOST / WEBHOOK_PORT / WEBHOOK_URLS left by the old setup-systemd.sh."""
    out: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() in ("WEBHOOK_HOST", "WEBHOOK_PORT", "WEBHOOK_URLS"):
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _initial_config(legacy: Path | None) -> str:
    from ..config import from_legacy_file, legacy_to_toml

    urls = legacy_env_values().get("WEBHOOK_URLS", "").split()
    if urls:
        print(f"Migrating WEBHOOK_URLS from {ENV_FILE} -> {CONFIG_FILE}", file=sys.stderr)
        return legacy_to_toml(urls)
    if legacy and legacy.exists():
        cfg = from_legacy_file(legacy)
        print(f"Migrating {legacy} -> {CONFIG_FILE}", file=sys.stderr)
        return legacy_to_toml([d.url for d in cfg.destinations.values()])
    example = PROJECT_ROOT / "webhook-distributor.toml.example"
    print(f"Creating {CONFIG_FILE} from example — edit it before relying on the service!", file=sys.stderr)
    return example.read_text()


def install(
    runner: Runner,
    *,
    config: Path | None,
    host: str | None,
    port: int | None,
    legacy_file: Path | None,
    log_file: str,
) -> None:
    python = PROJECT_ROOT / ".venv" / "bin" / "python"
    if not runner.dry_run:
        if not python.exists():
            raise DeployError(f"{python} not found. Run `uv sync` first.")
        if shutil.which("systemctl") is None:
            raise DeployError("systemctl not found — this requires systemd.")

    old = legacy_env_values()
    host = host or old.get("WEBHOOK_HOST")
    port = port or (int(old["WEBHOOK_PORT"]) if old.get("WEBHOOK_PORT", "").isdigit() else None)
    cfg_path = config.expanduser().resolve() if config else CONFIG_FILE
    if runner.dry_run:
        print(f"[dry-run] would write {UNIT_FILE}:\n" + unit_text(python, cfg_path, host, port, log_file), file=sys.stderr)
    else:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if not ENV_FILE.exists():
            ENV_FILE.write_text(ENV_TEMPLATE)
            ENV_FILE.chmod(0o600)
            print(f"Created {ENV_FILE}", file=sys.stderr)
        if config is None and not CONFIG_FILE.exists():
            CONFIG_FILE.write_text(_initial_config(legacy_file))
            CONFIG_FILE.chmod(0o600)
        UNIT_DIR.mkdir(parents=True, exist_ok=True)
        UNIT_FILE.write_text(unit_text(python, cfg_path, host, port, log_file))
        print(f"Installed {UNIT_FILE}", file=sys.stderr)

    runner.run(["systemctl", "--user", "daemon-reload"])
    runner.run(["systemctl", "--user", "enable", "--now", SERVICE])
    runner.run(["systemctl", "--user", "restart", SERVICE])
    if shutil.which("loginctl") or runner.dry_run:
        runner.run(["loginctl", "enable-linger", getpass.getuser()], check=False)
    print(
        f"\nInstalled. Config: {cfg_path}\nSecrets: {ENV_FILE}\n"
        "Manage with: wd systemd status | logs | restart | uninstall",
        file=sys.stderr,
    )


def uninstall(runner: Runner) -> None:
    runner.run(["systemctl", "--user", "disable", "--now", SERVICE], check=False)
    if runner.dry_run:
        print(f"[dry-run] would remove {UNIT_FILE}", file=sys.stderr)
    else:
        UNIT_FILE.unlink(missing_ok=True)
    runner.run(["systemctl", "--user", "daemon-reload"])
    print(f"Service removed. Config left at {CONFIG_DIR} (delete manually if desired).", file=sys.stderr)


def simple(runner: Runner, action: str, follow: bool = True) -> None:
    if action == "logs":
        cmd = ["journalctl", "--user", "-u", SERVICE] + (["-f"] if follow else ["-n", "200", "--no-pager"])
        runner.run(cmd, check=False)
    else:
        runner.run(["systemctl", "--user", action, SERVICE], check=action != "status")
