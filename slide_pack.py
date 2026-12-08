"""Official slide packs for Emblade Starheart(TM).

The official deck can be updated for every player without a new app release:
a versioned slide pack (metadata-stripped 150 dpi PNGs) is published as a GitHub
release, and slides.json on main points at it. The app checks that manifest on
startup and on UPDATE GAME, downloads a newer pack, verifies every sha256 and
caches it in the user's app data.

Order of preference: newest verified cached pack (if newer than the bundled
deck), then the deck bundled in the app. Any failure (offline, bad hash, bad
manifest) leaves the previous slides in place. Never crashes.
(C)2026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import ssl
import time
from urllib.request import Request, urlopen

MANIFEST_URL = "https://raw.githubusercontent.com/Teobokki/emblade-starheart/main/slides.json"
ASSET_PREFIX = "https://github.com/Teobokki/emblade-starheart/releases/download/"
MAX_SLIDES = 500
MAX_SLIDE_BYTES = 40 * 1024 * 1024


def _test_url_ok(url):
    """Local test server only, and only when EMBLADE_SLIDE_TEST_BASE is set."""
    base = os.environ.get("EMBLADE_SLIDE_TEST_BASE", "")
    return bool(base) and base.startswith("http://127.0.0.1:") and url.startswith(base)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def app_data_dir():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        local = os.path.join(home, "AppData", "Local")
    path = os.path.join(local, "Emblade Starheart", "slidepacks")
    return path


def bundled_deck_version(slides_dir):
    try:
        with open(os.path.join(slides_dir, "deck.json"), encoding="utf-8") as f:
            return int(json.load(f).get("deck_version") or 0)
    except Exception:
        return 0


def _http_get(url, user_agent, timeout):
    req = Request(url, headers={"User-Agent": user_agent, "Cache-Control": "no-cache"})
    ctx = ssl.create_default_context()          # TLS verification stays on
    with urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read()


def validate_manifest(m):
    """Return a cleaned manifest or raise ValueError."""
    if not isinstance(m, dict):
        raise ValueError("manifest")
    ver = int(m.get("deck_version"))
    slides = m.get("slides")
    if ver < 1 or not isinstance(slides, list) or not (1 <= len(slides) <= MAX_SLIDES):
        raise ValueError("manifest fields")
    if int(m.get("slide_count") or len(slides)) != len(slides):
        raise ValueError("slide_count")
    out = []
    for i, s in enumerate(slides, 1):
        name = str(s.get("file") or "")
        sha = str(s.get("sha256") or "").lower()
        url = str(s.get("url") or "")
        if name != "slide-%d.png" % i:
            raise ValueError("slide order")
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("sha256")
        if ".." in url or not (url.startswith(ASSET_PREFIX) or _test_url_ok(url)):
            raise ValueError("url")
        out.append({"file": name, "sha256": sha, "url": url})
    cleaned = {"deck_version": ver, "slide_count": len(out), "slides": out}
    pdf = _validate_pdf_entry(m.get("pdf"))
    if pdf:
        cleaned["pdf"] = pdf
    return cleaned


MAX_PDF_BYTES = 150 * 1024 * 1024


def _validate_pdf_entry(p):
    """The official deck PDF of a manifest: {file, sha256, size, url} or None (old manifests have none)."""
    try:
        if not isinstance(p, dict):
            return None
        sha = str(p.get("sha256") or "").lower()
        url = str(p.get("url") or "")
        size = int(p.get("size") or 0)
        if str(p.get("file") or "") != "deck.pdf" or not re.fullmatch(r"[0-9a-f]{64}", sha):
            return None
        if ".." in url or not (url.startswith(ASSET_PREFIX) or _test_url_ok(url)):
            return None
        if size < 100 or size > MAX_PDF_BYTES:
            return None
        return {"file": "deck.pdf", "sha256": sha, "size": size, "url": url}
    except Exception:
        return None


def fetch_manifest(user_agent, timeout=10, url=None):
    url = url or os.environ.get("EMBLADE_SLIDES_URL") or MANIFEST_URL
    if not (url == MANIFEST_URL or _test_url_ok(url)):
        url = MANIFEST_URL
    sep = "&" if "?" in url else "?"
    raw = _http_get(url + "%st=%d" % (sep, int(time.time())), user_agent, timeout)
    return validate_manifest(json.loads(raw.decode("utf-8")))


def _pack_dir(version):
    return os.path.join(app_data_dir(), "deck-%d" % int(version))


def _pack_ok(d, manifest=None):
    try:
        with open(os.path.join(d, "pack.json"), encoding="utf-8") as f:
            m = validate_manifest(json.load(f))
    except Exception:
        return None
    if manifest is not None and m["deck_version"] != manifest["deck_version"]:
        return None
    for s in m["slides"]:
        p = os.path.join(d, s["file"])
        if not os.path.isfile(p) or sha256_file(p) != s["sha256"]:
            return None
    return m


def cached_packs():
    """Verified cached packs, newest deck_version first: [(version, dir, manifest)]."""
    root = app_data_dir()
    out = []
    try:
        names = os.listdir(root)
    except Exception:
        return out
    for name in names:
        m = re.fullmatch(r"deck-(\d+)", name)
        if not m:
            continue
        d = os.path.join(root, name)
        pm = _pack_ok(d)
        if pm and pm["deck_version"] == int(m.group(1)):
            out.append((pm["deck_version"], d, pm))
    out.sort(key=lambda x: -x[0])
    return out


def best_slides(bundled_dir, bundled_count, bundled_version):
    """Return (paths, deck_version, source)."""
    for ver, d, pm in cached_packs():
        if ver > bundled_version:
            return [os.path.join(d, s["file"]) for s in pm["slides"]], ver, "cache"
    return [os.path.join(bundled_dir, "slide-%d.png" % i) for i in range(1, bundled_count + 1)], bundled_version, "bundled"


def download_pack(manifest, user_agent, timeout=30, progress=None):
    """Download and verify a pack into the cache. Returns the pack dir. Raises on failure."""
    root = app_data_dir()
    os.makedirs(root, exist_ok=True)
    final = _pack_dir(manifest["deck_version"])
    if _pack_ok(final):
        return final
    tmp = final + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    try:
        n = len(manifest["slides"])
        for i, s in enumerate(manifest["slides"], 1):
            if progress:
                progress(i - 1, n, "Downloading slide %d of %d\u2026" % (i, n))
            data = _http_get(s["url"], user_agent, timeout)
            if len(data) > MAX_SLIDE_BYTES or hashlib.sha256(data).hexdigest() != s["sha256"]:
                raise ValueError("slide %d did not match its checksum" % i)
            if not data.startswith(b"\x89PNG"):
                raise ValueError("slide %d is not a PNG" % i)
            with open(os.path.join(tmp, s["file"]), "wb") as f:
                f.write(data)
        with open(os.path.join(tmp, "pack.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1)
        shutil.rmtree(final, ignore_errors=True)
        os.rename(tmp, final)
        if progress:
            progress(n, n, "Done")
        return final
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def sync_slides(user_agent, current_version, timeout=10, progress=None, url=None):
    """Check the manifest and download a newer pack.

    Returns ('updated', version) | ('current', version) | ('error', message).
    """
    try:
        m = fetch_manifest(user_agent, timeout=timeout, url=url)
    except Exception as e:
        return "error", str(getattr(e, "reason", None) or e)
    if m["deck_version"] <= current_version:
        return "current", current_version
    try:
        download_pack(m, user_agent, timeout=max(timeout, 30), progress=progress)
    except Exception as e:
        return "error", str(getattr(e, "reason", None) or e)
    return "updated", m["deck_version"]


def prune_old_packs(keep_version):
    for ver, d, _ in cached_packs():
        if ver < keep_version:
            shutil.rmtree(d, ignore_errors=True)


# ---- official deck as a PDF (1.4.0): downloaded, verified, cached; the app renders it live ------------
def pdf_root():
    return os.path.join(os.path.dirname(app_data_dir()), "pdfdecks")


_verified = {}


def _file_sha_memo(path):
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime)
    if key not in _verified:
        if len(_verified) > 20:
            _verified.clear()
        _verified[key] = sha256_file(path)
    return _verified[key]


def _pdf_pack_ok(d):
    try:
        with open(os.path.join(d, "pack.json"), encoding="utf-8") as f:
            m = validate_manifest(json.load(f))
        entry = m.get("pdf")
        path = os.path.join(d, "deck.pdf")
        if entry and os.path.isfile(path) and os.path.getsize(path) == entry["size"] and _file_sha_memo(path) == entry["sha256"]:
            return m
    except Exception:
        pass
    return None


def cached_pdfs():
    """Verified cached official PDFs, newest first: [(version, pdf_path, sha256, manifest)]."""
    root = pdf_root()
    out = []
    try:
        names = os.listdir(root)
    except Exception:
        return out
    for name in names:
        mm = re.fullmatch(r"deck-(\d+)", name)
        if not mm:
            continue
        d = os.path.join(root, name)
        pm = _pdf_pack_ok(d)
        if pm and pm["deck_version"] == int(mm.group(1)):
            out.append((pm["deck_version"], os.path.join(d, "deck.pdf"), pm["pdf"]["sha256"], pm))
    out.sort(key=lambda x: -x[0])
    return out


def best_pdf(bundled_pdf, bundled_version):
    """(path, version, source) of the newest verified official PDF: a cached download beats the bundled deck."""
    for ver, path, sha, _m in cached_pdfs():
        if ver > bundled_version:
            return path, ver, "cache"
    return bundled_pdf, bundled_version, "bundled"


def download_pdf(manifest, user_agent, timeout=60, progress=None):
    entry = manifest.get("pdf")
    if not entry:
        raise ValueError("no pdf in manifest")
    final = os.path.join(pdf_root(), "deck-%d" % int(manifest["deck_version"]))
    if _pdf_pack_ok(final):
        return final
    tmp = final + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    try:
        if progress:
            progress(0, 1, "Downloading the official deck\u2026")
        data = _http_get(entry["url"], user_agent, timeout)
        if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"] or not data.startswith(b"%PDF"):
            raise ValueError("the deck did not match its checksum")
        with open(os.path.join(tmp, "deck.pdf"), "wb") as f:
            f.write(data)
        with open(os.path.join(tmp, "pack.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1)
        shutil.rmtree(final, ignore_errors=True)
        os.rename(tmp, final)
        for ver, path, _sha, _m in cached_pdfs()[2:]:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
        if progress:
            progress(1, 1, "Done")
        return final
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def sync_pdf(user_agent, current_version, timeout=10, progress=None, url=None):
    """Check the manifest and download a newer official PDF. ('updated', v) | ('current', v) | ('error', msg)."""
    try:
        m = fetch_manifest(user_agent, timeout=timeout, url=url)
    except Exception as e:
        return "error", str(getattr(e, "reason", None) or e)
    if not m.get("pdf") or m["deck_version"] <= current_version:
        return "current", current_version
    try:
        download_pdf(m, user_agent, timeout=max(timeout, 60), progress=progress)
    except Exception as e:
        return "error", str(getattr(e, "reason", None) or e)
    return "updated", m["deck_version"]
