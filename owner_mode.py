"""Owner mode for Emblade Starheart(TM): publish the owner's saved deck to every player automatically.

Off for everybody. It turns on only on a PC that has BOTH
  * %LOCALAPPDATA%\\Emblade Starheart\\owner.json  with  "owner": true, and
  * the GitHub CLI signed in as the publishing account (Teobokki).
There is no UI, no file picker and no way for a player to load a deck. While on, a background
thread follows the newest-saved Emblade deck (.pptx), waits for the file to be stable and readable,
converts it to a PDF with LibreOffice (owner\\live\\deck.pdf + live.json), which the open game picks
up within seconds and renders live, then publishes the metadata-stripped PDF (and slide images for
older apps) as a deck-N release + slides.json via tools/publish_deck.py. The raw .pptx is never uploaded. Every failure is logged and retried;
nothing here can stop the app.

(C)2026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED
"""
from __future__ import annotations

import hashlib
import json
import logging
import logging.handlers
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import deque

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "tools")):      # running from source; the frozen app has both bundled
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)
import slide_pack  # noqa: E402

PUBLISHER = "Teobokki"
DEFAULT_MATCH = "emblade"
DEFAULT_EXCLUDE = ["origin"]
MESSAGES = deque(maxlen=20)     # drained by the UI thread
_started = None


def base_dir():
    return os.path.dirname(slide_pack.app_data_dir())      # %LOCALAPPDATA%\\Emblade Starheart


def owner_dir():
    d = os.path.join(base_dir(), "owner")
    os.makedirs(d, exist_ok=True)
    return d


def config_path():
    return os.path.join(base_dir(), "owner.json")


def _read_json(path):
    """JSON that tolerates a UTF-8 BOM (PowerShell 5 writes one)."""
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def messages_path():
    return os.path.join(owner_dir(), "messages.log")


def post_message(text):
    """Status line for the app window (works across processes: worker -> app)."""
    try:
        with open(messages_path(), "a", encoding="utf-8") as f:
            f.write("%d\t%s\n" % (int(time.time() * 1000), text.replace("\n", " ")))
    except Exception:
        pass


def load_config():
    """The owner config, or None when this PC is not set up as the owner's."""
    try:
        cfg = _read_json(config_path())
    except Exception:
        return None
    if not isinstance(cfg, dict) or cfg.get("owner") is not True:
        return None
    if str(cfg.get("publisher") or PUBLISHER) != PUBLISHER:
        return None
    return cfg


def _logger():
    lg = logging.getLogger("emblade.owner")
    if not lg.handlers:
        lg.setLevel(logging.INFO)
        try:
            h = logging.handlers.RotatingFileHandler(os.path.join(owner_dir(), "owner.log"), maxBytes=300000,
                                                     backupCount=2, encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            lg.addHandler(h)
        except Exception:
            lg.addHandler(logging.NullHandler())
    return lg


def default_dirs():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    dirs = [os.path.join(home, n) for n in ("Downloads", "Documents", "Desktop")]
    for env in ("OneDrive", "OneDriveConsumer"):
        if os.environ.get(env):
            dirs += [os.environ[env], os.path.join(os.environ[env], "Desktop"), os.path.join(os.environ[env], "Documents")]
    out, seen = [], set()
    for d in dirs:
        k = os.path.normcase(d)
        if k not in seen and os.path.isdir(d):
            seen.add(k)
            out.append(d)
    return out


DECK_EXTS = (".pptx", ".pptm")


def open_shared(path):
    """Open a file for reading WITHOUT blocking the editor: on Windows the handle is opened with
    FILE_SHARE_READ|WRITE|DELETE, so PowerPoint can still replace/rename the file while we read it
    (Python's open() omits share-delete, which makes PowerPoint's save fail with 'file in use')."""
    if os.name != "nt":
        return open(path, "rb")
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    h = k32.CreateFileW(os.path.abspath(path), 0x80000000, 7, None, 3, 0x80, None)   # GENERIC_READ, share R|W|D, OPEN_EXISTING
    if h in (None, wintypes.HANDLE(-1).value, 0xFFFFFFFF, -1):
        raise ctypes.WinError(ctypes.get_last_error())
    fd = msvcrt.open_osfhandle(h, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    return os.fdopen(fd, "rb")


def lower_priority():
    """Run this process (and the LibreOffice it starts) at below-normal priority so PowerPoint stays responsive."""
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00004000)     # BELOW_NORMAL_PRIORITY_CLASS
        except Exception:
            pass


def media_fingerprint(path):
    """sha256 of every embedded picture in a pptx (ppt/media/*). Used to recognise the deck by content."""
    out = set()
    try:
        with open_shared(path) as fh, zipfile.ZipFile(fh) as z:
            for n in z.namelist():
                if n.startswith("ppt/media/") and not n.endswith("/"):
                    out.add(hashlib.sha256(z.read(n)).hexdigest())
    except Exception:
        pass
    return out


def _reference_fingerprint(cfg):
    ref = cfg.get("fingerprint")
    if isinstance(ref, list) and ref:
        return set(str(x).lower() for x in ref)
    path = os.path.join(owner_dir(), "fingerprint.json")
    try:
        data = _read_json(path)
        if isinstance(data, list) and data:
            return set(data)
    except Exception:
        pass
    return set()


def remember_fingerprint(path):
    fp = media_fingerprint(path)
    if len(fp) >= 3:
        try:
            with open(os.path.join(owner_dir(), "fingerprint.json"), "w", encoding="utf-8") as f:
                json.dump(sorted(fp), f)
        except Exception:
            pass
    return fp


_fp_cache = {}


def _cached_fp(path, st):
    if time.time() - st.st_mtime < 60:
        return set()        # still being edited/saved: never read it (the next scan sees it once it has settled)
    key = (path, st.st_size, st.st_mtime)
    if key not in _fp_cache:
        if len(_fp_cache) > 200:
            _fp_cache.clear()
        _fp_cache[key] = media_fingerprint(path)
    return _fp_cache[key]


_walk = [0.0, [], None]


def find_decks(cfg):
    """Candidate decks, best first: [(mtime, size, path)].

    A deck qualifies when its name contains "Emblade" (and not "origin"), when it is the deck path the
    owner recorded in owner.json, or when its pictures are mostly the official deck's pictures (so a
    Save As under another name, or in another folder, is still followed). Newest save wins.
    """
    match = str(cfg.get("match") or DEFAULT_MATCH).lower()
    exclude = [str(x).lower() for x in (cfg.get("exclude") if cfg.get("exclude") is not None else DEFAULT_EXCLUDE)]
    pinned = [os.path.normcase(os.path.abspath(p)) for p in (cfg.get("deck_paths") or []) if p]
    ref = _reference_fingerprint(cfg)
    cands = []
    for p in (cfg.get("deck_paths") or []):
        try:
            st = os.stat(p)
            cands.append((st.st_mtime, st.st_size, p, st))
        except OSError:
            pass
    now = time.time()
    if now - _walk[0] > 20 or _walk[2] is not cfg:      # walking Downloads/OneDrive every 4 s is wasteful: rescan every 20 s
        paths = []
        for root in (cfg.get("deck_dirs") or default_dirs()):
            depth0 = root.rstrip("\\/").count(os.sep)
            try:
                for dp, dns, fns in os.walk(root):
                    if dp.count(os.sep) - depth0 >= 3:
                        dns[:] = []
                    for fn in fns:
                        low = fn.lower()
                        if low.endswith(DECK_EXTS) and not low.startswith("~$"):
                            paths.append(os.path.join(dp, fn))
            except Exception:
                pass
        _walk[:] = [now, paths, cfg]
    for p in _walk[1]:
        try:
            st = os.stat(p)
        except OSError:
            continue
        cands.append((st.st_mtime, st.st_size, p, st))
    found, seen = [], set()
    for mtime, size, p, st in cands:
        k = os.path.normcase(os.path.abspath(p))
        if k in seen:
            continue
        seen.add(k)
        low = os.path.basename(p).lower()
        ok = k in pinned
        if not ok and match in low and not any(x and x in low for x in exclude):
            ok = True
        if not ok and ref and not any(x and x in low for x in exclude):
            fp = _cached_fp(p, st)
            if fp and len(fp & ref) >= max(3, int(0.5 * len(ref))):
                ok = True
        if ok:
            found.append((mtime, size, p))
    found.sort(reverse=True)
    return found


def tools_env(cfg):
    """Point PATH / EMBLADE_SOFFICE at the owner tools (gh, LibreOffice) installed for owner mode."""
    tdir = cfg.get("tools_dir") or os.path.join(owner_dir(), "tools")
    gh_dir = cfg.get("gh_dir") or os.path.join(tdir, "gh", "bin")
    if os.path.isdir(gh_dir):
        os.environ["PATH"] = gh_dir + os.pathsep + os.environ.get("PATH", "")
    soffice = cfg.get("soffice_path")
    if not soffice:
        for c in (os.path.join(tdir, "LibreOffice", "program", "soffice.exe"),
                  os.path.join(tdir, "LibreOffice", "App", "libreoffice", "program", "soffice.exe")):
            if os.path.isfile(c):
                soffice = c
                break
        if not soffice:
            try:
                for dp, dns, fns in os.walk(os.path.join(tdir, "LibreOffice")):
                    if "soffice.exe" in fns:
                        soffice = os.path.join(dp, "soffice.exe")
                        break
            except Exception:
                pass
    if soffice and os.path.isfile(soffice):
        os.environ["EMBLADE_SOFFICE"] = soffice
    return soffice


def stable_copy(path, dst, min_age):
    """Copy a deck the editor may still be writing. Returns its sha256, or None until it is stable and readable."""
    st = os.stat(path)
    if time.time() - st.st_mtime < min_age:
        return None
    with open_shared(path) as f, open(dst, "wb") as out:      # fails only while another app holds it exclusively; never blocks the editor
        shutil.copyfileobj(f, out)
    st2 = os.stat(path)
    if (st2.st_size, st2.st_mtime) != (st.st_size, st.st_mtime) or os.path.getsize(dst) != st.st_size:
        return None
    if not zipfile.is_zipfile(dst):
        return None
    with zipfile.ZipFile(dst) as z:
        if "ppt/presentation.xml" not in z.namelist():
            return None
    return slide_pack.sha256_file(dst)


def live_dir():
    d = os.path.join(owner_dir(), "live")
    os.makedirs(d, exist_ok=True)
    return d


def read_live():
    """The owner's live deck {pdf, sha256, slide_count, source_sha256, built} if it is complete, else None."""
    try:
        d = _read_json(os.path.join(live_dir(), "live.json"))
        pdf = os.path.join(live_dir(), "deck.pdf")
        if d.get("sha256") and os.path.isfile(pdf) and slide_pack.sha256_file(pdf) == d["sha256"]:
            d["pdf"] = pdf
            return d
    except Exception:
        pass
    return None


def live_stamp():
    """Cheap change marker for the GUI's timer (mtime of live.json); 0 when there is no live deck."""
    try:
        return os.stat(os.path.join(live_dir(), "live.json")).st_mtime_ns
    except OSError:
        return 0


def write_live(stripped_pdf, source_sha):
    """Install a finished, metadata-stripped PDF as the owner's live deck (live.json is written last)."""
    import deck_pdf
    new_pdf = os.path.join(live_dir(), "deck.pdf")
    tmp = new_pdf + ".new"
    shutil.copyfile(stripped_pdf, tmp)
    sha = slide_pack.sha256_file(tmp)
    count = deck_pdf.page_count(tmp)
    os.replace(tmp, new_pdf)
    info = {"sha256": sha, "slide_count": count, "source_sha256": source_sha, "built": int(time.time())}
    jtmp = os.path.join(live_dir(), "live.json.new")
    with open(jtmp, "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.replace(jtmp, os.path.join(live_dir(), "live.json"))      # written last: the GUI keys off it
    info["pdf"] = new_pdf
    return info


def build_live(snap, source_sha, log=None):
    """Convert the saved pptx snapshot to the metadata-stripped PDF the game renders. Returns the live dict."""
    import deck_pdf
    raw = os.path.join(owner_dir(), "work", "raw.pdf")
    prof = os.path.join(owner_dir(), "lo-profile")
    try:
        try:
            deck_pdf.convert_pptx_to_pdf(snap, raw, profile_dir=prof)
        except Exception:
            shutil.rmtree(prof, ignore_errors=True)      # a damaged profile must not block the owner
            deck_pdf.convert_pptx_to_pdf(snap, raw, profile_dir=prof)
        tmp = os.path.join(owner_dir(), "work", "live-stripped.pdf")
        deck_pdf.strip_pdf(raw, tmp)
        return write_live(tmp, source_sha)
    finally:
        try:
            os.remove(raw)
        except OSError:
            pass


# ---- "Emblade Starheart media(TM)": post new characters when the deck is not updating -----------------
MEDIA_NAME = "Emblade Starheart media\u2122"
MAX_POST_IMAGES = 20
MAX_IMAGE_BYTES = 40 * 1024 * 1024
_tools_done = [False]


def jobs_dir():
    d = os.path.join(owner_dir(), "jobs")
    os.makedirs(d, exist_ok=True)
    return d


def posted_dir():
    d = os.path.join(owner_dir(), "posted")
    os.makedirs(d, exist_ok=True)
    return d


def posted_path():
    return os.path.join(owner_dir(), "posted.json")


def load_posted():
    try:
        d = _read_json(posted_path())
        return d if isinstance(d, list) else []
    except Exception:
        return []


def save_posted(items):
    tmp = posted_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=1)
    os.replace(tmp, posted_path())


def publisher_ready():
    """True only on the owner's PC: owner.json present AND gh signed in as the publishing account. Never raises."""
    try:
        if os.environ.get("EMBLADE_OWNER_OFF"):
            return False
        cfg = load_config()
        if cfg is None:
            return False
        if not _tools_done[0]:
            tools_env(cfg)
            _tools_done[0] = True
        import publish_deck
        return publish_deck.gh_login() == PUBLISHER
    except BaseException:
        return False


def check_image(path):
    """Raise ValueError unless path is a usable picture."""
    import deck_pdf
    if not str(path).lower().endswith(deck_pdf.IMAGE_EXTS):
        raise ValueError("%s is not a picture file" % os.path.basename(path))
    if os.path.getsize(path) > MAX_IMAGE_BYTES:
        raise ValueError("%s is too large" % os.path.basename(path))
    from PIL import Image
    with Image.open(path) as im:
        im.verify()


def submit_post(items):
    """GUI side: queue a post of [(image_path, caption)] for the worker. Returns the job id. The worker keeps
    going if the window closes and resumes the job after a restart."""
    items = [(p, c) for p, c in items if p]
    if not items:
        raise ValueError("Choose at least one image.")
    if len(items) > MAX_POST_IMAGES:
        raise ValueError("Post at most %d images at a time." % MAX_POST_IMAGES)
    for p, _c in items:
        check_image(p)
    jid = time.strftime("%Y%m%d-%H%M%S") + "-%04d" % (int(time.time() * 1000) % 10000)
    d = os.path.join(jobs_dir(), jid + ".tmp")
    os.makedirs(d, exist_ok=True)
    out = []
    for i, (p, c) in enumerate(items, 1):
        ext = os.path.splitext(p)[1].lower()
        name = "img-%d%s" % (i, ext)
        shutil.copyfile(p, os.path.join(d, name))
        out.append({"file": name, "caption": str(c or "").strip()[:120], "source": os.path.basename(p)})
    with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": jid, "items": out, "created": int(time.time())}, f, indent=1)
    os.rename(d, os.path.join(jobs_dir(), jid))      # the worker only sees complete jobs
    post_message("%s: queued %d character(s)" % (MEDIA_NAME, len(out)))
    return jid


def submit_board(path):
    """GUI side: queue ONE picture for the image board. The publishing worker uploads it and keeps going if the
    window closes (resumes after a restart). Returns the job id."""
    check_image(path)
    jid = "board-" + time.strftime("%Y%m%d-%H%M%S") + "-%04d" % (int(time.time() * 1000) % 10000)
    d = os.path.join(jobs_dir(), jid + ".tmp")
    os.makedirs(d, exist_ok=True)
    name = "picture" + os.path.splitext(path)[1].lower()
    shutil.copyfile(path, os.path.join(d, name))
    with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": jid, "kind": "board", "file": name, "source": os.path.basename(path), "created": int(time.time())}, f)
    os.rename(d, os.path.join(jobs_dir(), jid))
    post_message("Image board: picture queued")
    return jid


BOARD_MAX_SCENES = None   # 1.6.7: no limit on board scenes (was 30)


def board_draft_dir():
    d = os.path.join(owner_dir(), "board-draft")
    os.makedirs(d, exist_ok=True)
    return d


def load_board_draft(published_paths):
    """The owner's saved scene list [(path, source_name)], or None when there is no draft yet (then the published
    scenes are the starting point)."""
    d = board_draft_dir()
    try:
        j = _read_json(os.path.join(d, "draft.json"))
        out = []
        for it in j.get("scenes", []):
            p = os.path.join(d, it["file"])
            if os.path.isfile(p):
                out.append((p, it.get("source") or it["file"]))
        return out
    except Exception:
        return None


def save_board_draft(scenes):
    """scenes: [(path, source_name)]. Copies are kept in owner\\board-draft so Downloads files can move."""
    d = board_draft_dir()
    tmp = os.path.join(d, "_new")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    items = []
    for i, (p, src) in enumerate(scenes, 1):
        name = "scene-%d%s" % (i, os.path.splitext(p)[1].lower() or ".jpg")
        shutil.copyfile(p, os.path.join(tmp, name))
        items.append({"file": name, "source": src})
    for n in os.listdir(d):
        if n.startswith("scene-"):
            os.remove(os.path.join(d, n))
    for n in os.listdir(tmp):
        os.replace(os.path.join(tmp, n), os.path.join(d, n))
    shutil.rmtree(tmp, ignore_errors=True)
    with open(os.path.join(d, "draft.json.tmp"), "w", encoding="utf-8") as f:
        json.dump({"scenes": items}, f)
    os.replace(os.path.join(d, "draft.json.tmp"), os.path.join(d, "draft.json"))
    return load_board_draft([])


def submit_board_scenes(paths):
    """GUI side: queue the whole scene set (1..7 pictures, in order) for the worker. Returns the job id."""
    paths = [p for p in paths if p]
    if not paths:
        raise ValueError("Add at least one scene.")
    if BOARD_MAX_SCENES is not None and len(paths) > BOARD_MAX_SCENES:
        raise ValueError("%d scenes max." % BOARD_MAX_SCENES)
    for p in paths:
        check_image(p)
    jid = "board-" + time.strftime("%Y%m%d-%H%M%S") + "-%04d" % (int(time.time() * 1000) % 10000)
    d = os.path.join(jobs_dir(), jid + ".tmp")
    os.makedirs(d, exist_ok=True)
    files = []
    for i, p in enumerate(paths, 1):
        name = "scene-%d%s" % (i, os.path.splitext(p)[1].lower())
        shutil.copyfile(p, os.path.join(d, name))
        files.append(name)
    with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": jid, "kind": "board", "files": files, "file": files[0], "source": "%d scene(s)" % len(files),
                   "created": int(time.time())}, f)
    os.rename(d, os.path.join(jobs_dir(), jid))
    post_message("Image board: %d scene(s) queued" % len(files))
    return jid


def job_status(jid):
    """{'pct': 0-100, 'msg': str, 'done': bool, 'ok': bool|None, 'version': int|None}"""
    for base in (os.path.join(jobs_dir(), jid), os.path.join(posted_dir(), jid)):
        try:
            res = os.path.join(base, "result.json")
            if os.path.isfile(res):
                r = _read_json(res)
                return {"pct": 100, "msg": r.get("message", ""), "done": True, "ok": bool(r.get("ok")),
                        "version": r.get("version")}
            pr = os.path.join(base, "progress.json")
            if os.path.isfile(pr):
                r = _read_json(pr)
                return {"pct": int(r.get("pct") or 0), "msg": str(r.get("msg") or ""), "done": False, "ok": None,
                        "version": None}
        except Exception:
            pass
    if os.path.isdir(os.path.join(jobs_dir(), jid)):
        return {"pct": 0, "msg": "Waiting for the publisher\u2026", "done": False, "ok": None, "version": None}
    return {"pct": 0, "msg": "Job not found", "done": True, "ok": False, "version": None}


class Owner(threading.Thread):
    def __init__(self, cfg):
        super().__init__(name="emblade-owner", daemon=True)
        self.cfg = cfg
        self.log = _logger()
        self.state_path = os.path.join(owner_dir(), "state.json")
        self.state = self._load_state()
        self.stop_flag = threading.Event()
        self.poll = float(cfg.get("poll_seconds") or 4)
        self.stable = float(cfg.get("stable_seconds") or 12)
        self.dry_run = bool(cfg.get("dry_run"))
        self.auth_ok_at = 0.0
        self.last_auth = None
        self.seen = None            # (path, size, mtime) currently being watched
        self.done_sig = None        # signature already handled
        self.retry_at = 0.0
        self.fails = 0

    # -- state -------------------------------------------------------------------------------
    def _load_state(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                st = json.load(f)
            if isinstance(st, dict):
                return st
        except Exception:
            pass
        return {}

    def _save_state(self):
        try:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=1)
            os.replace(tmp, self.state_path)
        except Exception:
            self.log.exception("could not save state")

    def say(self, text):
        MESSAGES.append(text)
        post_message(text)
        self.log.info(text)

    def known_shas(self):
        out = {str(self.cfg.get("baseline_sha256") or "").lower(), str(self.state.get("last_sha256") or "").lower()}
        out.discard("")
        return out

    # -- auth --------------------------------------------------------------------------------
    def authed(self):
        import publish_deck
        now = time.time()
        if now < self.auth_ok_at:
            return True
        who = publish_deck.gh_login()
        if who != self.last_auth:
            self.log.info("GitHub login seen by gh: %s", who or "(not signed in)")
            self.last_auth = who
        if who == PUBLISHER:
            self.auth_ok_at = now + 300
            return True
        self.auth_ok_at = 0
        self.retry_at = now + 60
        return False

    # -- main loop ---------------------------------------------------------------------------
    def run(self):
        self.log.info("owner mode started (pid %s, version %s)", os.getpid(), self.cfg.get("app_version", "?"))
        while not self.stop_flag.is_set():
            try:
                self.tick()
            except BaseException:
                self.log.exception("owner tick failed; will try again")
                self.retry_at = time.time() + 30
            self.stop_flag.wait(self.poll)

    # -- Emblade Starheart media(TM): posted characters --------------------------------------------
    def _jprogress(self, d, pct, msg):
        try:
            tmp = os.path.join(d, "progress.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"pct": pct, "msg": msg}, f)
            os.replace(tmp, os.path.join(d, "progress.json"))
        except Exception:
            pass

    def _jfinish(self, d, ok, message, version=None, terminal=True):
        with open(os.path.join(d, "result.json"), "w", encoding="utf-8") as f:
            json.dump({"ok": ok, "message": message, "version": version, "at": int(time.time())}, f)
        self.say(message)

    def process_jobs(self):
        if time.time() < getattr(self, "job_retry_at", 0):
            return
        try:
            names = sorted(n for n in os.listdir(jobs_dir()) if not n.endswith(".tmp"))
        except OSError:
            return
        for n in names:
            d = os.path.join(jobs_dir(), n)
            if not os.path.isdir(d) or os.path.isfile(os.path.join(d, "result.json")):
                continue
            try:
                self.post_job(d)
            except BaseException as e:
                self.job_fails = getattr(self, "job_fails", 0) + 1
                self.log.exception("post job %s failed (attempt %d)", n, self.job_fails)
                self._jprogress(d, 0, "Failed, trying again shortly: %s" % str(e)[:140])
                self.say("Post failed, retrying")
                self.job_retry_at = time.time() + min(600, 30 * (2 ** min(self.job_fails, 4)))
            return          # one job per tick

    def board_job(self, d, job, jp):
        """Publish the job's picture as the image board (resumable: the version is fixed in job.json first)."""
        import board
        self.log.info("board job %s (%s)", job["id"], job.get("source"))
        if not self.dry_run and not self.authed():
            self._jprogress(d, 0, "Waiting for GitHub sign-in as %s\u2026" % PUBLISHER)
            self.job_retry_at = time.time() + 30
            return
        if not self.dry_run and not job.get("version"):
            job["version"] = board.current_version() + 1
            with open(jp, "w", encoding="utf-8") as f:
                json.dump(job, f)
        paths = [os.path.join(d, n) for n in (job.get("files") or [job["file"]])]      # 1.6.0 jobs have only "file"
        res = board.publish(paths, version=job.get("version") or 1, dry_run=self.dry_run,
                            log=self.log.info, progress=lambda p, m: self._jprogress(d, p, m))
        self.job_fails = 0
        if self.dry_run:
            msg = "Image board: dry run, %d scene(s) shown here only; nothing published" % res.get("scenes", 1)
        elif res["store"] is False:
            msg = "Image board: posted for players (board %d). The HYPERION DIGITAL EX update failed; it was not retried." % res["version"]
        else:
            msg = "Image board: posted (board %d). Players and HYPERION DIGITAL EX get it automatically." % res["version"]
        for n in (job.get("files") or [job["file"]]):
            try:
                os.remove(os.path.join(d, n))      # the pictures now live on the board; the originals stay in Downloads
            except OSError:
                pass
        self._jfinish(d, True, msg, res["version"])
        dest = os.path.join(posted_dir(), os.path.basename(d))
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(d, dest)

    def post_job(self, d):
        """Append the job's images to the current official deck PDF and publish it as the next deck (resumable)."""
        import deck_pdf
        import publish_deck
        jp = os.path.join(d, "job.json")
        job = _read_json(jp)
        jid = job["id"]
        if job.get("kind") == "board":
            return self.board_job(d, job, jp)
        self.log.info("post job %s: %d image(s)", jid, len(job["items"]))
        if not self.dry_run and not self.authed():
            self._jprogress(d, 0, "Waiting for GitHub sign-in as %s\u2026" % PUBLISHER)
            self.job_retry_at = time.time() + 30
            return
        self._jprogress(d, 5, "Getting the current official deck\u2026")
        raw = None
        if not self.dry_run:
            raw = publish_deck.current_manifest()
        if not raw:
            raw = slide_pack.fetch_manifest("EmbladeStarheart/%s" % self.cfg.get("app_version", "owner"), timeout=30)
        man = slide_pack.validate_manifest(raw) if raw else None
        if not man or not man.get("pdf"):
            self._jfinish(d, False, "%s: no official deck PDF to add to" % MEDIA_NAME)
            return
        live_version = int(man["deck_version"])
        combined = os.path.join(owner_dir(), "work", "post-%s.pdf" % jid)
        os.makedirs(os.path.dirname(combined), exist_ok=True)
        # already published by an interrupted earlier run?
        done_sha = job.get("combined_sha")
        if done_sha and not self.dry_run and man["pdf"]["sha256"] == done_sha:
            self._record_post(d, job, man["deck_version"], published=True)
            self._jfinish(d, True, "%s: posted %d character(s) (deck %d)" % (MEDIA_NAME, len(job["items"]), man["deck_version"]),
                          man["deck_version"])
            return
        base_dir_ = slide_pack.download_pdf(man, "EmbladeStarheart/owner", timeout=90)
        base_pdf = os.path.join(base_dir_, "deck.pdf")
        self._jprogress(d, 25, "Preparing the new slides\u2026")
        work = os.path.join(owner_dir(), "work", "post-%s" % jid)
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        jpgs = []
        for i, it in enumerate(job["items"], 1):
            jpgs.append(deck_pdf.compose_slide(os.path.join(d, it["file"]), it.get("caption"), os.path.join(work, "c%d.jpg" % i)))
            self._jprogress(d, 25 + int(25 * i / len(job["items"])), "Preparing slide %d of %d\u2026" % (i, len(job["items"])))
        rawpdf = os.path.join(work, "combined-raw.pdf")
        deck_pdf.append_image_pages(base_pdf, jpgs, rawpdf)
        deck_pdf.strip_pdf(rawpdf, combined)
        job["combined_sha"] = slide_pack.sha256_file(combined)
        if not job.get("version"):
            job["version"] = live_version + 1
        job["base_version"] = live_version
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1)
        # the owner's own game shows the new characters straight away
        cur = read_live()
        write_live(combined, (cur or {}).get("source_sha256") or self.state.get("last_sha256") or ("posted:" + jid))
        self._jprogress(d, 60, "Publishing for players\u2026")
        publish_deck.RENDER_LOG[0] = self.log.info
        version, count = publish_deck.publish(combined, version=job["version"], dry_run=self.dry_run,
                                              source_sha="posted:" + jid, log=self.log.info, official_pdf=combined)
        self._record_post(d, job, version, published=not self.dry_run)
        msg = ("%s: dry run, built deck %d with %d new slide(s); nothing published" % (MEDIA_NAME, version, len(jpgs))
               if self.dry_run else
               "%s: posted %d character(s) as deck %d; players get them automatically" % (MEDIA_NAME, len(jpgs), version))
        self.job_fails = 0
        shutil.rmtree(work, ignore_errors=True)
        try:
            os.remove(combined)
        except OSError:
            pass
        self._jfinish(d, True, msg, version)
        # keep the finished job (images + captions) so the characters can be re-added to the PowerPoint
        dest = os.path.join(posted_dir(), os.path.basename(d))
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(d, dest)

    def _record_post(self, d, job, version, published):
        posted = load_posted()
        if any(p.get("job") == job["id"] for p in posted):
            return
        posted.append({"job": job["id"], "version": version, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "captions": [it.get("caption") or it.get("source") for it in job["items"]],
                       "published": published, "dropped": False})
        save_posted(posted)
        if published:
            self.state["last_version"] = version
            self.state["posted_since_powerpoint"] = True
            self._save_state()

    def warn_posted_dropped(self, path):
        """A new PowerPoint save replaces the deck: tell the owner which posted characters it leaves out."""
        posted = [p for p in load_posted() if not p.get("dropped") and p.get("published")]
        if not posted:
            return
        names = []
        for p in posted:
            names += [str(c) for c in p.get("captions") or []]
            p["dropped"] = True
        allp = load_posted()
        for p in allp:
            if any(p.get("job") == q.get("job") for q in posted):
                p["dropped"] = True
                p["dropped_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_posted(allp)
        self.log.warning("PowerPoint saved (%s): characters posted with %s are NOT in the PowerPoint and are no longer in the deck: %s",
                         os.path.basename(path), MEDIA_NAME, ", ".join(names))
        self.say("PowerPoint saved: %d posted character(s) are not in it and left the deck. Add them to the PowerPoint "
                 "(images are kept in owner\\posted)." % len(names))

    def tick(self):
        self.process_jobs()
        if time.time() < self.retry_at:
            return
        decks = find_decks(self.cfg)
        if not decks:
            if self.seen is not None:
                self.log.info("no matching deck found")
            self.seen = None
            return
        mtime, size, path = decks[0]
        sig = (path, size, mtime)
        if sig != self.seen:
            self.seen = sig
            self.fails = 0
            self.log.info("watching %s (%d bytes)", path, size)
        if sig == self.done_sig:
            return
        if time.time() - mtime < self.stable:
            return
        self.process(sig)

    def process(self, sig):
        import publish_deck
        path = sig[0]
        work = os.path.join(owner_dir(), "work")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        snap = os.path.join(work, "deck.pptx")
        try:
            sha = stable_copy(path, snap, self.stable)
        except Exception as e:
            self.log.info("deck not readable yet (%s)", e)
            return
        if not sha:
            return
        remember_fingerprint(snap)      # from our private copy, never from the file PowerPoint is saving
        live = read_live()
        if not live or live.get("source_sha256") != sha:
            if live is not None:
                self.warn_posted_dropped(path)
            self.say("Deck saved in %s - updating the game..." % os.path.basename(path))
            publish_deck.RENDER_LOG[0] = self.log.info
            try:
                live = build_live(snap, sha, self.log.info)
            except BaseException:
                self.fails += 1
                self.log.exception("could not build the live deck (attempt %d)", self.fails)
                self.say("Could not update the game from the saved deck; retrying")
                self.retry_at = time.time() + min(300, 20 * (2 ** min(self.fails, 4)))
                return
            self.say("Game updated: %d slides" % live["slide_count"])
        if sha in self.known_shas() and not self.cfg.get("force"):
            self.log.info("deck unchanged since the last published one (%s...); nothing to publish", sha[:8])
            self.done_sig = sig
            shutil.rmtree(work, ignore_errors=True)
            return
        if not self.dry_run and not self.authed():
            self.log.info("new deck saved but GitHub is not signed in as %s; waiting", PUBLISHER)
            return
        if not self.dry_run:
            lm = publish_deck.current_manifest()
            if str(lm.get("source_sha256") or "").lower() == sha and lm.get("pdf"):
                self.log.info("live official deck already built from this deck; nothing to publish")
                self.state["last_sha256"] = sha
                self._save_state()
                self.done_sig = sig
                return
        self.say("Publishing the deck for players...")
        try:
            version, count = publish_deck.publish(snap, dry_run=self.dry_run, source_sha=sha, log=self.log.info,
                                                  official_pdf=live["pdf"])
        except BaseException:
            self.fails += 1
            self.log.exception("publish failed (attempt %d)", self.fails)
            self.say("Deck publish failed; retrying")
            self.retry_at = time.time() + min(900, 60 * (2 ** min(self.fails, 4)))
            return
        if not self.dry_run:
            self.state.update({"last_sha256": sha, "last_version": version,
                               "last_published": time.strftime("%Y-%m-%d %H:%M:%S"), "deck": path})
            self._save_state()
        self.done_sig = sig
        self.fails = 0
        shutil.rmtree(work, ignore_errors=True)
        if self.dry_run:
            self.say("Dry run: rendered deck %d (%d slides), nothing published" % (version, count))
        else:
            self.say("Emblade Starheart\u2122 deck published (deck %d)" % version)


_lock_handle = None


def acquire_worker_lock():
    """Only one owner worker at a time. The OS releases the lock when the process ends."""
    global _lock_handle
    path = os.path.join(owner_dir(), "worker.lock")
    try:
        fh = open(path, "a+")
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        _lock_handle = fh
        return True
    except Exception:
        try:
            fh.close()
        except Exception:
            pass
        return False


def worker_alive():
    """True when an owner worker holds the lock."""
    path = os.path.join(owner_dir(), "worker.lock")
    try:
        fh = open(path, "a+")
    except Exception:
        return False
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False
    except Exception:
        return True
    finally:
        fh.close()


def spawn_worker():
    """Start the owner worker as its own hidden process, so closing the app window never stops a publish."""
    if worker_alive():
        return True
    exe = sys.executable
    cmd = [exe, "--owner-worker"] if getattr(sys, "frozen", False) else [exe, os.path.abspath(__file__), "--owner-worker"]
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x01000000      # DETACHED_PROCESS | NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB
    try:
        subprocess.Popen(cmd, creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=owner_dir())
        return True
    except Exception:
        if os.name == "nt":
            try:
                subprocess.Popen(cmd, creationflags=0x00000008 | 0x00000200, close_fds=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=owner_dir())
                return True
            except Exception:
                pass
        return False


def run_worker():
    """Entry point of the detached owner worker (the app exe started with --owner-worker)."""
    log = _logger()
    try:
        cfg = load_config()
        if cfg is None:
            return 0
        lower_priority()
        if not acquire_worker_lock():
            return 0
        os.environ.setdefault("EMBLADE_BUILD_DIR", os.path.join(owner_dir(), "build"))
        import publish_deck
        tied = publish_deck.tie_children_to_this_process()
        tools_env(cfg)
        log.info("owner worker started (pid %s, children tied: %s)", os.getpid(), tied)
        Owner(cfg).run()
    except BaseException:
        log.exception("owner worker stopped unexpectedly")
    return 0


def start_if_owner():
    """Start owner mode when this PC has the owner setup. Safe to call from anywhere; never raises.
    Returns a truthy marker when this PC is the owner's (the app then shows owner status lines)."""
    global _started
    try:
        if _started is not None or os.environ.get("EMBLADE_OWNER_OFF"):
            return _started
        cfg = load_config()
        if cfg is None:
            return None
        if spawn_worker():
            _started = "worker"
            return _started
        # could not detach: fall back to a thread inside the app
        os.environ.setdefault("EMBLADE_BUILD_DIR", os.path.join(owner_dir(), "build"))
        tools_env(cfg)
        if acquire_worker_lock():
            _started = Owner(cfg)
            _started.start()
        else:
            _started = "worker"
        return _started
    except BaseException:
        try:
            _logger().exception("owner mode could not start")
        except Exception:
            pass
        return None


def drain_messages():
    """New status lines since the last call (from the worker's messages file, plus local ones)."""
    out = []
    try:
        path = messages_path()
        if os.path.isfile(path):
            size = os.path.getsize(path)
            if _msg_pos[0] is None or _msg_pos[0] > size:
                _msg_pos[0] = size          # first call: skip history
            elif size > _msg_pos[0]:
                with open(path, "rb") as f:
                    f.seek(_msg_pos[0])
                    chunk = f.read(size - _msg_pos[0])
                _msg_pos[0] = size
                for line in chunk.decode("utf-8", "replace").splitlines():
                    if "\t" in line:
                        out.append(line.split("\t", 1)[1])
    except Exception:
        pass
    try:
        while MESSAGES:
            m = MESSAGES.popleft()
            if m not in out:
                out.append(m)
    except Exception:
        pass
    return out


if __name__ == "__main__":      # python owner_mode.py --owner-worker   |   --once [--dry-run]
    if "--owner-worker" in sys.argv:
        sys.exit(run_worker())
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    cfg = load_config() or {}
    cfg["owner"] = True
    if "--dry-run" in sys.argv:
        cfg["dry_run"] = True
        cfg["stable_seconds"] = 1
        cfg["force"] = "--force" in sys.argv
    if "--deck" in sys.argv:
        dk = sys.argv[sys.argv.index("--deck") + 1]
        cfg["deck_dirs"] = [os.path.dirname(os.path.abspath(dk))]
        cfg["match"] = os.path.basename(dk).lower()
        cfg["exclude"] = []
    os.environ.setdefault("EMBLADE_BUILD_DIR", os.path.join(owner_dir(), "build"))
    tools_env(cfg)
    o = Owner(cfg)
    o.log.addHandler(logging.StreamHandler(sys.stdout))
    o.tick()
    print("messages:", drain_messages())
