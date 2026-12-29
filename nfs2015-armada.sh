#!/usr/bin/env bash
# User-friendly entrypoint for Need for Speed (2015) Armada OS diagnostics & fixes.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DIAG_PY="${SCRIPT_DIR}/scripts/nfs2015_diag.py"

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 is required (normally preinstalled on Armada OS)." >&2
    exit 1
fi

if [[ $# -gt 0 ]]; then
    exec python3 "${DIAG_PY}" "$@"
fi

# Interactive menu for handheld Desktop Mode / SSH users
while true; do
    echo ""
    echo "============================================================"
    echo "  Need for Speed (2015) — Armada OS Fix & Diagnostics Tool"
    echo "============================================================"
    echo "  1) Run Doctor (inspect OS, Proton, NFS 2015 & EA prefix)"
    echo "  2) Install latest official Armada Proton (recommended)"
    echo "  3) Fix EA Desktop prefix (stub link + disable IGO overlay)"
    echo "  4) Install Steam launch wrapper & hang monitor"
    echo "  5) Switch test profile (baseline / ea-cpuid / denuvo-smc / safe)"
    echo "  6) Collect & triage logs (creates redacted .tar.gz bundle)"
    echo "  7) Undo EA prefix fixes"
    echo "  q) Quit"
    echo ""
    read -r -p "Choose an option [1-7, q]: " choice
    echo ""
    case "${choice}" in
        1) python3 "${DIAG_PY}" doctor || true ;;
        2) python3 "${DIAG_PY}" install-armada-proton || true ;;
        3) python3 "${DIAG_PY}" fix-prefix || true ;;
        4) python3 "${DIAG_PY}" install-wrapper || true ;;
        5)
            python3 "${DIAG_PY}" set-profile || true
            echo ""
            read -r -p "Enter profile name (or press Enter to keep current): " pname
            if [[ -n "${pname}" ]]; then
                python3 "${DIAG_PY}" set-profile "${pname}" || true
            fi
            ;;
        6) python3 "${DIAG_PY}" collect-logs || true ;;
        7) python3 "${DIAG_PY}" fix-prefix --restore || true ;;
        q|Q) exit 0 ;;
        *) echo "Invalid selection: ${choice}" ;;
    esac
done
