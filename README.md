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

Optional, not in git. Create it next to `main.py`:

```json
{
  "browser_categories": ["youtube"],
  "stats_server_port": 8765
}
```

- `browser_categories`: which browser categories to track (`youtube`, `reddit`, `geoguessr`). Omit to track all.
- `stats_server_port`: serve a read-only stats page at `http://<this-pc>:<port>/` (JSON at `/data.json`). Omit to turn it off. Restart the app after changing it.

Windows Firewall must allow inbound TCP on that port on a **Private** network. If no prompt appears on first start, run in an admin terminal:

```
netsh advfirewall firewall add rule name="Gaming Clock stats" dir=in action=allow protocol=TCP localport=8765 profile=private
```

## Files

| File | Purpose |
|---|---|
| `main.py` | Application source |
| `Gaming Clock.vbs` | Silent launcher (no console window) |
| `gaming_processes.json` | Configured game process → name mappings |
| `gaming_data.json` | Daily time records (auto-pruned after 5 weeks) |
| `settings.json` | Optional per-PC settings (not in git) |
