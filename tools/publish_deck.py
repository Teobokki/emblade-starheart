"""Publish a new official Emblade Starheart(TM) slide pack. One step, no app release.

    python tools/publish_deck.py "new deck.pptx"            # next deck version
    python tools/publish_deck.py "new deck.pdf" --dry-run   # render + manifest only
    python tools/publish_deck.py deck.pptx --bundle         # also replace the deck bundled in the app

Steps: LibreOffice renders the pptx to PDF, poppler renders 150 dpi PNGs, metadata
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import slide_pack  # noqa: E402

REPO = "Teobokki/emblade-starheart"
DPI = 150


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def render(src, out_dir):
    work = tempfile.mkdtemp(prefix="emblade-deck-")
    try:
        if src.lower().endswith(".pdf"):
            pdf = src
        else:
            run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", work, src],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
            pdfs = glob.glob(os.path.join(work, "*.pdf"))
            if not pdfs:
                raise SystemExit("LibreOffice did not produce a PDF")
            pdf = pdfs[0]
        run(["pdftoppm", "-r", str(DPI), "-png", pdf, os.path.join(work, "p")])
        pages = sorted(glob.glob(os.path.join(work, "p-*.png")),
                       key=lambda p: int(os.path.basename(p)[2:-4]))
        if not pages:
            raise SystemExit("no pages rendered")
        from PIL import Image
        os.makedirs(out_dir, exist_ok=True)
        for f in glob.glob(os.path.join(out_dir, "slide-*.png")):
            os.remove(f)
        names = []
        for i, p in enumerate(pages, 1):
            im = Image.open(p).convert("RGB")
            clean = Image.new("RGB", im.size)       # fresh image: drops dpi, text and other metadata
            clean.paste(im)
            dst = os.path.join(out_dir, "slide-%d.png" % i)
            clean.save(dst, "PNG", optimize=True)
            names.append(dst)
        return names
    finally:
        shutil.rmtree(work, ignore_errors=True)


def current_manifest_version():
    try:
        out = subprocess.run(["gh", "api", "repos/%s/contents/slides.json" % REPO, "-H", "Accept: application/vnd.github.raw"],
                             check=True, capture_output=True, text=True).stdout
        return int(json.loads(out).get("deck_version") or 0)
    except Exception:
        return 0


def build_manifest(pngs, version):
    slides = []
    for i, p in enumerate(pngs, 1):
        slides.append({
            "file": "slide-%d.png" % i,
            "sha256": slide_pack.sha256_file(p),
            "size": os.path.getsize(p),
            "url": "https://github.com/%s/releases/download/deck-%d/slide-%d.png" % (REPO, version, i),
        })
    return {"deck_version": version, "slide_count": len(slides), "dpi": DPI,
            "published": time.strftime("%Y-%m-%d"), "slides": slides}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("--deck-version", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--bundle", action="store_true", help="also replace assets/slides in the app source")
    a = ap.parse_args()

    version = a.deck_version or (current_manifest_version() + 1)
    out = os.path.join(ROOT, "deck_build", "deck-%d" % version)
    pngs = render(os.path.abspath(a.deck), out)
    m = build_manifest(pngs, version)
    mpath = os.path.join(out, "slides.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1)
        f.write("\n")
    print("deck-%d: %d slides rendered to %s" % (version, len(pngs), out))
    if a.bundle:
        b = os.path.join(ROOT, "assets", "slides")
        for f in glob.glob(os.path.join(b, "slide-*.png")):
            os.remove(f)
        for p in pngs:
            shutil.copyfile(p, b)
        with open(os.path.join(b, "deck.json"), "w", encoding="utf-8") as f:
            json.dump({"deck_version": version, "slide_count": len(pngs)}, f)
        print("bundled deck replaced")
    if a.dry_run:
        return

    tag = "deck-%d" % version
    notes = "Official Emblade Starheart slide pack, deck %d (%d slides). Used by the app's automatic slide update." % (version, len(pngs))
    run(["gh", "release", "create", tag, "--repo", REPO, "--title", "Emblade Starheart slide pack %d" % version,
         "--notes", notes, "--latest=false"] + pngs)
    # commit slides.json
    subprocess.run(["git", "-C", ROOT, "pull", "-q"], check=False)
    shutil.copyfile(mpath, os.path.join(ROOT, "slides.json"))
    run(["git", "-C", ROOT, "add", "slides.json"])
    run(["git", "-C", ROOT, "-c", "user.name=EX Inc.", "-c", "user.email=exinc@hyperion.local",
         "commit", "-q", "-m", "slides.json: official deck %d (%d slides)" % (version, len(pngs))])
    run(["git", "-C", ROOT, "push", "-q", "origin", "main"])
    print("published", tag, "and slides.json")


if __name__ == "__main__":
    main()
