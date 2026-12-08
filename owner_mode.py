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


def media_fingerprint(path):
    """sha256 of every embedded picture in a pptx (ppt/media/*). Used to recognise the deck by content."""
    out = set()
    try:
        with zipfile.ZipFile(path) as z:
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
    key = (path, st.st_size, st.st_mtime)
    if key not in _fp_cache:
        if len(_fp_cache) > 200:
            _fp_cache.clear()
        _fp_cache[key] = media_fingerprint(path)
    return _fp_cache[key]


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
    for root in (cfg.get("deck_dirs") or default_dirs()):
        depth0 = root.rstrip("\\/").count(os.sep)
        try:
            for dp, dns, fns in os.walk(root):
                if dp.count(os.sep) - depth0 >= 3:
                    dns[:] = []
                for fn in fns:
                    low = fn.lower()
                    if not low.endswith(DECK_EXTS) or low.startswith("~$"):
                        continue
                    p = os.path.join(dp, fn)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    cands.append((st.st_mtime, st.st_size, p, st))
        except Exception:
            pass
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
        new_pdf = os.path.join(live_dir(), "deck.pdf")
        tmp = new_pdf + ".new"
        deck_pdf.strip_pdf(raw, tmp)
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
    finally:
        try:
            os.remove(raw)
        except OSError:
            pass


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
            remember_fingerprint(path)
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
        live = read_live()
        if not live or live.get("source_sha256") != sha:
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
