"""Konto-XP: der echte Kontostand (z. B. „123.456 xp“) aus dem Profilbalken in Lobby/Hauptmenü.

Der Stundenbericht nennt damit, was nach einer Runde wirklich gutgeschrieben wurde – Multiplikator und Siegprämie
inklusive – statt der Punkte, die während der Runde angezeigt werden. Jeder neue Stand wird mit Zeitstempel in
daten/konto_xp.jsonl angehängt.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import ocr

DATEI = Path(__file__).resolve().parents[1] / "daten" / "konto_xp.jsonl"
ORT = {"lobby": (125, 150, 260, 42), "hauptmenue": (112, 206, 270, 38)}


def lesen(img, zustand: str) -> int | None:
    b = ORT.get(zustand)
    if b is None or img is None:
        return None
    h, w = img.shape[:2]
    f, g = w / 1875.0, h / 1360.0
    ber = (int(b[0] * f), int(b[1] * g), int(b[2] * f), int(b[3] * g))
    for sk in (1.0, 3.0):
        for z in ocr.lesen(img, ber, skala=sk):
            m = re.search(r"\d{1,3}(?:[.,]\d{3})+", z.text.replace(" ", ""))
            if m:
                return int(re.sub(r"\D", "", m.group(0)))
    return None


def staende() -> list[dict]:
    out = []
    try:
        for z in DATEI.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(z)
                out.append({**d, "t": float(d["t"]), "xp": int(d["xp"])})
            except Exception:
                continue
    except OSError:
        pass
    out.sort(key=lambda d: d["t"])
    return out


def letzter() -> dict | None:
    s = staende()
    return s[-1] if s else None


def merken(xp: int, **mehr) -> None:
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    with open(DATEI, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 1), "xp": xp, **mehr}, ensure_ascii=False) + "\n")


def zeitraum(von: float, bis: float) -> dict:
    """Zugewinn zwischen zwei Zeitpunkten: jede Gutschrift zählt in die Stunde, in der sie auf dem Konto ankam."""
    s = staende()
    runden, summe, vor = [], 0, None
    for d in s:
        if vor is not None and von <= d["t"] < bis and d["xp"] > vor["xp"]:
            runden.append({**d, "plus": d["xp"] - vor["xp"]})
            summe += d["xp"] - vor["xp"]
        if d["t"] < bis:
            vor = d
    return {"plus": summe, "gutschriften": runden, "stand": vor["xp"] if vor else None}
