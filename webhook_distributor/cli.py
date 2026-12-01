"""`wd` — single entry point for running, configuring and deploying Webhook Distributor.

    wd serve            run the HTTP server (Flask)
    wd token            generate an auth token
    wd config ...       validate / show / migrate / push configuration
    wd systemd ...      manage the systemd user service
    wd deploy ...       deploy to Azure Functions or AWS Lambda
    wd url|logs|destroy ...   manage a serverless deployment
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal, Union

import tyro
from loguru import logger

from . import config as config_mod
from .config import ConfigError

Sub = tyro.conf.subcommand


# ---------------------------------------------------------------------------
# shared argument groups
# ---------------------------------------------------------------------------


@dataclass
class AzureArgs:
    name: str | None = None
    """Function App name (globally unique). Remembered in .wd/azure.json."""
    resource_group: str | None = None
    location: str | None = None
    """Azure region, e.g. eastasia, japaneast, westeurope."""
    storage: str | None = None
    """Storage account name (default: derived from --name)."""

    def target(self):
        from .deploy.azure import AzureTarget

        return AzureTarget.resolve(self.name, self.resource_group, self.location, self.storage)


@dataclass
class AwsArgs:
    name: str | None = None
    """Lambda function name. Remembered in .wd/aws.json."""
    region: str | None = None
    """AWS region (default: $AWS_REGION)."""

    def target(self):
        from .deploy.aws import AwsTarget

        return AwsTarget.resolve(self.name, self.region)


def _runner(dry_run: bool):
    from .deploy import Runner

    return Runner(dry_run=dry_run)


def _read_config_text(path: str | None) -> str:
    """Load and validate a TOML config, returning its raw text for upload."""
    p = Path(path or config_mod.DEFAULT_TOML)
    text = p.read_text()
    # Validate structure without requiring secrets to be present locally.
    from .config import from_toml_string

    from_toml_string(text, env=_PermissiveEnv(), source=str(p))
    return text


class _PermissiveEnv(dict):
    """Env mapping that resolves any ${VAR} to a dummy (structure-only validation)."""

    def __contains__(self, key):  # noqa: D401
        return True

    def __getitem__(self, key):
        return os.environ.get(key) or ("x" * 32 if "TOKEN" in key else f"https://example.invalid/{key}")


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------


@dataclass
class Serve:
    """Run the HTTP server."""

    config: str | None = None
    """TOML config path (see webhook-distributor.toml.example)."""
    host: str | None = None
    """Override [server].host (default 127.0.0.1; use 0.0.0.0 to listen on all interfaces)."""
    port: int | None = None
    """Override [server].port (default 3128)."""
    webhooks: tuple[str, ...] = ()
    """Legacy: destination URLs (single default route, no auth)."""
    webhooks_file: str = config_mod.DEFAULT_LEGACY
    """Legacy: one URL per line, used when no TOML config is found."""
    log_file: str | None = None
    """Override [server].log_file ('' disables file logging)."""

    def run(self) -> None:
        logger.remove()
        logger.add(sys.stderr, level="INFO")
        try:
            cfg = config_mod.load(config_path=self.config, webhooks=self.webhooks, legacy_file=self.webhooks_file)
        except (ConfigError, OSError) as e:
            logger.error("{}", e)
            sys.exit(1)
        log_file = cfg.server.log_file if self.log_file is None else self.log_file
        if log_file:
            logger.add(log_file, rotation="10 MB", retention="7 days", level="DEBUG")
        host = self.host or cfg.server.host
        port = self.port or cfg.server.port

        logger.info("Config: {}", cfg.source)
        if not cfg.auth_enabled:
            logger.warning("No [auth] tokens configured — ANYONE who can reach this port can post to your webhooks")
        for route, members in cfg.routes.items():
            logger.info("  route {:<12} -> {}", route, ", ".join(members))
        if cfg.abuse.enabled:
            logger.info("Abuse guard: per_ip={} duplicate={} ban_after={} ban={}s storage={}",
                        cfg.abuse.per_ip, cfg.abuse.duplicate, cfg.abuse.ban_after,
                        cfg.abuse.ban_seconds, cfg.abuse.storage_uri.split("@")[-1])

        from .adapters.flask_app import create_app

        logger.info("Starting Webhook Distributor on {}:{}", host, port)
        create_app(cfg).run(host=host, port=port, threaded=True)


# ---------------------------------------------------------------------------
# token
# ---------------------------------------------------------------------------


@dataclass
class TokenNew:
    """Generate a random URL-safe auth token."""

    nbytes: int = 32

    def run(self) -> None:
        from .auth import new_token

        print(new_token(self.nbytes))


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------


def _mask_url(url: str) -> str:
    # https://discord.com/api/webhooks/<id>/<token> -> keep host + id, hide token
    head, _, tail = url.rpartition("/")
    return f"{head}/{tail[:4]}…" if head.count("/") >= 3 else url


@dataclass
class ConfigValidate:
    """Validate a config (with secrets resolved from the current environment)."""

    config: str | None = None
    webhooks_file: str = config_mod.DEFAULT_LEGACY

    def run(self) -> None:
        try:
            cfg = config_mod.load(config_path=self.config, legacy_file=self.webhooks_file)
        except (ConfigError, OSError) as e:
            print(f"INVALID: {e}", file=sys.stderr)
            sys.exit(1)
        print(f"OK: {cfg.source}: {len(cfg.destinations)} destinations, {len(cfg.routes)} routes, "
              f"{len(cfg.rules)} rules, {len(cfg.tokens)} tokens, abuse={'on' if cfg.abuse.enabled else 'off'}")
        if not cfg.auth_enabled:
            print("WARNING: no auth tokens configured", file=sys.stderr)


@dataclass
class ConfigShow:
    """Print the resolved config with secrets masked."""

    config: str | None = None
    webhooks_file: str = config_mod.DEFAULT_LEGACY

    def run(self) -> None:
        cfg = config_mod.load(config_path=self.config, legacy_file=self.webhooks_file)
        print(f"# source: {cfg.source}")
        print("[destinations]")
        for d in cfg.destinations.values():
            print(f"  {d.name:<14} {_mask_url(d.url)}  timeout={d.timeout} sanitize_mentions={d.sanitize_mentions}")
        print("[routes]")
        for r, m in cfg.routes.items():
            print(f"  {r:<14} {', '.join(m)}")
        for i, rule in enumerate(cfg.rules):
            print(f"[rules.{i}] -> {rule.route}  match={dict(rule.match)} match_regex={dict(rule.match_regex)}")
        print("[auth] tokens: " + (", ".join(f"{n}={t[:4]}…" for n, t in cfg.tokens.items()) or "(none — open!)"))
        print(f"[abuse] {cfg.abuse}")


@dataclass
class ConfigMigrate:
    """Convert a legacy webhooks.txt into TOML."""

    webhooks_file: str = config_mod.DEFAULT_LEGACY
    output: str | None = None
    """Write here instead of stdout (refuses to overwrite)."""

    def run(self) -> None:
        cfg = config_mod.from_legacy_file(self.webhooks_file)
        text = config_mod.legacy_to_toml([d.url for d in cfg.destinations.values()])
        if self.output:
            out = Path(self.output)
            if out.exists():
                sys.exit(f"{out} exists; refusing to overwrite")
            out.write_text(text)
            out.chmod(0o600)
            print(f"Wrote {out}", file=sys.stderr)
        else:
            print(text)


@dataclass
class ConfigPushAzure:
    """Upload config (+ referenced ${VAR} secrets) as Function App settings."""

    config: str | None = None
    azure: Annotated[AzureArgs, tyro.conf.OmitArgPrefixes] = field(default_factory=AzureArgs)
    dry_run: bool = False

    def run(self) -> None:
        from .deploy import azure

        azure.push_config(_runner(self.dry_run), self.azure.target(), _read_config_text(self.config))


@dataclass
class ConfigPushAws:
    """Upload config (+ referenced ${VAR} secrets) as Lambda environment variables."""

    config: str | None = None
    aws: Annotated[AwsArgs, tyro.conf.OmitArgPrefixes] = field(default_factory=AwsArgs)
    dry_run: bool = False

    def run(self) -> None:
        from .deploy import aws

        aws.push_config(_runner(self.dry_run), self.aws.target(), _read_config_text(self.config))


@dataclass
class ConfigCmd:
    """Validate / show / migrate / push configuration."""

    cmd: Union[
        Annotated[ConfigValidate, Sub("validate")],
        Annotated[ConfigShow, Sub("show")],
        Annotated[ConfigMigrate, Sub("migrate")],
        Annotated[ConfigPushAzure, Sub("push-azure")],
        Annotated[ConfigPushAws, Sub("push-aws")],
    ]

    def run(self) -> None:
        self.cmd.run()


# ---------------------------------------------------------------------------
# systemd
# ---------------------------------------------------------------------------


@dataclass
class SystemdInstall:
    """Install (or reinstall) and start the systemd user service."""

    config: str | None = None
    """TOML config (default: ~/.config/webhook-distributor/config.toml, created if missing)."""
    host: str | None = None
    port: int | None = None
    webhooks_file: str = "webhooks.systemd.txt"
    """Legacy file to migrate into config.toml on first install."""
    log_file: str = "webhook-distributor.systemd.log"
    dry_run: bool = False

    def run(self) -> None:
        from .deploy import PROJECT_ROOT, systemd

        legacy = Path(self.webhooks_file)
        legacy = legacy if legacy.is_absolute() else PROJECT_ROOT / legacy
        systemd.install(_runner(self.dry_run), config=Path(self.config) if self.config else None,
                        host=self.host, port=self.port, legacy_file=legacy, log_file=self.log_file)


@dataclass
class _SystemdAction:
    dry_run: bool = False
    _action = ""

    def run(self) -> None:
        from .deploy import systemd

        r = _runner(self.dry_run)
        if self._action == "uninstall":
            systemd.uninstall(r)
        else:
            systemd.simple(r, self._action, follow=not getattr(self, "no_follow", False))


def _systemd_action(name: str, doc: str) -> type:
    return type(f"Systemd{name.title()}", (_SystemdAction,), {"_action": name, "__doc__": doc})


SystemdUninstall = dataclass(_systemd_action("uninstall", "Stop, disable and remove the service (config kept)."))
SystemdStatus = dataclass(_systemd_action("status", "systemctl --user status"))
SystemdStart = dataclass(_systemd_action("start", "systemctl --user start"))
SystemdStop = dataclass(_systemd_action("stop", "systemctl --user stop"))
SystemdRestart = dataclass(_systemd_action("restart", "systemctl --user restart (reload config)"))


@dataclass
class SystemdLogs(_SystemdAction):
    """journalctl --user -u webhook-distributor"""

    no_follow: bool = False
    """Print the last 200 lines instead of following."""
    _action = "logs"


@dataclass
class SystemdCmd:
    """Manage the systemd user service."""

    cmd: Union[
        Annotated[SystemdInstall, Sub("install")],
        Annotated[SystemdUninstall, Sub("uninstall")],
        Annotated[SystemdStatus, Sub("status")],
        Annotated[SystemdStart, Sub("start")],
        Annotated[SystemdStop, Sub("stop")],
        Annotated[SystemdRestart, Sub("restart")],
        Annotated[SystemdLogs, Sub("logs")],
    ]

    def run(self) -> None:
        self.cmd.run()


# ---------------------------------------------------------------------------
# serverless
# ---------------------------------------------------------------------------


@dataclass
class DeployAzure:
    """Create/update an Azure Function App (Flex Consumption) and publish the code."""

    azure: Annotated[AzureArgs, tyro.conf.OmitArgPrefixes] = field(default_factory=AzureArgs)
    config: str | None = None
    """Also push this TOML config as the WD_CONFIG app setting."""
    python_version: str = "3.13"
    skip_infra: bool = False
    """Only upload code/config (infra provisioned elsewhere, e.g. by main.bicep)."""
    dry_run: bool = False

    def run(self) -> None:
        from .deploy import azure

        text = _read_config_text(self.config) if self.config else None
        azure.deploy(_runner(self.dry_run), self.azure.target(), python_version=self.python_version,
                     config_text=text, skip_infra=self.skip_infra)


@dataclass
class DeployAws:
    """Create/update a Lambda function with a public Function URL."""

    aws: Annotated[AwsArgs, tyro.conf.OmitArgPrefixes] = field(default_factory=AwsArgs)
    config: str | None = None
    """Also push this TOML config as the WD_CONFIG environment variable."""
    python_version: str = "3.13"
    arch: Literal["x86_64", "arm64"] = "arm64"
    memory: int = 256
    timeout: int = 30
    reserved_concurrency: int | None = None
    """Cap concurrent executions (cost guard against floods)."""
    dry_run: bool = False

    def run(self) -> None:
        from .deploy import aws

        text = _read_config_text(self.config) if self.config else None
        aws.deploy(_runner(self.dry_run), self.aws.target(), python_version=self.python_version, arch=self.arch,
                   memory=self.memory, timeout=self.timeout, reserved_concurrency=self.reserved_concurrency,
                   config_text=text)


@dataclass
class DeployCmd:
    """Deploy to a serverless platform."""

    cmd: Union[Annotated[DeployAzure, Sub("azure")], Annotated[DeployAws, Sub("aws")]]

    def run(self) -> None:
        self.cmd.run()


Platform = tyro.conf.Positional[Literal["azure", "aws"]]


@dataclass
class _PlatformCmd:
    platform: Platform
    azure: AzureArgs = field(default_factory=AzureArgs)
    aws: AwsArgs = field(default_factory=AwsArgs)
    dry_run: bool = False

    def _mod_target(self):
        if self.platform == "azure":
            from .deploy import azure as mod

            return mod, self.azure.target()
        from .deploy import aws as mod

        return mod, self.aws.target()


@dataclass
class Url(_PlatformCmd):
    """Print the deployed base URL (clients use <base>/hook/<token>[/<route>])."""

    def run(self) -> None:
        mod, t = self._mod_target()
        print(mod.url(_runner(self.dry_run), t))


@dataclass
class Logs(_PlatformCmd):
    """Show recent logs (Azure: Application Insights; AWS: CloudWatch)."""

    minutes: int = 30
    follow: bool = False
    """AWS only: keep streaming."""

    def run(self) -> None:
        mod, t = self._mod_target()
        r = _runner(self.dry_run)
        mod.logs(r, t, self.minutes, self.follow) if self.platform == "aws" else mod.logs(r, t, self.minutes)


@dataclass
class Destroy(_PlatformCmd):
    """Delete the deployment (irreversible; needs --yes)."""

    yes: bool = False
    delete_resource_group: bool = False
    """Azure only: delete the whole resource group."""

    def run(self) -> None:
        if not (self.yes or self.dry_run):
            sys.exit("destroy is irreversible: re-run with --yes (or --dry-run to preview)")
        mod, t = self._mod_target()
        r = _runner(self.dry_run)
        if self.platform == "azure":
            mod.destroy(r, t, delete_resource_group=self.delete_resource_group)
        else:
            mod.destroy(r, t)


@dataclass
class Build:
    """Build a deployment bundle (zip) without deploying — used by the IaC (Bicep/SAM) flow."""

    platform: Platform
    output: str = "build"
    python_version: str = "3.13"
    arch: Literal["x86_64", "arm64"] = "arm64"
    """AWS only."""

    def run(self) -> None:
        out = Path(self.output).resolve()
        out.mkdir(parents=True, exist_ok=True)
        if self.platform == "azure":
            from .deploy.azure import build_bundle

            print(build_bundle(out / "azure-functionapp"))
        else:
            from .deploy.aws import build_zip

            print(build_zip(out / "aws-lambda", self.python_version, self.arch))


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

Command = Union[
    Annotated[Serve, Sub("serve")],
    Annotated[TokenNew, Sub("token")],
    Annotated[ConfigCmd, Sub("config")],
    Annotated[SystemdCmd, Sub("systemd")],
    Annotated[DeployCmd, Sub("deploy")],
    Annotated[Build, Sub("build")],
    Annotated[Url, Sub("url")],
    Annotated[Logs, Sub("logs")],
    Annotated[Destroy, Sub("destroy")],
]

SUBCOMMANDS = {"serve", "build", "token", "config", "systemd", "deploy", "url", "logs", "destroy"}


def main(argv: list[str] | None = None) -> None:
    from .deploy import DeployError

    args = list(sys.argv[1:] if argv is None else argv)
    # Backwards compatibility: `python app.py --host ... --port ...` == `wd serve ...`
    if not args or (args[0] not in SUBCOMMANDS and args[0] not in ("-h", "--help")):
        args = ["serve", *args]
    cmd = tyro.cli(
        Command,
        args=args,
        prog="wd",
        description="Run, configure and deploy Webhook Distributor (self-hosted, systemd, Azure Functions, AWS Lambda).",
        config=(tyro.conf.OmitSubcommandPrefixes,),
    )
    try:
        cmd.run()
    except (DeployError, ConfigError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
