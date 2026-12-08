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

import slide_pack
import deck_pdf
try:
    import owner_mode          # owner-only auto publish; inert unless this PC has the owner setup
except Exception:
    owner_mode = None
import threading
import time
from urllib.request import Request, urlopen

APP = "Emblade Starheart™"
APP_VERSION = "1.4.1"
# ASCII-only User-Agent: HTTP headers are latin-1, and APP contains ™.
USER_AGENT = "EmbladeStarheart/%s" % APP_VERSION
REPO = "Teobokki/emblade-starheart"
UPDATE_URL = "https://raw.githubusercontent.com/%s/main/latest.json" % REPO
SLIDE_COUNT = 25
DECK_NAME = "Emblade Starheart"

# Dark palette with a soft coral accent from the app icon. Flat, no glow.
BG = "#0C0D10"
PANEL = "#15171B"
CARD = "#1C1F24"
BORDER = "#2B2F36"
TXT = "#F4F4F2"
MUT = "#9DA1A8"
DIM = "#6F737A"
ACC = "#E9A08F"
ACC_DN = "#C47F6F"
ACC_UP = "#F2B7A9"
DANGER = "#C44A3A"

from PySide6.QtCore import Qt, QTimer, QUrl, QSize, QEvent, Signal, QObject, QEventLoop, QThread, QPoint
from PySide6.QtGui import (
    QIcon, QPixmap, QPainter, QAction, QFont, QKeySequence, QColor, QDesktopServices,
    QShortcut, QFontDatabase, QCursor, QPen,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QMessageBox, QStackedWidget, QDialog, QProgressBar, QSizePolicy,
    QFrame, QScrollArea, QStatusBar, QMenuBar, QMenu,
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
    """Flat download-arrow icon in the EX coral accent. No glow."""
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
  background: %s; color: %s; border: 1px solid %s; border-radius: 2px;
  padding: 8px 16px; font-weight: 700; letter-spacing: 1px; outline: none;
}
QPushButton:hover { background: %s; border-color: %s; }
QPushButton:pressed { background: %s; }
QPushButton:disabled { color: %s; border-color: %s; background: %s; }
QPushButton#accent {
  background: %s; color: #111; border: 1px solid %s; padding: 10px 28px;
  font-size: 14px; letter-spacing: 2px;
}
QPushButton#accent:hover { background: %s; }
QPushButton#accent:pressed { background: %s; }
QPushButton#flat {
  background: transparent; color: %s; border: 1px solid %s; padding: 7px 14px;
}
QPushButton#flat:hover { color: %s; border-color: %s; }
QPushButton#navbtn {
  background: %s; color: %s; border: 1px solid %s; min-width: 44px; padding: 8px 14px;
  font-size: 16px;
}
QPushButton#thumb {
  background: transparent; border: 2px solid %s; border-radius: 0; padding: 0;
}
QPushButton#thumb:hover { border-color: %s; }
QPushButton#thumb[current="true"] { border-color: %s; }
QProgressBar { background: %s; border: 0; border-radius: 0; max-height: 3px; min-height: 3px; }
QProgressBar::chunk { background: %s; }
QMenuBar { background: %s; color: %s; border: 0; }
QMenuBar::item { background: transparent; padding: 6px 10px; }
QMenuBar::item:selected { background: %s; }
QMenu { background: %s; color: %s; border: 1px solid %s; }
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
    "#101114",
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
QWidget#home { background: transparent; }
QWidget#home QLabel { background: transparent; }
"""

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
        QMessageBox.warning(parent, APP, "No installer was listed for this update.")
        return False
    remote = str((data or {}).get("version") or "update")
    sha = str((data or {}).get("sha256") or "").strip()
    size = (data or {}).get("size") if isinstance((data or {}).get("size"), int) else 0
    dest = os.path.join(tempfile.gettempdir(), "Emblade-Starheart-Setup-%s.exe" % remote)

    dlg = QDialog(parent)
    dlg.setWindowTitle(APP)
    dlg.setWindowIcon(load_app_icon())
    dlg.setModal(True)
    dlg.setMinimumWidth(440)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(20, 18, 20, 18)
    lab = QLabel("Downloading version %s…" % remote)
    lab.setWordWrap(True)
    lay.addWidget(lab)
    bar = QProgressBar()
    bar.setRange(0, 0)
    bar.setTextVisible(False)
    lay.addWidget(bar)
    dlg.show()
    QApplication.processEvents()

    def progress(i, n, msg):
        if n:
            bar.setRange(0, n)
            bar.setValue(min(i, n))
        if msg:
            lab.setText(msg)
        QApplication.processEvents()

    try:
        download_installer(url, dest, sha, size, progress)
    except Exception as e:
        dlg.close()
        dlg.deleteLater()
        QMessageBox.warning(parent, APP, "Could not download the update.\n%s" % e)
        return False
    dlg.close()
    dlg.deleteLater()
    QApplication.processEvents()
    try:
        run_installer(dest)
    except Exception as e:
        QMessageBox.information(
            parent, APP,
            "The installer was saved here:\n%s\n\nOpen it to finish the update.\n%s" % (dest, e),
        )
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
        if QMessageBox.question(parent, APP, msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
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
            thumb = pm.scaled(128, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation)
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
            thumb = pm.scaled(128, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation)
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



class HomePage(QWidget):
    start = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("home")
        self._bg = QPixmap(res_path("assets", "home_bg.jpg"))
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 32, 40, 24)
        v.setSpacing(0)
        v.addStretch(2)
        logo = QLabel()
        logo.setAlignment(Qt.AlignCenter)
        pm = QPixmap(res_path("assets", "emblem.png"))
        logo.setPixmap(pm.scaled(140, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        v.addWidget(logo, 0, Qt.AlignCenter)
        v.addSpacing(28)
        kicker = QLabel("EX PRESENTS")
        kicker.setObjectName("kicker")
        kicker.setAlignment(Qt.AlignCenter)
        v.addWidget(kicker)
        v.addSpacing(8)
        hero = QLabel(APP)
        hero.setObjectName("hero")
        hero.setAlignment(Qt.AlignCenter)
        hero.setWordWrap(True)
        v.addWidget(hero)
        v.addSpacing(36)
        b = QPushButton(APP)
        b.setObjectName("accent")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(self.start.emit)
        v.addWidget(b, 0, Qt.AlignCenter)
        v.addStretch(3)
        foot = QLabel(COPYRIGHT)
        foot.setObjectName("foot")
        foot.setAlignment(Qt.AlignCenter)
        v.addWidget(foot)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BG))
        if not self._bg.isNull():
            sc = self._bg.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            x = (self.width() - sc.width()) // 2
            y = (self.height() - sc.height()) // 2
            p.drawPixmap(x, y, sc)
            p.fillRect(self.rect(), QColor(8, 9, 12, 186))   # flat dim, no glow
        p.end()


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
        self.home.start.connect(self.start_deck)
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
        bh.addWidget(b_pres)
        bh.addStretch(1)
        b_open_file = QPushButton("UPDATE GAME")
        b_open_file.setObjectName("flat")
        b_open_file.setToolTip("Check for a new version and install it")
        b_open_file.setIcon(update_game_icon())
        b_open_file.setIconSize(QSize(16, 16))
        b_open_file.clicked.connect(self.update_game)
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

        self.show_home()
        self._refresh()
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
        dlg = QDialog(self)
        dlg.setWindowTitle(APP)
        dlg.setWindowIcon(load_app_icon())
        dlg.setModal(True)
        dlg.setMinimumWidth(420)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 18)
        lab = QLabel(message)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        lay.addWidget(bar)
        dlg.show()
        QApplication.processEvents()

        def progress(i, n, msg):
            if n:
                bar.setRange(0, n)
                bar.setValue(i)
            if msg:
                lab.setText(msg)
            QApplication.processEvents()

        try:
            return fn(progress)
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
                QMessageBox.warning(self, APP, "Could not draw the new deck.\n%s" % e)
        # 2) app update (latest.json)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        st, data = check_update_sync(timeout=12)
        QApplication.restoreOverrideCursor()
        remote = str((data or {}).get("version") or "") if st == "ok" else ""
        app_newer = bool(remote) and vtuple(remote) > vtuple(APP_VERSION)
        if app_newer:
            if slides_updated:
                QMessageBox.information(self, APP, "Emblade Starheart\u2122 slides updated")
            offer_update(data, parent=self, ask=False)
        elif slides_updated:
            QMessageBox.information(self, APP, "Emblade Starheart\u2122 slides updated")
        elif st != "ok" and sst == "error":
            QMessageBox.warning(self, APP, "Could not check for updates.\n%s" % data)
        else:
            QMessageBox.information(self, APP, "Emblade Starheart\u2122 is up to date")
        self.status.showMessage(COPYRIGHT)

    def goto_slide(self, n):
        n = max(1, min(self.slide_count(), int(n)))
        self.index = n
        if self.stack.currentIndex() != 1:
            self.show_slides()
        else:
            self._refresh()

    def next_slide(self):
        if self.stack.currentIndex() == 1 and self.index < self.slide_count():
            self.index += 1
            self._refresh()

    def prev_slide(self):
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
        m.setWindowTitle("About")
        m.setText(COPYRIGHT)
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
    win.grab().save(os.path.join(out_dir, "emblade_home.png"))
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
        "QFrame#menupanel { background: %s; color: %s; border: 1px solid %s; }"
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
