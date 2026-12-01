#!/usr/bin/env bash
# Backwards-compatible wrapper around `wd systemd ...`.
#
#   ./setup-systemd.sh [--host H] [--port P] [--config FILE]   -> wd systemd install ...
#   ./setup-systemd.sh --uninstall                             -> wd systemd uninstall
#
# Prefer calling `uv run wd systemd {install,uninstall,status,restart,logs}` directly.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [[ ! -x .venv/bin/python ]]; then
    echo "ERROR: .venv not found. Run 'uv sync' first." >&2
    exit 1
fi

args=()
action=install
for a in "$@"; do
    case "$a" in
        --uninstall) action=uninstall ;;
        -h|--help) exec .venv/bin/python -m webhook_distributor systemd install --help ;;
        *) args+=("$a") ;;
    esac
done

exec .venv/bin/python -m webhook_distributor systemd "$action" ${args[@]+"${args[@]}"}
