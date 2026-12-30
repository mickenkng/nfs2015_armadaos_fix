#!/usr/bin/env bash
# User-friendly entrypoint for Need for Speed (2015) Armada OS fix & tools.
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
    echo "  Need for Speed (2015) — Armada OS Fix & Utilities"
    echo "============================================================"
    echo "  1) Install / update Armada Proton NFS2015 (recommended)"
    echo "  2) Back up EA login session & .dlf license (backup-ea)"
    echo "  3) Restore EA login session & .dlf license (restore-ea)"
    echo "  4) Repair EA Desktop prefix (stub link + disable IGO overlay)"
    echo "  5) Undo EA prefix repairs"
    echo "  6) Run environment check (doctor)"
    echo "  7) Install latest official Armada Proton"
    echo "  8) Install optional Steam diagnostic wrapper"
    echo "  9) Switch diagnostic wrapper profile"
    echo " 10) Collect & triage diagnostic logs (.tar.gz)"
    echo "  q) Quit"
    echo ""
    read -r -p "Choose an option [1-10, q]: " choice
    echo ""
    case "${choice}" in
        1) python3 "${DIAG_PY}" install-custom-proton || true ;;
        2) python3 "${DIAG_PY}" backup-ea || true ;;
        3) python3 "${DIAG_PY}" restore-ea || true ;;
        4) python3 "${DIAG_PY}" fix-prefix || true ;;
        5) python3 "${DIAG_PY}" fix-prefix --restore || true ;;
        6) python3 "${DIAG_PY}" doctor || true ;;
        7) python3 "${DIAG_PY}" install-armada-proton || true ;;
        8) python3 "${DIAG_PY}" install-wrapper || true ;;
        9)
            python3 "${DIAG_PY}" set-profile || true
            echo ""
            read -r -p "Enter profile name (or press Enter to keep current): " pname
            if [[ -n "${pname}" ]]; then
                python3 "${DIAG_PY}" set-profile "${pname}" || true
            fi
            ;;
        10) python3 "${DIAG_PY}" collect-logs || true ;;
        q|Q) exit 0 ;;
        *) echo "Invalid selection: ${choice}" ;;
    esac
done
