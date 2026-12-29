#!/usr/bin/env bash
# One-command installer for nfs2015_armadaos_fix on Armada OS.
# Usage on Armada OS (Desktop Mode Konsole or SSH):
#   curl -fsSL https://raw.githubusercontent.com/mickenkng/nfs2015_armadaos_fix/main/install.sh | bash
set -euo pipefail

REPO_URL="${NFS2015_FIX_REPO:-https://github.com/mickenkng/nfs2015_armadaos_fix.git}"
INSTALL_DIR="${NFS2015_FIX_DIR:-${HOME}/nfs2015_armadaos_fix}"

echo "Installing nfs2015_armadaos_fix into ${INSTALL_DIR} ..."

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

echo ""
echo "Running initial environment check (doctor)..."
echo ""
"${INSTALL_DIR}/nfs2015-armada.sh" doctor

echo ""
echo "Done! To open the interactive menu anytime, run:"
echo "  ${INSTALL_DIR}/nfs2015-armada.sh"
