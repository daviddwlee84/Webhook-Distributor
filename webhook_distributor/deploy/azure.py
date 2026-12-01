"""Azure Functions deployment via the `az` CLI (Flex Consumption plan, Linux, Python).

Imperative counterpart of ``deploy/azure/main.bicep``.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import (
    PROJECT_ROOT,
    DeployError,
    Runner,
    copy_package,
    load_state,
    referenced_env,
    runtime_requirements,
    save_state,
)

AZ_TEMPLATE_DIR = PROJECT_ROOT / "deploy" / "azure"


@dataclass
class AzureTarget:
    name: str
    resource_group: str
    location: str = "eastasia"
    storage: str | None = None

    @property
    def storage_account(self) -> str:
        if self.storage:
            return self.storage
        # 3-24 chars, lowercase alphanumerics, globally unique
        base = "".join(c for c in self.name.lower() if c.isalnum())
        return (base + "wdstore")[:24]

    @classmethod
    def resolve(cls, name: str | None, resource_group: str | None, location: str | None, storage: str | None) -> "AzureTarget":
        st = load_state("azure")
        name = name or st.get("name")
        rg = resource_group or st.get("resource_group")
        if not name or not rg:
            raise DeployError("--name and --resource-group are required (no saved state in .wd/azure.json)")
        return cls(name=name, resource_group=rg, location=location or st.get("location", "eastasia"), storage=storage or st.get("storage"))


def build_bundle(out_dir: Path) -> Path:
    """Assemble a Functions app folder and zip it (remote build installs requirements)."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for f in ("function_app.py", "host.json"):
        shutil.copy2(AZ_TEMPLATE_DIR / f, out_dir / f)
    (out_dir / "requirements.txt").write_text("\n".join(["azure-functions", *runtime_requirements()]) + "\n")
    copy_package(out_dir)
    zip_path = shutil.make_archive(str(out_dir), "zip", out_dir)
    return Path(zip_path)


def deploy(runner: Runner, t: AzureTarget, *, python_version: str, config_text: str | None,
           skip_infra: bool = False) -> None:
    az = ["az"]
    if not skip_infra:
        _provision(runner, t, python_version)
    if not runner.dry_run:
        save_state("azure", {"name": t.name, "resource_group": t.resource_group,
                             "location": t.location, "storage": t.storage_account})

    if config_text is not None:
        push_config(runner, t, config_text)

    with tempfile.TemporaryDirectory() as tmp:
        zip_path = build_bundle(Path(tmp) / "bundle")
        runner.run(az + [
            "functionapp", "deployment", "source", "config-zip", "-g", t.resource_group, "-n", t.name,
            "--src", str(zip_path), "--build-remote", "true", "-o", "none",
        ])
    print_url(runner, t)


def _provision(runner: Runner, t: AzureTarget, python_version: str) -> None:
    az = ["az"]
    runner.run(az + ["group", "create", "-n", t.resource_group, "-l", t.location, "-o", "none"])
    if not runner.ok(az + ["storage", "account", "show", "-n", t.storage_account, "-g", t.resource_group]):
        runner.run(az + [
            "storage", "account", "create", "-n", t.storage_account, "-g", t.resource_group,
            "-l", t.location, "--sku", "Standard_LRS", "--allow-blob-public-access", "false", "-o", "none",
        ])
    if not runner.ok(az + ["functionapp", "show", "-n", t.name, "-g", t.resource_group]):
        runner.run(az + [
            "functionapp", "create", "-n", t.name, "-g", t.resource_group,
            "--storage-account", t.storage_account, "--flexconsumption-location", t.location,
            "--runtime", "python", "--runtime-version", python_version, "-o", "none",
        ])


def push_config(runner: Runner, t: AzureTarget, config_text: str) -> None:
    settings = {"WD_CONFIG": config_text, **referenced_env(config_text, os.environ)}
    runner.secrets.extend(v for v in settings.values() if v)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fp:
        json.dump(settings, fp)
        path = fp.name
    try:
        os.chmod(path, 0o600)
        runner.run(["az", "functionapp", "config", "appsettings", "set", "-g", t.resource_group, "-n", t.name,
                    "--settings", f"@{path}", "-o", "none"])
    finally:
        os.unlink(path)
    print(f"Pushed WD_CONFIG + {len(settings) - 1} referenced secret(s): {', '.join(sorted(settings)[:20])}", file=sys.stderr)


def url(runner: Runner, t: AzureTarget) -> str:
    host = runner.run(["az", "functionapp", "show", "-g", t.resource_group, "-n", t.name,
                       "--query", "defaultHostName", "-o", "tsv"], capture=True)
    return f"https://{host}" if host else "https://<app>.azurewebsites.net"


def print_url(runner: Runner, t: AzureTarget) -> None:
    base = url(runner, t)
    print(f"\nBase URL: {base}\nClients:  {base}/hook/<token>[/<route>]", file=sys.stderr)


def logs(runner: Runner, t: AzureTarget, minutes: int) -> None:
    query = f"traces | where timestamp > ago({minutes}m) | order by timestamp asc | project timestamp, severityLevel, message"
    runner.run(["az", "monitor", "app-insights", "query", "--app", t.name, "-g", t.resource_group,
                "--analytics-query", query, "-o", "table"], check=False)


def destroy(runner: Runner, t: AzureTarget, *, delete_resource_group: bool) -> None:
    if delete_resource_group:
        runner.run(["az", "group", "delete", "-n", t.resource_group, "--yes"])
        return
    runner.run(["az", "functionapp", "delete", "-g", t.resource_group, "-n", t.name], check=False)
    runner.run(["az", "monitor", "app-insights", "component", "delete", "--app", t.name, "-g", t.resource_group], check=False)
    runner.run(["az", "storage", "account", "delete", "-n", t.storage_account, "-g", t.resource_group, "--yes"], check=False)
