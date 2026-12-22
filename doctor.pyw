"""Desktop Borg Doctor (user 2026-12-06): double-click when the app is frozen or closed. Free, no AI.
Checks: app alive (context/ui_health.json heartbeat every 2 s + pid), internet, usage, helpers. Offers a restart."""
import ctypes, json, os, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); os.chdir(HERE)
K = ctypes.windll.kernel32


def pid_alive(pid):
    h = K.OpenProcess(0x1000, False, int(pid or 0))
    if not h:
        return False
    code = ctypes.c_ulong(); K.GetExitCodeProcess(h, ctypes.byref(code)); K.CloseHandle(h)
    return code.value == 259


hb = HERE / "context" / "ui_health.json"
try:
    d = json.loads(hb.read_text(encoding="utf-8")); age = time.time() - hb.stat().st_mtime; alive = pid_alive(d.get("pid"))
except Exception:
    d, age, alive = {}, 1e9, False
bad, lines = [], []
if not alive:
    bad.append("The Borg app is CLOSED.")
elif age > 15:
    bad.append(f"The Borg app is FROZEN (no sign of life for {int(age)} s).")
else:
    lines.append("app: running" + (", working on a reply" if d.get("busy") else ", idle") + (", speaking" if d.get("speaking") else ""))
try:
    import health
    lines += health.report(None)
except Exception as e:
    lines.append(f"health check failed: {e}")
bad += [x for x in lines if "DOWN" in x or "STUCK" in x or "100% used" in x]
msg = ("PROBLEM:\n" + "\n".join(bad) if bad else "All good.") + "\n\n" + "\n".join(lines)
app_dead = not alive or age > 15
if app_dead:
    if ctypes.windll.user32.MessageBoxW(0, msg + "\n\nRestart Borg now?", "Borg Doctor", 0x4 | 0x30 | 0x40000) == 6:
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File",
                          str(HERE / "restart_bg.ps1")], creationflags=0x08000000)
else:
    ctypes.windll.user32.MessageBoxW(0, msg + "\n\nIn the chat: /doctor (free) or /stop if I'm stuck.", "Borg Doctor", 0x40 | 0x40000)
