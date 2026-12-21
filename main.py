import copy
import ctypes
import html
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import winsound
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tkinter import messagebox

import psutil
import win32api
import win32com.client
import win32con
import win32gui
import win32process

# ── Paths ──────────────────────────────────────────────────────────────────────
BASE_DIR       = os.path.dirname(os.path.abspath(__file__))
DATA_FILE      = os.path.join(BASE_DIR, "gaming_data.json")


def _config_path(filename: str) -> str:
    """Per-PC config: pcs/<COMPUTERNAME>/<filename> (in git) if that file
    exists, else <filename> next to main.py (local, gitignored)."""
    name = os.environ.get("COMPUTERNAME", "").lower()
    pcs  = os.path.join(BASE_DIR, "pcs")
    if os.path.isdir(pcs):
        for d in os.listdir(pcs):
            path = os.path.join(pcs, d, filename)
            if d.lower() == name and os.path.exists(path):
                return path
    return os.path.join(BASE_DIR, filename)


PROCESSES_FILE = _config_path("gaming_processes.json")
SETTINGS_FILE  = _config_path("settings.json")
NO_WINDOW      = 0x08000000   # CREATE_NO_WINDOW for git subprocesses

# ── Constants ──────────────────────────────────────────────────────────────────
NOTIFY_INTERVAL      = 60 * 60   # session limit: alert + forced on top
SNOOZE_DURATION      = 10 * 60   # snooze → alert comes back after this
AUTO_POLL_MS         = 10_000
SAVE_EVERY_SECS      = 60        # running session is flushed to disk this often
REMINDER_REPEAT_SECS = 5 * 60    # unanswered alert: re-beep + re-grab focus
IDLE_THRESHOLD_SECS        = 5 * 60    # 5 minutes of no input → away
IDLE_THRESHOLD_YOUTUBE_SECS = 20 * 60  # 20 minutes for passive YouTube watching

_DEFAULT_GAME_PROCESSES = {
    "cs2.exe":         "CS2",
    "trackmania.exe":  "Trackmania",
    "hearthstone.exe": "Hearthstone",
    "druidstone.exe":  "Druidstone",
}

BROWSER_PROCESSES = {"chrome.exe", "msedge.exe", "firefox.exe"}
BROWSER_NAMES     = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox"}
BROWSER_KEYWORDS  = {
    "geoguessr": ["geoguessr"],
    "youtube":   ["youtube"],
    "reddit":    ["reddit"],
}

# ── Colors & fonts ─────────────────────────────────────────────────────────────
BG        = "#1a1a2e"
BG2       = "#16213e"
BG_NOTIF  = "#1e1200"
C_DIM     = "#505070"
C_DIMMER  = "#303050"
C_WHITE   = "#f0f0ff"
C_GAME    = "#00d4ff"
C_YT      = "#ff4444"
C_REDDIT  = "#ff6314"
C_WARN    = "#ffaa00"
C_WEB     = "#66dd88"

F_DATE     = ("Segoe UI", 11)
F_TIMER    = ("Courier New", 46, "bold")
F_BTN      = ("Segoe UI", 14, "bold")
F_STATUS   = ("Segoe UI", 10)
F_AUTO     = ("Segoe UI", 9)
F_NOTIF    = ("Segoe UI", 12, "bold")
F_WEEK_H   = ("Segoe UI", 9, "bold")
F_WEEK     = ("Segoe UI", 10)
F_GAME_SUB = ("Segoe UI", 9)


# ── Windows idle-time helper ───────────────────────────────────────────────────
class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


# ── Game process config ────────────────────────────────────────────────────────
def load_game_processes() -> dict[str, str]:
    if os.path.exists(PROCESSES_FILE):
        try:
            with open(PROCESSES_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    save_game_processes(_DEFAULT_GAME_PROCESSES)
    return dict(_DEFAULT_GAME_PROCESSES)


def save_game_processes(procs: dict[str, str]) -> None:
    with open(PROCESSES_FILE, "w") as f:
        json.dump(procs, f, indent=2)


# ── Per-PC settings (settings.json, optional) ───────────────────────────────────
# {
#   "browser_categories": ["youtube"],   # which BROWSER_KEYWORDS to track (default: all)
#   "stats_server_port": 8765,           # serve a read-only stats page on the LAN (default: off)
#   "track_other_browsing": true,        # other sites count as "web:<Browser>" (default: off)
#   "auto_update": true,                 # updater.py resets to origin/main (default: off)
#   "update_check_hours": 3              # while running, check GitHub this often (default: 3)
# }
def load_settings() -> dict:
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {}


# ── Data helpers ───────────────────────────────────────────────────────────────
def _week_dates() -> list[date]:
    today  = date.today()
    monday = today - timedelta(days=today.weekday())
    return [monday + timedelta(days=i) for i in range(7)]


def _past_week_groups() -> list[list[date]]:
    today  = date.today()
    monday = today - timedelta(days=today.weekday())
    return [
        [monday - timedelta(weeks=w) + timedelta(days=i) for i in range(7)]
        for w in range(1, 5)
    ]


def load_data() -> dict:
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {}


def save_data(data: dict) -> None:
    cutoff = (date.today() - timedelta(weeks=5)).isoformat()
    pruned = {k: v for k, v in data.items() if k >= cutoff}
    with open(DATA_FILE, "w") as f:
        json.dump(pruned, f, indent=2)


def _gaming_total(day_data: dict) -> int:
    total = sum(v for k, v in day_data.items() if k.startswith("game:"))
    total += day_data.get("gaming", 0)
    total += day_data.get("geoguessr", 0)
    return total


def _gaming_games(day_data: dict) -> list[tuple[str, int]]:
    games = [(k[5:], v) for k, v in day_data.items() if k.startswith("game:") and v > 0]
    geo = day_data.get("geoguessr", 0)
    if geo > 0:
        games.append(("Geoguessr", geo))
    legacy = day_data.get("gaming", 0)
    if legacy > 0:
        games.append(("Gaming", legacy))
    return sorted(games, key=lambda x: -x[1])


# ── Formatting ─────────────────────────────────────────────────────────────────
def fmt_timer(s: int) -> str:
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


def fmt_duration(s: int) -> str:
    if s <= 0:
        return "—"
    h, rem = divmod(s, 3600)
    m, _   = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m"
    return f"{s}s"


# ── Startup shortcut ───────────────────────────────────────────────────────────
def _ensure_startup_shortcut() -> None:
    startup_dir   = os.path.join(
        os.environ["APPDATA"],
        "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
    )
    shortcut_path = os.path.join(startup_dir, "Gaming Clock.lnk")
    if os.path.exists(shortcut_path):
        return
    vbs_path = os.path.join(BASE_DIR, "Gaming Clock.vbs")
    shell    = win32com.client.Dispatch("WScript.Shell")
    lnk      = shell.CreateShortcut(shortcut_path)
    lnk.TargetPath       = vbs_path
    lnk.WorkingDirectory = BASE_DIR
    lnk.save()


# ── App ────────────────────────────────────────────────────────────────────────
class GamingClock:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Gaming Clock")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)

        self.data: dict           = load_data()
        self.game_processes: dict = load_game_processes()
        self.settings: dict       = load_settings()
        cats = self.settings.get("browser_categories")
        self.browser_keywords     = (
            {c: kw for c, kw in BROWSER_KEYWORDS.items() if c in cats}
            if cats is not None else dict(BROWSER_KEYWORDS)
        )
        self.active: str | None   = None
        self.elapsed: int         = 0
        self.next_notify: int     = NOTIFY_INTERVAL
        self._job                 = None
        self._notif_shown: bool   = False
        self._notif_job           = None
        self._last_detected: str | None = None
        self._idle_triggered: bool      = False
        # Read by the stats-server thread.  Only ever *replaced* (never mutated)
        # from the tkinter thread, so the server always sees a consistent copy.
        self._shared_data: dict  = copy.deepcopy(self.data)
        self._saved: int         = 0           # secs of current session already on disk
        # (active category, elapsed secs, secs of it already in _shared_data)
        self._shared_live: tuple = (None, 0, 0)
        self._update_ready: bool = False       # set by the update-check thread

        self._build_ui()
        self._refresh_week()
        self._tick_date()
        self._auto_poll()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        port = self.settings.get("stats_server_port")
        if port:
            _start_stats_server(self, int(port))
        self._schedule_update_check()

        # Live in the tray: start hidden (no taskbar button), show on tray click.
        self._tray = TrayIcon()
        self.root.withdraw()
        self._poll_tray()

    def _poll_tray(self) -> None:
        # The tray runs its own thread; it only sets a flag, tkinter acts on it here.
        if self._tray.show_requested:
            self._tray.show_requested = False
            self._steal_focus()
        self.root.after(250, self._poll_tray)

    # ── Self-update (only with "auto_update": true) ────────────────────────────
    def _schedule_update_check(self) -> None:
        if not self.settings.get("auto_update"):
            return
        hours = float(self.settings.get("update_check_hours", 3))
        self.root.after(int(hours * 3600 * 1000), self._check_for_update)

    def _check_for_update(self) -> None:
        def work() -> None:
            def git(*args: str) -> str:
                return subprocess.run(
                    ["git", *args], cwd=BASE_DIR, capture_output=True, text=True,
                    timeout=120, creationflags=NO_WINDOW,
                ).stdout.strip()
            try:
                git("fetch", "origin", "main")
                head, remote = git("rev-parse", "HEAD"), git("rev-parse", "origin/main")
                self._update_ready = bool(head and remote and head != remote)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()
        self.root.after(120_000, self._apply_update_when_idle)

    def _apply_update_when_idle(self) -> None:
        if not self._update_ready:
            self._schedule_update_check()
            return
        if self.active:   # never restart mid-session; try again in a minute
            self.root.after(60_000, self._apply_update_when_idle)
            return
        if _mutex_handle:
            ctypes.windll.kernel32.CloseHandle(_mutex_handle)
        self._tray.remove()
        subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "updater.py"), "--restart"],
                         cwd=BASE_DIR, creationflags=NO_WINDOW)
        self.root.destroy()

    # ── Build UI ───────────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        p = dict(bg=BG)

        # Date
        self.lbl_date = tk.Label(self.root, font=F_DATE, fg=C_DIM, **p)
        self.lbl_date.pack(pady=(20, 2))

        # Timer
        self.lbl_timer = tk.Label(self.root, text="00:00:00",
                                  font=F_TIMER, fg=C_WHITE, **p)
        self.lbl_timer.pack(pady=(0, 14))

        # Detected category display
        self.lbl_detected = tk.Label(self.root, text="● idle",
                                     font=F_BTN, fg=C_DIM, **p)
        self.lbl_detected.pack(pady=(0, 4))

        # Session status line
        self.lbl_status = tk.Label(self.root, text="", font=F_STATUS, fg=C_DIM, **p)
        self.lbl_status.pack(pady=(2, 4))

        # Notification bar — not packed until triggered
        self.frm_notif = tk.Frame(self.root, bg=BG_NOTIF)

        self.lbl_notif = tk.Label(
            self.frm_notif, text="", font=F_NOTIF, fg=C_WARN, bg=BG_NOTIF,
            wraplength=360, justify="center",   # long text wraps, window keeps its width
        )
        self.lbl_notif.pack(pady=(14, 6))

        nb = tk.Frame(self.frm_notif, bg=BG_NOTIF)
        nb.pack(pady=(0, 14))

        tk.Button(
            nb, text="  Stop  ", font=F_BTN,
            bg="#882222", fg=C_WHITE, activebackground="#aa3333",
            relief="flat", cursor="hand2",
            command=self._stop,
        ).grid(row=0, column=0, padx=12)

        tk.Button(
            nb, text="  Snooze +10m  ", font=F_BTN,
            bg="#224488", fg=C_WHITE, activebackground="#3366aa",
            relief="flat", cursor="hand2",
            command=self._snooze,
        ).grid(row=0, column=1, padx=12)

        # Divider
        tk.Frame(self.root, height=1, bg="#2a2a4a").pack(fill="x", padx=24, pady=(16, 10))

        # Week header with Manage Games link
        hdr = tk.Frame(self.root, **p)
        hdr.pack(fill="x", padx=36)
        tk.Label(hdr, text="THIS WEEK", font=F_WEEK_H, fg=C_DIM, **p).pack(side="left")
        tk.Button(
            hdr, text="⚙ Configure", font=F_AUTO,
            bg=BG2, fg=C_DIM, activebackground="#2a2a4a", activeforeground=C_WHITE,
            relief="flat", bd=0, cursor="hand2", padx=8, pady=4,
            command=self._manage_games,
        ).pack(side="right")

        # Week grid
        self.frm_week = tk.Frame(self.root, **p)
        self.frm_week.pack(fill="x", padx=36, pady=(8, 8))

        # Past weeks button
        tk.Button(
            self.root, text="Past 4 Weeks ▸", font=F_AUTO,
            bg=BG, fg=C_DIM, activebackground=BG2, activeforeground=C_WHITE,
            relief="flat", bd=0, cursor="hand2",
            command=self._open_history,
        ).pack(pady=(0, 18))

    # ── Auto-detection ─────────────────────────────────────────────────────────
    def _detect_category(self) -> str | None:
        try:
            hwnd      = win32gui.GetForegroundWindow()
            _, pid    = win32process.GetWindowThreadProcessId(hwnd)
            proc_name = psutil.Process(pid).name().lower()
            game_name = self.game_processes.get(proc_name)
            if game_name:
                return f"game:{game_name}"
            if proc_name in BROWSER_PROCESSES:
                title = win32gui.GetWindowText(hwnd).lower()
                for cat, keywords in self.browser_keywords.items():
                    if any(kw in title for kw in keywords):
                        return cat
                # Any other site: counted per browser, e.g. "web:Firefox".
                if self.settings.get("track_other_browsing"):
                    return f"web:{BROWSER_NAMES[proc_name]}"
        except Exception:
            pass
        return None

    def _auto_poll(self) -> None:
        idle_secs = self._get_idle_seconds()

        # Reset the away-flag once the user is back at the keyboard/mouse.
        idle_threshold = IDLE_THRESHOLD_YOUTUBE_SECS if self.active == "youtube" else IDLE_THRESHOLD_SECS
        if idle_secs < idle_threshold:
            self._idle_triggered = False

        # If the user has walked away while a session is running, save the
        # session and steal focus so the tracked app (e.g. YouTube) is no
        # longer the foreground window — preventing phantom time accumulation.
        if self.active and idle_secs >= idle_threshold and not self._idle_triggered:
            self._idle_triggered = True
            self._stop()
            self.lbl_status.config(text="Away detected — session saved", fg=C_WARN)
            self._steal_focus()          # brief focus steal; no stay_on_top
            self._last_detected = None   # require re-confirmation when user returns
            self.root.after(AUTO_POLL_MS, self._auto_poll)
            return

        detected = self._detect_category()
        self._update_auto_label(detected)
        if detected != self.active and detected == self._last_detected:
            if self.active:
                self._stop()
            if detected:
                self._start(detected)
        self._last_detected = detected
        self.root.after(AUTO_POLL_MS, self._auto_poll)

    def _update_auto_label(self, detected: str | None) -> None:
        if detected and detected.startswith("game:"):
            self.lbl_detected.config(text=f"● {detected[5:]}", fg=C_GAME)
            return
        if detected and detected.startswith("web:"):
            self.lbl_detected.config(text=f"● {detected[4:]}", fg=C_WEB)
            return
        text, color = {
            "youtube":   ("● YouTube",   C_YT),
            "reddit":    ("● Reddit",    C_REDDIT),
            "geoguessr": ("● Geoguessr", C_GAME),
        }.get(detected, ("● idle", C_DIM))
        self.lbl_detected.config(text=text, fg=color)

    # ── Focus / idle helpers ───────────────────────────────────────────────────
    @staticmethod
    def _get_idle_seconds() -> int:
        """Return seconds since the last keyboard or mouse input."""
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(info)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
        millis = ctypes.windll.kernel32.GetTickCount() - info.dwTime
        return int(millis // 1000)

    def _steal_focus(self, stay_on_top: bool = False) -> None:
        """Bring the Gaming Clock window to the foreground.

        If *stay_on_top* is True the window keeps the WS_EX_TOPMOST flag until
        the user dismisses the alert (snooze or stop).  Otherwise topmost is
        cleared after 500 ms — enough to steal focus without permanently locking
        the window above everything else.
        """
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        self.root.focus_force()
        if not stay_on_top:
            self.root.after(500, lambda: self.root.attributes("-topmost", False))

    # ── Timer logic ────────────────────────────────────────────────────────────
    def _start(self, category: str) -> None:
        self.active       = category
        self.elapsed      = 0
        self._saved       = 0
        self.next_notify  = NOTIFY_INTERVAL
        self._notif_shown = False
        self._cancel_notif_job()
        self._hide_notif()
        if category.startswith("game:"):
            color = C_GAME
            name  = category[5:]
        elif category.startswith("web:"):
            color = C_WEB
            name  = category[4:]
        else:
            color = {"youtube": C_YT, "reddit": C_REDDIT}.get(category, C_GAME)
            name  = {"youtube": "YouTube", "reddit": "Reddit", "geoguessr": "Geoguessr"}.get(category, "Gaming")
        self.lbl_status.config(text=f"{name} session running…", fg=color)
        self._tick()

    def _tick(self) -> None:
        self.elapsed += 1
        self.lbl_timer.config(text=fmt_timer(self.elapsed))
        if self.elapsed - self._saved >= SAVE_EVERY_SECS:
            self._flush_session()
        self._shared_live = (self.active, self.elapsed, self._saved)
        if self.elapsed >= self.next_notify:
            self._notify()
        self._job = self.root.after(1000, self._tick)

    def _notify(self) -> None:
        """Limit reached: show the alert and force the window on top.

        The window stays topmost until the user clicks Stop or Snooze.  While
        the alert is unanswered it re-beeps and re-grabs focus every
        REMINDER_REPEAT_SECS.
        """
        if self._notif_shown:
            return
        self._notif_shown = True
        minutes = self.elapsed // 60
        self.lbl_notif.config(text=f"Alert! {minutes} minutes non stop PC usage - you need a break!!!")
        self.frm_notif.pack_forget()
        self.frm_notif.pack(fill="x", padx=20, pady=6, after=self.lbl_status)
        self._alert()

    def _alert(self) -> None:
        if not self.active or not self._notif_shown:
            self._notif_job = None
            return
        threading.Thread(target=self._play_sound, daemon=True).start()
        self._steal_focus(stay_on_top=True)
        self._notif_job = self.root.after(REMINDER_REPEAT_SECS * 1000, self._alert)

    def _cancel_notif_job(self) -> None:
        if self._notif_job:
            self.root.after_cancel(self._notif_job)
            self._notif_job = None

    @staticmethod
    def _play_sound() -> None:
        try:
            for freq, dur in [(880, 160), (1100, 160), (880, 160), (1320, 300)]:
                winsound.Beep(freq, dur)
        except Exception:
            pass

    def _stop(self) -> None:
        self.root.attributes("-topmost", False)   # release any forced-focus state
        if self._job:
            self.root.after_cancel(self._job)
            self._job = None
        self._cancel_notif_job()

        self._flush_session()

        self.active       = None
        self.elapsed      = 0
        self._saved       = 0
        self._shared_live = (None, 0, 0)
        self._notif_shown = False
        self.lbl_timer.config(text="00:00:00")
        self.lbl_status.config(text="")
        self._hide_notif()
        self._refresh_week()

    def _flush_session(self) -> None:
        """Write the not-yet-saved part of the running session to disk.

        Called every SAVE_EVERY_SECS and from _stop(), so a shutdown or crash
        mid-session loses at most a minute.  Each flush goes to the date it
        happens on, so a session past midnight is split across both days.
        """
        delta = self.elapsed - self._saved
        if not self.active or delta <= 0:
            return
        today = date.today().isoformat()
        self.data.setdefault(today, {})
        self.data[today][self.active] = self.data[today].get(self.active, 0) + delta
        self._saved = self.elapsed
        save_data(self.data)
        self._shared_data = copy.deepcopy(self.data)

    def _snooze(self) -> None:
        self._cancel_notif_job()
        self._notif_shown = False
        self._hide_notif()
        self.root.attributes("-topmost", False)   # release forced-focus state
        self.next_notify = self.elapsed + SNOOZE_DURATION

    def _hide_notif(self) -> None:
        self.frm_notif.pack_forget()

    # ── Week view ──────────────────────────────────────────────────────────────
    def _render_day_rows(self, frm: tk.Frame, row: int, d: date, is_today: bool) -> int:
        ds      = d.isoformat()
        day_d   = self.data.get(ds, {})
        fg_day  = C_WHITE if is_today else C_DIM
        day_txt = d.strftime("%a %b %d") + ("  ◀" if is_today else "")
        p       = dict(bg=BG)

        tk.Label(frm, text=day_txt, font=F_WEEK, fg=fg_day,
                 **p, anchor="w").grid(row=row, column=0, sticky="w", pady=2)
        for col, (_, color, secs_of) in enumerate(self._week_columns(), start=1):
            secs = secs_of(day_d)
            tk.Label(frm, text=fmt_duration(secs), font=F_WEEK,
                     fg=color if secs else C_DIMMER, **p,
                     anchor="e").grid(row=row, column=col, sticky="e", pady=2)
        row += 1

        for game_name, secs in _gaming_games(day_d):
            tk.Label(frm, text=f"  ↳ {game_name}", font=F_GAME_SUB,
                     fg=C_DIM, **p, anchor="w").grid(
                         row=row, column=0, sticky="w", pady=0)
            tk.Label(frm, text=fmt_duration(secs), font=F_GAME_SUB,
                     fg=C_DIMMER, **p, anchor="e").grid(
                         row=row, column=1, sticky="e", pady=0)
            row += 1

        return row

    def _week_columns(self) -> list[tuple[str, str, "callable"]]:
        """(header, color, day_data -> seconds) for the weekly grids."""
        cols = [
            ("Gaming",  C_GAME, _gaming_total),
            ("YouTube", C_YT,   lambda dd: dd.get("youtube", 0)),
        ]
        if "reddit" in self.browser_keywords:
            cols.append(("Reddit", C_REDDIT, lambda dd: dd.get("reddit", 0)))
        if self.settings.get("track_other_browsing"):
            cols.append(("Browser", C_WEB,
                         lambda dd: sum(v for k, v in dd.items() if k.startswith("web:"))))
        return cols

    def _grid_header(self, frm: tk.Frame, row: int) -> None:
        p = dict(bg=BG)
        tk.Label(frm, text="", **p, width=14, anchor="w").grid(row=row, column=0)
        for col, (title, color, _) in enumerate(self._week_columns(), start=1):
            tk.Label(frm, text=title, font=F_WEEK_H, fg=color, **p,
                     width=9, anchor="e").grid(row=row, column=col)

    def _refresh_week(self) -> None:
        for w in self.frm_week.winfo_children():
            w.destroy()

        today = date.today()
        self._grid_header(self.frm_week, 0)

        row = 1
        for d in _week_dates():
            row = self._render_day_rows(self.frm_week, row, d, d == today)

    # ── History popup ──────────────────────────────────────────────────────────
    def _open_history(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Past 4 Weeks")
        win.configure(bg=BG)
        win.resizable(False, False)

        p = dict(bg=BG)
        tk.Label(win, text="PAST 4 WEEKS", font=F_WEEK_H, fg=C_DIM, **p).pack(pady=(18, 4))

        frm = tk.Frame(win, **p)
        frm.pack(fill="x", padx=36, pady=(4, 20))

        row = 0
        for week_dates in _past_week_groups():
            week_start = week_dates[0].strftime("%b %d")
            week_end   = week_dates[-1].strftime("%b %d")
            tk.Label(frm, text=f"{week_start} – {week_end}", font=F_WEEK_H,
                     fg=C_WHITE, **p).grid(row=row, column=0, columnspan=5,
                                           sticky="w", pady=(10, 2))
            row += 1

            self._grid_header(frm, row)
            row += 1

            for d in week_dates:
                row = self._render_day_rows(frm, row, d, False)

            tk.Frame(frm, height=1, bg="#2a2a4a").grid(
                row=row, column=0, columnspan=5, sticky="ew", pady=(6, 2))
            row += 1

    # ── Manage games dialog ────────────────────────────────────────────────────
    def _manage_games(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Manage Games")
        win.configure(bg=BG)
        win.resizable(False, False)

        p = dict(bg=BG)
        tk.Label(win, text="GAME PROCESSES", font=F_WEEK_H, fg=C_DIM, **p).pack(pady=(18, 6))

        frm_browser = tk.Frame(win, bg=BG2)
        frm_browser.pack(fill="x", padx=24, pady=(0, 12))
        tk.Label(frm_browser, text="Browser games (auto-detected by page title)",
                 font=F_AUTO, fg=C_DIM, bg=BG2).pack(anchor="w", padx=8, pady=(6, 2))
        tk.Label(frm_browser, text="  geoguessr.com  →  Geoguessr",
                 font=F_WEEK, fg=C_GAME, bg=BG2).pack(anchor="w", padx=8, pady=(0, 6))

        frm_list = tk.Frame(win, bg=BG2)
        frm_list.pack(fill="both", padx=24, pady=(0, 10))

        listbox = tk.Listbox(
            frm_list, font=F_WEEK, bg=BG2, fg=C_WHITE,
            selectbackground="#224488", selectforeground=C_WHITE,
            relief="flat", bd=0, height=8, width=36,
            activestyle="none",
        )
        listbox.pack(side="left", fill="both")

        scrollbar = tk.Scrollbar(frm_list, orient="vertical", command=listbox.yview)
        scrollbar.pack(side="right", fill="y")
        listbox.configure(yscrollcommand=scrollbar.set)

        def _reload_list() -> None:
            listbox.delete(0, tk.END)
            for exe, name in sorted(self.game_processes.items()):
                listbox.insert(tk.END, f"{exe}  →  {name}")

        _reload_list()

        # Add fields
        frm_add = tk.Frame(win, **p)
        frm_add.pack(fill="x", padx=24, pady=(0, 10))

        tk.Label(frm_add, text="Game name:", font=F_AUTO, fg=C_DIM, **p).grid(
            row=0, column=0, sticky="w")
        ent_name = tk.Entry(frm_add, font=F_WEEK, bg=BG2, fg=C_WHITE,
                            insertbackground=C_WHITE, relief="flat", width=14)
        ent_name.grid(row=0, column=1, padx=(4, 12), ipady=3)

        tk.Label(frm_add, text="Process (.exe):", font=F_AUTO, fg=C_DIM, **p).grid(
            row=0, column=2, sticky="w")
        ent_exe = tk.Entry(frm_add, font=F_WEEK, bg=BG2, fg=C_WHITE,
                           insertbackground=C_WHITE, relief="flat", width=18)
        ent_exe.grid(row=0, column=3, padx=(4, 0), ipady=3)

        def _add() -> None:
            exe  = ent_exe.get().strip().lower()
            name = ent_name.get().strip()
            if not exe or not name:
                return
            if not exe.endswith(".exe"):
                exe += ".exe"
            self.game_processes[exe] = name
            save_game_processes(self.game_processes)
            ent_exe.delete(0, tk.END)
            ent_name.delete(0, tk.END)
            _reload_list()

        def _remove() -> None:
            sel = listbox.curselection()
            if not sel:
                return
            exe = sorted(self.game_processes.keys())[sel[0]]
            del self.game_processes[exe]
            save_game_processes(self.game_processes)
            _reload_list()

        btn_row = tk.Frame(win, **p)
        btn_row.pack(pady=(0, 18))

        tk.Button(
            btn_row, text="Add", font=F_BTN,
            bg="#224488", fg=C_WHITE, activebackground="#3366aa",
            relief="flat", cursor="hand2", command=_add,
        ).grid(row=0, column=0, padx=8)

        tk.Button(
            btn_row, text="Remove selected", font=F_BTN,
            bg="#442222", fg=C_WHITE, activebackground="#663333",
            relief="flat", cursor="hand2", command=_remove,
        ).grid(row=0, column=1, padx=8)

    # ── Date ticker ────────────────────────────────────────────────────────────
    def _tick_date(self) -> None:
        self.lbl_date.config(text=datetime.now().strftime("%A, %B %d  %Y"))
        self.root.after(60_000, self._tick_date)

    # ── Close handler ──────────────────────────────────────────────────────────
    def _on_close(self) -> None:
        """The window's X hides it to the tray: the app is meant to run all the
        time.  To really quit, end pythonw.exe in Task Manager."""
        self.root.withdraw()


# ── Tray icon ──────────────────────────────────────────────────────────────────
class TrayIcon:
    """Notification-area icon via pywin32, on its own thread with its own
    hidden window and message loop.  Never touches tkinter: a click only sets
    *show_requested*, which GamingClock._poll_tray() picks up.
    """
    WM_TRAY = win32con.WM_USER + 20

    def __init__(self) -> None:
        self.show_requested = False
        self.hwnd = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            taskbar_created = win32gui.RegisterWindowMessage("TaskbarCreated")
            wc = win32gui.WNDCLASS()
            wc.hInstance     = win32api.GetModuleHandle(None)
            wc.lpszClassName = "GamingClockTray"
            wc.lpfnWndProc   = {
                self.WM_TRAY:    self._on_tray,
                taskbar_created: self._on_taskbar_created,  # Explorer restarted
            }
            cls = win32gui.RegisterClass(wc)
            self.hwnd = win32gui.CreateWindow(cls, "GamingClockTray", 0, 0, 0, 0, 0,
                                              0, 0, wc.hInstance, None)
        except Exception:
            self.show_requested = True   # no tray: show the window instead
            return
        # Right after login the taskbar may not exist yet: retry for ~1 minute.
        for _ in range(30):
            if self._add():
                break
            time.sleep(2)
        else:
            self.show_requested = True
        win32gui.PumpMessages()

    @staticmethod
    def _icon():
        try:
            large, small = win32gui.ExtractIconEx(sys.executable, 0)
            for h in large[1:] + small[1:]:
                win32gui.DestroyIcon(h)
            if small:
                if large:
                    win32gui.DestroyIcon(large[0])
                return small[0]
        except Exception:
            pass
        return win32gui.LoadIcon(0, win32con.IDI_APPLICATION)

    def _add(self) -> bool:
        flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, (
                self.hwnd, 0, flags, self.WM_TRAY, self._icon(), "Gaming Clock"))
            return True
        except Exception:
            return False

    def _on_tray(self, hwnd, msg, wparam, lparam) -> int:
        if lparam in (win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP):
            self.show_requested = True
        return 0

    def _on_taskbar_created(self, hwnd, msg, wparam, lparam) -> int:
        self._add()
        return 0

    def remove(self) -> None:
        if self.hwnd:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, 0))
            except Exception:
                pass


# ── LAN stats page ─────────────────────────────────────────────────────────────
_CAT_NAMES = {"youtube": "YouTube", "reddit": "Reddit", "geoguessr": "Geoguessr"}


def _cat_name(cat: str) -> str:
    if cat.startswith("game:"):
        return cat[5:]
    if cat.startswith("web:"):
        return f"{cat[4:]} (other sites)"
    return _CAT_NAMES.get(cat, cat)


def render_stats_html(data: dict, live: tuple) -> str:
    """Read-only HTML page with today, this week and the past 4 weeks.

    *live* is (active category, elapsed secs, secs already saved) of the
    running session.  The unsaved part (elapsed - saved) is not yet in *data*,
    so it is added to today's numbers here.
    """
    active, elapsed, saved = live
    today = date.today()
    data  = copy.deepcopy(data)
    if active and elapsed > saved:
        day = data.setdefault(today.isoformat(), {})
        day[active] = day.get(active, 0) + elapsed - saved

    def cats_in(days: list[date]) -> list[str]:
        found = {k for d in days for k, v in data.get(d.isoformat(), {}).items() if v > 0}
        games = sorted(k for k in found if k.startswith("game:") or k == "gaming")
        other = sorted(k for k in found if k not in games)
        return games + other

    def table(days: list[date], mark_today: bool) -> str:
        cats = cats_in(days)
        if not cats:
            return "<p class=dim>Nothing tracked.</p>"
        head = "".join(f"<th>{html.escape(_cat_name(c))}</th>" for c in cats)
        rows, totals = [], {c: 0 for c in cats}
        for d in days:
            day_d = data.get(d.isoformat(), {})
            cells = ""
            for c in cats:
                v = day_d.get(c, 0)
                totals[c] += v
                cells += f"<td>{fmt_duration(v)}</td>"
            day_total = sum(day_d.get(c, 0) for c in cats)
            cls = " class=today" if mark_today and d == today else ""
            rows.append(f"<tr{cls}><td>{d.strftime('%a %b %d')}</td>{cells}"
                        f"<td><b>{fmt_duration(day_total)}</b></td></tr>")
        foot = "".join(f"<td><b>{fmt_duration(totals[c])}</b></td>" for c in cats)
        return (f"<table><tr><th></th>{head}<th>Total</th></tr>{''.join(rows)}"
                f"<tr class=sum><td>Total</td>{foot}"
                f"<td><b>{fmt_duration(sum(totals.values()))}</b></td></tr></table>")

    if active:
        now = (f"<p class=now>Now: <b>{html.escape(_cat_name(active))}</b> "
               f"&mdash; {fmt_timer(elapsed)} this session</p>")
    else:
        now = "<p class=dim>Now: nothing tracked running</p>"

    past = "".join(
        f"<h3>Week of {w[0].strftime('%b %d')}</h3>{table(w, False)}"
        for w in _past_week_groups()
    )
    return f"""<!DOCTYPE html><html><head><meta charset=utf-8>
<meta http-equiv=refresh content=30><meta name=viewport content="width=device-width">
<title>Gaming Clock stats</title><style>
body{{font-family:Segoe UI,sans-serif;background:{BG};color:{C_WHITE};margin:24px}}
table{{border-collapse:collapse;margin-bottom:20px}}
td,th{{padding:4px 14px;text-align:right}} td:first-child{{text-align:left}}
th{{color:{C_GAME};font-weight:600}} .today td{{color:{C_WARN}}}
.sum td{{border-top:1px solid {C_DIM}}} .dim{{color:{C_DIM}}} .now{{font-size:1.2em}}
h3{{color:{C_DIM};font-weight:normal}}
</style></head><body>
<h2>Gaming Clock &mdash; {today.strftime('%A, %B %d %Y')}</h2>{now}
<h3>This week</h3>{table(_week_dates(), True)}{past}
<p class=dim>Updated {datetime.now().strftime('%H:%M:%S')}, refreshes every 30 s.</p>
</body></html>"""


def _start_stats_server(app: "GamingClock", port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/data.json":
                body  = json.dumps({"data": app._shared_data,
                                    "live": list(app._shared_live)}).encode()
                ctype = "application/json"
            elif self.path in ("/", "/index.html"):
                body  = render_stats_html(app._shared_data, app._shared_live).encode()
                ctype = "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:   # pythonw has no console
            pass

    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError as e:
        app.lbl_status.config(text=f"Stats server failed on port {port}: {e}", fg=C_WARN)
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()


# ── Single-instance guard ──────────────────────────────────────────────────────
_mutex_handle = None

def _acquire_instance_lock() -> None:
    global _mutex_handle
    _mutex_handle = ctypes.windll.kernel32.CreateMutexW(None, False, "GamingClockSingleInstance")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        root = tk.Tk()
        root.withdraw()
        messagebox.showwarning("Gaming Clock", "Gaming Clock is already running.")
        root.destroy()
        sys.exit(0)


# ── Entry point ────────────────────────────────────────────────────────────────
def main() -> None:
    _acquire_instance_lock()
    _ensure_startup_shortcut()
    root = tk.Tk()
    GamingClock(root)
    root.mainloop()


if __name__ == "__main__":
    main()
