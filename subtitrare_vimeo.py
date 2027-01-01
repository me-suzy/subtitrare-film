"""Subtitrare SRT peste filmul din Chrome, sincronizata automat cu playerul.

Pornire: dublu-click pe acest fisier, apoi pui filmul pe tot ecranul (fullscreen).

Windows stie in fiecare moment la ce secunda a ajuns filmul din Chrome (aceleasi
date ca in panoul de volum/media). Scriptul citeste acea pozitie, deci subtitrarea
urmeaza singura pauza, derularea si viteza de redare.

Taste (functioneaza si in fullscreen):
    Ctrl+F8  = subtitrarea apare cu 0,2 sec mai devreme
    Ctrl+F9  = subtitrarea apare cu 0,2 sec mai tarziu
"""
import argparse
import bisect
import ctypes
import json
import os
import re
import subprocess
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, font as tkfont

FOLDER = Path(__file__).resolve().parent
CONFIG_FILE = FOLDER / "subtitrare_vimeo_config.json"
BROWSERS = ("chrome.exe", "msedge.exe", "brave.exe")
DEFAULT_CONFIG = {
    "srt": "www-titrari-ro-110308-Wait_Until_Dark_(1967)-23_976_FPS.srt",
    "film": "Wait Until Dark",  # titlul filmului, asa cum apare in Chrome
    "durata": 0,                # durata in secunde; 0 = filmul e recunoscut doar dupa titlu
    # Secunde adaugate la timpii din fiecare SRT. 0.9 = masurat pe filmul de pe Vimeo,
    # acelasi decalaj la inceputul, mijlocul si finalul filmului.
    "decalaje": {"www-titrari-ro-110308-Wait_Until_Dark_(1967)-23_976_FPS.srt": 0.9},
    # Pentru filme cu scene taiate: liste [secunda din SRT, decalaj de acolo inainte].
    "taieturi": {},
    "marime": 100,              # marimea textului, in procente
}
STEP = 0.2
TRANSPARENT = "#000000"
OUTLINE = "#010101"

# --------------------------------------------------------------- subtitrarea


def seconds(value):
    h, m, s, ms = re.match(r"\s*(\d+):(\d+):(\d+)[,.](\d+)", value).groups()
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000


def load_srt(path):
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250", errors="replace")  # subtitrarile romanesti vechi
    text = text.translate(str.maketrans("şţŞŢ", "șțȘȚ"))
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        i = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if i is None:
            continue
        start, end = lines[i].split("-->", 1)
        body = "\n".join(lines[i + 1:]).strip()
        italic = body.startswith("<i>")
        body = re.sub(r"<[^>]*>|\{\\[^}]*\}", "", body).strip()
        if body:
            cues.append((seconds(start), seconds(end), body, italic))
    if not cues:
        raise ValueError("fișierul nu conține replici SRT valide")
    return sorted(cues)


def shift_cues(cues, segments):
    """Muta replicile dupa montajul filmului; se adauga peste corectia manuala."""
    shifted = []
    for start, end, text, italic in cues:
        delta = 0.0
        for since, value in sorted(segments):
            if start >= since:
                delta = value
        shifted.append((start + delta, end + delta, text, italic))
    return sorted(shifted)


# --------------------------------------------------- pozitia filmului (Windows)

# Fara ghilimele duble in acest text: este trimis ca argument in linia de comanda.
PS_READER = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($o, $t) { $k = $as.MakeGenericMethod($t).Invoke($null, @($o)); if ($k.Wait(3000)) { $k.Result } }
$MT = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$PT = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
$mgr = Wait-Op ($MT::RequestAsync()) $MT
while (Get-Process -Id PARENT_PID -ErrorAction SilentlyContinue) {
  $list = @()
  foreach ($s in $mgr.GetSessions()) {
    try {
      $p = Wait-Op ($s.TryGetMediaPropertiesAsync()) $PT
      $t = $s.GetTimelineProperties(); $i = $s.GetPlaybackInfo()
      $list += @{ app = $s.SourceAppUserModelId; title = $p.Title; pos = $t.Position.TotalSeconds; end = $t.EndTime.TotalSeconds
        upd = $t.LastUpdatedTime.ToUnixTimeMilliseconds() / 1000; playing = ($i.PlaybackStatus.ToString() -eq 'Playing'); rate = $i.PlaybackRate }
    } catch { }
  }
  [Console]::Out.WriteLine((ConvertTo-Json -Compress -InputObject @($list)))
  Start-Sleep -Milliseconds 200
}
"""


class MediaReader(threading.Thread):
    """Citeste continuu sesiunile media raportate de Windows."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sessions = []
        self.received = 0.0
        self.process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             PS_READER.replace("PARENT_PID", str(os.getpid()))],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)

    def run(self):
        for line in self.process.stdout:
            try:
                self.sessions = json.loads(line.decode("utf-8"))
                self.received = time.time()
            except ValueError:
                pass

    def film(self, app, title, duration=0):
        """Sesiunea filmului cautat; cea care ruleaza are prioritate.

        Durata ajuta cand site-ul schimba titlul in timpul filmului (de ex. ok.ru
        afiseaza pentru scurt timp "Реклама")."""
        if time.time() - self.received > 5:
            return None
        found = [s for s in self.sessions if app in (s["app"] or "").lower()
                 and (title.lower() in (s["title"] or "").lower()
                      or (duration and abs(s["end"] - duration) < 2))]
        return max(found, key=lambda s: (s["playing"], s["upd"]), default=None)

    @staticmethod
    def position(session):
        pos = session["pos"]
        if session["playing"]:
            pos += (time.time() - session["upd"]) * (session["rate"] or 1.0)
        return pos

    def close(self):
        self.process.terminate()


# ------------------------------------------------------- fereastra fullscreen

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
MONITORPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORPROC, wintypes.LPARAM]


def process_name(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size))
        return os.path.basename(buffer.value).lower()
    finally:
        kernel32.CloseHandle(handle)


def monitors():
    rects = []

    def add(_monitor, _dc, rect, _data):
        r = rect.contents
        rects.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORPROC(add), 0)
    return rects


def fullscreen_browser():
    """Monitorul pe care un browser ocupa tot ecranul (F11 / fullscreen), sau None."""
    for monitor in monitors():
        left, top, right, bottom = monitor
        # Mai multe puncte, ca panoul nostru sa nu poata ascunde filmul de test.
        for fx, fy in ((0.5, 0.5), (0.1, 0.5), (0.9, 0.5)):
            point = wintypes.POINT(int(left + (right - left) * fx), int(top + (bottom - top) * fy))
            hwnd = user32.GetAncestor(user32.WindowFromPoint(point), 2)
            if not hwnd:
                continue
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            if (r.left, r.top, r.right, r.bottom) == monitor and process_name(hwnd) in BROWSERS:
                return monitor
    return None


class Hotkeys(threading.Thread):
    """Ctrl+F8 / Ctrl+F9, active si cand filmul este in fullscreen."""

    def __init__(self):
        super().__init__(daemon=True)
        self.pending = []

    def run(self):
        user32.RegisterHotKey(None, 1, 0x0002, 0x77)
        user32.RegisterHotKey(None, 2, 0x0002, 0x78)
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0312:
                self.pending.append(-STEP if message.wParam == 1 else STEP)


# ----------------------------------------------------------------- aplicatia


class App:
    def __init__(self, options, defaults=DEFAULT_CONFIG, config_file=CONFIG_FILE):
        self.options = options
        self.config_file = config_file
        self.config = dict(defaults)
        try:
            self.config.update(json.loads(config_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.cues, self.starts = [], []
        self.shown = None
        self.monitor = None
        self.note, self.note_until = "", 0.0
        self.media = MediaReader()
        self.hotkeys = Hotkeys()

        self.root = tk.Tk()
        self.build_panel()
        self.build_overlay()
        self.open_srt(FOLDER / self.config["srt"])
        self.media.start()
        self.hotkeys.start()

    # Panoul de control
    def build_panel(self):
        root = self.root
        root.title("Subtitrare film")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.status, self.film_text = tk.StringVar(), tk.StringVar()
        self.srt_text, self.offset_text = tk.StringVar(), tk.StringVar()
        tk.Label(root, textvariable=self.status, font=("Segoe UI", 12, "bold"), wraplength=460).pack(padx=16, pady=(14, 4))
        tk.Label(root, textvariable=self.film_text, font=("Segoe UI", 10), wraplength=460).pack(padx=16)
        tk.Label(root, textvariable=self.srt_text, font=("Segoe UI", 9), fg="#1f4e78", wraplength=460).pack(padx=16, pady=(6, 8))
        row = tk.Frame(root)
        row.pack(pady=4)
        for text, delta in (("−1 s", -1), ("−0,2 s", -STEP), ("+0,2 s", STEP), ("+1 s", 1)):
            tk.Button(row, text=text, width=8, command=lambda d=delta: self.adjust(d)).pack(side="left", padx=3)
        tk.Label(root, textvariable=self.offset_text, font=("Segoe UI", 9)).pack()
        tk.Label(root, text="− mai devreme (Ctrl+F8)      + mai târziu (Ctrl+F9)", font=("Segoe UI", 9), fg="#666").pack()
        row = tk.Frame(root)
        row.pack(pady=(10, 14))
        tk.Button(row, text="Text mai mic", command=lambda: self.resize(-10)).pack(side="left", padx=3)
        tk.Button(row, text="Text mai mare", command=lambda: self.resize(10)).pack(side="left", padx=3)
        tk.Button(row, text="Altă subtitrare…", command=self.choose_srt).pack(side="left", padx=3)

    # Textul de peste film
    def build_overlay(self):
        self.overlay = tk.Toplevel(self.root)
        self.overlay.overrideredirect(True)
        self.overlay.attributes("-topmost", True, "-transparentcolor", TRANSPARENT)
        self.canvas = tk.Canvas(self.overlay, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.overlay.update_idletasks()
        hwnd = user32.GetAncestor(self.overlay.winfo_id(), 2)
        # layered + click-through + fara buton in taskbar + nu preia focusul
        style = user32.GetWindowLongW(hwnd, -20) | 0x80000 | 0x20 | 0x80 | 0x08000000
        user32.SetWindowLongW(hwnd, -20, style)
        self.overlay.withdraw()

    def draw(self, monitor, text, italic):
        wanted = (monitor, text, italic, self.config["marime"])
        if wanted == self.shown:
            return
        self.shown = wanted
        self.canvas.delete("all")
        if not monitor or not text:
            self.overlay.withdraw()
            return
        left, top, right, bottom = monitor
        width, screen_height = right - left, bottom - top
        size = max(14, int(screen_height * 0.05 * self.config["marime"] / 100))
        font = tkfont.Font(root=self.root, family="Arial", size=-size, weight="bold",
                           slant="italic" if italic else "roman")
        height = size * 6
        # Deasupra barei de comenzi a playerului
        y = bottom - int(screen_height * 0.075) - height
        self.overlay.geometry(f"{width}x{height}+{left}+{y}")
        border = max(2, size // 16)
        common = dict(text=text, font=font, anchor="s", justify="center", width=int(width * 0.9))
        for dx in (-border, 0, border):
            for dy in (-border, 0, border):
                if dx or dy:
                    self.canvas.create_text(width // 2 + dx, height - border * 2 + dy, fill=OUTLINE, **common)
        self.canvas.create_text(width // 2, height - border * 2, fill="#FFFFFF", **common)
        self.overlay.deiconify()
        self.overlay.lift()

    # Setari
    @property
    def offset(self):
        return self.config["decalaje"].get(self.srt.name, 0.0)

    def save(self):
        self.config_file.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def show_offset(self):
        self.offset_text.set(f"Corecție: {self.offset:+.1f} s".replace(".", ","))

    def adjust(self, delta):
        self.config["decalaje"][self.srt.name] = round(self.offset + delta, 2)
        self.save()
        self.show_offset()
        self.note = f"[ {self.offset_text.get()} ]"
        self.note_until = time.time() + 1.5

    def resize(self, delta):
        self.config["marime"] = min(200, max(50, self.config["marime"] + delta))
        self.save()

    def open_srt(self, path):
        self.srt = Path(path)
        try:
            self.cues = shift_cues(load_srt(path), self.config["taieturi"].get(self.srt.name, []))
            self.srt_text.set(f"{self.srt.name}  ({len(self.cues)} replici)")
        except (OSError, ValueError) as error:
            self.cues = []
            self.srt_text.set(f"Nu pot citi subtitrarea: {error}")
        self.starts = [cue[0] for cue in self.cues]
        self.show_offset()

    def choose_srt(self):
        path = filedialog.askopenfilename(parent=self.root, initialdir=FOLDER, filetypes=[("Subtitrări", "*.srt")])
        if not path:
            return
        self.open_srt(path)
        if self.cues:
            # Subtitrarea noua se leaga de filmul deschis acum in Chrome.
            current = self.media.film(self.options.app, "")
            if current and current["title"]:
                self.config["film"] = current["title"]
                self.config["durata"] = current["end"]
            self.config["srt"] = str(self.srt)
            self.save()

    # Bucla principala
    def cue_at(self, moment):
        i = bisect.bisect_right(self.starts, moment) - 1
        if i >= 0 and moment <= self.cues[i][1]:
            return self.cues[i][2], self.cues[i][3]
        return "", False

    def tick(self):
        while self.hotkeys.pending:
            self.adjust(self.hotkeys.pending.pop(0))
        session = self.media.film(self.options.app, self.config["film"], self.config["durata"])
        monitor = monitors()[0] if self.options.mereu else fullscreen_browser()
        text, italic = "", False
        if session:
            position = self.media.position(session)
            text, italic = self.cue_at(position - self.offset)
            p = int(position)
            self.film_text.set(f"{self.config['film']} — {p // 3600}:{p // 60 % 60:02d}:{p % 60:02d}"
                               + ("" if session["playing"] else " (pauză)"))
            self.status.set("Subtitrarea este pe film" if monitor else "Gata. Pune filmul pe tot ecranul.")
        else:
            self.film_text.set("")
            self.status.set(f"Pornește filmul „{self.config['film']}” în Chrome")
        if time.time() < self.note_until:
            text, italic = (text + "\n" + self.note).strip(), False
        self.draw(monitor, text, italic)
        self.root.after(50, self.tick)

    def close(self):
        self.media.close()
        self.root.destroy()

    def run(self):
        self.tick()
        self.root.mainloop()


def main(defaults=DEFAULT_CONFIG, config_file=CONFIG_FILE):
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", default="chrome", help="aplicația care redă filmul")
    parser.add_argument("--mereu", action="store_true", help="arată subtitrarea și fără fullscreen")
    arguments = parser.parse_args()
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except OSError:
        pass
    App(arguments, defaults, config_file).run()


if __name__ == "__main__":
    main()
