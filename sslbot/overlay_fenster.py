"""Overlay über dem ShellShock-Live-Fenster – zeigt, was der Bot beim letzten Schuss erkannt und
berechnet hat (Boden, Panzer, Banden, Löcher, geplante Bahn, Endpunkt, Kennzahlen).

Durchsichtig, immer oben, klick-durchlässig (WS_EX_TRANSPARENT) und nur sichtbar, wenn das Spiel im Vordergrund ist.
Der Bot nimmt seine Bilder per PrintWindow direkt vom Spielfenster auf – das Overlay stört die Erkennung nicht.
Start: der Bot startet es selbst (sslbot/overlay_daten.starten), Aufruf: pythonw overlay_fenster.py <Bot-PID>.
An/Aus: Schalter „Anzeige im Spiel“ im Dashboard (Einstellung spiel.overlay, wirkt sofort).
Legende:  türkis = erkannter Boden   grün = ich   rot = Gegner   gelb = Banden   blau = Schwarzes Loch
          orange/hellblau = Portale  lila = x2/x3   gold = Kisten/Drohnen   weiß = geplante Bahn   X = Einschlag
          Kreuz im Kreis = Endpunkt nach Rollen/Ausrollen
"""
import ctypes
import ctypes.wintypes as W
import json
import sys
import time
import tkinter as tk
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent
PFAD = BASIS / "daten" / "overlay.json"
TITEL = "ShellShockLive"
KEY = "#010203"

u = ctypes.windll.user32
k32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    u.SetProcessDPIAware()

ELTERN = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 0
IMMER = "--immer" in sys.argv
SICHTBAR = "--sichtbar" in sys.argv
u.WindowFromPoint.argtypes = [W.POINT]
u.WindowFromPoint.restype = W.HWND
u.GetAncestor.argtypes = [W.HWND, W.UINT]
u.GetAncestor.restype = W.HWND


def unverdeckt(h, rect) -> bool:
    """liegt an mindestens 4 von 5 Stellen wirklich das Spiel obenauf? (das Overlay selbst ist klick-durchlässig)"""
    x, y, b, hh = rect
    n = 0
    for fx, fy in ((.5, .3), (.15, .2), (.85, .2), (.2, .75), (.8, .75)):
        g = u.WindowFromPoint(W.POINT(int(x + b * fx), int(y + hh * fy)))
        n += bool(g) and u.GetAncestor(g, 2) == h
    return n >= 4


def eltern_lebt() -> bool:
    if not ELTERN:
        return True
    h = k32.OpenProcess(0x1000, False, ELTERN)
    if not h:
        return False
    code = W.DWORD()
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value == 259


def spiel_rect():
    h = u.FindWindowW(None, TITEL)
    if not h or u.IsIconic(h):
        return None, None
    r = W.RECT()
    u.GetClientRect(h, ctypes.byref(r))
    p = W.POINT(0, 0)
    u.ClientToScreen(h, ctypes.byref(p))
    return h, (p.x, p.y, r.right, r.bottom)


class Overlay:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("SSL-Overlay")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.config(bg=KEY)
        self.root.attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(self.root, bg=KEY, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        self.root.update_idletasks()
        hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        ex = u.GetWindowLongW(hwnd, -20)
        u.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20 | 0x80 | 0x08000000)
        self.hwnd = hwnd
        self.rect = None
        self.daten_t = 0.0
        self.daten = None
        self.sichtbar = True
        self.root.after(200, self.takt)

    def txt(self, x, y, t, farbe="#ffffff", groesse=13, anker="nw"):
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1), (2, 0), (0, 2)):
            self.c.create_text(x + dx, y + dy, text=t, fill="#000000", font=("Segoe UI", groesse, "bold"), anchor=anker)
        self.c.create_text(x, y, text=t, fill=farbe, font=("Segoe UI", groesse, "bold"), anchor=anker)

    def zeichnen(self) -> None:
        c = self.c
        c.delete("all")
        d = self.daten
        if not d or not self.rect:
            return
        _, _, cw, ch = self.rect
        sx = cw / max(1, d.get("breite") or cw)
        sy = ch / max(1, d.get("hoehe") or ch)
        P = lambda x, y: (x * sx, y * sy)
        bb, bh = d.get("breite") or 1875, d.get("hoehe") or 1360
        if abs((cw / max(1, ch)) / (bb / bh) - 1) > 0.012:
            sy = sx
            P = lambda x, y: (x * sx, ch - (bh - y) * sx)
        alter = time.time() - max(d.get("t", 0), d.get("t_ergebnis") or 0)
        st = d.get("boden_schritt", 3)
        pts = []
        for i, y in enumerate(d.get("boden") or []):
            if y is None:
                if len(pts) >= 4:
                    c.create_line(*pts, fill="#00e5ff", width=2)
                pts = []
                continue
            pts += list(P(i * st, y))
        if len(pts) >= 4:
            c.create_line(*pts, fill="#00e5ff", width=2)
        for kx, ky, kr in [k for k in d.get("kreise") or [] if None not in k]:
            x, y = P(kx, ky)
            c.create_oval(x - kr * sx, y - kr * sy, x + kr * sx, y + kr * sy, outline="#ffee00", width=2)
        for s_ in [s for s in d.get("striche") or [] if None not in s]:
            c.create_line(*P(s_[0], s_[1]), *P(s_[2], s_[3]), fill="#ffee00", width=3)
        for lx, ly, lr in [l for l in d.get("loecher") or [] if None not in l]:
            x, y = P(lx, ly)
            c.create_oval(x - lr * sx, y - lr * sy, x + lr * sx, y + lr * sy, outline="#3a6bff", width=2, dash=(6, 4))
        for i, p_ in enumerate(d.get("portale") or []):
            if None in p_:
                continue
            x, y = P(p_[0], p_[1])
            r = (p_[2] if len(p_) > 2 else 30) * sx
            c.create_oval(x - r, y - r, x + r, y + r, outline=("#ff9900" if i % 2 == 0 else "#66ccff"), width=2)
        for m in d.get("mal") or []:
            if None in m:
                continue
            x, y = P(m[0], m[1])
            r = (m[2] if len(m) > 2 else 25) * sx
            c.create_oval(x - r, y - r, x + r, y + r, outline="#d050ff", width=2)
        for b in d.get("bonus") or []:
            if None in b[:2]:
                continue
            x, y = P(b[0], b[1])
            c.create_rectangle(x - 12, y - 12, x + 12, y + 12, outline="#ffc000", width=2)
        for q in d.get("boden_kisten") or []:
            if None in q[:2]:
                continue
            x, y = P(q[0], q[1])
            fa = "#40ff40" if q[2] == "heil" else "#ff4040"
            c.create_rectangle(x - 16, y - 16, x + 16, y + 16, outline=fa, width=3, dash=(() if q[3] else (4, 3)))
            self.txt(x, y - 20, "Kiste" if q[3] else "Kiste (Luft)", fa, 10, "s")
        plan = d.get("plan") or {}
        for i, (gx, gy, name) in enumerate(d.get("gegner") or []):
            if gx is None:
                continue
            x, y = P(gx, gy)
            ziel = plan.get("ziel") == i
            c.create_rectangle(x - 22, y - 14, x + 22, y + 10, outline=("#ff2020" if not ziel else "#ff00ff"),
                               width=(2 if not ziel else 4))
            self.txt(x, y + 14, f"{i}", "#ff8080" if not ziel else "#ff66ff", 11, "n")
        if d.get("ich"):
            x, y = P(*d["ich"])
            c.create_rectangle(x - 22, y - 14, x + 22, y + 10, outline="#20ff40", width=3)
        s_ = d.get("schaden") or {}
        ist = d.get("schaden_echt")
        for i, (gx, gy, name) in enumerate(d.get("gegner") or []):
            if gx is None or i >= len(s_.get("gegner") or []):
                continue
            x, y = P(gx, gy)
            v = s_["gegner"][i]
            t = f"≈ {v}" + (f"  →  {ist[i]}" if ist and i < len(ist) else "")
            self.txt(x, y - 46, t, "#ffb020" if v >= 10 else "#b0b0b0", 20 if v >= 10 else 14, "s")
            if (s_.get("sperre") or [])[i:i + 1] == [True]:
                self.txt(x, y - 78, "Bande schirmt ab", "#ff60ff", 11, "s")
        if s_.get("ich") and d.get("ich"):
            x, y = P(*d["ich"])
            self.txt(x, y - 46, f"ich: ≈ {s_['ich']}", "#ff5050", 16, "s")
        bahn = [q for q in plan.get("bahn") or [] if None not in q]
        vo = d.get("vorstellung") or {}
        if vo.get("bahnen"):
            self.vorstellung(vo, P, sx, sy)
        elif len(bahn) >= 2:
            stueck = [bahn[0]]
            for a, b_ in zip(bahn, bahn[1:]):
                if abs(b_[0] - a[0]) + abs(b_[1] - a[1]) > 90:
                    if len(stueck) >= 2:
                        c.create_line(*[v for q in stueck for v in P(*q)], fill="#ffffff", width=2, dash=(8, 4))
                    x1, y1 = P(*a)
                    x2, y2 = P(*b_)
                    c.create_oval(x1 - 6, y1 - 6, x1 + 6, y1 + 6, outline="#ffffff", width=2)
                    c.create_oval(x2 - 6, y2 - 6, x2 + 6, y2 + 6, outline="#ffffff", width=2)
                    stueck = [b_]
                else:
                    stueck.append(b_)
            if len(stueck) >= 2:
                c.create_line(*[v for q in stueck for v in P(*q)], fill="#ffffff", width=2, dash=(8, 4))
            ex, ey = P(*bahn[-1])
            c.create_line(ex - 10, ey - 10, ex + 10, ey + 10, fill="#ff3030", width=3)
            c.create_line(ex - 10, ey + 10, ex + 10, ey - 10, fill="#ff3030", width=3)
        for q in d.get("echt") or []:
            x, y = P(q[0], q[1])
            c.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#30ff30", outline="#004000")
        en = plan.get("ende")
        if en and None not in en and bahn and not vo.get("bahnen") and abs(en[0] - bahn[-1][0]) > 6:
            x, y = P(*en)
            c.create_oval(x - 11, y - 11, x + 11, y + 11, outline="#ff9900", width=3)
            c.create_line(x - 7, y, x + 7, y, fill="#ff9900", width=2)
            c.create_line(x, y - 7, x, y + 7, fill="#ff9900", width=2)
        if alter > 25:
            c.delete("all")
        z = []
        z.append(f"{d.get('waffe_de') or d.get('waffe')}")
        if vo.get("schritte"):
            z.append("So stellt er sich den Schuss vor:")
            z += [f"   {t}" for _, t in vo["schritte"]]
        elif d.get("modell"):
            z.append(f"Flugmodell: {d['modell']}")
        if plan:
            ziel = plan.get("ziel")
            zt = (f"Gegner {ziel} {plan.get('ziel_name') or ''}".strip() if ziel is not None and ziel >= 0 and
                  (plan.get("wert") or 0) >= 10 else ("Kiste/Drohne" if ziel is not None and ziel < 0 else "nur Bande"))
            z.append(f"Winkel {d.get('winkel')}°, Stärke {d.get('staerke')}, Ziel: {zt}{plan.get('extras') or ''}")
            z.append(f"Sicherheit: {plan.get('haertetest')} von 4 Proben mit kleinen Messfehlern treffen noch (Planwert {plan.get('wert')})")
        else:
            z.append(f"Kein Plan gefunden, Notschuss {d.get('winkel')}° / {d.get('staerke')}")
        z.append(f"Wind {d.get('wind')}   erkannt: {len(d.get('gegner') or [])} Gegner, {len(d.get('kreise') or [])} Ringe, "
                 f"{len(d.get('striche') or [])} Striche, {len(d.get('loecher') or [])} Löcher, "
                 f"{len(d.get('portale') or []) // 2} Portale")
        z.append(f"Ergebnis: {d.get('ergebnis') or '…'}   (vor {alter:.0f} s)")
        z += d.get("genau") or []
        if alter > 25:
            z.insert(0, f"LETZTER ZUG (vor {alter:.0f} s) – Zeichnung ausgeblendet, neuer Plan im eigenen Zug")
        elif str(d.get("ergebnis") or "").startswith("Zug läuft"):
            z.insert(0, "VORLÄUFIGER PLAN – vor Fahrt/Kiste/Waffenwechsel, der Schuss kann noch anders werden")
        y0 = 60 * ch / 1360
        for i, t in enumerate(z):
            fa = "#ffe070" if i == 0 else "#ffffff"
            if i == 0 and (alter > 25 or str(d.get("ergebnis") or "").startswith("Zug läuft")):
                fa = "#ff9040"
            self.txt(12, y0 + i * 21, t, fa)
        self.txt(12, y0 + len(z) * 21 + 2,
                 "weiß = geplante Bahn · orange = Teile, Regen, Rollweg · roter Kreis = Wirkradius · grau gestrichelt = nur geschätzt · "
                 "grüne Punkte = echter Flug · lila Kasten = Ziel", "#b0b0b0", 10)

    def linie(self, punkte, P, **k) -> None:
        """Linienzug; an Portal-Sprüngen (> 90 px) unterbrochen"""
        stueck = []
        for q in punkte:
            if stueck and abs(q[0] - stueck[-1][0]) + abs(q[1] - stueck[-1][1]) > 90:
                if len(stueck) >= 2:
                    self.c.create_line(*[v for a in stueck for v in P(*a)], **k)
                stueck = []
            stueck.append(q)
        if len(stueck) >= 2:
            self.c.create_line(*[v for a in stueck for v in P(*a)], **k)

    def vorstellung(self, vo, P, sx, sy) -> None:
        c = self.c
        for p in vo.get("geschaetzt") or []:
            self.linie(p, P, fill="#b8b8b8", width=1, dash=(3, 4))
        for x, y, r, art in vo.get("wirkung") or []:
            a, b = P(x, y)
            c.create_oval(a - r * sx, b - r * sy, a + r * sx, b + r * sy, outline="#ff4040",
                          width={"ring": 4, "ende": 2}.get(art, 1), dash=(() if art in ("ring", "ende") else (4, 4)))
        for x1, y1, x2, y2, art in vo.get("faelle") or []:
            c.create_line(*P(x1, y1), *P(x2, y2), width=(3 if art == "trifft" else 1), arrow="last",
                          fill={"trifft": "#ff9900", "zu": "#ff60ff"}.get(art, "#c08040"), dash=(() if art == "trifft" else (3, 4)))
        for x1, y1, x2, y2 in vo.get("strahlen") or []:
            c.create_line(*P(x1, y1), *P(x2, y2), fill="#ff9900", width=3, arrow="last")
        for i, p in enumerate(vo.get("bahnen") or []):
            self.linie(p, P, fill="#ffffff", width=(3 if i == 0 else 1), dash=(() if i == 0 else (6, 3)))
        for p in vo.get("teile") or []:
            self.linie(p, P, fill="#ff9900", width=2)
        for p in vo.get("rollweg") or []:
            c.create_line(*[v for a in p for v in P(*a)], fill="#ff9900", width=4, arrow="last")
        for n, (x, y, art) in enumerate(vo.get("kontakte") or [], 1):
            a, b = P(x, y)
            c.create_oval(a - 10, b - 10, a + 10, b + 10, fill="#202020", width=2,
                          outline={"bande": "#ffee00", "boden": "#00e5ff"}.get(art, "#ff9900"))
            c.create_text(a, b, text=str(n), fill="#ffffff", font=("Segoe UI", 10, "bold"))
        for x, y, _ in vo.get("punkte") or []:
            a, b = P(x, y)
            c.create_oval(a - 5, b - 5, a + 5, b + 5, fill="#ff9900", outline="#000000")
        for p in (vo.get("bahnen") or [])[:1]:
            a, b = P(*p[-1])
            c.create_line(a - 9, b - 9, a + 9, b + 9, fill="#ff3030", width=3)
            c.create_line(a - 9, b + 9, a + 9, b - 9, fill="#ff3030", width=3)

    def takt(self) -> None:
        if not eltern_lebt():
            self.root.destroy()
            return
        h, rect = spiel_rect()
        vorne = h is not None and (IMMER or u.GetForegroundWindow() in (h, self.hwnd)
                                   or (SICHTBAR and rect is not None and unverdeckt(h, rect)))
        if not vorne or rect is None:
            if self.sichtbar:
                self.root.withdraw()
                self.sichtbar = False
            self.root.after(500, self.takt)
            return
        if not self.sichtbar:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self.sichtbar = True
        neu = False
        if rect != self.rect:
            self.rect = rect
            x, y, w, hh = rect
            self.root.geometry(f"{w}x{hh}+{x}+{y}")
            neu = True
        try:
            mt = PFAD.stat().st_mtime
            if mt != self.daten_t:
                self.daten = json.loads(PFAD.read_text(encoding="utf-8"))
                self.daten_t = mt
                neu = True
        except Exception:
            pass
        if neu or int(time.time()) % 2 == 0:
            self.zeichnen()
        self.root.after(400, self.takt)


if __name__ == "__main__":
    Overlay().root.mainloop()
