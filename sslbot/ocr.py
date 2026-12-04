"""Texterkennung über die eingebaute Windows-OCR (Deutsch). Liefert Wörter und Zeilen mit Positionen."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

import numpy as np

from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter


@dataclass
class Zeile:
    text: str
    x: int
    y: int
    b: int
    h: int

    @property
    def mitte(self) -> tuple[int, int]:
        return self.x + self.b // 2, self.y + self.h // 2


_engine = None


def _motor():
    global _engine
    if _engine is None:
        _engine = OcrEngine.try_create_from_language(Language("de-DE")) or OcrEngine.try_create_from_user_profile_languages()
    return _engine


async def _erkennen(rgb: np.ndarray):
    h, w = rgb.shape[:2]
    rgba = np.dstack([rgb, np.full((h, w), 255, np.uint8)]).astype(np.uint8)
    dw = DataWriter()
    dw.write_bytes(rgba.tobytes())
    bmp = SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), BitmapPixelFormat.RGBA8, w, h, BitmapAlphaMode.PREMULTIPLIED)
    return await _motor().recognize_async(bmp)


def lesen(rgb: np.ndarray, bereich: tuple[int, int, int, int] | None = None, skala: float = 1.0,
          invert: bool = False) -> list[Zeile]:
    """OCR auf einem Bildausschnitt (x, y, b, h). Koordinaten im Ergebnis beziehen sich auf das Gesamtbild."""
    ox = oy = 0
    img = rgb
    if bereich:
        ox, oy, b, h = bereich
        img = rgb[max(0, oy):oy + h, max(0, ox):ox + b]
    if img.size == 0:
        return []
    if invert:
        img = 255 - img
    if skala != 1.0:
        from PIL import Image
        im = Image.fromarray(img)
        img = np.asarray(im.resize((max(1, int(im.width * skala)), max(1, int(im.height * skala))), Image.LANCZOS))
    try:
        erg = asyncio.run(_erkennen(np.ascontiguousarray(img)))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            erg = loop.run_until_complete(_erkennen(np.ascontiguousarray(img)))
        finally:
            loop.close()
    zeilen = []
    for ln in erg.lines:
        ws = list(ln.words)
        if not ws:
            continue
        xs = [w.bounding_rect.x for w in ws]
        ys = [w.bounding_rect.y for w in ws]
        x2 = [w.bounding_rect.x + w.bounding_rect.width for w in ws]
        y2 = [w.bounding_rect.y + w.bounding_rect.height for w in ws]
        zeilen.append(Zeile(ln.text, int(ox + min(xs) / skala), int(oy + min(ys) / skala),
                            int((max(x2) - min(xs)) / skala), int((max(y2) - min(ys)) / skala)))
    return zeilen


def normal(t: str) -> str:
    t = t.lower().replace("ß", "ss")
    return re.sub(r"[^a-z0-9äöü]+", "", t)


def finde(zeilen: list[Zeile], *woerter: str) -> Zeile | None:
    """Erste Zeile, die eines der Wörter (normalisiert) enthält."""
    for w in woerter:
        n = normal(w)
        for z in zeilen:
            if n and n in normal(z.text):
                return z
    return None


def zahl(t: str) -> int | None:
    m = re.search(r"-?\d+", t.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1"))
    return int(m.group()) if m else None
