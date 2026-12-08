#!/usr/bin/env python3
"""Emblade Starheart(TM) UI art in the AGE OF CHICS style: a gold square tile with Emblade's own portrait
inset, plus the Inno Setup wizard images. The window / exe icon stays the character photo (appicon-*, logo.ico).
Styling follows AGE OF CHICS' tools/make_assets.py (read-only reference); no AOC images are used."""
from __future__ import annotations
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
GOLD = (245, 168, 4)
DARK = (11, 11, 13)
CREAM = (244, 244, 240)
TITLE = "Emblade Starheart\u2122"


def load_font(size, bold=False):
    return ImageFont.truetype(os.path.join(ASSETS, "fonts", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)


def emblem_tile(size):
    photo = Image.open(os.path.join(ASSETS, "emblem_photo.png")).convert("RGB")
    pad = round(size * 0.09)
    inner = size - 2 * pad
    tile = Image.new("RGB", (size, size), GOLD)
    tile.paste(photo.resize((inner, inner), Image.Resampling.LANCZOS), (pad, pad))
    return tile


def make_wizard(tile):
    def tall(w, h):
        im = Image.new("RGB", (w, h), DARK)
        s = int(w * 0.72)
        im.paste(tile.resize((s, s), Image.Resampling.LANCZOS), ((w - s) // 2, int(h * 0.12)))
        d = ImageDraw.Draw(im)
        font = load_font(max(9, w // 14), True)
        bb = d.textbbox((0, 0), TITLE, font=font)
        d.text(((w - (bb[2] - bb[0])) // 2, int(h * 0.12) + s + 12), TITLE, font=font, fill=CREAM)
        return im
    tall(164, 314).save(os.path.join(ASSETS, "wizard_large.bmp"))
    tall(328, 628).save(os.path.join(ASSETS, "wizard_large2x.bmp"))
    tile.resize((55, 55), Image.Resampling.LANCZOS).save(os.path.join(ASSETS, "wizard_small.bmp"))
    tile.resize((110, 110), Image.Resampling.LANCZOS).save(os.path.join(ASSETS, "wizard_small2x.bmp"))


def main():
    tile = emblem_tile(512)
    tile.save(os.path.join(ASSETS, "emblem.png"))
    make_wizard(tile)
    print("ui assets written")


if __name__ == "__main__":
    main()
