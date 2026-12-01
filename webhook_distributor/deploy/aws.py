"""AWS Lambda deployment via the `aws` CLI (Lambda + Function URL).

Imperative counterpart of ``deploy/aws/template.yaml`` (SAM).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import DeployError, Runner, copy_package, load_state, referenced_env, runtime_requirements, save_state

HANDLER = "webhook_distributor.adapters.aws_lambda.handler"
BASIC_EXEC_POLICY = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
TRUST_POLICY = {
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}],
}


@dataclass
class AwsTarget:
    name: str
    region: str

    @property
    def role_name(self) -> str:
        return f"{self.name}-role"

    def aws(self, *args: str) -> list[str]:
        return ["aws", *args, "--region", self.region]

    @classmethod
    def resolve(cls, name: str | None, region: str | None) -> "AwsTarget":
        st = load_state("aws")
        name = name or st.get("name")
        region = region or st.get("region") or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        if not name or not region:
            raise DeployError("--name and --region are required (no saved state in .wd/aws.json)")
        return cls(name=name, region=region)


def build_zip(out_dir: Path, python_version: str, arch: str) -> Path:
    """Vendor runtime deps for the Lambda platform + our package into a zip."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    platform = "aarch64-manylinux2014" if arch == "arm64" else "x86_64-manylinux2014"
    if shutil.which("uv"):
        cmd = ["uv", "pip", "install", "--quiet", "--target", str(out_dir),
               "--python-platform", platform, "--python-version", python_version, "--only-binary", ":all:",
               *runtime_requirements()]
    else:
        pip_plat = "manylinux2014_aarch64" if arch == "arm64" else "manylinux2014_x86_64"
        cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--target", str(out_dir),
               "--platform", pip_plat, "--python-version", python_version, "--only-binary=:all:",
               *runtime_requirements()]
    print("$ " + " ".join(cmd), file=sys.stderr)
    subprocess.run(cmd, check=True)
    copy_package(out_dir)
    return Path(shutil.make_archive(str(out_dir), "zip", out_dir))


def _env_json(config_text: str) -> str:
    variables = {"WD_CONFIG": config_text, **referenced_env(config_text, os.environ)}
    size = sum(len(k) + len(v) for k, v in variables.items())
    if size > 4096:
        raise DeployError(f"Lambda environment is limited to 4 KB (config + secrets = {size} bytes); "
                          "store the config in S3/SSM and set WD_CONFIG_PATH instead")
    return json.dumps({"Variables": variables})


def _write_secret_file(content: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as fp:
        fp.write(content)
    os.chmod(path, 0o600)
    return path


def _ensure_role(runner: Runner, t: AwsTarget) -> str:
    if runner.ok(["aws", "iam", "get-role", "--role-name", t.role_name]):
        return runner.run(["aws", "iam", "get-role", "--role-name", t.role_name,
                           "--query", "Role.Arn", "--output", "text"], capture=True)
    arn = runner.run(["aws", "iam", "create-role", "--role-name", t.role_name,
                      "--assume-role-policy-document", json.dumps(TRUST_POLICY),
                      "--query", "Role.Arn", "--output", "text"], capture=True)
    runner.run(["aws", "iam", "attach-role-policy", "--role-name", t.role_name, "--policy-arn", BASIC_EXEC_POLICY])
    if not runner.dry_run:
        print("Waiting 10s for IAM role propagation...", file=sys.stderr)
        time.sleep(10)
    return arn or f"arn:aws:iam::<account>:role/{t.role_name}"


def deploy(
    runner: Runner,
    t: AwsTarget,
    *,
    python_version: str,
    arch: str,
    memory: int,
    timeout: int,
    reserved_concurrency: int | None,
    config_text: str | None,
) -> None:
    role_arn = _ensure_role(runner, t)
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / "bundle.zip"
        if runner.dry_run:
            print(f"[dry-run] would build {zip_path} (deps: {', '.join(runtime_requirements())})", file=sys.stderr)
        else:
            zip_path = build_zip(Path(tmp) / "bundle", python_version, arch)

        exists = runner.ok(t.aws("lambda", "get-function", "--function-name", t.name))
        if exists:
            runner.run(t.aws("lambda", "update-function-code", "--function-name", t.name,
                             "--zip-file", f"fileb://{zip_path}", "--output", "text", "--query", "LastUpdateStatus"))
            runner.run(t.aws("lambda", "wait", "function-updated-v2", "--function-name", t.name))
        else:
            create = t.aws("lambda", "create-function", "--function-name", t.name,
                           "--runtime", f"python{python_version}", "--architectures", arch,
                           "--handler", HANDLER, "--role", role_arn,
                           "--zip-file", f"fileb://{zip_path}",
                           "--memory-size", str(memory), "--timeout", str(timeout),
                           "--output", "text", "--query", "FunctionArn")
            for attempt in range(4):  # IAM eventual consistency
                try:
                    runner.run(create)
                    break
                except DeployError as e:
                    if attempt == 3 or "role" not in str(e).lower():
                        raise
                    time.sleep(5)
            runner.run(t.aws("lambda", "wait", "function-active-v2", "--function-name", t.name))

    if config_text is not None:
        push_config(runner, t, config_text)

    if reserved_concurrency is not None:
        # Hard cap on parallel executions: bounds cost if someone floods the URL.
        runner.run(t.aws("lambda", "put-function-concurrency", "--function-name", t.name,
                         "--reserved-concurrent-executions", str(reserved_concurrency)))

    if not runner.ok(t.aws("lambda", "get-function-url-config", "--function-name", t.name)):
        runner.run(t.aws("lambda", "create-function-url-config", "--function-name", t.name,
                         "--auth-type", "NONE", "--output", "text", "--query", "FunctionUrl"))
        runner.run(t.aws("lambda", "add-permission", "--function-name", t.name,
                         "--statement-id", "FunctionURLAllowPublicAccess",
                         "--action", "lambda:InvokeFunctionUrl", "--principal", "*",
                         "--function-url-auth-type", "NONE", "--output", "text"), check=False)
        # Since Oct 2025 new function URLs also need lambda:InvokeFunction, scoped to
        # invocations that arrive via the URL (lambda:InvokedViaFunctionUrl condition).
        runner.run(t.aws("lambda", "add-permission", "--function-name", t.name,
                         "--statement-id", "FunctionURLInvokeAllowPublicAccess",
                         "--action", "lambda:InvokeFunction", "--principal", "*",
                         "--invoked-via-function-url", "--output", "text"), check=False)
    if not runner.dry_run:
        save_state("aws", {"name": t.name, "region": t.region})
    base = url(runner, t)
    print(f"\nBase URL: {base}\nClients:  {base}hook/<token>[/<route>]", file=sys.stderr)


def push_config(runner: Runner, t: AwsTarget, config_text: str) -> None:
    payload = _env_json(config_text)
    runner.secrets.extend(json.loads(payload)["Variables"].values())
    path = _write_secret_file(payload)
    try:
        runner.run(t.aws("lambda", "update-function-configuration", "--function-name", t.name,
                         "--environment", f"file://{path}", "--output", "text", "--query", "LastUpdateStatus"))
        runner.run(t.aws("lambda", "wait", "function-updated-v2", "--function-name", t.name))
    finally:
        os.unlink(path)


def url(runner: Runner, t: AwsTarget) -> str:
    out = runner.run(t.aws("lambda", "get-function-url-config", "--function-name", t.name,
                           "--query", "FunctionUrl", "--output", "text"), capture=True)
    return out or "https://<id>.lambda-url.<region>.on.aws/"


def logs(runner: Runner, t: AwsTarget, minutes: int, follow: bool) -> None:
    cmd = t.aws("logs", "tail", f"/aws/lambda/{t.name}", "--since", f"{minutes}m")
    runner.run(cmd + (["--follow"] if follow else []), check=False)


def destroy(runner: Runner, t: AwsTarget) -> None:
    runner.run(t.aws("lambda", "delete-function-url-config", "--function-name", t.name), check=False)
    runner.run(t.aws("lambda", "delete-function", "--function-name", t.name), check=False)
    runner.run(["aws", "iam", "detach-role-policy", "--role-name", t.role_name, "--policy-arn", BASIC_EXEC_POLICY], check=False)
    runner.run(["aws", "iam", "delete-role", "--role-name", t.role_name], check=False)
    runner.run(t.aws("logs", "delete-log-group", "--log-group-name", f"/aws/lambda/{t.name}"), check=False)
