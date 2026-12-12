"""Emblade Starheart™ — standalone presentation app.

Plays the official bundled presentation.
©2026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import sys
import tempfile

import shutil
import slide_pack
import deck_pdf
import board
try:
    import owner_mode          # owner-only auto publish; inert unless this PC has the owner setup
except Exception:
    owner_mode = None
import threading
import time
from urllib.request import Request, urlopen

APP = "Emblade Starheart™"
APP_VERSION = "1.6.7"
# ASCII-only User-Agent: HTTP headers are latin-1, and APP contains ™.
USER_AGENT = "EmbladeStarheart/%s" % APP_VERSION
REPO = "Teobokki/emblade-starheart"
UPDATE_URL = "https://raw.githubusercontent.com/%s/main/latest.json" % REPO
SLIDE_COUNT = 26
DECK_NAME = "Emblade Starheart"

# Cinematic dark palette shared with AGE OF CHICS (flat, no glow): near-black panels, EX gold accent.
BG = "#0B0B0D"
PANEL = "#141416"
CARD = "#1B1B1E"
BORDER = "#2A2A2E"
TXT = "#F4F4F0"
MUT = "#9A9A94"
DIM = "#6E6E68"
ACC = "#F5A804"
ACC_DN = "#C48403"
ACC_UP = "#FFC43A"
DANGER = "#C44A3A"

from PySide6.QtCore import Qt, QTimer, QUrl, QSize, QEvent, Signal, QObject, QEventLoop, QThread, QPoint
from PySide6.QtGui import (
    QIcon, QPixmap, QPainter, QAction, QFont, QKeySequence, QColor, QDesktopServices,
    QShortcut, QFontDatabase, QCursor, QPen,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QMessageBox, QStackedWidget, QDialog, QProgressBar, QSizePolicy,
    QFrame, QScrollArea, QStatusBar, QMenuBar, QMenu, QFileDialog, QLineEdit,
)


def res_path(*parts):
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, *parts)


def _load_copyright():
    """One place for the copyright line: assets/copyright.txt (also used by the installer and exe version info)."""
    try:
        with open(res_path("assets", "copyright.txt"), encoding="utf-8") as f:
            t = f.read().strip()
        if t:
            return t
    except Exception:
        pass
    return "\u00a92026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED"


COPYRIGHT = _load_copyright()


def load_app_icon():
    """Window / taskbar / exe icon: the character photo, never the in-app H emblem."""
    icon = QIcon()
    for s in (16, 32, 48, 64, 128, 256):
        path = res_path("assets", "appicon-%d.png" % s)
        if os.path.isfile(path):
            icon.addFile(path, QSize(s, s))
    ico = res_path("assets", "logo.ico")
    if os.path.isfile(ico):
        icon.addFile(ico)
    if icon.isNull():
        png = res_path("assets", "logo256.png")
        if os.path.isfile(png):
            icon.addFile(png)
    return icon



def update_game_icon():
    """Flat download-arrow icon in the EX gold accent. No glow."""
    from PySide6.QtCore import QPoint, QRectF
    from PySide6.QtGui import QPainterPath, QBrush
    icon = QIcon()
    color = QColor(ACC)
    for side in (16, 20, 24, 32, 48):
        pm = QPixmap(side, side)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        # Design in a 16-unit box, scaled to the pixmap.
        sc = side / 16.0
        p.scale(sc, sc)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(color))
        shaft = QPainterPath()
        shaft.addRect(QRectF(6.5, 1.4, 3.0, 6.2))
        head = QPainterPath()
        head.moveTo(3.2, 7.4)
        head.lineTo(12.8, 7.4)
        head.lineTo(8.0, 12.2)
        head.closeSubpath()
        p.drawPath(shaft.united(head))
        # Tray under the arrow
        w = 1.35
        p.setBrush(Qt.NoBrush)
        pen = QPen(color, w)
        pen.setCapStyle(Qt.SquareCap)
        pen.setJoinStyle(Qt.MiterJoin)
        p.setPen(pen)
        tray = QPainterPath()
        tray.moveTo(2.4, 12.0)
        tray.lineTo(2.4, 14.3)
        tray.lineTo(13.6, 14.3)
        tray.lineTo(13.6, 12.0)
        p.drawPath(tray)
        p.end()
        icon.addPixmap(pm)
    return icon


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


def is_wine():
    if os.name != "nt":
        return False
    try:
        import ctypes
        return hasattr(ctypes.windll.ntdll, "wine_get_version")
    except Exception:
        return False







QSS = """
QWidget { background: %s; color: %s; font-family: 'Segoe UI', 'DejaVu Sans', sans-serif; font-size: 13px; }
QMainWindow, QDialog, QWidget#root, QWidget#splash, QWidget#stage, QWidget#present {
  background: %s; color: %s; border: 0;
}
QWidget#topbar, QWidget#bar, QWidget#thumbs, QWidget#home { background: %s; }
QWidget#hline { background: %s; }
QLabel#apptitle { color: %s; font-size: 15px; font-weight: 700; letter-spacing: 2px; }
QLabel#muted, QLabel#foot { color: %s; font-size: 11px; }
QLabel#kicker { color: %s; font-size: 13px; font-weight: 700; letter-spacing: 4px; }
QLabel#hero { color: %s; font-size: 36px; font-weight: 700; letter-spacing: 2px; }
QLabel#sub { color: %s; font-size: 14px; font-weight: 700; letter-spacing: 3px; }
QLabel#splashTitle { color: %s; font-size: 16px; font-weight: 700; letter-spacing: 1px; }
QLabel#splashMsg { color: %s; font-size: 13px; }
QLabel#counter { color: %s; font-size: 13px; font-weight: 700; letter-spacing: 1px; }
QPushButton {
  background: %s; color: %s; border: 1px solid %s; border-radius: 17px;
  padding: 0 20px; min-height: 34px; font-weight: 700; letter-spacing: 1px; outline: none;
}
QPushButton:hover { background: %s; border-color: %s; }
QPushButton:pressed { background: %s; }
QPushButton:disabled { color: %s; border-color: %s; background: %s; }
QPushButton#accent {
  background: %s; color: #111; border: 1px solid %s; border-radius: 22px; padding: 0 34px;
  min-height: 44px; font-size: 14px; letter-spacing: 2px;
}
QPushButton#accent:hover { background: %s; }
QPushButton#accent:pressed { background: %s; }
QPushButton#flat {
  background: transparent; color: %s; border: 1px solid %s; border-radius: 17px; padding: 0 18px;
  min-height: 34px;
}
QPushButton#flat:hover { color: %s; border-color: %s; }
QPushButton#navbtn {
  background: %s; color: %s; border: 1px solid %s; border-radius: 19px; min-width: 52px; min-height: 38px;
  padding: 0 14px; font-size: 16px;
}
QPushButton#thumb {
  background: transparent; border: 2px solid %s; border-radius: 7px; padding: 0;
}
QPushButton#thumb:hover { border-color: %s; }
QPushButton#thumb[current="true"] { border-color: %s; }
QProgressBar { background: %s; border: 0; border-radius: 0; max-height: 3px; min-height: 3px; }
QProgressBar::chunk { background: %s; }
QMenuBar { background: %s; color: %s; border: 0; }
QMenuBar::item { background: transparent; padding: 6px 10px; border-radius: 8px; }
QMenuBar::item:selected { background: %s; }
QMenu { background: %s; color: %s; border: 1px solid %s; border-radius: 10px; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: %s; }
QStatusBar { background: %s; color: %s; border: 0; }
QScrollArea { border: 0; background: %s; }
QScrollBar:horizontal { background: %s; height: 8px; border: 0; }
QScrollBar::handle:horizontal { background: %s; min-width: 32px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QMessageBox { background: %s; }
""" % (
    BG, TXT,
    BG, TXT,
    PANEL,
    BORDER,
    TXT,
    MUT,
    ACC,
    TXT,
    MUT,
    TXT,
    MUT,
    TXT,
    CARD, TXT, BORDER,
    "#222226", ACC,
    "#101012",
    DIM, BORDER, PANEL,
    ACC, ACC,
    ACC_UP,
    ACC_DN,
    MUT, BORDER,
    TXT, ACC,
    CARD, TXT, BORDER,
    BORDER,
    MUT,
    ACC,
    CARD,
    ACC,
    PANEL, TXT,
    CARD,
    PANEL, TXT, BORDER,
    CARD,
    PANEL, MUT,
    PANEL,
    BG,
    BORDER,
    PANEL,
)




QSS += """
QLabel { background: transparent; }
QLineEdit { background: %s; color: %s; border: 1px solid %s; border-radius: 17px; padding: 0 14px; min-height: 34px;
  selection-background-color: %s; selection-color: #111; }
QLineEdit:focus { border-color: %s; }
QLabel#mediatitle { color: %s; font-size: 26px; font-weight: 700; letter-spacing: 2px; }
QWidget#mediarow { background: %s; border: 1px solid %s; border-radius: 14px; }
QWidget#mediarow QLabel { background: transparent; }
QDialog#appdlg, QMessageBox { background: %s; }
QLabel#dlgtitle { color: %s; font-size: 16px; font-weight: 700; letter-spacing: 1px; }
QLabel#dlgtext { color: %s; font-size: 13px; }
QMessageBox QLabel { color: %s; background: transparent; font-size: 13px; }
QMessageBox QPushButton, QDialog#appdlg QPushButton { min-width: 96px; }
QProgressBar { border-radius: 2px; }
QProgressBar::chunk { border-radius: 2px; }
""" % (CARD, TXT, BORDER, ACC, ACC, TXT, PANEL, BORDER, BG, TXT, MUT, TXT)

def emblem_pixmap(size):
    return QPixmap(res_path("assets", "emblem.png")).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def notify(parent, text, warn=False):
    """Message dialog in the app's AOC-style look: gold emblem tile, flat buttons."""
    m = QMessageBox(parent)
    m.setWindowTitle(APP)
    m.setWindowIcon(load_app_icon())
    m.setIconPixmap(emblem_pixmap(56))
    m.setText(text)
    m.setStandardButtons(QMessageBox.Ok)
    m.exec()


def _ask_widget(parent, text, yes="Yes", no="No"):
    m = QMessageBox(parent)
    m.setWindowTitle(APP)
    m.setWindowIcon(load_app_icon())
    m.setIconPixmap(emblem_pixmap(56))
    m.setText(text)
    by = m.addButton(yes, QMessageBox.AcceptRole)
    m.addButton(no, QMessageBox.RejectRole)
    m.setDefaultButton(by)
    return m, by


def ask_box(parent, text, yes="Yes", no="No"):
    m, by = _ask_widget(parent, text, yes, no)
    m.exec()
    return m.clickedButton() is by


def round_pixmap(pm, radius):
    """A copy of pm with rounded corners (thumbnails)."""
    from PySide6.QtGui import QPainterPath
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(0, 0, pm.width(), pm.height(), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


class SoftGlow(QObject):
    """Soft drop shadow under a rounded button that eases up on hover (modern, flat, no hard edges)."""

    def __init__(self, button, color, rest=10, hover=26, alpha=95, alpha_rest=None):
        super().__init__(button)
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        self.fx = QGraphicsDropShadowEffect(button)
        self.color = QColor(color)
        self.rest, self.hover = float(rest), float(hover)
        self.a_hover = alpha
        self.a_rest = int(alpha * 0.6) if alpha_rest is None else alpha_rest
        self.f = 0.0
        self.fx.setOffset(0, 3)
        self._apply()
        button.setGraphicsEffect(self.fx)
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(160)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._set)
        button.installEventFilter(self)

    def _set(self, v):
        self.f = float(v)
        self._apply()

    def _apply(self):
        c = QColor(self.color)
        c.setAlpha(int(self.a_rest + (self.a_hover - self.a_rest) * self.f))
        self.fx.setColor(c)
        self.fx.setBlurRadius(max(1.0, self.rest + (self.hover - self.rest) * self.f))

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t in (QEvent.Enter, QEvent.Leave):
            self.anim.stop()
            self.anim.setStartValue(self.f)
            self.anim.setEndValue(1.0 if t == QEvent.Enter else 0.0)
            self.anim.start()
        return False


class AppDialog(QDialog):
    """Progress / update dialog in the AGE OF CHICS splash style: emblem tile, title, message, thin gold bar."""

    def __init__(self, parent, message):
        super().__init__(parent)
        self.setObjectName("appdlg")
        self.setWindowTitle(APP)
        self.setWindowIcon(load_app_icon())
        self.setModal(True)
        self.setFixedWidth(460)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 24, 24, 18)
        v.setSpacing(0)
        logo = QLabel()
        logo.setAlignment(Qt.AlignCenter)
        logo.setPixmap(emblem_pixmap(64))
        v.addWidget(logo, 0, Qt.AlignCenter)
        v.addSpacing(14)
        t = QLabel(APP)
        t.setObjectName("splashTitle")
        t.setAlignment(Qt.AlignCenter)
        v.addWidget(t)
        v.addSpacing(8)
        self.lab = QLabel(message)
        self.lab.setObjectName("splashMsg")
        self.lab.setAlignment(Qt.AlignCenter)
        self.lab.setWordWrap(True)
        v.addWidget(self.lab)
        v.addSpacing(16)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        v.addSpacing(16)
        foot = QLabel(COPYRIGHT)
        foot.setObjectName("foot")
        foot.setAlignment(Qt.AlignCenter)
        v.addWidget(foot)

    def progress(self, i, n, msg=None):
        if n:
            self.bar.setRange(0, n)
            self.bar.setValue(min(i, n))
        if msg:
            self.lab.setText(msg)
        QApplication.processEvents()


def check_update_sync(timeout=10):
    """Fetch latest.json. Returns ('ok', data) or ('error', message). Never disables TLS."""
    try:
        req = Request(
            UPDATE_URL + "?t=%d" % int(time.time()),
            headers={"User-Agent": USER_AGENT},
        )
        ctx = ssl.create_default_context()
        with urlopen(req, timeout=timeout, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return "ok", data if isinstance(data, dict) else {}
    except Exception as e:
        return "error", str(getattr(e, "reason", None) or e)


def installer_url_of(data):
    if not isinstance(data, dict):
        return ""
    for k in ("installer_url", "url"):
        v = str(data.get(k) or "").strip()
        if v.startswith("https://github.com/Teobokki/emblade-starheart/") and v.lower().endswith(".exe"):
            return v
    return ""


def download_installer(url, dest, expected_sha=None, expected_size=0, progress=None):
    """Download the installer over TLS. Never disables SSL."""
    ctx = ssl.create_default_context()
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=60, context=ctx) as resp:
        total = int(resp.headers.get("Content-Length") or 0) or int(expected_size or 0)
        digest = hashlib.sha256()
        got = 0
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        with open(dest, "wb") as out:
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total or got, "Downloading update…")
    if expected_sha and digest.hexdigest().lower() != expected_sha.lower():
        try:
            os.remove(dest)
        except Exception:
            pass
        raise RuntimeError("The download did not match the expected file.")
    return dest


def run_installer(path):
    path = os.path.abspath(path)
    if os.name == "nt":
        os.startfile(path)
        return True
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def download_and_install(data, parent=None):
    """Download the listed Setup .exe with a progress dialog, then run it."""
    url = installer_url_of(data)
    if not url:
        notify(parent, "No installer was listed for this update.", warn=True)
        return False
    remote = str((data or {}).get("version") or "update")
    sha = str((data or {}).get("sha256") or "").strip()
    size = (data or {}).get("size") if isinstance((data or {}).get("size"), int) else 0
    dest = os.path.join(tempfile.gettempdir(), "Emblade-Starheart-Setup-%s.exe" % remote)

    dlg = AppDialog(parent, "Downloading version %s\u2026" % remote)
    dlg.show()
    QApplication.processEvents()
    progress = dlg.progress

    try:
        download_installer(url, dest, sha, size, progress)
    except Exception as e:
        dlg.close()
        dlg.deleteLater()
        notify(parent, "Could not download the update.\n%s" % e, warn=True)
        return False
    dlg.close()
    dlg.deleteLater()
    QApplication.processEvents()
    try:
        run_installer(dest)
    except Exception as e:
        notify(parent, "The installer was saved here:\n%s\n\nOpen it to finish the update.\n%s" % (dest, e))
        return False
    return True


class UpdateSplash(QDialog):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Dialog)
        self.setObjectName("splash")
        self.setWindowTitle(APP)
        self.setWindowIcon(load_app_icon())
        self.setModal(True)
        self.setFixedSize(520, 300)
        self.setStyleSheet(QSS)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 28, 24, 24)
        v.setSpacing(0)
        v.addStretch(1)
        logo = QLabel()
        logo.setAlignment(Qt.AlignCenter)
        pm = QPixmap(res_path("assets", "emblem.png"))
        logo.setPixmap(pm.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        v.addWidget(logo, 0, Qt.AlignCenter)
        v.addSpacing(16)
        t = QLabel(APP)
        t.setObjectName("splashTitle")
        t.setAlignment(Qt.AlignCenter)
        t.setWordWrap(True)
        v.addWidget(t)
        v.addSpacing(10)
        self.msg = QLabel("Checking for updates\u2026")
        self.msg.setObjectName("splashMsg")
        self.msg.setAlignment(Qt.AlignCenter)
        v.addWidget(self.msg)
        v.addSpacing(18)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        v.addWidget(bar)
        v.addStretch(1)
        foot = QLabel(COPYRIGHT)
        foot.setObjectName("foot")
        foot.setAlignment(Qt.AlignCenter)
        v.addWidget(foot)

    def set_message(self, text):
        self.msg.setText(text)


def offer_update(data, parent=None, ask=True):
    remote = str((data or {}).get("version") or "")
    notes = str((data or {}).get("notes") or "").strip()
    msg = "Version %s is available (you have %s)." % (remote, APP_VERSION)
    if notes:
        msg += "\n\n" + notes
    if ask:
        msg += "\n\nDownload and install it now?"
        if not ask_box(parent, msg, "Update now", "Later"):
            return False
    return download_and_install(data, parent)


def run_startup_update_check(app, force_shots=False):
    """Show the splash, check latest.json, offer an update if one exists, then continue.
    Network failures (offline, timeout, missing file) are ignored and the app starts."""
    splash = UpdateSplash()
    splash.show()
    splash.raise_()
    app.processEvents()
    grabbed = None
    box = [None]

    def work():
        box[0] = check_update_sync(timeout=10)
        try:
            slide_pack.sync_pdf(USER_AGENT, bundled_deck_version(), timeout=8)
        except Exception:
            pass

    th = threading.Thread(target=work, daemon=True)
    t0 = time.time()
    th.start()
    # Keep the splash visible long enough to read, and pump the UI.
    min_s = 1.2 if force_shots else 0.85
    while th.is_alive() or (time.time() - t0) < min_s:
        if force_shots and grabbed is None and (time.time() - t0) > 0.25:
            grabbed = splash.grab()
        app.processEvents()
        time.sleep(0.03)
        if time.time() - t0 > 14:
            break
    th.join(timeout=0.2)
    st, data = box[0] if box[0] else ("error", "timeout")
    splash.close()
    app.processEvents()
    if st == "ok" and vtuple(str((data or {}).get("version") or "")) > vtuple(APP_VERSION):
        offer_update(data)
    return grabbed


class SlideStage(QWidget):
    """Letterboxed slide on a black stage. No glow."""
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("stage")
        self._pm = QPixmap()
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_pixmap(self, pm: QPixmap):
        self._pm = pm
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0))
        if self._pm.isNull():
            p.end()
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = self.rect()
        scaled = self._pm.scaled(r.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = r.x() + (r.width() - scaled.width()) // 2
        y = r.y() + (r.height() - scaled.height()) // 2
        p.drawPixmap(x, y, scaled)
        p.end()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.clicked.emit()


class ThumbBar(QWidget):
    jumped = Signal(int)

    def __init__(self, pixmaps, parent=None):
        super().__init__(parent)
        self.setObjectName("thumbs")
        self.buttons = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        lay.addStretch(1)
        for i, pm in enumerate(pixmaps, start=1):
            b = QPushButton()
            b.setObjectName("thumb")
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            thumb = round_pixmap(pm.scaled(128, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation), 5)
            b.setIcon(QIcon(thumb))
            b.setIconSize(QSize(thumb.width(), thumb.height()))
            b.setFixedSize(thumb.width() + 8, thumb.height() + 8)
            b.setProperty("index", i)
            b.clicked.connect(lambda _=False, n=i: self.jumped.emit(n))
            self.buttons.append(b)
            lay.addWidget(b)
        lay.addStretch(1)

    def _clear(self):
        lay = self.layout()
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.buttons = []

    def rebuild(self, pixmaps):
        self._clear()
        lay = self.layout()
        lay.addStretch(1)
        for i, pm in enumerate(pixmaps, start=1):
            b = QPushButton()
            b.setObjectName("thumb")
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            thumb = round_pixmap(pm.scaled(128, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation), 5)
            b.setIcon(QIcon(thumb))
            b.setIconSize(QSize(thumb.width(), thumb.height()))
            b.setFixedSize(thumb.width() + 8, thumb.height() + 8)
            b.setProperty("index", i)
            b.clicked.connect(lambda _=False, n=i: self.jumped.emit(n))
            self.buttons.append(b)
            lay.addWidget(b)
        lay.addStretch(1)

    def set_current(self, index):
        for b in self.buttons:
            on = b.property("index") == index
            b.setProperty("current", "true" if on else "false")
            b.style().unpolish(b)
            b.style().polish(b)


class PresentWindow(QWidget):
    closed = Signal()

    def __init__(self, pixmaps, index, parent=None):
        super().__init__(None, Qt.Window)
        self.setObjectName("present")
        self.setWindowTitle(APP + " \u2014 Present")
        self.setWindowIcon(load_app_icon())
        self.setStyleSheet(QSS)
        self.pixmaps = pixmaps
        self.index = index
        self.stage = SlideStage(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stage)
        self.badge = QLabel(self)
        self.badge.setObjectName("counter")
        self.badge.setStyleSheet(
            "QLabel#counter { background: rgba(0,0,0,180); color: #F4F4F0; padding: 4px 10px; }"
        )
        self.badge.adjustSize()
        self._hide_badge = QTimer(self)
        self._hide_badge.setSingleShot(True)
        self._hide_badge.timeout.connect(lambda: self.badge.hide())
        self._apply()
        self.setMouseTracking(True)
        self.stage.clicked.connect(self.next_slide)

    def _apply(self):
        if not self.pixmaps:
            return
        self.index = max(1, min(len(self.pixmaps), int(self.index)))
        self.stage.set_pixmap(self.pixmaps[self.index - 1])
        self.badge.setText("%d / %d" % (self.index, len(self.pixmaps)))
        self.badge.adjustSize()
        self.badge.move(16, 16)
        self.badge.show()
        self._hide_badge.start(1800)

    def set_pixmaps(self, pixmaps, index=None):
        self.pixmaps = pixmaps
        if index is not None:
            self.index = index
        self._apply()

    def next_slide(self):
        if self.index < len(self.pixmaps):
            self.index += 1
            self._apply()

    def prev_slide(self):
        if self.index > 1:
            self.index -= 1
            self._apply()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k in (Qt.Key_Escape, Qt.Key_Q):
            self.close()
        elif k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Space, Qt.Key_PageDown, Qt.Key_N):
            self.next_slide()
        elif k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Backspace, Qt.Key_PageUp, Qt.Key_P):
            self.prev_slide()
        elif k == Qt.Key_Home:
            self.index = 1
            self._apply()
        elif k == Qt.Key_End:
            self.index = len(self.pixmaps)
            self._apply()
        elif k == Qt.Key_F5:
            self.close()
        else:
            super().keyPressEvent(ev)

    def mouseMoveEvent(self, ev):
        self.badge.show()
        self._hide_badge.start(1800)
        super().mouseMoveEvent(ev)

    def closeEvent(self, ev):
        ev.accept()
        self.closed.emit()



def slide_path(i):
    return res_path("assets", "slides", "slide-%d.png" % i)


BUNDLED_DIR = None


def bundled_dir():
    return res_path("assets", "slides")


def bundled_deck_version():
    return slide_pack.bundled_deck_version(bundled_dir())


def bundled_pdf():
    return res_path("assets", "deck", "official.pdf")


def bundled_slide_count():
    try:
        with open(os.path.join(bundled_dir(), "deck.json"), encoding="utf-8") as f:
            return int(json.load(f).get("slide_count") or SLIDE_COUNT)
    except Exception:
        return SLIDE_COUNT





def downloads_dir():
    home = os.path.expanduser("~")
    for key in ("USERPROFILE", "HOME"):
        if os.environ.get(key):
            home = os.environ[key]
            break
    d = os.path.join(home, "Downloads")
    return d if os.path.isdir(d) else home


MAX_BOARD_SCENES = None   # 1.6.7: no limit on board scenes (was 30)
CONFIRM_LIST_MAX = 20     # 1.6.7: the ES ADAUGA confirm lists at most 20 scenes, so it fits on screen with many scenes


class BoardView(QWidget):
    """The image board: the current scene shown whole (never cropped) in a rounded frame, with small discreet
    previous/next arrows at the sides and a small "1 / N" pill when there is more than one scene. Read-only."""
    prev = Signal()
    next = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pm = None
        self.owner = False
        self.pos = (1, 1)
        self.setMinimumSize(360, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        css = ("QPushButton { background: rgba(10,10,12,150); color: %s; border: 1px solid rgba(255,255,255,40);"
               " border-radius: 19px; font-size: 20px; padding: 0; min-width: 38px; max-width: 38px;"
               " min-height: 38px; max-height: 38px; }"
               "QPushButton:hover { background: rgba(245,168,4,190); color: #000000; border-color: %s; }" % (TXT, ACC))
        self.btn_prev = QPushButton("\u2039", self)
        self.btn_next = QPushButton("\u203a", self)
        for bt, sig, tip in ((self.btn_prev, self.prev, "Previous scene (Left)"), (self.btn_next, self.next, "Next scene (Right)")):
            bt.setStyleSheet(css)
            bt.setCursor(Qt.PointingHandCursor)
            bt.setToolTip(tip)
            bt.setFocusPolicy(Qt.NoFocus)
            bt.clicked.connect(sig.emit)
            bt.hide()
        self.badge = QLabel("", self)
        self.badge.setStyleSheet("QLabel { background: rgba(10,10,12,150); color: %s; border-radius: 11px;"
                                 " padding: 2px 10px; font-size: 12px; font-weight: 700; }" % TXT)
        self.badge.hide()

    def set_picture(self, path):
        pm = QPixmap(path) if path else QPixmap()
        self.pm = pm if not pm.isNull() else None
        self.update()

    def set_owner(self, on):
        self.owner = bool(on)
        self.update()

    def set_position(self, i, n):
        self.pos = (i, n)
        many = n > 1
        self.btn_prev.setVisible(many)
        self.btn_next.setVisible(many)
        self.badge.setVisible(many)
        self.badge.setText("%d / %d" % (i, n))
        self.badge.adjustSize()
        self._place()

    def _place(self):
        y = (self.height() - self.btn_prev.height()) // 2
        self.btn_prev.move(14, y)
        self.btn_next.move(self.width() - self.btn_next.width() - 14, y)
        self.badge.move((self.width() - self.badge.width()) // 2, self.height() - self.badge.height() - 14)
        self.btn_prev.raise_()
        self.btn_next.raise_()
        self.badge.raise_()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place()

    def paintEvent(self, ev):
        from PySide6.QtGui import QPainterPath
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        p.fillPath(path, QColor(PANEL))
        if self.pm is not None:
            inner = r.adjusted(8, 8, -8, -8)
            sc = self.pm.scaled(inner.size() * self.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            sc.setDevicePixelRatio(self.devicePixelRatioF())
            w, h = sc.width() / self.devicePixelRatioF(), sc.height() / self.devicePixelRatioF()
            x, y = inner.x() + (inner.width() - w) / 2, inner.y() + (inner.height() - h) / 2
            clip = QPainterPath()
            clip.addRoundedRect(x, y, w, h, 10, 10)
            p.setClipPath(clip)
            p.drawPixmap(int(x), int(y), sc)
            p.setClipping(False)
        else:
            p.setPen(QColor(MUT))
            f = p.font()
            f.setPointSize(11)
            p.setFont(f)
            msg = ("No scenes yet. Use + ADD SCENE below to add a picture from your Downloads"
                   if self.owner else "Nothing on the board yet")
            p.drawText(r, Qt.AlignCenter, msg)
        p.setClipping(False)
        p.setPen(QPen(QColor(BORDER), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()


class SceneThumb(QLabel):
    """One small scene thumbnail in the owner's strip; click to show that scene."""
    picked = Signal(int)

    def __init__(self, i, path, current, parent=None):
        super().__init__(parent)
        self.i = i
        self.setFixedSize(84, 50)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)
        pm = QPixmap(path)
        if not pm.isNull():
            self.setPixmap(round_pixmap(pm.scaled(80, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation), 6))
        self.setStyleSheet("QLabel { border: 2px solid %s; border-radius: 8px; background: %s; }"
                           % (ACC if current else BORDER, PANEL))
        self.setToolTip("Scene %d" % (i + 1))

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.picked.emit(self.i)


class HomePage(QWidget):
    """Home screen: the EX badge, the title, the image board (scenes) and the copyright line. Players get only small
    arrows on the board. The owner also gets a scene strip and small scene controls."""
    add_scene = Signal()
    replace_scene = Signal()
    delete_scene = Signal()
    move_left = Signal()
    move_right = Signal()
    publish = Signal()
    scene_picked = Signal(int)
    fullscreen = Signal()
    prev_scene = Signal()
    next_scene = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("home")
        self.owner = False
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 82, 40, 18)      # room for the EX badge + wordmark row above the title
        v.setSpacing(0)
        kicker = QLabel("EX PRESENTS")
        kicker.setObjectName("kicker")
        kicker.setAlignment(Qt.AlignCenter)
        v.addWidget(kicker)
        v.addSpacing(6)
        hero = QLabel(APP)
        hero.setObjectName("hero")
        hero.setAlignment(Qt.AlignCenter)
        v.addWidget(hero)
        v.addSpacing(18)
        self.board = BoardView()
        self.board.prev.connect(self.prev_scene.emit)
        self.board.next.connect(self.next_scene.emit)
        v.addWidget(self.board, 1)
        v.addSpacing(8)
        self.caption = QLabel("")
        self.caption.setObjectName("muted")
        self.caption.setAlignment(Qt.AlignCenter)
        v.addWidget(self.caption)
        # fullscreen button for everyone, in the gold accent style
        v.addSpacing(8)
        fs_row = QHBoxLayout()
        fs_row.addStretch(1)
        self.btn_fullscreen = QPushButton(APP + " FULLSCREEN MODE")
        self.btn_fullscreen.setObjectName("accent")
        self.btn_fullscreen.setCursor(Qt.PointingHandCursor)
        self.btn_fullscreen.setToolTip("Show the board scenes fullscreen (Esc to leave)")
        self.btn_fullscreen.clicked.connect(self.fullscreen.emit)
        SoftGlow(self.btn_fullscreen, ACC, 10, 26, 100)
        fs_row.addWidget(self.btn_fullscreen)
        fs_row.addStretch(1)
        v.addLayout(fs_row)
        # owner-only scene editor: thumbnail strip + small controls
        self.editor = QWidget()
        ev = QVBoxLayout(self.editor)
        ev.setContentsMargins(0, 6, 0, 0)
        ev.setSpacing(6)
        # the strip scrolls horizontally, so up to 30 thumbnails keep a readable size
        self.strip_area = QScrollArea()
        self.strip_area.setObjectName("scenestrip")
        self.strip_area.setWidgetResizable(True)
        self.strip_area.setFrameShape(QFrame.NoFrame)
        self.strip_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.strip_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip_area.setFixedHeight(62)
        self.strip_area.setStyleSheet("QScrollArea#scenestrip, QScrollArea#scenestrip > QWidget > QWidget { background: transparent; }"
                                      "QScrollBar:horizontal { height: 8px; background: transparent; margin: 0; }"
                                      "QScrollBar::handle:horizontal { background: %s; border-radius: 4px; min-width: 40px; }"
                                      "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }"
                                      "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }" % BORDER)
        inner = QWidget()
        strip = QHBoxLayout(inner)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(8)
        strip.addStretch(1)
        self.strip = strip
        self.thumbs = []
        strip.addStretch(1)
        self.strip_area.setWidget(inner)
        ev.addWidget(self.strip_area)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.btn_add = QPushButton("+ ADD SCENE")
        self.btn_add.setToolTip("Add a scene with a picture from your Downloads")
        self.btn_replace = QPushButton("Replace")
        self.btn_replace.setToolTip("Replace the picture of the scene shown")
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Delete the scene shown")
        self.btn_ml = QPushButton("\u25c0 Move")
        self.btn_ml.setToolTip("Move the scene shown one place to the left")
        self.btn_mr = QPushButton("Move \u25b6")
        self.btn_mr.setToolTip("Move the scene shown one place to the right")
        self.btn_publish = QPushButton("ES ADAUGA")           # lives inside the popup of btn_dev, not in the row
        self.btn_publish.setObjectName("accent")
        self.btn_publish.setCursor(Qt.PointingHandCursor)
        self.btn_publish.setToolTip("Publish all scenes for players and HYPERION DIGITAL EX")
        self.btn_publish.clicked.connect(self.publish.emit)
        self.btn_publish.clicked.connect(lambda: self.dev_popup.hide())
        self.dev_popup = QFrame(self, Qt.Popup)
        self.dev_popup.setObjectName("devpopup")
        self.dev_popup.setStyleSheet("QFrame#devpopup { background: %s; border: 1px solid %s; border-radius: 14px; }" % (PANEL, BORDER))
        dp = QHBoxLayout(self.dev_popup)
        dp.setContentsMargins(8, 8, 8, 8)
        dp.setSpacing(8)
        self.btn_replace.setObjectName("flat")
        self.btn_replace.setCursor(Qt.PointingHandCursor)
        self.btn_replace.clicked.connect(self.replace_scene.emit)
        self.btn_replace.clicked.connect(lambda: self.dev_popup.hide())
        dp.addWidget(self.btn_replace)                # Replace sits next to Delete and ES ADAUGA, hidden behind EX DEV ONLY CONTROLS
        self.btn_delete.setObjectName("flat")
        self.btn_delete.setCursor(Qt.PointingHandCursor)
        self.btn_delete.clicked.connect(self.delete_scene.emit)
        self.btn_delete.clicked.connect(lambda: self.dev_popup.hide())
        dp.addWidget(self.btn_delete)                 # Delete sits next to ES ADAUGA, hidden behind EX DEV ONLY CONTROLS
        dp.addWidget(self.btn_publish)
        self.btn_dev = QPushButton("EX DEV ONLY CONTROLS")   # sits where the publish button was; reveals ES ADAUGA
        self.btn_dev.setObjectName("flat")
        self.btn_dev.setCursor(Qt.PointingHandCursor)
        self.btn_dev.setToolTip("Show Replace, Delete and ES ADAUGA")
        self.btn_dev.clicked.connect(self.toggle_dev_popup)
        for bt, sig in ((self.btn_add, self.add_scene),
                        (self.btn_ml, self.move_left),
                        (self.btn_mr, self.move_right), (self.btn_dev, None)):
            if bt.objectName() != "accent":
                bt.setObjectName("flat")
            bt.setCursor(Qt.PointingHandCursor)
            if sig is not None:
                bt.clicked.connect(sig.emit)
            row.addWidget(bt)

        self.lbl_max = QLabel("")                  # 1.6.7: plain scene count ("12 scenes"), no "30 max"
        self.lbl_max.setObjectName("muted")
        row.addWidget(self.lbl_max)
        row.addStretch(1)
        ev.addLayout(row)
        self.editor.hide()
        v.addWidget(self.editor)
        v.addSpacing(8)
        foot = QLabel(COPYRIGHT)
        foot.setObjectName("foot")
        foot.setAlignment(Qt.AlignCenter)
        v.addWidget(foot)
        # EX logo badge, top left: rounded square, original colours and aspect ratio
        self.ex_badge = QLabel(self)
        self.ex_badge.setObjectName("exbadge")
        self.ex_badge.setFixedSize(56, 56)
        self.ex_badge.setPixmap(round_pixmap(
            QPixmap(res_path("assets", "ex_logo.png")).scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation), 14))
        self.ex_badge.move(20, 16)
        self.ex_badge.raise_()
        # red "Emblade Starheart™" wordmark right beside the EX badge: badge height, original aspect ratio, unaltered
        self.wordmark = QLabel(self)
        self.wordmark.setObjectName("wordmark")
        self.wordmark.setStyleSheet("QLabel#wordmark { background: transparent; }")
        wm = QPixmap(res_path("assets", "emblade_wordmark_red.png"))
        wm_h = 56
        wm_w = max(1, round(wm.width() * wm_h / max(1, wm.height())))
        self.wordmark.setFixedSize(wm_w, wm_h)
        self.wordmark.setPixmap(wm.scaled(int(wm_w * self.devicePixelRatioF()), int(wm_h * self.devicePixelRatioF()),
                                          Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.wordmark.pixmap().setDevicePixelRatio(self.devicePixelRatioF())
        self.wordmark.move(20 + 56 + 14, 16)
        self.wordmark.raise_()

    def toggle_dev_popup(self):
        if self.dev_popup.isVisible():
            self.dev_popup.hide()
            return
        self.dev_popup.adjustSize()
        g = self.btn_dev.mapToGlobal(self.btn_dev.rect().topLeft())
        x = g.x() + (self.btn_dev.width() - self.dev_popup.width()) // 2
        self.dev_popup.move(x, g.y() - self.dev_popup.height() - 6)
        self.dev_popup.show()

    def set_owner(self, on):
        self.owner = bool(on)
        self.board.set_owner(on)
        self.editor.setVisible(self.owner)

    def set_scenes(self, paths, index, updated="", dirty=False):
        """Show scene `index` (0-based) of `paths`."""
        n = len(paths)
        index = max(0, min(index, n - 1)) if n else 0
        self.board.set_picture(paths[index] if n else None)
        self.board.set_position(index + 1, n)
        txt = ("Posted %s" % updated) if (n and updated) else ""
        if self.owner:
            txt = "Scene %d of %d%s" % (index + 1, n, "  \u00b7  not published yet" if dirty else "") if n else ""
        self.caption.setText(txt)
        if self.owner:
            self._fill_strip(paths, index)
            self.btn_add.setVisible(True)                  # 1.6.7: always shown, no scene limit
            self.lbl_max.setText("%d scene%s" % (n, "" if n == 1 else "s"))
            self.lbl_max.setVisible(n > 0)
            self.btn_replace.setEnabled(n > 0)
            self.btn_delete.setEnabled(n > 0)
            self.btn_ml.setEnabled(index > 0)
            self.btn_mr.setEnabled(n > 0 and index < n - 1)
            self.btn_publish.setEnabled(dirty)
            if not dirty:
                self.dev_popup.hide()

    def _fill_strip(self, paths, index):
        while self.strip.count():                 # clear everything, stretches included (no leftovers)
            it = self.strip.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        self.strip.addStretch(1)
        self.thumbs = []
        for i, p in enumerate(paths):
            t = SceneThumb(i, p, i == index, self.strip_area.widget())
            t.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            t.picked.connect(self.scene_picked.emit)
            self.strip.addWidget(t)
            self.thumbs.append(t)
        self.strip.addStretch(1)
        inner = self.strip.parentWidget()
        n_t = len(self.thumbs)
        inner.setMinimumWidth(n_t * 84 + max(0, n_t - 1) * self.strip.spacing() + 4)   # keeps full-size thumbnails; the strip scrolls
        if self.thumbs and 0 <= index < len(self.thumbs):
            QTimer.singleShot(0, lambda t=self.thumbs[index]: self.strip_area.ensureWidgetVisible(t, 24, 0))


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.setWindowIcon(load_app_icon())
        self.resize(1280, 800)
        self.setMinimumSize(960, 600)
        self.index = 1
        self.present_win = None
        self.pixmaps = []
        self._external_path = None
        self._updated = False
        self._owner = None
        self._media_ok = False
        self._ready_thread = None
        self._ready_res = None
        self._ready_at = 0
        self._load_bundled_pixmaps()

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        top = QWidget()
        top.setObjectName("topbar")
        th = QHBoxLayout(top)
        th.setContentsMargins(12, 8, 12, 8)
        th.setSpacing(10)
        emblem = QLabel()
        epm = QPixmap(res_path("assets", "emblem.png"))
        emblem.setPixmap(epm.scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        th.addWidget(emblem)
        title = QLabel(APP)
        title.setObjectName("apptitle")
        th.addWidget(title)
        ver = QLabel("v" + APP_VERSION)
        ver.setObjectName("muted")
        th.addWidget(ver)
        th.addStretch(1)
        self.btn_home = QPushButton("Home")
        self.btn_home.setObjectName("flat")
        self.btn_home.clicked.connect(self.show_home)
        th.addWidget(self.btn_home)
        b_upd = QPushButton("Check for updates")
        b_upd.setObjectName("flat")
        b_upd.clicked.connect(self.update_game)
        th.addWidget(b_upd)
        b_ab = QPushButton("About")
        b_ab.setObjectName("flat")
        b_ab.clicked.connect(self.about)
        th.addWidget(b_ab)
        v.addWidget(top)
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("hline")
        v.addWidget(line)

        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)

        self.home = HomePage()
        h = self.home                                               # scene board
        h.prev_scene.connect(lambda: self.scene_step(-1))
        h.next_scene.connect(lambda: self.scene_step(1))
        h.add_scene.connect(self.add_scene)                         # the rest are owner-only controls
        h.replace_scene.connect(self.replace_scene)
        h.delete_scene.connect(self.delete_scene)
        h.move_left.connect(lambda: self.move_scene(-1))
        h.move_right.connect(lambda: self.move_scene(1))
        h.publish.connect(self.publish_scenes)
        h.scene_picked.connect(self.pick_scene)
        h.fullscreen.connect(self.fullscreen_board)
        self.board_present_win = None
        self.scene_i = 0
        self.pub_scenes = []          # published scenes shown to players (and to the owner when there is no draft)
        self.pub_updated = ""
        self.pub_version = 0
        self.draft = None             # owner: [(path, source name)] being edited, None = show the published scenes
        self.draft_dirty = False
        self.stack.addWidget(self.home)

        viewer = QWidget()
        vv = QVBoxLayout(viewer)
        vv.setContentsMargins(0, 0, 0, 0)
        vv.setSpacing(0)
        self.stage = SlideStage()
        self.stage.clicked.connect(self.next_slide)
        vv.addWidget(self.stage, 1)

        bar = QWidget()
        bar.setObjectName("bar")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(16, 10, 16, 10)
        bh.setSpacing(10)
        self.btn_prev = QPushButton("\u25c0")
        self.btn_prev.setObjectName("navbtn")
        self.btn_prev.setToolTip("Previous slide (Left)")
        self.btn_prev.clicked.connect(self.prev_slide)
        bh.addWidget(self.btn_prev)
        self.counter = QLabel()
        self.counter.setObjectName("counter")
        self.counter.setAlignment(Qt.AlignCenter)
        self.counter.setMinimumWidth(80)
        bh.addWidget(self.counter)
        self.btn_next = QPushButton("\u25b6")
        self.btn_next.setObjectName("navbtn")
        self.btn_next.setToolTip("Next slide (Right)")
        self.btn_next.clicked.connect(self.next_slide)
        bh.addWidget(self.btn_next)
        bh.addSpacing(12)
        b_pres = QPushButton("Present")
        b_pres.setObjectName("accent")
        b_pres.setToolTip("Fullscreen present mode (F5)")
        b_pres.clicked.connect(self.start_present)
        SoftGlow(b_pres, ACC, 10, 26, 100)
        bh.addWidget(b_pres)
        bh.addStretch(1)
        b_open_file = QPushButton("UPDATE GAME")
        b_open_file.setObjectName("flat")
        b_open_file.setToolTip("Check for a new version and install it")
        b_open_file.setIcon(update_game_icon())
        b_open_file.setIconSize(QSize(16, 16))
        b_open_file.clicked.connect(self.update_game)
        SoftGlow(b_open_file, ACC, 2, 18, 80, alpha_rest=0)
        bh.addWidget(b_open_file)
        vv.addWidget(bar)

        self.thumbs = ThumbBar(self.pixmaps)
        self.thumbs.jumped.connect(self.goto_slide)
        vv.addWidget(self.thumbs)
        self.stack.addWidget(viewer)

        self._build_menus()
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage(COPYRIGHT)

        QShortcut(QKeySequence(Qt.Key_Right), self, self.next_slide)
        QShortcut(QKeySequence(Qt.Key_Left), self, self.prev_slide)
        QShortcut(QKeySequence(Qt.Key_Space), self, self.next_slide)
        QShortcut(QKeySequence(Qt.Key_PageDown), self, self.next_slide)
        QShortcut(QKeySequence(Qt.Key_PageUp), self, self.prev_slide)
        QShortcut(QKeySequence(Qt.Key_Home), self, lambda: self.goto_slide(1))
        QShortcut(QKeySequence(Qt.Key_End), self, lambda: self.goto_slide(self.slide_count()))
        QShortcut(QKeySequence(Qt.Key_F5), self, self.start_present)
        QShortcut(QKeySequence("Ctrl+O"), self, self.update_game)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self._esc)
        QShortcut(QKeySequence(Qt.Key_Return), self, self._enter)
        self._board_stamp = -1
        self._board_thread = None
        self._board_at = 0

        self.show_home()
        self._refresh()
        if "--shots" in sys.argv:
            self._board_at = time.time()          # screenshots/tests never touch the network
        try:
            self._refresh_board()
        except Exception:
            pass
        self._owner = None
        if owner_mode is not None and "--shots" not in sys.argv:
            self._owner = owner_mode.start_if_owner()

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("File")
        act_upd = QAction(update_game_icon(), "UPDATE GAME", self)
        act_upd.setShortcut(QKeySequence("Ctrl+O"))
        act_upd.triggered.connect(self.update_game)
        f.addAction(act_upd)
        self.act_board = QAction("Edit board scenes\u2026", self)      # owner PC only
        self.act_board.triggered.connect(self.show_home)
        self.act_board.setVisible(False)
        f.addAction(self.act_board)
        f.addSeparator()
        f.addAction("Exit", self.close)
        v = mb.addMenu("View")
        v.addAction("Home", self.show_home)
        v.addAction("Slides", self.show_slides)
        v.addAction("Present\tF5", self.start_present)
        v.addSeparator()
        v.addAction("Previous slide\tLeft", self.prev_slide)
        v.addAction("Next slide\tRight", self.next_slide)
        h = mb.addMenu("Help")
        h.addAction("UPDATE GAME", self.update_game)
        h.addAction("About", self.about)

    def _esc(self):
        if self.stack.currentIndex() != 0:
            self.show_home()

    def show_home(self):
        self.stack.setCurrentIndex(0)
        self.btn_home.setEnabled(False)
        self.status.showMessage(COPYRIGHT)

    def _enter(self):
        if self.stack.currentIndex() == 0:
            self.start_deck()

    def _set_media_ok(self, on):
        """Owner PC only: the board becomes clickable and File > Post board picture appears."""
        self._media_ok = bool(on)
        self.home.set_owner(on)
        self.act_board.setVisible(bool(on))
        if on:
            self._load_draft()
        self._show_scenes()

    # ---- scene board ---------------------------------------------------------------------------
    def _load_draft(self):
        if owner_mode is None:
            return
        try:
            d = owner_mode.load_board_draft([])
        except Exception:
            d = None
        self.draft = d

    def _owner_editing(self):
        return bool(getattr(self, "_media_ok", False)) and self.draft is not None

    def _scene_paths(self):
        if self._owner_editing():
            return [p for p, _s in self.draft]
        return list(self.pub_scenes)

    def _show_scenes(self):
        paths = self._scene_paths()
        self.scene_i = max(0, min(self.scene_i, len(paths) - 1)) if paths else 0
        dirty = self._owner_editing() and (self.draft_dirty or self._draft_differs())
        self.home.set_scenes(paths, self.scene_i, self.pub_updated if not self._owner_editing() else "", dirty)

    def _draft_differs(self):
        """True when the draft scenes are not the published scenes (compared as the published JPEGs would be)."""
        try:
            a = [board.sha256_bytes(board.encode_jpeg(p, board.MAX_SIDE)[0]) for p, _s in self.draft]
            b = [board.sha256_bytes(open(p, "rb").read()) for p in self.pub_scenes]
            return a != b
        except Exception:
            return True

    def _save_draft(self):
        try:
            saved = owner_mode.save_board_draft(self.draft)
            if saved is not None:
                self.draft = saved
        except Exception:
            pass

    def _start_draft(self):
        """Owner: begin editing from the published scenes (copied) when there is no draft yet."""
        if self.draft is None:
            self.draft = [(p, os.path.basename(p)) for p in self.pub_scenes]

    def scene_step(self, d):
        n = len(self._scene_paths())
        if n > 1:
            self.scene_i = (self.scene_i + d) % n
            self._show_scenes()

    def pick_scene(self, i):
        self.scene_i = i
        self._show_scenes()

    def _choose_picture(self, title):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, title, downloads_dir(),
                                              "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;All files (*.*)")
        if not path:
            return None
        try:
            owner_mode.check_image(path)
        except Exception as e:
            notify(self, "That file can't be used: %s" % e, warn=True)
            return None
        return path

    def _owner_can_edit(self):
        return bool(getattr(self, "_media_ok", False)) and owner_mode is not None

    def add_scene(self):
        if not self._owner_can_edit():
            return
        self._start_draft()
        path = self._choose_picture("Add a scene: choose a picture")
        if not path:
            return
        self.draft.append((path, os.path.basename(path)))
        self.scene_i = len(self.draft) - 1
        self.draft_dirty = True
        self._save_draft()
        self._show_scenes()

    def replace_scene(self):
        if not self._owner_can_edit():
            return
        self._start_draft()
        if not self.draft:
            return
        path = self._choose_picture("Replace scene %d: choose a picture" % (self.scene_i + 1))
        if not path:
            return
        self.draft[self.scene_i] = (path, os.path.basename(path))
        self.draft_dirty = True
        self._save_draft()
        self._show_scenes()

    def delete_scene(self):
        if not self._owner_can_edit():
            return
        self._start_draft()
        if not self.draft:
            return
        if not ask_box(self, "Delete scene %d?\n\nNothing changes for players until you publish." % (self.scene_i + 1),
                       "Delete", "Cancel"):
            return
        del self.draft[self.scene_i]
        self.scene_i = max(0, min(self.scene_i, len(self.draft) - 1))
        self.draft_dirty = True
        self._save_draft()
        self._show_scenes()

    def move_scene(self, d):
        if not self._owner_can_edit():
            return
        self._start_draft()
        j = self.scene_i + d
        if not self.draft or not (0 <= j < len(self.draft)):
            return
        self.draft[self.scene_i], self.draft[j] = self.draft[j], self.draft[self.scene_i]
        self.scene_i = j
        self.draft_dirty = True
        self._save_draft()
        self._show_scenes()

    def publish_scenes(self):
        """Owner: publish the whole scene set in one go, after one confirm. The worker does the upload."""
        if not self._owner_can_edit() or not self._owner_editing() or not self.draft:
            if self._owner_can_edit() and self._owner_editing() and not self.draft:
                notify(self, "Add at least one scene before publishing.")
            return
        n = len(self.draft)
        if not ask_box(self, "ES ADAUGA: publish %d scene%s on the Emblade Starheart\u2122 board?\n\n%s\n\n"
                       "Everyone with the game or HYPERION DIGITAL EX will see them." % (
                           n, "" if n == 1 else "s", "\n".join(["%d. %s" % (i, s) for i, (_p, s) in enumerate(self.draft, 1)][:CONFIRM_LIST_MAX]
                                  + (["\u2026 and %d more" % (n - CONFIRM_LIST_MAX)] if n > CONFIRM_LIST_MAX else []))),
                       "ES ADAUGA", "Cancel"):
            return
        try:
            jid = owner_mode.submit_board_scenes([p for p, _s in self.draft])
        except Exception as e:
            notify(self, "Could not queue the scenes: %s" % e, warn=True)
            return
        dlg = AppDialog(self, "Publishing the scenes\u2026")
        dlg.show()
        res = None
        t0 = time.time()
        while time.time() - t0 < 900:
            st = owner_mode.job_status(jid)
            dlg.progress(st["pct"], 100, st["msg"] or None)
            if st["done"]:
                res = st
                break
            time.sleep(0.4)
        dlg.close()
        if res is not None and res["ok"]:
            self.draft_dirty = False
        self._board_stamp = -1
        self._refresh_board()
        if res is None:
            notify(self, "Still publishing in the background. The board updates when it is done.")
        else:
            notify(self, res["msg"] or ("Published." if res["ok"] else "Publishing failed."), warn=not res["ok"])

    def _refresh_board(self):
        """Show the cached board picture; fetch a newer one from GitHub in the background (every 10 minutes)."""
        st = board.stamp()
        if st != self._board_stamp:
            self._board_stamp = st
            paths, ver, upd = board.cached_scenes()
            self.pub_scenes, self.pub_version, self.pub_updated = paths, ver, upd
            self._show_scenes()
        t = self._board_thread
        if t is not None and not t.is_alive():
            self._board_thread = None
        if self._board_thread is None and time.time() - self._board_at > 600:
            self._board_at = time.time()
            self._board_thread = threading.Thread(target=self._board_sync, daemon=True)
            self._board_thread.start()

    @staticmethod
    def _board_sync():
        try:
            board.sync(USER_AGENT)
        except Exception:
            pass          # offline or nothing posted yet: the cached picture (or the empty board) stays

    def _poll_owner_ready(self):
        """Owner PC only: show the media button once owner.json exists AND gh is signed in as the publisher."""
        if owner_mode is None or getattr(self, "_owner", None) is None:
            return
        t = getattr(self, "_ready_thread", None)
        res = getattr(self, "_ready_res", None)
        if t is not None and not t.is_alive():
            self._ready_thread = None
            if res and res[0] != getattr(self, "_media_ok", False):
                self._set_media_ok(res[0])
            self._ready_at = time.time()
        if self._ready_thread is None and time.time() - getattr(self, "_ready_at", 0) > (30 if not getattr(self, "_media_ok", False) else 180):
            self._ready_res = [False]

            def chk(r=self._ready_res):
                r[0] = owner_mode.publisher_ready()
            self._ready_thread = threading.Thread(target=chk, daemon=True)
            self._ready_thread.start()

    def show_slides(self):
        self.stack.setCurrentIndex(1)
        self.btn_home.setEnabled(True)
        self._refresh()

    def start_deck(self):
        # The home button always plays the current game slides (an update if one is installed).
        self.index = 1
        self.show_slides()

    def slide_count(self):
        return max(1, len(self.pixmaps))

    def _source_label(self):
        src = getattr(self, "_source", None)
        return DECK_NAME + ("  \u00b7  live deck" if src and src.get("kind") == "live" else "")

    def _apply_title(self):
        self.setWindowTitle(APP)

    def _pixmaps_from_paths(self, paths):
        out = []
        for path in paths:
            pm = QPixmap(path)
            if pm.isNull():
                pm = QPixmap(1280, 720)
                pm.fill(QColor(0, 0, 0))
            out.append(pm)
        return out

    # ---- the deck is a PDF, drawn live ---------------------------------------------------------
    def _choose_source(self):
        """Newest deck document: the owner's live PDF (owner PC), else the newest verified official PDF,
        else the PDF bundled in the app. Returns {kind, pdf, sha, version}."""
        if owner_mode is not None and getattr(self, "_owner", None) is not None:
            try:
                live = owner_mode.read_live()
                if live:
                    return {"kind": "live", "pdf": live["pdf"], "sha": live["sha256"], "version": 0}
            except Exception:
                pass
        pdf, ver, kind = slide_pack.best_pdf(bundled_pdf(), bundled_deck_version())
        if not os.path.isfile(pdf):
            return None
        return {"kind": kind, "pdf": pdf, "sha": deck_pdf.sha256_file(pdf), "version": ver}

    def _load_bundled_pixmaps(self):
        """Startup: show the bundled slide images straight away, then render the newest deck PDF."""
        n = bundled_slide_count()
        paths = [os.path.join(bundled_dir(), "slide-%d.png" % i) for i in range(1, n + 1)]
        self.pixmaps = self._pixmaps_from_paths(paths)
        self.deck_version = bundled_deck_version()
        self._updated = False
        self._external_path = None
        self._shown_sha = None
        self._source = None
        self._render = None
        self._render_src = None
        self._live_stamp = None
        if not hasattr(self, "_pack_timer"):
            self._pack_timer = QTimer(self)
            self._pack_timer.setInterval(2000)
            self._pack_timer.timeout.connect(self._check_new_pack)
            self._pack_timer.start()
        self._start_deck_load()

    def _start_deck_load(self):
        """Show the newest deck: from the page cache at once, else render it on a background thread."""
        try:
            src = self._choose_source()
        except Exception:
            src = None
        if not src or src["sha"] == self._shown_sha:
            return
        pages = deck_pdf.cached_pages(src["sha"])
        if pages:
            self._apply_pages(pages, src)
            return
        if self._render is not None and self._render_src and self._render_src["sha"] == src["sha"]:
            return
        self._render_src = src
        self._render = deck_pdf.BackgroundRender(src["pdf"], src["sha"])
        self._render.start()
        try:
            if self.stack.currentIndex() == 1:
                self.status.showMessage("Preparing slides from the deck\u2026  \u00b7  " + COPYRIGHT, 8000)
        except Exception:
            pass          # window not built yet (startup)

    def _apply_pages(self, paths, src):
        keep = getattr(self, "index", 1)
        first = self._shown_sha is None
        self.pixmaps = self._pixmaps_from_paths(paths)
        self._shown_sha = src["sha"]
        self._source = src
        self.deck_version = src.get("version") or self.deck_version
        self.index = max(1, min(keep, self.slide_count()))
        if hasattr(self, "thumbs"):
            self._rebuild_thumbs()
            if self.present_win is not None:
                self.present_win.set_pixmaps(self.pixmaps, self.index)
            self._refresh()
            if not first:
                self.status.showMessage("Deck updated: %d slides  \u00b7  %s" % (self.slide_count(), COPYRIGHT), 8000)

    def _owner_status(self):
        """Owner PC only: show what the background publisher is doing. Does nothing for players."""
        try:
            if owner_mode is not None and getattr(self, "_owner", None) is not None:
                msgs = owner_mode.drain_messages()
                if msgs:
                    self.status.showMessage(msgs[-1] + "  \u00b7  " + COPYRIGHT, 20000)
        except Exception:
            pass

    def _check_new_pack(self):
        self._owner_status()
        try:
            self._poll_owner_ready()
        except Exception:
            pass
        try:
            self._refresh_board()
        except Exception:
            pass
        try:
            r = self._render
            if r is not None and r.done.is_set():
                self._render = None
                src = self._render_src
                if r.error:
                    self.status.showMessage("Could not draw the deck: %s" % r.error[:120], 15000)
                    self._failed_sha = src["sha"]
                else:
                    pages = deck_pdf.cached_pages(src["sha"])
                    if pages:
                        self._apply_pages(pages, src)
            if self._render is None:
                src = self._choose_source()
                if src and src["sha"] != self._shown_sha and src["sha"] != getattr(self, "_failed_sha", None):
                    self._start_deck_load()
        except Exception:
            pass

    def reload_slides(self):
        """Re-check which deck PDF is newest and show it (renders in the background if needed)."""
        self._failed_sha = None
        self._start_deck_load()

    def sync_slides_with_dialog(self):
        """Check the official manifest and download a newer deck PDF. Returns ('updated'|'current'|'error', v)."""
        return self._busy("Checking for a new deck\u2026",
                          lambda progress: slide_pack.sync_pdf(USER_AGENT, self.deck_version, progress=progress))

    def _rebuild_thumbs(self):
        self.thumbs.rebuild(self.pixmaps)

    def _busy(self, message, fn):
        dlg = AppDialog(self, message)
        dlg.show()
        QApplication.processEvents()
        try:
            return fn(dlg.progress)
        finally:
            dlg.close()
            dlg.deleteLater()
            QApplication.processEvents()

    def update_game(self):
        # 1) official slide pack
        self.status.showMessage("Checking for updates\u2026")
        sst, _sv = self.sync_slides_with_dialog()
        slides_updated = sst == "updated"
        if slides_updated:
            try:
                src = self._choose_source()
                if src and src["sha"] != self._shown_sha:
                    pages = self._busy("Preparing the new slides\u2026",
                                       lambda progress: deck_pdf.ensure_pages(src["pdf"], src["sha"], progress))
                    if pages:
                        self._apply_pages(pages, src)
            except Exception as e:
                notify(self, "Could not draw the new deck.\n%s" % e, warn=True)
        # 2) app update (latest.json)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        st, data = check_update_sync(timeout=12)
        QApplication.restoreOverrideCursor()
        remote = str((data or {}).get("version") or "") if st == "ok" else ""
        app_newer = bool(remote) and vtuple(remote) > vtuple(APP_VERSION)
        if app_newer:
            if slides_updated:
                notify(self, "Emblade Starheart\u2122 slides updated")
            offer_update(data, parent=self, ask=False)
        elif slides_updated:
            notify(self, "Emblade Starheart\u2122 slides updated")
        elif st != "ok" and sst == "error":
            notify(self, "Could not check for updates.\n%s" % data, warn=True)
        else:
            notify(self, "Emblade Starheart\u2122 is up to date")
        self.status.showMessage(COPYRIGHT)

    def goto_slide(self, n):
        n = max(1, min(self.slide_count(), int(n)))
        self.index = n
        if self.stack.currentIndex() != 1:
            self.show_slides()
        else:
            self._refresh()

    def next_slide(self):
        if self.stack.currentIndex() == 0:
            if self._scene_count() > 1:
                self.scene_step(1)     # Right flips through the board scenes
            else:
                self.start_deck()      # one scene (or none): Right opens the slides, as in 1.6.0
            return
        if self.stack.currentIndex() == 1 and self.index < self.slide_count():
            self.index += 1
            self._refresh()

    def _scene_count(self):
        try:
            return len(self._scene_paths())
        except Exception:
            return 0

    def prev_slide(self):
        if self.stack.currentIndex() == 0:
            self.scene_step(-1)        # Left flips back through the board scenes
            return
        if self.stack.currentIndex() == 1 and self.index > 1:
            self.index -= 1
            self._refresh()

    def _refresh(self):
        if not self.pixmaps:
            return
        self.index = max(1, min(self.slide_count(), int(self.index)))
        self.stage.set_pixmap(self.pixmaps[self.index - 1])
        self.counter.setText("%d / %d" % (self.index, self.slide_count()))
        self.thumbs.set_current(self.index)
        self.btn_prev.setEnabled(self.index > 1)
        self.btn_next.setEnabled(self.index < self.slide_count())
        self._apply_title()
        if self.stack.currentIndex() == 1:
            self.status.showMessage(
                "Slide %d of %d  \u00b7  %s  \u00b7  %s"
                % (self.index, self.slide_count(), self._source_label(), COPYRIGHT)
            )

    def fullscreen_board(self):
        """Home button: the board scenes fullscreen (AOC-style present window). With no scenes, the slides go fullscreen."""
        paths = self._scene_paths()
        pix = [QPixmap(p) for p in paths]
        pix = [p for p in pix if not p.isNull()]
        if not pix:
            self.index = 1
            self.start_present()
            return
        if self.board_present_win is not None:
            self.board_present_win.close()
        win = PresentWindow(pix, self.scene_i + 1, self)
        win.setWindowTitle(APP + " FULLSCREEN MODE")
        self.board_present_win = win

        def done():
            self.scene_i = max(0, win.index - 1)
            self.board_present_win = None
            self._show_scenes()
            self.activateWindow()

        win.closed.connect(done)
        win.showFullScreen()
        win.activateWindow()

    def start_present(self):
        if self.stack.currentIndex() != 1:
            self.show_slides()
        if self.present_win is not None:
            self.present_win.index = self.index
            self.present_win._apply()
            self.present_win.showFullScreen()
            self.present_win.activateWindow()
            return
        win = PresentWindow(self.pixmaps, self.index, self)
        self.present_win = win

        def done():
            self.index = win.index
            self.present_win = None
            self.show_slides()
            self._refresh()
            self.activateWindow()

        win.closed.connect(done)
        win.showFullScreen()
        win.activateWindow()


    def about(self):
        m = QMessageBox(self)
        m.setWindowTitle("About " + APP)
        m.setWindowIcon(load_app_icon())
        m.setIconPixmap(emblem_pixmap(72))
        m.setText("<b>%s</b> &nbsp; v%s" % (APP, APP_VERSION))
        m.setInformativeText(COPYRIGHT)
        m.exec()

    def check_updates_manual(self):
        self.update_game()

    def closeEvent(self, ev):
        if self.present_win is not None:
            self.present_win.close()
        ev.accept()


def take_shots(app, win, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    win.resize(1280, 800)
    win.show()
    app.processEvents()
    win.show_home()
    app.processEvents()
    time.sleep(0.15)
    app.processEvents()
    # scene board: generated test scenes only (the shipped app has none); player view then owner editor
    from PIL import Image, ImageDraw
    blobs = []
    for k, col in enumerate([(212, 160, 23), (60, 140, 220), (200, 70, 120), (70, 180, 120)], 1):
        im = Image.new("RGB", (1600, 900), (20, 22, 30))
        d = ImageDraw.Draw(im)
        d.ellipse([560, 180, 1040, 660], fill=col)
        d.text((740, 420), "TEST SCENE %d" % k, fill=(0, 0, 0))
        buf = os.path.join(out_dir, "_scene_test.png")
        im.save(buf)
        blobs.append(board.encode_jpeg(buf, board.MAX_SIDE)[0])
        os.remove(buf)
    scenes = [{"file": "scene-%d.jpg" % i, "sha256": board.sha256_bytes(b), "size": len(b), "width": 1600, "height": 900,
               "url": board.ASSET_PREFIX + "1/scene-%d.jpg" % i} for i, b in enumerate(blobs[:3], 1)]
    board.install_scenes(blobs[:3], {"board_version": 1, "updated": "2026-12-11", "image": dict(scenes[0]), "scenes": scenes})
    win._board_stamp = -1
    win._refresh_board()
    win.scene_step(1)
    app.processEvents()
    time.sleep(0.15)
    app.processEvents()
    win.grab().save(os.path.join(out_dir, "emblade_home_player_scene2.png"))
    win.fullscreen_board()
    app.processEvents()
    time.sleep(0.4)
    app.processEvents()
    if win.board_present_win is not None:
        win.board_present_win.grab().save(os.path.join(out_dir, "emblade_fullscreen_board_scene2.png"))
        from PySide6.QtGui import QKeyEvent
        def _key(wdg, k):
            QApplication.sendEvent(wdg, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
            QApplication.sendEvent(wdg, QKeyEvent(QEvent.KeyRelease, k, Qt.NoModifier))
        _key(win.board_present_win, Qt.Key_Right)
        app.processEvents()
        print("FULLSCREEN after Right:", win.board_present_win.index, flush=True)
        _key(win.board_present_win, Qt.Key_Escape)
        app.processEvents()
        time.sleep(0.3)
        app.processEvents()
        print("FULLSCREEN closed:", win.board_present_win is None, "scene_i", win.scene_i, "stack", win.stack.currentIndex(), flush=True)
    win._set_media_ok(True)
    win._start_draft()
    win.scene_i = 0
    win._show_scenes()
    app.processEvents()
    win.grab().save(os.path.join(out_dir, "emblade_home_owner_editor.png"))
    # 60 scenes (1.6.7: no limit): + ADD SCENE stays visible and the scene count shows
    win.draft = [(p, os.path.basename(p)) for p in win._scene_paths()]
    base = list(win.draft)
    while len(win.draft) < 60:
        win.draft.append(base[len(win.draft) % 3])
    win.scene_i = 59
    win._show_scenes()
    app.processEvents()
    win.grab().save(os.path.join(out_dir, "emblade_home_owner_30max.png"))
    win.home.toggle_dev_popup()
    app.processEvents()
    time.sleep(0.2)
    app.processEvents()
    win.grab().save(os.path.join(out_dir, "emblade_home_owner_dev_controls_open.png"))
    win.home.dev_popup.hide()
    win.draft = None
    win._set_media_ok(False)
    app.processEvents()
    win.start_deck()
    win.goto_slide(2)
    app.processEvents()
    time.sleep(0.15)
    app.processEvents()
    win.grab().save(os.path.join(out_dir, "emblade_slide2.png"))
    print("SLIDES", win.slide_count(), win.windowTitle(), win.counter.text())
    # File menu lookalike with the real UPDATE GAME icon (QMenu.popup can hang under Wine).
    mb = win.menuBar()
    panel = QFrame(win)
    panel.setObjectName("menupanel")
    panel.setStyleSheet(
        "QFrame#menupanel { background: %s; color: %s; border: 1px solid %s; border-radius: 10px; }"
        "QLabel { background: transparent; color: %s; font-size: 13px; }"
        "QLabel#acc { color: %s; font-size: 12px; }"
        % (PANEL, TXT, BORDER, TXT, MUT)
    )
    pv = QVBoxLayout(panel)
    pv.setContentsMargins(4, 4, 4, 4)
    pv.setSpacing(0)
    def row(icon, text, shortcut=""):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(10, 5, 14, 5); h.setSpacing(8)
        labi = QLabel(); labi.setFixedSize(16, 16)
        if icon is not None:
            labi.setPixmap(icon.pixmap(16, 16))
        h.addWidget(labi)
        h.addWidget(QLabel(text), 1)
        if shortcut:
            acc = QLabel(shortcut); acc.setObjectName("acc"); h.addWidget(acc)
        pv.addWidget(w)
        return w
    row(update_game_icon(), "UPDATE GAME", "Ctrl+O")
    line = QWidget(); line.setFixedHeight(1); line.setStyleSheet("background:%s;" % BORDER); pv.addWidget(line)
    row(None, "Exit")
    panel.adjustSize()
    panel.move(12, mb.height() + 2)
    panel.raise_()
    panel.show()
    app.processEvents()
    time.sleep(0.2)
    app.processEvents()
    win.grab().save(os.path.join(out_dir, "emblade_menu_update.png"))
    print("MENU", True, flush=True)
    panel.hide()
    # update UI: version offer, download progress, about
    m, _by = _ask_widget(win, "Version 9.9.9 is available (you have %s).\n\nEmblade Starheart\u2122 test notes.\n\nDownload and install it now?" % APP_VERSION,
                         "Update now", "Later")
    m.show()
    app.processEvents()
    time.sleep(0.2)
    app.processEvents()
    m.grab().save(os.path.join(out_dir, "emblade_update_offer.png"))
    m.close()
    dlg = AppDialog(win, "Downloading version 9.9.9\u2026")
    dlg.show()
    dlg.progress(42, 100, "Downloading update\u2026")
    app.processEvents()
    time.sleep(0.2)
    app.processEvents()
    dlg.grab().save(os.path.join(out_dir, "emblade_update_dialog.png"))
    dlg.close()
    ab = QMessageBox(win)
    ab.setWindowTitle("About " + APP)
    ab.setIconPixmap(emblem_pixmap(72))
    ab.setText("<b>%s</b> &nbsp; v%s" % (APP, APP_VERSION))
    ab.setInformativeText(COPYRIGHT)
    ab.show()
    app.processEvents()
    time.sleep(0.2)
    app.processEvents()
    ab.grab().save(os.path.join(out_dir, "emblade_about.png"))
    ab.close()
    app.quit()


def main():
    if "--owner-worker" in sys.argv:      # hidden background publisher on the owner's PC only
        if owner_mode is None:
            return 0
        return owner_mode.run_worker()
    shots = "--shots" in sys.argv
    skip = "--skip-update" in sys.argv
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setOrganizationName("EX Inc.")
    app.setApplicationVersion(APP_VERSION)
    app.setWindowIcon(load_app_icon())
    for f in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"):
        QFontDatabase.addApplicationFont(res_path("assets", "fonts", f))
    QFont.insertSubstitutions("Segoe UI", ["Segoe UI Symbol", "DejaVu Sans"])
    app.setStyleSheet(QSS)

    if not skip:
        run_startup_update_check(app)

    win = Main()
    if shots:
        out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "docs"
        QTimer.singleShot(100, lambda: take_shots(app, win, out))
    else:
        win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
