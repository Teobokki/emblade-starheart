"""Publish a new official Emblade Starheart(TM) slide pack. One step, no app release.

    python tools/publish_deck.py "new deck.pptx"            # next deck version
    python tools/publish_deck.py "new deck.pdf" --dry-run   # render + manifest only
    python tools/publish_deck.py deck.pptx --bundle         # also replace the deck bundled in the app

Steps: LibreOffice renders the pptx to PDF, poppler (or PDFium) renders 150 dpi PNGs, metadata
is stripped, a GitHub release `deck-<N>` gets the PNGs, and slides.json on main is
updated to point at it. The raw pptx is never uploaded. Players pick the new pack
up on startup or with UPDATE GAME.
(C)2026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE) if os.path.basename(HERE).lower() == "tools" else HERE
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import slide_pack  # noqa: E402
import deck_pdf  # noqa: E402

REPO = "Teobokki/emblade-starheart"
PUBLISH_ACCOUNT = "Teobokki"
DPI = 150
BUILD_ROOT = os.environ.get("EMBLADE_BUILD_DIR") or os.path.join(ROOT, "deck_build")
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}   # CREATE_NO_WINDOW: never flash a console


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **_NOWIN, **kw)


JOB_NAME = "emblade-owner-kill-children-with-me"
_JOB_HANDLES = []


def tie_children_to_this_process():
    """Windows: put this process in a job that kills every child (LibreOffice, gh) when this process ends,
    so a closed app never leaves a half-finished render or upload behind. Returns True when active."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        job = k32.CreateJobObjectW(None, JOB_NAME)
        if not job:
            return False

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("a", "b", "c", "d", "e", "f")]

        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = EXT()
        info.BasicLimitInformation.LimitFlags = 0x2000      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return False
        if not k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
            return False
        _JOB_HANDLES.append(job)       # keep the handle open for the life of this process
        return True
    except Exception:
        return False


def find_soffice():
    return deck_pdf.find_soffice()


def make_official_pdf(src, dest_pdf):
    """pptx (or pdf) -> metadata-stripped official PDF at dest_pdf. LibreOffice does the conversion."""
    work = tempfile.mkdtemp(prefix="emblade-deck-")
    try:
        if src.lower().endswith(".pdf"):
            raw = src
        else:
            raw = os.path.join(work, "deck.pdf")
            deck_pdf.convert_pptx_to_pdf(src, raw, profile_dir=os.environ.get("EMBLADE_LO_PROFILE") or None)
        os.makedirs(os.path.dirname(os.path.abspath(dest_pdf)), exist_ok=True)
        deck_pdf.strip_pdf(raw, dest_pdf)
        return dest_pdf
    finally:
        shutil.rmtree(work, ignore_errors=True)


def rasterize(pdf, work):
    """PDF -> p-<n>.png at DPI. poppler when present, otherwise PDFium (pypdfium2; PIL or Qt writes the PNG)."""
    if shutil.which("pdftoppm"):
        run(["pdftoppm", "-r", str(DPI), "-png", pdf, os.path.join(work, "p")])
        return
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    try:
        for i in range(len(doc)):
            page = doc[i]
            bmp = page.render(scale=DPI / 72.0)
            dst = os.path.join(work, "p-%d.png" % (i + 1))
            try:
                bmp.to_pil().save(dst)
            except ImportError:
                _save_bitmap_qt(bmp, dst)
            page.close()
    finally:
        doc.close()


def _save_bitmap_qt(bmp, dst):
    from PySide6.QtGui import QImage
    fmt = {3: QImage.Format_BGR888, 4: QImage.Format_RGB32}.get(bmp.n_channels, QImage.Format_BGR888)
    img = QImage(bytes(bmp.buffer), bmp.width, bmp.height, bmp.stride, fmt).copy()
    if not img.save(dst, "PNG"):
        raise RuntimeError("could not write page image")


def _strip_png_chunks(path):
    """Keep only the chunks a PNG needs to display (drops pHYs, tEXt, iTXt, tIME, eXIf, ...)."""
    import struct
    keep = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS"}
    data = open(path, "rb").read()
    out, pos = [data[:8]], 8
    while pos + 8 <= len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        if kind in keep:
            out.append(data[pos:pos + 12 + n])
        pos += 12 + n
    with open(path, "wb") as f:
        f.write(b"".join(out))


def _clean_png(src, dst):
    """Re-save a page image with no metadata (dpi, text chunks) at all."""
    try:
        from PIL import Image
    except ImportError:
        from PySide6.QtGui import QImage
        im = QImage(src).convertToFormat(QImage.Format_RGB888)
        im.setDotsPerMeterX(0)
        im.setDotsPerMeterY(0)
        if im.isNull() or not im.save(dst, "PNG"):
            raise RuntimeError("could not write slide image")
        _strip_png_chunks(dst)
        return
    im = Image.open(src).convert("RGB")
    clean = Image.new("RGB", im.size)       # fresh image: drops dpi, text and other metadata
    clean.paste(im)
    clean.save(dst, "PNG", compress_level=6)


def gh_login():
    """Login the gh CLI is signed in as (None if not signed in). Never reads or prints the token."""
    try:
        r = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True, timeout=60, **_NOWIN)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def require_publisher():
    who = gh_login()
    if who != PUBLISH_ACCOUNT:
        raise RuntimeError("gh is signed in as %r; publishing needs %s" % (who, PUBLISH_ACCOUNT))


def _render_log(msg):
    cb = RENDER_LOG[0]
    if cb:
        try:
            cb(msg)
        except Exception:
            pass


RENDER_LOG = [None]


def render(src, out_dir):
    work = tempfile.mkdtemp(prefix="emblade-deck-")
    try:
        if src.lower().endswith(".pdf"):
            pdf = src
        else:
            soffice = find_soffice()
            if not soffice:
                raise RuntimeError("LibreOffice (soffice) not found")
            profile = os.path.join(work, "lo-profile").replace("\\", "/")
            run([soffice, "-env:UserInstallation=file:///" + profile.lstrip("/"), "--headless", "--norestore",
                 "--convert-to", "pdf", "--outdir", work, src],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900)
            pdfs = glob.glob(os.path.join(work, "*.pdf"))
            if not pdfs:
                raise RuntimeError("LibreOffice did not produce a PDF")
            pdf = pdfs[0]
        rasterize(pdf, work)
        pages = sorted(glob.glob(os.path.join(work, "p-*.png")),
                       key=lambda p: int(os.path.basename(p)[2:-4]))
        if not pages:
            raise RuntimeError("no pages rendered")
        os.makedirs(out_dir, exist_ok=True)
        for f in glob.glob(os.path.join(out_dir, "slide-*.png")):
            os.remove(f)
        names = []
        for i, p in enumerate(pages, 1):
            dst = os.path.join(out_dir, "slide-%d.png" % i)
            _clean_png(p, dst)
            names.append(dst)
        _render_log("rendered %d slides" % len(names))
        return names
    finally:
        shutil.rmtree(work, ignore_errors=True)


def current_manifest_version():
    return int(current_manifest().get("deck_version") or 0)


def current_manifest():
    try:
        out = subprocess.run(["gh", "api", "repos/%s/contents/slides.json" % REPO, "-H", "Accept: application/vnd.github.raw"],
                             check=True, capture_output=True, text=True, **_NOWIN).stdout
        return json.loads(out)
    except Exception:
        return {}


def build_manifest(pngs, version, source_sha=None, pdf=None):
    slides = []
    for i, p in enumerate(pngs, 1):
        slides.append({
            "file": "slide-%d.png" % i,
            "sha256": slide_pack.sha256_file(p),
            "size": os.path.getsize(p),
            "url": "https://github.com/%s/releases/download/deck-%d/slide-%d.png" % (REPO, version, i),
        })
    m = {"deck_version": version, "slide_count": len(slides), "dpi": DPI,
         "published": time.strftime("%Y-%m-%d"), "slides": slides}
    if pdf:
        m["pages"] = len(slides)
        m["pdf"] = {"file": "deck.pdf", "sha256": slide_pack.sha256_file(pdf), "size": os.path.getsize(pdf),
                    "url": "https://github.com/%s/releases/download/deck-%d/deck.pdf" % (REPO, version)}
    if source_sha:
        m["source_sha256"] = source_sha     # extra key, ignored by the app; lets publishers skip an unchanged deck
    return m


def put_manifest(mpath, version, count):
    """Update slides.json on main. With a local clone use git; otherwise the GitHub contents API (no git needed)."""
    msg = "slides.json: official deck %d (%d slides)" % (version, count)
    if os.path.isdir(os.path.join(ROOT, ".git")):
        subprocess.run(["git", "-C", ROOT, "pull", "-q"], check=False)
        shutil.copyfile(mpath, os.path.join(ROOT, "slides.json"))
        run(["git", "-C", ROOT, "add", "slides.json"])
        run(["git", "-C", ROOT, "-c", "user.name=EX Inc.", "-c", "user.email=exinc@hyperion.local", "commit", "-q", "-m", msg])
        run(["git", "-C", ROOT, "push", "-q", "origin", "main"])
        return
    import base64
    sha = subprocess.run(["gh", "api", "repos/%s/contents/slides.json" % REPO, "--jq", ".sha"],
                         capture_output=True, text=True, **_NOWIN).stdout.strip()
    with open(mpath, "rb") as f:
        body = {"message": msg, "branch": "main", "content": base64.b64encode(f.read()).decode("ascii"),
                "committer": {"name": "EX Inc.", "email": "exinc@hyperion.local"},
                "author": {"name": "EX Inc.", "email": "exinc@hyperion.local"}}
    if sha:
        body["sha"] = sha
    run(["gh", "api", "-X", "PUT", "repos/%s/contents/slides.json" % REPO, "--input", "-"],
        input=json.dumps(body).encode("ascii"), stdout=subprocess.DEVNULL)


def release_exists(tag):
    return subprocess.run(["gh", "release", "view", tag, "--repo", REPO], capture_output=True, **_NOWIN).returncode == 0


def publish(deck, version=None, dry_run=False, bundle=False, source_sha=None, log=print, on_rendered=None,
            official_pdf=None):
    """Publish `deck` (pptx or pdf) as the next official deck: a metadata-stripped PDF plus PNG slide packs
    (the PNGs keep older app versions working). Returns (version, slide_count). Never uploads the pptx."""
    if not dry_run:
        require_publisher()
    version = version or (current_manifest_version() + 1)
    out = os.path.join(BUILD_ROOT, "deck-%d" % version)
    os.makedirs(out, exist_ok=True)
    pdf = os.path.join(out, "deck.pdf")
    if official_pdf:
        shutil.copyfile(official_pdf, pdf)               # already built and stripped by the caller
    else:
        make_official_pdf(os.path.abspath(deck), pdf)
    pngs = render(pdf, out)
    m = build_manifest(pngs, version, source_sha, pdf=pdf)
    mpath = os.path.join(out, "slides.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1)
        f.write("\n")
    log("deck-%d: %d slides rendered to %s" % (version, len(pngs), out))
    if on_rendered:
        on_rendered(version, pngs, m)
    if bundle:
        b = os.path.join(ROOT, "assets", "slides")
        for f in glob.glob(os.path.join(b, "slide-*.png")):
            os.remove(f)
        for p in pngs:
            shutil.copyfile(p, os.path.join(b, os.path.basename(p)))
        with open(os.path.join(b, "deck.json"), "w", encoding="utf-8") as f:
            json.dump({"deck_version": version, "slide_count": len(pngs)}, f)
        d = os.path.join(ROOT, "assets", "deck")
        os.makedirs(d, exist_ok=True)
        shutil.copyfile(pdf, os.path.join(d, "official.pdf"))
        with open(os.path.join(d, "deck.json"), "w", encoding="utf-8") as f:
            json.dump({"deck_version": version, "slide_count": len(pngs), "sha256": m["pdf"]["sha256"]}, f)
        log("bundled deck replaced")
    if dry_run:
        return version, len(pngs)
    tag = "deck-%d" % version
    files = [pdf] + pngs
    if release_exists(tag):          # a previous attempt died after creating the release: finish it
        run(["gh", "release", "upload", tag, "--repo", REPO, "--clobber"] + files)
    else:
        notes = "Official Emblade Starheart deck %d (%d slides): the deck PDF plus slide images. Used by the app's automatic deck update." % (version, len(pngs))
        run(["gh", "release", "create", tag, "--repo", REPO, "--title", "Emblade Starheart deck %d" % version,
             "--notes", notes, "--latest=false"] + files)
    put_manifest(mpath, version, len(pngs))
    log("published %s and slides.json" % tag)
    return version, len(pngs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("--deck-version", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--bundle", action="store_true", help="also replace assets/slides in the app source")
    a = ap.parse_args()
    publish(a.deck, a.deck_version, a.dry_run, a.bundle, slide_pack.sha256_file(a.deck) if a.deck.lower().endswith(".pptx") else None)


if __name__ == "__main__":
    main()
