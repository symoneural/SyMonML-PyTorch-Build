#!/usr/bin/env bash
# ==============================================================================
# scripts/symonoauth_replace_krunner.sh
#
# Safely replaces KDE Plasma 6 KRunner (Alt+Space / Alt+F2 / Search) with the
# SymonOAuth zero-disk PyQt6 overlay, with full backup and `--rollback`.
#
# Usage:
#   bash scripts/symonoauth_replace_krunner.sh --status
#   bash scripts/symonoauth_replace_krunner.sh --dry-run
#   bash scripts/symonoauth_replace_krunner.sh --apply --yes-approved
#   bash scripts/symonoauth_replace_krunner.sh --rollback
# ==============================================================================
set -euo pipefail

STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UI_BIN="/usr/bin/python3"
UI_APP="${STACK_ROOT}/portal/app/linux/symonoauth/app.py"
DESKTOP_DIR="${HOME}/.local/share/applications"
DESKTOP_FILE="${DESKTOP_DIR}/symonoauth.desktop"
BACKUP_DIR="${HOME}/.local/share/symonoauth-rollback"
SHORTCUTS_RC="${HOME}/.config/kglobalshortcutsrc"

MODE="status"
APPROVED=0

for arg in "$@"; do
    case "${arg}" in
        --status) MODE="status" ;;
        --dry-run) MODE="dry-run" ;;
        --apply) MODE="apply" ;;
        --rollback) MODE="rollback" ;;
        --yes-approved) APPROVED=1 ;;
        -h|--help)
            sed -n '2,15p' "${BASH_SOURCE[0]}"
            exit 0
            ;;
        *)
            echo "Unknown argument: ${arg}" >&2
            exit 2
            ;;
    esac
done

show_status() {
    echo "=== SymonOAuth / KRunner Status ==="
    echo "UI entrypoint       : ${UI_APP}"
    echo "Desktop launcher    : $([[ -f "${DESKTOP_FILE}" ]] && echo "INSTALLED (${DESKTOP_FILE})" || echo "not installed")"
    echo "plasma-krunner unit : $(systemctl --user is-enabled plasma-krunner.service 2>&1 || true)"
    echo "Rollback snapshot   : $([[ -f "${BACKUP_DIR}/kglobalshortcutsrc.bak" ]] && echo "PRESENT (${BACKUP_DIR})" || echo "none")"
}

reload_kglobalaccel() {
    if systemctl --user list-unit-files plasma-kglobalaccel.service >/dev/null 2>&1; then
        systemctl --user restart plasma-kglobalaccel.service 2>/dev/null || true
    fi
}

case "${MODE}" in
    status)
        show_status
        ;;
    dry-run)
        show_status
        echo ""
        echo "=== Dry-Run Plan (--apply --yes-approved) ==="
        echo "1. Back up ${SHORTCUTS_RC} -> ${BACKUP_DIR}/kglobalshortcutsrc.bak"
        echo "2. Write ${DESKTOP_FILE} bound to Alt+Space, Alt+F2, Search"
        echo "3. Stop & mask user unit: plasma-krunner.service"
        echo "4. Unbind KRunner shortcuts in kglobalshortcutsrc via kwriteconfig6"
        echo "5. Bind symonoauth.desktop shortcuts and restart plasma-kglobalaccel.service"
        echo "6. Rollback available anytime via: bash scripts/symonoauth_replace_krunner.sh --rollback"
        ;;
    apply)
        if [[ ${APPROVED} -ne 1 ]]; then
            echo "Refusing to alter live KDE shortcuts/services without --yes-approved." >&2
            echo "Run --dry-run first, then pass: --apply --yes-approved" >&2
            exit 2
        fi
        [[ -f "${UI_APP}" ]] || { echo "Missing ${UI_APP}" >&2; exit 1; }
        mkdir -p "${DESKTOP_DIR}" "${BACKUP_DIR}"
        if [[ -f "${SHORTCUTS_RC}" && ! -f "${BACKUP_DIR}/kglobalshortcutsrc.bak" ]]; then
            cp -a "${SHORTCUTS_RC}" "${BACKUP_DIR}/kglobalshortcutsrc.bak"
        fi

        cat > "${DESKTOP_FILE}" <<EOF
[Desktop Entry]
Type=Application
Name=SymonOAuth
Comment=SyMoNeuRaL Zero-Disk Authenticate-and-Shred Overlay
Exec=${UI_BIN} ${UI_APP}
Icon=security-high
Categories=Utility;Security;
NoDisplay=false
StartupNotify=false
X-KDE-Shortcuts=Alt+Space,Alt+F2,Search
EOF
        chmod 755 "${DESKTOP_FILE}"

        systemctl --user mask --now plasma-krunner.service 2>/dev/null || true
        pkill -x krunner 2>/dev/null || true

        if command -v kwriteconfig6 >/dev/null 2>&1; then
            kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "org.kde.krunner.desktop" \
                --key "_launch" "none"
            kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "symonoauth.desktop" \
                --key "_launch" "Alt+Space\tAlt+F2\tSearch"
        fi
        reload_kglobalaccel
        echo "[OK] KRunner replaced with SymonOAuth (Alt+Space / Alt+F2)."
        echo "     Rollback: bash scripts/symonoauth_replace_krunner.sh --rollback"
        ;;
    rollback)
        if [[ -f "${BACKUP_DIR}/kglobalshortcutsrc.bak" ]]; then
            cp -a "${BACKUP_DIR}/kglobalshortcutsrc.bak" "${SHORTCUTS_RC}"
        fi
        rm -f "${DESKTOP_FILE}"
        systemctl --user unmask plasma-krunner.service 2>/dev/null || true
        reload_kglobalaccel
        echo "[OK] Restored KRunner and removed SymonOAuth desktop override."
        ;;
esac
