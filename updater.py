"""Gaming Clock launcher + updater.

Started by "Gaming Clock.vbs" (at login) and by main.py when an update is
ready.  If this PC's settings have "auto_update": true, it first resets the
checkout to origin/main, then starts main.py.

Kept tiny and separate from main.py on purpose: if a pushed main.py is ever
broken, this script still pulls the fix at the next start.
"""
import json
import os
import subprocess
import sys
import time

BASE_DIR  = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW: no console flash for git


def pc_settings() -> dict:
    """pcs/<COMPUTERNAME>/settings.json if present, else ./settings.json."""
    name = os.environ.get("COMPUTERNAME", "").lower()
    pcs  = os.path.join(BASE_DIR, "pcs")
    candidates = []
    if os.path.isdir(pcs):
        candidates += [os.path.join(pcs, d, "settings.json")
                       for d in os.listdir(pcs) if d.lower() == name]
    candidates.append(os.path.join(BASE_DIR, "settings.json"))
    for path in candidates:
        if os.path.exists(path):
            try:
                with open(path, "r") as f:
                    return json.load(f)
            except (ValueError, OSError):
                pass
    return {}


def git(*args: str) -> None:
    subprocess.run(["git", *args], cwd=BASE_DIR, capture_output=True,
                   timeout=120, creationflags=NO_WINDOW)


def main() -> None:
    if "--restart" in sys.argv:
        time.sleep(3)   # let the old instance exit and release its mutex
    if pc_settings().get("auto_update"):
        try:
            git("fetch", "origin", "main")
            git("reset", "--hard", "origin/main")
        except Exception:
            pass        # offline or git missing: start the current version
    subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "main.py")],
                     cwd=BASE_DIR)


if __name__ == "__main__":
    main()
