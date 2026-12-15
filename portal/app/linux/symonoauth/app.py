#!/usr/bin/env python3
"""SymonOAuth Native PyQt6 Desktop Overlay — KRunner Replacement.

Frameless Apple-dark SyMoNeuRaL overlay bound to Alt+Space / Alt+F2 via
`scripts/symonoauth_replace_krunner.sh`.

Security contract:
  - Hardens process memory (`PR_SET_DUMPABLE=0`, `RLIMIT_CORE=0`) before any UI input.
  - Zero KWallet calls, zero `.env` writes, zero disk history, zero clipboard copies.
  - Authenticates directly against SymonStack `/api/auth/login`, IMMEDIATELY shreds
    the password buffer and overwrites Qt input widgets, holds only the revocable
    session token + optional runtime secrets in RAM behind a `0600` tmpfs `AF_UNIX`
    `SO_PEERCRED` broker with automatic TTL expiration, and revokes + zeroizes
    everything on Shred or exit.
"""

from __future__ import annotations

import argparse
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path

STACK_ROOT = Path(__file__).resolve().parents[4]
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from shared.auth.symonoauth import (
    DEFAULT_BROKER_TTL_SEC,
    SecretBuffer,
    SymonOAuthAuthError,
    SymonOAuthBroker,
    SymonOAuthError,
    SymonOAuthVault,
    authenticate_symon_session,
    broker_shred,
    broker_status,
    harden_process_memory,
    make_session_revoker,
)

DEFAULT_API_URL = "http://127.0.0.1:8000"

SYMON_STYLESHEET = """
QWidget#RootCard {
    background-color: #141519;
    border: 1px solid #2b2f3a;
    border-radius: 14px;
    color: #f5f5f7;
    font-family: "Inter", "Noto Sans", sans-serif;
}
QLabel#BrandTitle {
    color: #f5f5f7;
    font-size: 15px;
    font-weight: 600;
    letter-spacing: 0.3px;
}
QLabel#BrandSub {
    color: #9ca3af;
    font-size: 12px;
}
QLabel#BadgeLive {
    color: #30d158;
    background-color: rgba(48, 209, 88, 0.12);
    border: 1px solid rgba(48, 209, 88, 0.35);
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#BadgeIdle {
    color: #f59e0b;
    background-color: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#FieldLabel {
    color: #cbd5e1;
    font-size: 12px;
    font-weight: 500;
}
QLabel#StatusText {
    color: #fca5a5;
    font-size: 12px;
}
QLineEdit, QComboBox {
    background-color: #1c1e24;
    border: 1px solid #303543;
    border-radius: 8px;
    padding: 8px 10px;
    color: #f5f5f7;
    font-size: 13px;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #30d158;
}
QCheckBox {
    color: #cbd5e1;
    font-size: 12px;
    spacing: 6px;
}
QPushButton#PrimaryBtn {
    background-color: #30d158;
    color: #0b0d10;
    border: none;
    border-radius: 8px;
    padding: 9px 14px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #3fe067;
}
QPushButton#DangerBtn {
    background-color: #dc2626;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 9px 14px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#DangerBtn:hover {
    background-color: #ef4444;
}
QPushButton#GhostBtn {
    background-color: #22252e;
    color: #e5e7eb;
    border: 1px solid #323746;
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#GhostBtn:hover {
    background-color: #2b2f3a;
}
"""


def _wipe_line_edit(field: QLineEdit) -> None:
    """Overwrite widget contents before clearing so entered text does not linger."""
    length = len(field.text())
    if length:
        field.setText("\x00" * length)
    field.clear()


class SymonOAuthOverlay(QWidget):
    """Frameless top-center desktop overlay replacing KRunner for zero-disk auth."""

    def __init__(
        self,
        *,
        api_url: str = DEFAULT_API_URL,
        ttl_sec: int = DEFAULT_BROKER_TTL_SEC,
        socket_path: Path | None = None,
    ) -> None:
        super().__init__()
        self._api_url = api_url
        self._default_ttl = ttl_sec
        self._socket_path = socket_path
        self._vault: SymonOAuthVault | None = None
        self._broker: SymonOAuthBroker | None = None

        self.setWindowTitle("SymonOAuth")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(540)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setObjectName("RootCard")
        card.setStyleSheet(SYMON_STYLESHEET)
        outer.addWidget(card)

        root = QVBoxLayout(card)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("SyMoNeuRaL  ·  SymonOAuth Runtime")
        title.setObjectName("BrandTitle")
        sub = QLabel("RAM-only authentication · zero disk storage · instant credential shred")
        sub.setObjectName("BrandSub")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        hdr.addLayout(title_box, 1)

        self._badge = QLabel("LOCKED")
        self._badge.setObjectName("BadgeIdle")
        hdr.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(hdr)

        # Quick command runner bar (replaces basic KRunner launch without saving history)
        cmd_row = QHBoxLayout()
        self._cmd_input = QLineEdit()
        self._cmd_input.setPlaceholderText("Quick launch app or command (zero history saved) — press Enter")
        self._cmd_input.returnPressed.connect(self._launch_quick_command)
        cmd_row.addWidget(self._cmd_input, 1)
        root.addLayout(cmd_row)

        self._stack = QStackedWidget()
        root.addWidget(self._stack)

        # Page 0: Authenticate & Shred form
        self._auth_page = QWidget()
        auth_layout = QVBoxLayout(self._auth_page)
        auth_layout.setContentsMargins(0, 4, 0, 0)
        auth_layout.setSpacing(8)

        self._api_input = QLineEdit(self._api_url)
        self._api_input.setPlaceholderText("SymonStack API URL (e.g. http://127.0.0.1:8000)")
        auth_layout.addWidget(self._label("SymonStack API URL"))
        auth_layout.addWidget(self._api_input)

        cred_row = QHBoxLayout()
        self._email_input = QLineEdit()
        self._email_input.setPlaceholderText("Email")
        self._password_input = QLineEdit()
        self._password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._password_input.setPlaceholderText("Password (shredded immediately after auth)")
        self._password_input.returnPressed.connect(self._authenticate_and_shred)
        cred_row.addWidget(self._email_input, 1)
        cred_row.addWidget(self._password_input, 1)
        auth_layout.addWidget(self._label("Account Credentials (never saved to disk or KWallet)"))
        auth_layout.addLayout(cred_row)

        self._swarms_toggle = QCheckBox("Also inject masked Neon DATABASE_URL & OPENAI_API_KEY (RAM-only)")
        self._swarms_toggle.toggled.connect(self._toggle_swarms_fields)
        auth_layout.addWidget(self._swarms_toggle)

        self._swarms_box = QWidget()
        swarms_layout = QVBoxLayout(self._swarms_box)
        swarms_layout.setContentsMargins(0, 0, 0, 0)
        swarms_layout.setSpacing(6)
        self._db_url_input = QLineEdit()
        self._db_url_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._db_url_input.setPlaceholderText("Neon DATABASE_URL (masked, RAM-only)")
        self._openai_key_input = QLineEdit()
        self._openai_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._openai_key_input.setPlaceholderText("OPENAI_API_KEY (masked, RAM-only)")
        swarms_layout.addWidget(self._db_url_input)
        swarms_layout.addWidget(self._openai_key_input)
        self._swarms_box.setVisible(False)
        auth_layout.addWidget(self._swarms_box)

        ttl_row = QHBoxLayout()
        ttl_row.addWidget(self._label("Auto-shred TTL"))
        self._ttl_combo = QComboBox()
        self._ttl_combo.addItem("15 minutes", 900)
        self._ttl_combo.addItem("30 minutes", 1800)
        self._ttl_combo.addItem("1 hour", 3600)
        self._ttl_combo.addItem("2 hours", 7200)
        ttl_idx = self._ttl_combo.findData(self._default_ttl)
        if ttl_idx < 0:
            self._ttl_combo.addItem(f"{self._default_ttl} seconds (custom)", self._default_ttl)
            ttl_idx = self._ttl_combo.count() - 1
        self._ttl_combo.setCurrentIndex(ttl_idx)
        ttl_row.addWidget(self._ttl_combo, 1)
        auth_layout.addLayout(ttl_row)

        self._error_lbl = QLabel("")
        self._error_lbl.setObjectName("StatusText")
        self._error_lbl.setWordWrap(True)
        auth_layout.addWidget(self._error_lbl)

        btn_row = QHBoxLayout()
        close_btn = QPushButton("Close (Esc)")
        close_btn.setObjectName("GhostBtn")
        close_btn.clicked.connect(self.close)
        auth_btn = QPushButton("Authenticate & Shred Inputs")
        auth_btn.setObjectName("PrimaryBtn")
        auth_btn.clicked.connect(self._authenticate_and_shred)
        btn_row.addWidget(close_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(auth_btn)
        auth_layout.addLayout(btn_row)

        # Page 1: Active RAM-only session panel
        self._live_page = QWidget()
        live_layout = QVBoxLayout(self._live_page)
        live_layout.setContentsMargins(0, 6, 0, 0)
        live_layout.setSpacing(10)

        self._live_summary = QLabel("")
        self._live_summary.setObjectName("FieldLabel")
        self._live_summary.setWordWrap(True)
        live_layout.addWidget(self._live_summary)

        live_btns = QHBoxLayout()
        hide_btn = QPushButton("Hide Overlay (Keep RAM Session)")
        hide_btn.setObjectName("GhostBtn")
        hide_btn.clicked.connect(self.hide)
        shred_btn = QPushButton("Shred & Revoke Now")
        shred_btn.setObjectName("DangerBtn")
        shred_btn.clicked.connect(self._shred_now)
        live_btns.addWidget(hide_btn)
        live_btns.addStretch(1)
        live_btns.addWidget(shred_btn)
        live_layout.addLayout(live_btns)

        self._stack.addWidget(self._auth_page)
        self._stack.addWidget(self._live_page)

        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._handle_escape)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1000)
        self._poll_timer.timeout.connect(self._refresh_live_status)
        self._poll_timer.start()

        self._refresh_live_status()
        self._position_top_center()

    @staticmethod
    def _label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("FieldLabel")
        return lbl

    def _position_top_center(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + max(48, geo.height() // 8)
        self.move(x, y)

    def _toggle_swarms_fields(self, checked: bool) -> None:
        self._swarms_box.setVisible(checked)
        self.adjustSize()

    def _handle_escape(self) -> None:
        if self._broker is not None:
            self.hide()
        else:
            self.close()

    def _launch_quick_command(self) -> None:
        raw = self._cmd_input.text().strip()
        _wipe_line_edit(self._cmd_input)
        if not raw:
            return
        try:
            argv = shlex.split(raw)
            if argv:
                subprocess.Popen(argv, start_new_session=True)
                self._handle_escape()
        except (OSError, ValueError) as exc:
            self._error_lbl.setText(f"Launch failed: {exc}")

    def _wipe_all_inputs(self) -> None:
        _wipe_line_edit(self._password_input)
        _wipe_line_edit(self._db_url_input)
        _wipe_line_edit(self._openai_key_input)

    def _authenticate_and_shred(self) -> None:
        self._error_lbl.setText("")
        api_url = self._api_input.text().strip() or self._api_url
        email = self._email_input.text().strip()
        pw_buf = SecretBuffer(self._password_input.text())
        db_buf = SecretBuffer(self._db_url_input.text().strip()) if self._swarms_toggle.isChecked() else None
        openai_buf = (
            SecretBuffer(self._openai_key_input.text().strip()) if self._swarms_toggle.isChecked() else None
        )
        # Immediately wipe all typed widget strings before network I/O finishes.
        self._wipe_all_inputs()

        ttl = int(self._ttl_combo.currentData() or self._default_ttl)
        vault = SymonOAuthVault(ttl_sec=ttl)
        try:
            session_buf, user_info = authenticate_symon_session(api_url, email, pw_buf)
            vault.add_revoke_callback(make_session_revoker(api_url, session_buf))
            vault.set_secret("SYMON_SESSION_COOKIE", session_buf)
            if db_buf is not None:
                if db_buf.reveal_bytes():
                    vault.set_secret("DATABASE_URL", db_buf)
                else:
                    db_buf.shred()
            if openai_buf is not None:
                if openai_buf.reveal_bytes():
                    vault.set_secret("OPENAI_API_KEY", openai_buf)
                else:
                    openai_buf.shred()

            broker = SymonOAuthBroker(vault, socket_path=self._socket_path, ttl_sec=ttl)
            broker.start()
            self._vault = vault
            self._broker = broker
            who = user_info.get("email") or email
            self._live_summary.setText(
                f"Authenticated as {who}. Raw credentials shredded immediately.\n"
                f"Active RAM keys: {', '.join(vault.keys())}"
            )
            self._refresh_live_status()
        except (SymonOAuthAuthError, SymonOAuthError) as exc:
            vault.shred_all()
            if db_buf is not None:
                db_buf.shred()
            if openai_buf is not None:
                openai_buf.shred()
            self._error_lbl.setText(str(exc))

    def _refresh_live_status(self) -> None:
        info = broker_status(socket_path=self._socket_path)
        if info and info.get("active"):
            keys = ", ".join(info.get("keys") or [])
            rem = int(float(info.get("ttl_remaining_sec") or 0))
            mins, secs = divmod(rem, 60)
            self._badge.setText(f"RAM LIVE · {mins:02d}:{secs:02d}")
            self._badge.setObjectName("BadgeLive")
            self._badge.setStyleSheet(SYMON_STYLESHEET)
            self._live_summary.setText(
                f"Zero secrets on disk · Raw login credentials shredded.\n"
                f"RAM-only keys loaded: {keys}\n"
                f"Auto-shred & server logout in: {mins:02d}m {secs:02d}s"
            )
            self._stack.setCurrentIndex(1)
            return

        self._badge.setText("LOCKED · 0 SECRETS")
        self._badge.setObjectName("BadgeIdle")
        self._badge.setStyleSheet(SYMON_STYLESHEET)
        self._stack.setCurrentIndex(0)

    def _shred_now(self) -> None:
        if self._broker is not None:
            self._broker.shred_and_stop()
            self._broker = None
            self._vault = None
        else:
            broker_shred(socket_path=self._socket_path)
        self._wipe_all_inputs()
        self._refresh_live_status()
        self.close()

    def closeEvent(self, event: object) -> None:
        self._poll_timer.stop()
        self._wipe_all_inputs()
        if self._broker is not None:
            self._broker.shred_and_stop()
            self._broker = None
            self._vault = None
        super().closeEvent(event)  # type: ignore[arg-type]
        app = QApplication.instance()
        if app is not None and not app.quitOnLastWindowClosed():
            app.quit()


def main(argv: list[str] | None = None) -> int:
    harden_process_memory()
    parser = argparse.ArgumentParser(description="SymonOAuth PyQt6 Desktop Overlay")
    parser.add_argument("--api-url", default=os.environ.get("SYMON_API_URL", DEFAULT_API_URL))
    parser.add_argument("--ttl", type=int, default=DEFAULT_BROKER_TTL_SEC)
    parser.add_argument("--socket", default="")
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1])
    app.setApplicationName("SymonOAuth")
    app.setQuitOnLastWindowClosed(False)

    sock_path = Path(args.socket) if args.socket else None
    win = SymonOAuthOverlay(api_url=args.api_url, ttl_sec=args.ttl, socket_path=sock_path)

    def _sig_shred(_signum: int, _frame: object) -> None:
        win._shred_now()
        app.quit()

    signal.signal(signal.SIGINT, _sig_shred)
    signal.signal(signal.SIGTERM, _sig_shred)

    win.show()
    win.raise_()
    win.activateWindow()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
