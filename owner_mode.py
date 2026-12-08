"""Owner mode for Emblade Starheart(TM): publish the owner's saved deck to every player automatically.

Off for everybody. It turns on only on a PC that has BOTH
  * %LOCALAPPDATA%\\Emblade Starheart\\owner.json  with  "owner": true, and
  * the GitHub CLI signed in as the publishing account (Teobokki).
There is no UI, no file picker and no way for a player to load a deck. While on, a background
thread follows the newest-saved Emblade deck (.pptx), waits for the file to be stable and readable,
renders it with LibreOffice at 150 dpi (metadata stripped), shows the new slides in the app
straight away (as the newest cached pack) and publishes a deck-N release + slides.json exactly
like tools/publish_deck.py. The raw .pptx is never uploaded. Every failure is logged and retried;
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


def load_config():
    """The owner config, or None when this PC is not set up as the owner's."""
    try:
        with open(config_path(), encoding="utf-8") as f:
            cfg = json.load(f)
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


def find_decks(cfg):
    """Matching decks (Emblade in the name), newest-saved first: [(mtime, size, path)]."""
    match = str(cfg.get("match") or DEFAULT_MATCH).lower()
    exclude = [str(x).lower() for x in (cfg.get("exclude") if cfg.get("exclude") is not None else DEFAULT_EXCLUDE)]
    found = []
    for root in (cfg.get("deck_dirs") or default_dirs()):
        depth0 = root.rstrip("\\/").count(os.sep)
        try:
            for dp, dns, fns in os.walk(root):
                if dp.count(os.sep) - depth0 >= 2:
                    dns[:] = []
                for fn in fns:
                    low = fn.lower()
                    if not low.endswith(".pptx") or low.startswith("~$") or match not in low:
                        continue
                    if any(x and x in low for x in exclude):
                        continue
                    p = os.path.join(dp, fn)
                    try:
                        st = os.stat(p)
                        found.append((st.st_mtime, st.st_size, p))
                    except OSError:
                        pass
        except Exception:
            pass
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
    with open(path, "rb") as f, open(dst, "wb") as out:      # fails while another app holds it exclusively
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


def install_pack(version, pngs, manifest):
    """Put the new slides in the app's pack cache so the viewer shows them straight away."""
    final = slide_pack._pack_dir(version)
    tmp = final + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    for p in pngs:
        shutil.copyfile(p, os.path.join(tmp, os.path.basename(p)))
    with open(os.path.join(tmp, "pack.json"), "w", encoding="utf-8") as f:
        json.dump(slide_pack.validate_manifest(manifest), f, indent=1)
    shutil.rmtree(final, ignore_errors=True)
    os.rename(tmp, final)


class Owner(threading.Thread):
    def __init__(self, cfg):
        super().__init__(name="emblade-owner", daemon=True)
        self.cfg = cfg
        self.log = _logger()
        self.state_path = os.path.join(owner_dir(), "state.json")
        self.state = self._load_state()
        self.stop_flag = threading.Event()
        self.poll = float(cfg.get("poll_seconds") or 4)
        self.stable = float(cfg.get("stable_seconds") or 6)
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

    def tick(self):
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
        if sha in self.known_shas() and not self.cfg.get("force"):
            self.log.info("deck unchanged since the last published one (%s...); nothing to publish", sha[:8])
            self.done_sig = sig
            shutil.rmtree(work, ignore_errors=True)
            return
        if not self.dry_run and not self.authed():
            self.log.info("new deck saved but GitHub is not signed in as %s; waiting", PUBLISHER)
            return
        if not self.dry_run:
            live = publish_deck.current_manifest()
            if str(live.get("source_sha256") or "").lower() == sha:
                self.log.info("live pack already built from this deck; nothing to publish")
                self.state["last_sha256"] = sha
                self._save_state()
                self.done_sig = sig
                return
        self.say("New slides saved in %s - rendering..." % os.path.basename(path))
        try:
            def shown(version, pngs, manifest):
                install_pack(version, pngs, manifest)
                self.say("Showing deck %d (%d slides)" % (version, len(pngs)))

            version, count = publish_deck.publish(snap, dry_run=self.dry_run, source_sha=sha, log=self.log.info,
                                                  on_rendered=None if (self.dry_run and not self.cfg.get("show_in_dry_run")) else shown)
        except BaseException as e:
            self.fails += 1
            self.log.exception("publish failed (attempt %d)", self.fails)
            self.say("Slide publish failed; retrying")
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
            self.say("Emblade Starheart\u2122 slides published (deck %d)" % version)


def start_if_owner():
    """Start owner mode when this PC has the owner setup. Safe to call from anywhere; never raises."""
    global _started
    try:
        if _started is not None or os.environ.get("EMBLADE_OWNER_OFF"):
            return _started
        cfg = load_config()
        if cfg is None:
            return None
        os.environ.setdefault("EMBLADE_BUILD_DIR", os.path.join(owner_dir(), "build"))
        tools_env(cfg)
        cfg["app_version"] = cfg.get("app_version") or ""
        _started = Owner(cfg)
        _started.start()
        return _started
    except BaseException:
        try:
            _logger().exception("owner mode could not start")
        except Exception:
            pass
        return None


def drain_messages():
    out = []
    try:
        while MESSAGES:
            out.append(MESSAGES.popleft())
    except Exception:
        pass
    return out


if __name__ == "__main__":      # python owner_mode.py --once [--dry-run]  : one pass, prints the log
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
