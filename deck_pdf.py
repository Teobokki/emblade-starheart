"""Live deck rendering for Emblade Starheart(TM): a PDF is the deck, its pages are drawn live in the app.

* pptx -> PDF with LibreOffice (same approach and find-soffice logic as AOC's deck_io),
* PDF -> page images with the bundled PDFium (pypdfium2), cached by the PDF's sha256 so a deck is
  only rendered once,
* strip_pdf() rewrites a PDF through PDFium and blanks its info dictionary, so a published deck
  carries no author, producer or date metadata.

(C)2026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote
import threading
import time

import slide_pack

RENDER_DPI = 150
HERE = os.path.dirname(os.path.abspath(__file__))
_NOWIN = {"creationflags": 0x08000000 | 0x00004000} if os.name == "nt" else {}      # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY


class DeckError(Exception):
    pass


def base_dir():
    return os.path.dirname(slide_pack.app_data_dir())                  # %LOCALAPPDATA%\Emblade Starheart


def render_root():
    d = os.path.join(base_dir(), "render")
    os.makedirs(d, exist_ok=True)
    return d


def sha256_file(path):
    return slide_pack.sha256_file(path)


# ---- LibreOffice (pptx -> pdf) ----------------------------------------------------------------
def find_soffice():
    cands = [os.environ.get("EMBLADE_SOFFICE"), shutil.which("soffice"), shutil.which("soffice.exe")]
    if os.name == "nt":
        if os.path.isdir(os.path.join(HERE, "LibreOffice")):
            cands += glob.glob(os.path.join(HERE, "LibreOffice", "**", "program", "soffice.exe"), recursive=True)
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMW6432"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"), r"C:\Program Files", r"C:\Program Files (x86)"):
            if not base:
                continue
            cands.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
            try:
                for name in os.listdir(base):
                    if name.lower().startswith("libreoffice"):
                        cands.append(os.path.join(base, name, "program", "soffice.exe"))
            except Exception:
                pass
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def convert_pptx_to_pdf(src, dest_pdf, profile_dir=None, timeout=900):
    """LibreOffice headless: pptx -> pdf at dest_pdf. Raises DeckError."""
    soffice = find_soffice()
    if not soffice:
        raise DeckError("LibreOffice (soffice) not found")
    src = os.path.abspath(src)
    work = tempfile.mkdtemp(prefix="emblade-conv-")
    try:
        prof = profile_dir or os.path.join(work, "lo-profile")
        os.makedirs(prof, exist_ok=True)
        uri = "file:///" + quote(prof.replace("\\", "/").lstrip("/"), safe="/:")
        cmd = [soffice, "-env:UserInstallation=" + uri, "--headless", "--nologo", "--nofirststartwizard", "--norestore",
               "--convert-to", "pdf", "--outdir", work, src]
        subprocess.run(cmd, check=False, timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_NOWIN)
        base = os.path.splitext(os.path.basename(src))[0] + ".pdf"
        got = os.path.join(work, base)
        if not os.path.isfile(got):
            pdfs = glob.glob(os.path.join(work, "*.pdf"))
            got = pdfs[0] if pdfs else None
        if not got or os.path.getsize(got) < 100:
            raise DeckError("LibreOffice did not produce a PDF")
        os.makedirs(os.path.dirname(os.path.abspath(dest_pdf)), exist_ok=True)
        shutil.move(got, dest_pdf)
        return dest_pdf
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---- PDF clean-up ----------------------------------------------------------------------------
_INFO_RE = re.compile(rb"<<(?:/(?:CreationDate|ModDate|Creator|Producer|Title|Author|Subject|Keywords)\((?:\\.|[^)\\])*\))+>>")


def strip_pdf(src, dst):
    """Rewrite src through PDFium into dst and blank the document-info dictionary (no producer, dates, author)."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(src)
    new = pdfium.PdfDocument.new()
    try:
        new.import_pages(doc)
        tmp = dst + ".tmp"
        new.save(tmp)
    finally:
        new.close()
        doc.close()
    with open(tmp, "rb") as f:
        data = f.read()
    data = _INFO_RE.sub(lambda m: b"<<" + b" " * (len(m.group(0)) - 4) + b">>", data)      # same length: xref stays valid
    with open(tmp, "wb") as f:
        f.write(data)
    check = pdfium.PdfDocument(tmp)                                    # must still open and have pages
    try:
        if len(check) < 1:
            raise DeckError("stripped PDF has no pages")
    finally:
        check.close()
    os.replace(tmp, dst)
    return dst


def page_count(pdf):
    import pypdfium2 as pdfium
    d = pdfium.PdfDocument(pdf)
    try:
        return len(d)
    finally:
        d.close()


# ---- PDF -> page images ----------------------------------------------------------------------
_pdfium_lock = threading.Lock()


def _save_bitmap(bmp, dst):
    try:
        bmp.to_pil().convert("RGB").save(dst, "PNG", compress_level=1)
        return
    except ImportError:
        pass
    from PySide6.QtGui import QImage
    fmt = {3: QImage.Format_BGR888, 4: QImage.Format_RGB32}.get(bmp.n_channels, QImage.Format_BGR888)
    img = QImage(bytes(bmp.buffer), bmp.width, bmp.height, bmp.stride, fmt).copy()
    if not img.save(dst, "PNG"):
        raise DeckError("could not write a page image")


def _dir_for(sha):
    return os.path.join(render_root(), sha[:24])


def cached_pages(sha):
    """Page image paths for a PDF whose pages were already rendered, else None."""
    d = _dir_for(sha)
    try:
        with open(os.path.join(d, "pages.json"), encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("sha256") != sha or meta.get("dpi") != RENDER_DPI:
            return None
        paths = [os.path.join(d, n) for n in meta["pages"]]
        if paths and all(os.path.isfile(p) and os.path.getsize(p) > 0 for p in paths):
            return paths
    except Exception:
        pass
    return None


def ensure_pages(pdf, sha, progress=None):
    """Render every page of `pdf` (sha256 `sha`) to images, once. Returns the page paths."""
    got = cached_pages(sha)
    if got:
        return got
    import pypdfium2 as pdfium
    final = _dir_for(sha)
    tmp = final + ".tmp"
    with _pdfium_lock:
        got = cached_pages(sha)
        if got:
            return got
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        try:
            doc = pdfium.PdfDocument(pdf)
        except Exception as e:
            raise DeckError("Could not read the deck.\n%s" % e)
        try:
            n = len(doc)
            if n < 1:
                raise DeckError("The deck has no pages.")
            names = []
            for i in range(n):
                if progress:
                    progress(i, n, "Preparing slide %d of %d\u2026" % (i + 1, n))
                page = doc[i]
                try:
                    bmp = page.render(scale=RENDER_DPI / 72.0)
                    name = "page-%03d.png" % (i + 1)
                    _save_bitmap(bmp, os.path.join(tmp, name))
                    names.append(name)
                finally:
                    page.close()
        finally:
            doc.close()
        with open(os.path.join(tmp, "pages.json"), "w", encoding="utf-8") as f:
            json.dump({"sha256": sha, "dpi": RENDER_DPI, "pages": names, "built": int(time.time())}, f)
        shutil.rmtree(final, ignore_errors=True)
        os.rename(tmp, final)
        prune_renders(keep=sha)
        if progress:
            progress(n, n, "Done")
    return cached_pages(sha) or []


def prune_renders(keep, max_keep=3):
    try:
        root = render_root()
        dirs = [os.path.join(root, n) for n in os.listdir(root) if not n.endswith(".tmp")]
        dirs = [d for d in dirs if os.path.isdir(d)]
        dirs.sort(key=lambda d: os.path.getmtime(d), reverse=True)
        keepd = _dir_for(keep)
        for d in dirs[max_keep:]:
            if d != keepd:
                shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass


class BackgroundRender(threading.Thread):
    """Render a deck's pages off the UI thread. `done` is set when the pages are cached (or it failed)."""

    def __init__(self, pdf, sha):
        super().__init__(name="emblade-render", daemon=True)
        self.pdf, self.sha = pdf, sha
        self.error = None
        self.progress = (0, 0)
        self.done = threading.Event()

    def run(self):
        try:
            def prog(i, n, msg):
                self.progress = (i, n)
            ensure_pages(self.pdf, self.sha, prog)
        except BaseException as e:           # never take the app down
            self.error = str(e)
        finally:
            self.done.set()


# ---- posting extra pages (images) onto a deck PDF -------------------------------------------------
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
PAGE_W, PAGE_H = 960.0, 540.0          # same 16:9 point size as the deck's own pages


def compose_slide(img_path, caption, dest_jpg, size=(1920, 1080)):
    """A 16:9 slide: the image fitted on black, the optional name/caption in a soft bottom band."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    src = ImageOps.exif_transpose(Image.open(img_path)).convert("RGB")
    W, H = size
    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    s = min(W / src.width, H / src.height)
    im = src.resize((max(1, int(src.width * s)), max(1, int(src.height * s))), Image.Resampling.LANCZOS)
    x, y = (W - im.width) // 2, (H - im.height) // 2
    canvas.paste(im, (x, y))
    caption = (caption or "").strip()
    if caption:
        fpath = os.path.join(HERE, "assets", "fonts", "DejaVuSans-Bold.ttf")
        try:
            import sys as _sys
            base = getattr(_sys, "_MEIPASS", HERE)
            fpath = os.path.join(base, "assets", "fonts", "DejaVuSans-Bold.ttf")
            font = ImageFont.truetype(fpath, 54)
        except Exception:
            font = ImageFont.load_default()
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        band = 150
        d.rectangle((0, H - band, W, H), fill=(0, 0, 0, 170))
        bb = d.textbbox((0, 0), caption, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        while tw > W - 120 and getattr(font, "size", 0) > 24:
            font = ImageFont.truetype(fpath, font.size - 4)
            bb = d.textbbox((0, 0), caption, font=font)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
        d.text(((W - tw) // 2 - bb[0], H - band + (band - th) // 2 - bb[1]), caption, font=font, fill=(244, 244, 240, 255))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
    canvas.save(dest_jpg, "JPEG", quality=90, optimize=True)
    return dest_jpg


def append_image_pages(base_pdf, jpgs, dest_pdf):
    """base_pdf plus one page per JPEG at the end, saved to dest_pdf (not yet metadata-stripped)."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument.new()
    base = pdfium.PdfDocument(base_pdf)
    try:
        doc.import_pages(base)
        for jpg in jpgs:
            page = doc.new_page(PAGE_W, PAGE_H)
            img = pdfium.PdfImage.new(doc)
            img.load_jpeg(jpg)
            img.set_matrix(pdfium.PdfMatrix().scale(PAGE_W, PAGE_H))
            page.insert_obj(img)
            page.gen_content()
            page.close()
        doc.save(dest_pdf)
    finally:
        base.close()
        doc.close()
    return dest_pdf
