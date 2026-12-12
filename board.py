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


MAX_SCENES = None        # 1.6.7: no limit on board scenes (was 30)
STORE_MAX_SCENES = 7      # store gallery shows at most 7 board scenes (thumbnails do not scroll)
SCENE_RE = re.compile(r"^board-(\d+)-(\d+)\.jpg$")
LEGACY_RE = re.compile(r"^board-(\d+)\.jpg$")


def _check_entry(im):
    url, sha, size = str(im.get("url") or ""), str(im.get("sha256") or "").lower(), int(im.get("size") or 0)
    if not url.startswith(ASSET_PREFIX) or ".." in url or len(url) > 300:
        raise ValueError("board image url not allowed")
    if not re.fullmatch(r"[0-9a-f]{64}", sha) or not (0 < size <= MAX_BYTES):
        raise ValueError("bad board image hash/size")
    return {"url": url, "sha256": sha, "size": size,
            "width": int(im.get("width") or 0), "height": int(im.get("height") or 0)}


def validate(m):
    """Cleaned board manifest or ValueError. Scenes come from "scenes" (1.6.1+, up to 7); a 1.6.0 board.json
    without it is one scene = "image". "image" is always scene 1 so 1.6.0 players keep working."""
    if not isinstance(m, dict):
        raise ValueError("board.json is not an object")
    v = int(m.get("board_version"))
    im = m.get("image")
    if v < 1 or not isinstance(im, dict):
        raise ValueError("bad board.json")
    scenes = m.get("scenes")
    if isinstance(scenes, list) and scenes:
        if (MAX_SCENES is not None and len(scenes) > MAX_SCENES) or not all(isinstance(x, dict) for x in scenes):
            raise ValueError("bad scenes list")
        scenes = [_check_entry(x) for x in scenes]
    else:
        scenes = [_check_entry(im)]
    return {"board_version": v, "updated": str(m.get("updated") or "")[:40], "image": scenes[0], "scenes": scenes}


# ---- player side -------------------------------------------------------------------------------------
def _http_get(url, user_agent, timeout):
    req = Request(url, headers={"User-Agent": user_agent, "Cache-Control": "no-cache"})
    with urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:     # TLS verification stays on
        return r.read(MAX_BYTES + 1)


def _scene_path(v, i):
    return os.path.join(board_dir(), "board-%d-%d.jpg" % (v, i))


def cached_scenes():
    """(paths, version, updated): the verified cached scenes in order, or ([], 0, "")."""
    try:
        d = board_dir()
        m = validate(_read_json(os.path.join(d, "board.json")))
        v = m["board_version"]
        out = []
        for i, sc in enumerate(m["scenes"], 1):
            p = _scene_path(v, i)
            if not os.path.isfile(p) and i == 1:
                p = os.path.join(d, "board-%d.jpg" % v)        # cache written by 1.6.0
            if os.path.isfile(p) and os.path.getsize(p) == sc["size"]:
                out.append(p)
            else:
                break                                          # missing later scene: show the ones before it
        if out:
            return out, v, m["updated"]
    except Exception:
        pass
    return [], 0, ""


def cached():
    """(path, version, updated) of the first cached scene, or None (1.6.0 name, kept for callers)."""
    paths, v, upd = cached_scenes()
    return (paths[0], v, upd) if paths else None


def stamp():
    """Cheap change marker for the GUI timer (mtime of the cached board.json); 0 when the board is empty."""
    try:
        return os.stat(os.path.join(board_dir(), "board.json")).st_mtime_ns
    except OSError:
        return 0


def install_scenes(blobs, manifest):
    """Install verified scene pictures + manifest into the cache (pictures first, board.json last)."""
    d = board_dir()
    v = manifest["board_version"]
    for i, b in enumerate(blobs, 1):
        p = _scene_path(v, i)
        with open(p + ".tmp", "wb") as f:
            f.write(b)
        os.replace(p + ".tmp", p)
    legacy = os.path.join(d, "board-%d.jpg" % v)       # 1.6.0 name of the first picture
    with open(legacy + ".tmp", "wb") as f:
        f.write(blobs[0])
    os.replace(legacy + ".tmp", legacy)
    with open(os.path.join(d, "board.json.tmp"), "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    os.replace(os.path.join(d, "board.json.tmp"), os.path.join(d, "board.json"))
    for n in os.listdir(d):                          # keep only the current board
        m1, m2 = SCENE_RE.match(n), LEGACY_RE.match(n)
        if (m1 and int(m1.group(1)) != v) or (m2 and int(m2.group(1)) != v):
            try:
                os.remove(os.path.join(d, n))
            except OSError:
                pass


def install(jpeg_bytes, manifest):
    install_scenes([jpeg_bytes], manifest)


def check_picture(b):
    from PIL import Image
    with Image.open(io.BytesIO(b)) as im:
        im.verify()
    with Image.open(io.BytesIO(b)) as im:
        return im.size


def sync(user_agent, timeout=15):
    """Fetch board.json and, when newer than the cache, every scene picture. Returns 'updated' | 'current'.
    Raises on network trouble or a failed check (the caller keeps showing the cached scenes)."""
    raw = _http_get(MANIFEST_URL + "?t=%d" % int(time.time()), user_agent, timeout)
    m = validate(json.loads(raw.decode("utf-8")))
    have = cached_scenes()
    if have[0] and have[1] >= m["board_version"]:
        return "current"
    blobs = []
    for sc in m["scenes"]:
        data = _http_get(sc["url"], user_agent, max(timeout, 60))
        if len(data) != sc["size"] or sha256_bytes(data) != sc["sha256"]:
            raise ValueError("board picture failed its size/sha256 check")
        check_picture(data)
        blobs.append(data)
    install_scenes(blobs, m)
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


def _delete_file(repo, path, message):
    meta = _gh_json("repos/%s/contents/%s" % (repo, path))
    if not meta or not meta.get("sha"):
        return
    body = {"message": message, "branch": "main", "sha": meta["sha"],
            "committer": {"name": "EX Inc.", "email": "exinc@hyperion.local"},
            "author": {"name": "EX Inc.", "email": "exinc@hyperion.local"}}
    r = _gh(["api", "-X", "DELETE", "repos/%s/contents/%s" % (repo, path), "--input", "-"],
            input=json.dumps(body).encode("ascii"))
    if r.returncode != 0:
        raise RuntimeError("could not delete %s/%s" % (repo, path))


def store_shot_name(i):
    """Store screenshot file for scene i (1-based): shot2.jpg .. shot8.jpg. shot0/shot1 are the official screenshots."""
    return "shot%d.jpg" % (i + 1)


def store_catalog_edit(text, store_jpegs, now=None):
    """The store catalog text with the Emblade screenshots shot2..shot(1+N) set to the scenes, older board
    screenshots beyond N removed (shot0/shot1 untouched), and catalog_version + 1.
    Same layout as tools/make_catalog.py writes (indent 1), so nothing else in the file changes."""
    doc = json.loads(text)
    hit = [t for t in doc.get("titles", []) if t.get("id") == STORE_APP]
    if not hit:
        raise RuntimeError("Emblade is not in the store catalog")
    art = hit[0].setdefault("art", {})
    for i, b in enumerate(store_jpegs, 1):
        art[store_shot_name(i)] = {"size": len(b), "sha256": sha256_bytes(b)}
    for i in range(len(store_jpegs) + 1, 16):          # drop board screenshots beyond the new count (incl. older ones)
        art.pop(store_shot_name(i), None)
    doc["catalog_version"] = int(doc.get("catalog_version") or 0) + 1
    doc["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now or time.time()))
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def store_update(store_jpegs, log=print, tries=3):
    """Add the scenes to the HYPERION DIGITAL EX catalog (pictures first, catalog last, stale ones removed after)."""
    base = "assets/apps/%s/" % STORE_APP
    for i, b in enumerate(store_jpegs, 1):
        _put_file(STORE_REPO, base + store_shot_name(i), b, "Emblade Starheart board scene %d (store screenshot)" % i)
    ver = None
    for i in range(tries):
        r = _gh(["api", "repos/%s/contents/catalog/catalog.json" % STORE_REPO, "-H", "Accept: application/vnd.github.raw"])
        if r.returncode != 0:
            raise RuntimeError("could not read the store catalog")
        new = store_catalog_edit(r.stdout.decode("utf-8"), store_jpegs)
        v = json.loads(new)["catalog_version"]
        try:
            _put_file(STORE_REPO, "catalog/catalog.json", new.encode("utf-8"),
                      "Catalog %d: Emblade Starheart board scenes" % v, tries=1)
            log("store catalog %d updated" % v)
            ver = v
            break
        except RuntimeError:
            time.sleep(3)           # someone else changed the catalog first: read it again and redo the edit
    if ver is None:
        raise RuntimeError("could not update the store catalog")
    for i in range(len(store_jpegs) + 1, 16):     # tidy: files no longer listed in the catalog
        try:
            _delete_file(STORE_REPO, base + store_shot_name(i), "Remove old Emblade Starheart board scene")
        except Exception as e:
            log("could not remove old store screenshot %s: %s" % (store_shot_name(i), e))
    return ver


def publish(image_paths, version=None, dry_run=False, log=print, progress=None, want_store=True):
    """Owner: post the scenes (1..7 pictures, in order) as the board. `image_paths` may also be one path.
    Returns {'version', 'store': bool|None, 'scenes': n}. Resumable: every step can be repeated safely."""
    def step(p, m):
        if progress:
            progress(p, m)
    if isinstance(image_paths, str):
        image_paths = [image_paths]
    image_paths = list(image_paths)
    if not image_paths:
        raise ValueError("Add at least one scene")
    if MAX_SCENES is not None and len(image_paths) > MAX_SCENES:
        raise ValueError("%d scenes max" % MAX_SCENES)
    step(5, "Preparing the scenes\u2026")
    jpegs, sizes = [], []
    for i, p in enumerate(image_paths, 1):
        j, wh = encode_jpeg(p, MAX_SIDE)
        if len(j) > MAX_BYTES:
            raise ValueError("Scene %d is too large" % i)
        jpegs.append(j)
        sizes.append(wh)
        step(5 + int(15 * i / len(image_paths)), "Preparing scene %d of %d\u2026" % (i, len(image_paths)))
    version = version or ((0 if dry_run else current_version()) + 1)
    scenes = [{"file": "scene-%d.jpg" % i, "sha256": sha256_bytes(j), "size": len(j), "width": wh[0], "height": wh[1],
               "url": "%s%d/scene-%d.jpg" % (ASSET_PREFIX, version, i)} for i, (j, wh) in enumerate(zip(jpegs, sizes), 1)]
    manifest = {"board_version": version, "updated": time.strftime("%Y-%m-%d"),
                "image": dict(scenes[0]),          # 1.6.0 players read this: the first scene
                "scenes": scenes}
    work = os.path.join(board_dir(), "publish")
    os.makedirs(work, exist_ok=True)
    files = []
    for i, j in enumerate(jpegs, 1):
        fp = os.path.join(work, "scene-%d.jpg" % i)
        with open(fp, "wb") as f:
            f.write(j)
        files.append(fp)
    first = os.path.join(work, "board.jpg")        # 1.6.0 players fetch image.url = .../board.jpg
    shutil.copyfile(files[0], first)
    store_ok = None
    if not dry_run:
        tag = "board-%d" % version
        step(30, "Uploading the scenes\u2026")
        up = [first] + files
        if _gh(["release", "view", tag, "--repo", REPO]).returncode == 0:
            r = _gh(["release", "upload", tag, "--repo", REPO, "--clobber"] + up)
        else:
            r = _gh(["release", "create", tag, "--repo", REPO, "--title", "Emblade Starheart board %d" % version,
                     "--notes", "Image board %d: %d scene(s), shown on the Emblade Starheart home screen." % (version, len(files)),
                     "--latest=false"] + up)
        if r.returncode != 0:
            raise RuntimeError("upload failed: " + r.stderr.decode("utf-8", "replace")[:200])
        step(60, "Publishing the board\u2026")
        _put_file(REPO, "board.json", (json.dumps(manifest, indent=1) + "\n").encode("ascii"),
                  "board.json: board %d (%d scenes)" % (version, len(files)))
        log("published %s and board.json" % tag)
    install_scenes(jpegs, manifest)            # the owner's own game shows it straight away
    if want_store and not dry_run:
        step(80, "Adding the scenes to HYPERION DIGITAL EX\u2026")
        store_jpegs = [encode_jpeg(p, STORE_SIDE)[0] for p in image_paths[:STORE_MAX_SCENES]]   # store: first 7 scenes
        try:
            store_update(store_jpegs, log)
            store_ok = True
        except Exception as e:
            log("store update failed: %s" % e)
            store_ok = False
    shutil.rmtree(work, ignore_errors=True)
    return {"version": version, "store": store_ok, "scenes": len(jpegs)}
