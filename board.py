"""Emblade Starheart(TM) image board: ONE picture the owner posts, shown on the home screen of every install
(and on the Emblade page of HYPERION DIGITAL EX).

Players: board.json on main (raw.githubusercontent.com/Teobokki/emblade-starheart) -> the picture is a release
asset (board-N/board.jpg). It is verified (size + sha256 + a real image), cached in %LOCALAPPDATA%, and shown read-only;
without a network the cached picture stays.
Owner (publishing worker only): re-encodes the chosen picture (no metadata, max 1920 px), creates the release,
writes board.json, then adds a small copy to the HYPERION DIGITAL EX catalog as the Emblade screenshot `shot2.jpg`
(the store already renders screenshots; no store build needed).
No image is bundled; the board is empty until the owner posts one. Only ASCII is used in HTTP headers.
(c)2026 EX Inc./HYPERION DIGITAL (c)2026
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import time
from urllib.request import Request, urlopen

REPO = "Teobokki/emblade-starheart"
STORE_REPO = "Teobokki/hyperion-digital-ex"
STORE_APP = "emblade-starheart"
STORE_SHOT = "shot2.jpg"
MANIFEST_URL = "https://raw.githubusercontent.com/%s/main/board.json" % REPO
ASSET_PREFIX = "https://github.com/%s/releases/download/board-" % REPO
MAX_BYTES = 20 * 1024 * 1024
MAX_SIDE = 1920
STORE_SIDE = 1280
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}


def board_dir():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        local = os.path.join(home, "AppData", "Local")
    d = os.path.join(local, "Emblade Starheart", "board")
    os.makedirs(d, exist_ok=True)
    return d


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def validate(m):
    """Cleaned board manifest or ValueError."""
    if not isinstance(m, dict):
        raise ValueError("board.json is not an object")
    v = int(m.get("board_version"))
    im = m.get("image")
    if v < 1 or not isinstance(im, dict):
        raise ValueError("bad board.json")
    url, sha, size = str(im.get("url") or ""), str(im.get("sha256") or "").lower(), int(im.get("size") or 0)
    if not url.startswith(ASSET_PREFIX) or ".." in url or len(url) > 300:
        raise ValueError("board image url not allowed")
    if not re.fullmatch(r"[0-9a-f]{64}", sha) or not (0 < size <= MAX_BYTES):
        raise ValueError("bad board image hash/size")
    return {"board_version": v, "updated": str(m.get("updated") or "")[:40],
            "image": {"url": url, "sha256": sha, "size": size,
                      "width": int(im.get("width") or 0), "height": int(im.get("height") or 0)}}


# ---- player side -------------------------------------------------------------------------------------
def _http_get(url, user_agent, timeout):
    req = Request(url, headers={"User-Agent": user_agent, "Cache-Control": "no-cache"})
    with urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:     # TLS verification stays on
        return r.read(MAX_BYTES + 1)


def cached():
    """(path, version, updated) of the verified cached picture, or None."""
    try:
        d = board_dir()
        m = validate(_read_json(os.path.join(d, "board.json")))
        p = os.path.join(d, "board-%d.jpg" % m["board_version"])
        if os.path.isfile(p) and os.path.getsize(p) == m["image"]["size"]:
            return p, m["board_version"], m["updated"]
    except Exception:
        pass
    return None


def stamp():
    """Cheap change marker for the GUI timer (mtime of the cached board.json); 0 when the board is empty."""
    try:
        return os.stat(os.path.join(board_dir(), "board.json")).st_mtime_ns
    except OSError:
        return 0


def install(jpeg_bytes, manifest):
    """Install a verified picture + manifest into the cache (picture first, board.json last)."""
    d = board_dir()
    v = manifest["board_version"]
    p = os.path.join(d, "board-%d.jpg" % v)
    with open(p + ".tmp", "wb") as f:
        f.write(jpeg_bytes)
    os.replace(p + ".tmp", p)
    with open(os.path.join(d, "board.json.tmp"), "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    os.replace(os.path.join(d, "board.json.tmp"), os.path.join(d, "board.json"))
    for n in os.listdir(d):                          # keep only the current picture
        if re.fullmatch(r"board-\d+\.jpg", n) and n != "board-%d.jpg" % v:
            try:
                os.remove(os.path.join(d, n))
            except OSError:
                pass


def check_picture(b):
    from PIL import Image
    with Image.open(io.BytesIO(b)) as im:
        im.verify()
    with Image.open(io.BytesIO(b)) as im:
        return im.size


def sync(user_agent, timeout=15):
    """Fetch board.json and, when newer than the cache, the picture. Returns 'updated' | 'current' | 'empty'.
    Raises on network trouble (the caller keeps showing the cached picture)."""
    raw = _http_get(MANIFEST_URL + "?t=%d" % int(time.time()), user_agent, timeout)
    m = validate(json.loads(raw.decode("utf-8")))
    have = cached()
    if have and have[1] >= m["board_version"]:
        return "current"
    im = m["image"]
    data = _http_get(im["url"], user_agent, max(timeout, 60))
    if len(data) != im["size"] or sha256_bytes(data) != im["sha256"]:
        raise ValueError("board picture failed its size/sha256 check")
    check_picture(data)
    install(data, m)
    return "updated"


# ---- owner side --------------------------------------------------------------------------------------
def encode_jpeg(path, max_side):
    """Re-encode any picture as a metadata-free RGB JPEG whose longest side is <= max_side."""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (0, 0, 0))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side), Image.LANCZOS)
        clean = Image.new("RGB", im.size)             # fresh image: no EXIF/ICC/text
        clean.paste(im)
        buf = io.BytesIO()
        clean.save(buf, "JPEG", quality=90, optimize=True)
        return buf.getvalue(), clean.size


def _gh(args, **kw):
    return subprocess.run(["gh"] + args, capture_output=True, **_NOWIN, **kw)


def _gh_json(path):
    r = _gh(["api", path])
    if r.returncode != 0:
        return None
    return json.loads(r.stdout.decode("utf-8"))


def current_version():
    """Board version currently on main (0 when there is none yet)."""
    r = _gh(["api", "repos/%s/contents/board.json" % REPO, "-H", "Accept: application/vnd.github.raw"])
    if r.returncode != 0:
        return 0
    try:
        return int(json.loads(r.stdout.decode("utf-8")).get("board_version") or 0)
    except Exception:
        return 0


def _put_file(repo, path, data, message, tries=4):
    """Create/update a file on main through the contents API (optimistic concurrency via the file's sha)."""
    last = ""
    for i in range(tries):
        meta = _gh_json("repos/%s/contents/%s" % (repo, path))
        body = {"message": message, "branch": "main", "content": base64.b64encode(data).decode("ascii"),
                "committer": {"name": "EX Inc.", "email": "exinc@hyperion.local"},
                "author": {"name": "EX Inc.", "email": "exinc@hyperion.local"}}
        if meta and meta.get("sha"):
            body["sha"] = meta["sha"]
        r = _gh(["api", "-X", "PUT", "repos/%s/contents/%s" % (repo, path), "--input", "-"],
                input=json.dumps(body).encode("ascii"))
        if r.returncode == 0:
            return
        last = r.stderr.decode("utf-8", "replace")[:200]
        time.sleep(2 + 3 * i)
    raise RuntimeError("could not write %s/%s: %s" % (repo, path, last))


def store_catalog_edit(text, store_jpeg, now=None):
    """The store catalog text with the Emblade screenshot `shot2.jpg` set to this picture and catalog_version + 1.
    Same layout as tools/make_catalog.py writes (indent 1), so nothing else in the file changes."""
    doc = json.loads(text)
    hit = [t for t in doc.get("titles", []) if t.get("id") == STORE_APP]
    if not hit:
        raise RuntimeError("Emblade is not in the store catalog")
    hit[0].setdefault("art", {})[STORE_SHOT] = {"size": len(store_jpeg), "sha256": sha256_bytes(store_jpeg)}
    doc["catalog_version"] = int(doc.get("catalog_version") or 0) + 1
    doc["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now or time.time()))
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def store_update(store_jpeg, log=print, tries=3):
    """Add the picture to the HYPERION DIGITAL EX catalog (picture first, catalog last)."""
    img_path = "assets/apps/%s/%s" % (STORE_APP, STORE_SHOT)
    _put_file(STORE_REPO, img_path, store_jpeg, "Emblade Starheart board picture (store screenshot)")
    for i in range(tries):
        r = _gh(["api", "repos/%s/contents/catalog/catalog.json" % STORE_REPO, "-H", "Accept: application/vnd.github.raw"])
        if r.returncode != 0:
            raise RuntimeError("could not read the store catalog")
        new = store_catalog_edit(r.stdout.decode("utf-8"), store_jpeg)
        v = json.loads(new)["catalog_version"]
        try:
            _put_file(STORE_REPO, "catalog/catalog.json", new.encode("utf-8"),
                      "Catalog %d: Emblade Starheart board picture" % v, tries=1)
            log("store catalog %d updated" % v)
            return v
        except RuntimeError:
            time.sleep(3)           # someone else changed the catalog first: read it again and redo the edit
    raise RuntimeError("could not update the store catalog")


def publish(image_path, version=None, dry_run=False, log=print, progress=None, want_store=True):
    """Owner: post `image_path` as the board picture. Returns {'version', 'store': bool|None}. Resumable: every step
    can be repeated safely."""
    def step(p, m):
        if progress:
            progress(p, m)
    step(10, "Preparing the picture\u2026")
    jpeg, (w, h) = encode_jpeg(image_path, MAX_SIDE)
    if len(jpeg) > MAX_BYTES:
        raise ValueError("The picture is too large")
    version = version or ((0 if dry_run else current_version()) + 1)
    manifest = {"board_version": version, "updated": time.strftime("%Y-%m-%d"),
                "image": {"file": "board.jpg", "sha256": sha256_bytes(jpeg), "size": len(jpeg), "width": w, "height": h,
                          "url": "%s%d/board.jpg" % (ASSET_PREFIX, version)}}
    work = os.path.join(board_dir(), "publish")
    os.makedirs(work, exist_ok=True)
    jpath = os.path.join(work, "board.jpg")
    with open(jpath, "wb") as f:
        f.write(jpeg)
    store_ok = None
    if not dry_run:
        tag = "board-%d" % version
        step(30, "Uploading the picture\u2026")
        if _gh(["release", "view", tag, "--repo", REPO]).returncode == 0:
            r = _gh(["release", "upload", tag, "--repo", REPO, "--clobber", jpath])
        else:
            r = _gh(["release", "create", tag, "--repo", REPO, "--title", "Emblade Starheart board %d" % version,
                     "--notes", "Image board picture %d (shown on the Emblade Starheart home screen)." % version,
                     "--latest=false", jpath])
        if r.returncode != 0:
            raise RuntimeError("upload failed: " + r.stderr.decode("utf-8", "replace")[:200])
        step(60, "Publishing the board\u2026")
        _put_file(REPO, "board.json", (json.dumps(manifest, indent=1) + "\n").encode("ascii"),
                  "board.json: board picture %d" % version)
        log("published %s and board.json" % tag)
    install(jpeg, manifest)                    # the owner's own game shows it straight away
    if want_store and not dry_run:
        step(80, "Adding it to HYPERION DIGITAL EX\u2026")
        store_jpeg, _ = encode_jpeg(image_path, STORE_SIDE)
        try:
            store_update(store_jpeg, log)
            store_ok = True
        except Exception as e:
            log("store update failed: %s" % e)
            store_ok = False
    shutil.rmtree(work, ignore_errors=True)
    return {"version": version, "store": store_ok}
