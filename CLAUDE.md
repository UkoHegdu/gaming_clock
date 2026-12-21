# Gaming Clock — Agent Instructions

A lightweight Windows desktop app (pure Python / tkinter) that auto-detects when
the user is playing games or watching tracked browser content, runs a session
timer, and reminds them to take breaks.

---

## Running the app

```
pythonw main.py          # silent (no console) — normal way
python  main.py          # with console — useful for debugging
"Gaming Clock.vbs"       # double-click launcher (pythonw updater.py → main.py)
```

The VBS launcher is what the Windows Startup shortcut points to.  The app
creates that shortcut automatically on first launch
(`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Gaming Clock.lnk`).

A **single-instance mutex** (`GamingClockSingleInstance`) prevents two copies
running at once.  If you need to restart during development, kill the existing
pythonw process first.

The app lives in the **tray**: it starts hidden (`root.withdraw()`, no taskbar
button), a tray click shows it, and the window's X hides it again
(`_on_close` → `withdraw()`).  There is no in-app way to quit; end
`pythonw.exe` in Task Manager.  Alerts call `_steal_focus()`, which
`deiconify()`s the window.

`TrayIcon` (pywin32 `Shell_NotifyIcon`) runs on its own thread with its own
hidden window and `PumpMessages()` loop.  It never touches tkinter: a click sets
`show_requested`, which `_poll_tray()` checks every 250 ms on the tk thread.

---

## Dependencies

All pure-Python or pip-installable.  No build step needed.

```
psutil
pywin32   (win32gui, win32process, win32com)
```

Standard library used: `ctypes`, `json`, `os`, `sys`, `threading`, `tkinter`,
`winsound`, `datetime`.

Install with:
```
pip install psutil pywin32
```

---

## File layout

| File | Purpose |
|---|---|
| `main.py` | Entire application (~660 lines). One class: `GamingClock`. |
| `updater.py` | Launcher. If settings have `auto_update`, `git reset --hard origin/main`, then starts `main.py`. Keep it tiny and stable: it is what pulls fixes if `main.py` breaks. |
| `pcs/<COMPUTERNAME>/` | Per-PC `settings.json` / `gaming_processes.json`, in git. Matched case-insensitively by `_config_path()`; falls back to the files next to `main.py`. |
| `gaming_processes.json` | Local (gitignored) map of `exe_name → display_name`, used when no `pcs/` entry. |
| `gaming_data.json` | Local (gitignored) daily totals. Auto-pruned to 5 weeks of history. |
| `settings.json` | Local (gitignored) settings, used when no `pcs/` entry: `browser_categories`, `track_other_browsing`, `stats_server_port`, `auto_update`, `update_check_hours`. |
| `Gaming Clock.vbs` | Silent launcher (`pythonw updater.py`). |
| `CLAUDE.md` | This file. |

---

## Architecture overview

```
main()
 └─ GamingClock(root)
     ├─ _auto_poll()          every 10 s  — detects active window, manages sessions, idle check
     ├─ _tick()               every 1 s   — increments elapsed, fires _notify() when due
     ├─ _tick_date()          every 60 s  — updates date label
     └─ _refresh_week()       on demand   — redraws weekly summary grid
```

### Auto-detection (`_detect_category`)

Calls `win32gui.GetForegroundWindow()` → process name via `psutil`:

1. If process name matches an entry in `gaming_processes.json` → `"game:<Name>"`
2. If process is a browser (`chrome.exe`, `msedge.exe`, `firefox.exe`) →
   checks window title for keywords → `"youtube"`, `"reddit"`, `"geoguessr"`;
   no keyword match and setting `track_other_browsing` → `"web:<Browser>"`
   (e.g. `"web:Firefox"`, shown as the "Browser" column)
3. Otherwise → `None` (idle / untracked)

Detection is **debounced**: `_auto_poll` only starts/stops a session if the same
category is returned in **two consecutive polls** (i.e. stable for ~20 s).

### Session lifecycle

```
_start(category)  →  sets self.active, resets elapsed, schedules _tick()
_tick()           →  every SAVE_EVERY_SECS (60 s) _flush_session() writes the unsaved part
_stop()           →  cancels tick job, _flush_session() for the rest, resets UI
_snooze()         →  hides alert, advances next_notify by SNOOZE_DURATION
```

`_stop()` is safe to call when no session is active (no-op on save).

### Notification / reminder cycle

```
elapsed >= next_notify  →  _notify()  →  _alert()   (beep + forced on top)
  unanswered: every REMINDER_REPEAT_SECS  →  _alert() again (no give-up)
  Snooze  →  next_notify = elapsed + SNOOZE_DURATION  →  _notify() again
  Stop    →  session saved and ended
```

Key constants (all at top of `main.py`):

| Constant | Default | Meaning |
|---|---|---|
| `NOTIFY_INTERVAL` | 60 min | Session limit: first alert after session start |
| `SNOOZE_DURATION` | 10 min | How long snooze delays next alert |
| `REMINDER_REPEAT_SECS` | 5 min | Re-beep / re-grab focus while alert is unanswered |
| `IDLE_THRESHOLD_SECS` | 5 min | Inactivity before away-detection triggers |
| `AUTO_POLL_MS` | 10 000 ms | Window-detection poll interval |

### Focus stealing (every alert)

Every alert calls `_steal_focus(stay_on_top=True)` via `_alert()`.
This sets the tkinter window always-on-top and forces keyboard focus, making the
user consciously click **Stop** or **Snooze** before continuing.

`stay_on_top` is cleared by both `_stop()` and `_snooze()`, which also cancel
the pending repeat job (`self._notif_job`).

### Away / idle detection

`_auto_poll()` calls `_get_idle_seconds()` (Windows `GetLastInputInfo` API) on
every poll.

- If idle ≥ `IDLE_THRESHOLD_SECS` and a session is running → session is stopped
  and saved, status shows "Away detected — session saved", Gaming Clock briefly
  steals focus (no `stay_on_top`) to pull itself in front of the tracked app,
  `_last_detected` is reset so tracking re-confirms from scratch when the user
  returns.
- `_idle_triggered` flag prevents the stop from firing more than once per away
  period.  It resets automatically once idle drops below the threshold.

---

## Self-update

With `auto_update`, `_schedule_update_check()` fires every `update_check_hours`:
a background thread runs `git fetch` and compares `HEAD` with `origin/main`.
`_apply_update_when_idle()` waits until no session is active, closes the
single-instance mutex, starts `updater.py --restart` (sleeps 3 s first) and
destroys the window.  Never restart mid-session.

## LAN stats server

If `settings.json` has `stats_server_port`, `_start_stats_server()` runs a
`ThreadingHTTPServer` on `0.0.0.0:<port>` in a daemon thread.  `/` renders
`render_stats_html()`, `/data.json` returns raw data + live session.

Thread safety: the server thread never touches tkinter or `self.data`.  It
reads `self._shared_data` (deep copy, replaced in `_flush_session()`)
and `self._shared_live` (`(active, elapsed, saved)` tuple, replaced every
`_tick()`; only `elapsed - saved` is missing from `_shared_data`).
Only ever *replace* these attributes, never mutate them.

## Data format (`gaming_data.json`)

```json
{
  "2026-05-20": {
    "game:CS2":       3600,
    "game:Hearthstone": 900,
    "youtube":        1800,
    "reddit":          300,
    "geoguessr":       120
  }
}
```

Values are **cumulative seconds** for that day.  Multiple sessions in the same
day are summed.  The legacy key `"gaming"` (pre-per-game tracking) is still
supported in display helpers.

Data older than 5 weeks is pruned on every `save_data()` call.

---

## UI structure

```
lbl_date          — "Wednesday, May 20  2026"
lbl_timer         — "00:30:42"  (large monospace)
lbl_detected      — "● YouTube"  (colored dot + name)
lbl_status        — "YouTube session running…"  (or away message)
frm_notif         — hidden until alert fires; contains lbl_notif + Stop/Snooze buttons
── divider ──
THIS WEEK header  + ⚙ Configure button
frm_week          — day grid, columns from _week_columns(): Gaming | YouTube | [Reddit] | [Browser]
Past 4 Weeks ▸    — opens _open_history() Toplevel
```

Colors: games = `C_GAME` (cyan), YouTube = `C_YT` (red), Reddit = `C_REDDIT`
(orange), warnings/away = `C_WARN` (amber).

---

## Adding a new tracked browser category

1. Add an entry to `BROWSER_KEYWORDS` in `main.py`:
   ```python
   "twitch": ["twitch.tv", "twitch"],
   ```
2. Add a color mapping in `_update_auto_label()`.
3. Add a column to `_week_columns()` if you want it in the weekly grids.

## Adding a new tracked game process

Either via the **⚙ Configure** dialog at runtime, or by editing
`gaming_processes.json` directly:
```json
{ "newgame.exe": "New Game" }
```

---

## Known quirks / gotchas

- **tkinter + threads**: `winsound.Beep` is called in a `threading.Thread` to
  avoid blocking the UI.  Never touch tkinter widgets from that thread.
- **`after_cancel` safety**: `_stop()` cancels `self._job` only if it is not
  None; always check before cancelling.
- **Debounce and idle interaction**: If the user walks away mid-debounce (i.e.
  `_last_detected` is set but the session hasn't started yet), the idle branch
  resets `_last_detected = None`, cleanly aborting the pending start.
- **Limit is per session, not per day**: `elapsed` resets whenever a session
  stops (category switch, away detection, Stop).  Switching from a game to
  YouTube starts a fresh 60-minute count.
- **Single file**: Everything is in `main.py`.  Keep it that way unless the
  file grows significantly — the simplicity is intentional.
- **No pytest suite yet**: Test by running the app manually.  If adding tests,
  mock `win32gui.GetForegroundWindow` and `ctypes.windll` calls.
