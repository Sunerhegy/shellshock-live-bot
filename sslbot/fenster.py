"""Fenster von ShellShock Live finden, Bild holen (PrintWindow, stört das Spiel nicht) und Eingaben senden.

Koordinaten sind immer Client-Pixel des Spielfensters. Für feste HUD-Stellen rechnet `rel()` von der
Basisgröße 1875x1360 (so wurde das Spiel beim Erkunden gemessen) auf die aktuelle Größe um.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import numpy as np

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
try:
    user32.SetProcessDPIAware()
except Exception:
    pass

TITEL = "ShellShockLive"
BASIS_B, BASIS_H = 1875, 1360

VK = {"links": 0x25, "hoch": 0x26, "rechts": 0x27, "runter": 0x28, "leer": 0x20, "enter": 0x0D, "esc": 0x1B,
      "tab": 0x09, "a": 0x41, "d": 0x44, "w": 0x57, "s": 0x53, "q": 0x51, "e": 0x45, "shift": 0x10}
ERWEITERT = {0x25, 0x26, 0x27, 0x28}


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("a", ctypes.c_int32), ("b", ctypes.c_int32),
                ("c", ctypes.c_uint32), ("d", ctypes.c_uint32)]


class Fenster:
    def __init__(self) -> None:
        self.h = 0
        self.haengt_seit = None
        self.log_fn = None

    def _haenger(self) -> bool:
        """(12.12. 03:51–04:33: ShellShockLive „Keine Rückmeldung“ nach 29 h Laufzeit, PrintWindow blockierte den
        Bot 40 min ohne eine Logzeile): Fenster hängt -> kein Bild holen; nach 120 s den Prozess DIESES Fensters beenden,
        schritt() startet das Spiel dann über Steam neu."""
        try:
            haengt = bool(user32.IsHungAppWindow(self.h))
        except Exception:
            return False
        if not haengt:
            if self.haengt_seit is not None and self.log_fn:
                self.log_fn(f"Spielfenster reagiert wieder (hing {time.time() - self.haengt_seit:.0f} s)")
            self.haengt_seit = None
            return False
        jetzt = time.time()
        if self.haengt_seit is None:
            self.haengt_seit = jetzt
            if self.log_fn:
                self.log_fn("Spielfenster reagiert nicht (Keine Rückmeldung) – warte bis 120 s")
        elif jetzt - self.haengt_seit > 120:
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(self.h, ctypes.byref(pid))
            if pid.value:
                k32 = ctypes.windll.kernel32
                hp = k32.OpenProcess(0x0001, False, pid.value)
                if hp:
                    k32.TerminateProcess(hp, 1)
                    k32.CloseHandle(hp)
                if self.log_fn:
                    self.log_fn(f"Spiel hing {jetzt - self.haengt_seit:.0f} s – Prozess {pid.value} beendet, "
                                f"Neustart über Steam folgt")
            self.haengt_seit = None
            time.sleep(3)
        return True

    def finden(self) -> bool:
        self.h = user32.FindWindowW(None, TITEL)
        return bool(self.h)

    def offen(self) -> bool:
        return bool(self.h) and bool(user32.IsWindow(self.h))

    def client(self) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        user32.GetClientRect(self.h, ctypes.byref(r))
        p = wintypes.POINT(0, 0)
        user32.ClientToScreen(self.h, ctypes.byref(p))
        return p.x, p.y, r.right, r.bottom

    def normalgroesse(self) -> bool:
        """Client auf 1875x1360 zurücksetzen. Das Fenster stand bei 1779 bzw. 1746 px Breite – alle
        festen Menü-Koordinaten (Einstellungs-Panel, Bereit-Haken, Rauswerfen) sind auf 1875 gemessen und lagen
        daneben (Bereit-Haken falsch gelesen, Steam-Profile statt Rauswerfen). True = Größe geändert."""
        if not self.offen() or user32.IsIconic(self.h) or user32.IsZoomed(self.h):
            return False
        w, h = self.groesse()
        if (w, h) == (BASIS_B, BASIS_H) or w <= 0 or h <= 0:
            return False
        r = wintypes.RECT()
        user32.GetWindowRect(self.h, ctypes.byref(r))
        ow = (r.right - r.left) + (BASIS_B - w)
        oh = (r.bottom - r.top) + (BASIS_H - h)
        user32.SetWindowPos(self.h, 0, r.left, r.top, ow, oh, 0x0004 | 0x0010)
        time.sleep(0.8)
        return True

    def groesse(self) -> tuple[int, int]:
        _, _, w, h = self.client()
        return w, h

    def rel(self, x: float, y: float) -> tuple[int, int]:
        """Basis-Koordinate (1875x1360) -> aktuelle Client-Koordinate."""
        w, h = self.groesse()
        return int(round(x * w / BASIS_B)), int(round(y * h / BASIS_H))

    def vorne(self) -> bool:
        return user32.GetForegroundWindow() == self.h

    def nach_vorne(self) -> None:
        if self.vorne():
            return
        user32.keybd_event(0x12, 0, 0, 0)
        user32.SetForegroundWindow(self.h)
        user32.keybd_event(0x12, 0, 2, 0)
        time.sleep(0.15)

    def bild(self) -> np.ndarray | None:
        """RGB-Bild des Client-Bereichs (H x W x 3, uint8)."""
        if not self.offen():
            return None
        if self._haenger():
            time.sleep(1.0)
            return None
        if user32.IsIconic(self.h):
            user32.ShowWindow(self.h, 9)
            time.sleep(1.0)
        _, _, w, h = self.client()
        if w < 50 or h < 50:
            return None
        hdc = user32.GetDC(self.h)
        mdc = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
        gdi32.SelectObject(mdc, bmp)
        user32.PrintWindow(self.h, mdc, 3)
        bih = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bih), 0)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(self.h, hdc)
        a = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
        return a[:, :, 2::-1].copy()

    def taste(self, name: str, n: int = 1, halten: float = 0.03, pause: float = 0.025) -> None:
        self.nach_vorne()
        vk = VK.get(name, name) if isinstance(name, str) else name
        sc = user32.MapVirtualKeyW(vk, 0)
        ext = 1 if vk in ERWEITERT else 0
        for _ in range(max(0, n)):
            user32.keybd_event(vk, sc, ext, 0)
            time.sleep(halten)
            user32.keybd_event(vk, sc, ext | 2, 0)
            time.sleep(pause)

    def text(self, t: str) -> None:
        self.nach_vorne()
        for ch in t:
            r = user32.VkKeyScanW(ord(ch))
            vk, shift = r & 0xFF, (r >> 8) & 1
            sc = user32.MapVirtualKeyW(vk, 0)
            if shift:
                user32.keybd_event(0x10, 0, 0, 0)
            user32.keybd_event(vk, sc, 0, 0)
            time.sleep(0.02)
            user32.keybd_event(vk, sc, 2, 0)
            if shift:
                user32.keybd_event(0x10, 0, 2, 0)
            time.sleep(0.02)

    def _maus(self, x: int, y: int) -> None:
        x0, y0, _, _ = self.client()
        user32.SetCursorPos(int(x0 + x), int(y0 + y))

    def klick(self, x: int, y: int, warten: float = 0.08) -> None:
        self.nach_vorne()
        self._maus(x, y)
        time.sleep(warten)
        user32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.05)

    def ziehen(self, x1: int, y1: int, x2: int, y2: int, dauer: float = 0.35, loslassen: bool = True) -> None:
        self.nach_vorne()
        self._maus(x1, y1)
        time.sleep(0.05)
        user32.mouse_event(2, 0, 0, 0, 0)
        schritte = max(6, int(dauer / 0.015))
        for i in range(1, schritte + 1):
            self._maus(x1 + (x2 - x1) * i / schritte, y1 + (y2 - y1) * i / schritte)
            time.sleep(dauer / schritte)
        if loslassen:
            user32.mouse_event(4, 0, 0, 0, 0)

    def maus_los(self) -> None:
        user32.mouse_event(4, 0, 0, 0, 0)

    def rad(self, x: int, y: int, klicks: int) -> None:
        self.nach_vorne()
        self._maus(x, y)
        user32.mouse_event(0x0800, 0, 0, int(120 * klicks), 0)
