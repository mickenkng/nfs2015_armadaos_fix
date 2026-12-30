#!/usr/bin/env bash
# One-command installer for Need for Speed (2015) on Armada OS.
# Usage on Armada OS (Desktop Mode Konsole or SSH):
#   curl -fsSL https://raw.githubusercontent.com/mickenkng/nfs2015_armadaos_fix/main/install.sh | bash
set -euo pipefail

REPO_URL="${NFS2015_FIX_REPO:-https://github.com/mickenkng/nfs2015_armadaos_fix.git}"
INSTALL_DIR="${NFS2015_FIX_DIR:-${HOME}/nfs2015_armadaos_fix}"

echo "============================================================"
echo "  Need for Speed (2015) — Armada OS One-Command Installer"
echo "============================================================"
echo ""
echo "[1/2] Fetching nfs2015_armadaos_fix into ${INSTALL_DIR} ..."

if [[ -d "${INSTALL_DIR}/.git" ]]; then
    git -C "${INSTALL_DIR}" pull --ff-only
elif command -v git >/dev/null 2>&1; then
    git clone "${REPO_URL}" "${INSTALL_DIR}"
else
    TMP_TAR="$(mktemp -t nfs2015-fix-XXXXXX.tar.gz)"
    trap 'rm -f "${TMP_TAR}"' EXIT
    curl -fsSL "https://github.com/mickenkng/nfs2015_armadaos_fix/archive/refs/heads/main.tar.gz" -o "${TMP_TAR}"
    mkdir -p "${INSTALL_DIR}"
    tar -xzf "${TMP_TAR}" --strip-components=1 -C "${INSTALL_DIR}"
fi

chmod +x "${INSTALL_DIR}/nfs2015-armada.sh" "${INSTALL_DIR}/scripts/nfs2015_diag.py" "${INSTALL_DIR}/scripts/nfs2015-armada-launch.py"

if [[ "${NFS2015_SKIP_PROTON:-0}" != "1" ]]; then
    echo ""
    echo "[2/2] Installing patched Armada Proton NFS2015 into Steam..."
    "${INSTALL_DIR}/nfs2015-armada.sh" install-custom-proton
else
    echo ""
    echo "[2/2] Skipping Proton download (NFS2015_SKIP_PROTON=1)."
fi

echo ""
echo "============================================================"
echo "  Installation complete!"
echo "============================================================"
echo "Next steps in Steam (Gaming Mode or Desktop Mode):"
echo "  1. Restart Steam so it detects 'Armada Proton NFS2015'."
echo "  2. Open Need for Speed (2015) (or your EA App shortcut) -> Properties -> Compatibility."
echo "  3. Check 'Force the use of a specific Steam Play compatibility tool' and select:"
echo "       Armada Proton NFS2015"
echo "  4. Launch the game! (No custom Launch Options are required.)"
echo ""
echo "Tip: After signing into EA App once, back up your session & license with:"
echo "  ${INSTALL_DIR}/nfs2015-armada.sh backup-ea"
echo ""
echo "To open the interactive menu anytime, run:"
echo "  ${INSTALL_DIR}/nfs2015-armada.sh"
