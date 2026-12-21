# Gaming Clock

A lightweight Windows desktop app that tracks time spent gaming and browsing, with automatic session detection and break reminders.

## What it does

- **Auto-detects active sessions** by watching the foreground window — recognizes configured game processes and browser tabs (YouTube, Reddit, Geoguessr)
- **Tracks time per category** and saves daily totals to `gaming_data.json`
- **Session limit**: after 60 minutes the window beeps and forces itself on top until Stop or Snooze; snooze brings it back after 10 minutes
- **Optional LAN stats page** another PC can open in a browser (see *Per-PC settings*)
- **Shows a weekly summary** with per-game breakdowns and a 4-week history view
- **Runs at startup** via a shortcut placed in the Windows Startup folder on first launch

## Tracked categories

| Category | How detected |
|---|---|
| CS2, Trackmania, Hearthstone, Druidstone | Process name (configurable via ⚙ Configure) |
| Geoguessr | Browser tab title |
| YouTube | Browser tab title |
| Reddit | Browser tab title |

## Configuration

Click **⚙ Configure** in the app to add or remove game processes. Each entry maps an `.exe` name to a display name.

## Per-PC settings (`settings.json`)

Looked up in this order:
1. `pcs/<COMPUTERNAME>/settings.json` (in git — change it by pushing)
2. `settings.json` next to `main.py` (local, gitignored)

The same applies to `gaming_processes.json`. `pcs/_template/` holds a starting point.

Example:

```json
{
  "browser_categories": ["youtube"],
  "stats_server_port": 8765,
  "auto_update": true,
  "update_check_hours": 3
}
```

- `browser_categories`: which browser categories to track (`youtube`, `reddit`, `geoguessr`). Omit to track all.
- `auto_update`: at every start, `updater.py` resets this checkout to `origin/main` (local edits to tracked files are discarded; data files are untracked and kept). While running, the app checks GitHub every `update_check_hours` and restarts itself into the new version when no session is running. Use only on a PC that just runs the app, not on one you develop on.
- `track_other_browsing`: count time on any other site in a browser as `<Browser>` (e.g. Firefox), in addition to the named categories.
- `stats_server_port`: serve a read-only stats page at `http://<this-pc>:<port>/` (JSON at `/data.json`). Omit to turn it off. Restart the app after changing it.

Windows Firewall must allow inbound TCP on that port on a **Private** network. If no prompt appears on first start, run in an admin terminal:

```
netsh advfirewall firewall add rule name="Gaming Clock stats" dir=in action=allow protocol=TCP localport=8765 profile=private
```

## Setting up a PC that updates itself

One time, on that PC:
1. Install Python (tick "Add to PATH") and Git for Windows.
2. `pip install psutil pywin32`
3. `git clone https://github.com/UkoHegdu/gaming_clock.git C:\GamingClock`
4. Copy `pcs\_template` to `pcs\<that PC's name>` in the repo and push (name: Settings → System → About → Device name).
5. Double-click `Gaming Clock.vbs`. It adds itself to Startup.

After that, push to `main` and the PC picks it up within `update_check_hours`, or at next login.

## Files

| File | Purpose |
|---|---|
| `main.py` | Application source |
| `updater.py` | Launcher: optional `git reset` to `origin/main`, then starts `main.py` |
| `pcs/<name>/` | Per-PC settings and game list, picked by computer name |
| `Gaming Clock.vbs` | Silent launcher (no console window) |
| `gaming_processes.json` | Configured game process → name mappings (local, not in git) |
| `gaming_data.json` | Daily time records (local, not in git; auto-pruned after 5 weeks) |
| `settings.json` | Optional per-PC settings (not in git) |
