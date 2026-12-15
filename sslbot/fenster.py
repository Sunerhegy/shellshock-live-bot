"""Fenster von ShellShock Live finden, Bild holen (PrintWindow, stört das Spiel nicht) und Eingaben senden.

Koordinaten sind immer Client-Pixel des Spielfensters. Für feste HUD-Stellen rechnet `rel()` von der
Basisgröße 1875x1360 (so wurde das Spiel beim Erkunden gemessen) auf die aktuelle Größe um.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

import numpy as np

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
kernel32.GetTickCount.restype = wintypes.DWORD


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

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
        self.sanft = True
        self._schub = None
        self._ein_t = 0.0
        self._ein_tick = 0
        self._haelt = False
        self._bot_pos = None
        self._nutzer_t = 0.0
        self._sperre = threading.RLock()
        threading.Thread(target=self._rueckgabe_lauf, name="rueckgabe", daemon=True).start()

    def _eigene_eingabe(self) -> None:
        self._ein_t = time.time()
        self._ein_tick = kernel32.GetTickCount()

    def nutzer_pause(self) -> float:
        """Sekunden seit der letzten echten Maus-/Tasteneingabe des Nutzers (eigene Eingaben zählen nicht)."""
        return time.time() - self._nutzer_t

    def nutzer_aktiv(self, s: float = 120.0) -> bool:
        return self.sanft and self.nutzer_pause() < s

    def _schub_auf(self) -> None:
        """Vor der ersten Eingabe eines Schubs: Fenster + Maus des Nutzers merken, kurze Tipp-Pause abwarten."""
        if not self.sanft or self._schub is not None:
            self._ein_t = time.time()
            return
        bis = time.time() + getattr(self, "schub_warte_s", 0.8)
        while time.time() < bis and self.nutzer_pause() < 0.5:
            time.sleep(0.05)
        with self._sperre:
            p = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(p))
            self._schub = {"fg": user32.GetForegroundWindow(), "pos": (p.x, p.y)}
            self._ein_t = time.time()

    def zurueckgeben(self) -> None:
        """Fenster und Maus des Nutzers wiederherstellen (nur, wenn er sie nicht selbst schon bewegt hat)."""
        with self._sperre:
            s, self._schub = self._schub, None
            if not s:
                return
            try:
                p = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(p))
                x0, y0, w, h = self.client()
                innen = x0 <= s["pos"][0] < x0 + w and y0 <= s["pos"][1] < y0 + h
                unbewegt = self._bot_pos is not None and abs(p.x - self._bot_pos[0]) + abs(p.y - self._bot_pos[1]) < 6
                war_spiel = s["fg"] == self.h
                if unbewegt and not (innen and war_spiel):
                    user32.SetCursorPos(int(s["pos"][0]), int(s["pos"][1]))
                if not war_spiel and s["fg"] and user32.IsWindow(s["fg"]) and self.vorne():
                    self._fenster_vor(s["fg"])
            except Exception:
                pass
            self._bot_pos = None
            self._ein_tick = kernel32.GetTickCount()

    def _rueckgabe_lauf(self) -> None:
        li = _LASTINPUT(ctypes.sizeof(_LASTINPUT), 0)
        alt = 0
        while True:
            time.sleep(0.08)
            try:
                user32.GetLastInputInfo(ctypes.byref(li))
                if li.dwTime != alt:
                    alt = li.dwTime
                    if self._schub is None and li.dwTime > self._ein_tick + 60:
                        self._nutzer_t = time.time()
                if self._schub is not None and not self._haelt and time.time() - self._ein_t > 0.7:
                    self.zurueckgeben()
            except Exception:
                pass

    @staticmethod
    def _fenster_vor(h) -> None:
        """Fenster nach vorne ohne Alt-Tastendruck (der öffnete im Programm des Nutzers die Menüleiste)."""
        g = user32.GetForegroundWindow()
        if g == h:
            return
        ich = kernel32.GetCurrentThreadId()
        tg = user32.GetWindowThreadProcessId(g, None) if g else 0
        an = bool(tg and tg != ich and not user32.IsHungAppWindow(g) and user32.AttachThreadInput(ich, tg, True))
        try:
            user32.BringWindowToTop(h)
            user32.SetForegroundWindow(h)
        finally:
            if an:
                user32.AttachThreadInput(ich, tg, False)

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
                try:
                    import subprocess
                    ps = ("Get-CimInstance Win32_Process -Filter \"Name='UnityCrashHandler64.exe'\" | "
                          f"Where-Object {{ $_.CommandLine -match '--attach {pid.value}( |$)' }} | "
                          "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
                    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                                   timeout=30, capture_output=True, creationflags=0x08000000)
                except Exception:
                    pass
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
        self._schub_auf()
        if self.vorne():
            return
        if self.sanft:
            self._fenster_vor(self.h)
            for _ in range(8):
                if self.vorne():
                    time.sleep(0.28)
                    self._ein_t = time.time()
                    return
                time.sleep(0.02)
        user32.keybd_event(0x12, 0, 0, 0)
        user32.SetForegroundWindow(self.h)
        user32.keybd_event(0x12, 0, 2, 0)
        time.sleep(0.15)

    def _sicher_vorne(self) -> bool:
        """Eingaben nur, wenn das Spiel wirklich vorne ist – sonst landen Klicks/Tasten im Programm des Nutzers
        (z. B. offene Windows-Suche lässt kein anderes Fenster nach vorne)."""
        for v in range(3):
            self.nach_vorne()
            if self.vorne():
                return True
            time.sleep(0.25)
        if self.log_fn and time.time() - getattr(self, "_nv_t", 0) > 30:
            self._nv_t = time.time()
            self.log_fn("Spiel kommt nicht nach vorne (anderes Fenster hält den Fokus) – Eingabe ausgelassen")
        return False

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
        if not self._sicher_vorne():
            return
        vk = VK.get(name, name) if isinstance(name, str) else name
        sc = user32.MapVirtualKeyW(vk, 0)
        ext = 1 if vk in ERWEITERT else 0
        for _ in range(max(0, n)):
            user32.keybd_event(vk, sc, ext, 0)
            time.sleep(halten)
            user32.keybd_event(vk, sc, ext | 2, 0)
            self._eigene_eingabe()
            time.sleep(pause)

    def text(self, t: str) -> None:
        if not self._sicher_vorne():
            return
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
            self._eigene_eingabe()
            time.sleep(0.02)

    def _maus(self, x: int, y: int) -> None:
        self._schub_auf()
        x0, y0, _, _ = self.client()
        user32.SetCursorPos(int(x0 + x), int(y0 + y))
        self._bot_pos = (int(x0 + x), int(y0 + y))
        self._eigene_eingabe()

    def klick(self, x: int, y: int, warten: float = 0.08) -> None:
        if not self._sicher_vorne():
            return
        self._maus(x, y)
        time.sleep(warten)
        user32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(4, 0, 0, 0, 0)
        self._eigene_eingabe()
        time.sleep(0.05)

    def ziehen(self, x1: int, y1: int, x2: int, y2: int, dauer: float = 0.35, loslassen: bool = True) -> None:
        if not self._sicher_vorne():
            return
        self._maus(x1, y1)
        time.sleep(0.05)
        self._haelt = True
        user32.mouse_event(2, 0, 0, 0, 0)
        schritte = max(6, int(dauer / 0.015))
        for i in range(1, schritte + 1):
            self._maus(x1 + (x2 - x1) * i / schritte, y1 + (y2 - y1) * i / schritte)
            time.sleep(dauer / schritte)
        if loslassen:
            user32.mouse_event(4, 0, 0, 0, 0)
            self._haelt = False
        self._eigene_eingabe()

    def maus_los(self) -> None:
        user32.mouse_event(4, 0, 0, 0, 0)
        self._haelt = False
        self._eigene_eingabe()

    def rad(self, x: int, y: int, klicks: int) -> None:
        if not self._sicher_vorne():
            return
        self._maus(x, y)
        user32.mouse_event(0x0800, 0, 0, int(120 * klicks), 0)
        self._eigene_eingabe()
