# Gaming Clock

A lightweight Windows desktop app that tracks time spent gaming and browsing, with automatic session detection and break reminders.

## What it does

- **Auto-detects active sessions** by watching the foreground window — recognizes configured game processes and browser tabs (YouTube, Reddit, Geoguessr)
- **Tracks time per category** and saves daily totals to `gaming_data.json`
- **Reminds you to take breaks** with a sound alert after 30 minutes; snooze extends by 10 minutes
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

## Files

| File | Purpose |
|---|---|
| `main.py` | Application source |
| `Gaming Clock.vbs` | Silent launcher (no console window) |
| `gaming_processes.json` | Configured game process → name mappings |
| `gaming_data.json` | Daily time records (auto-pruned after 5 weeks) |
