"""Borg launcher (desktop icon + Copilot key fallback in Windows settings).
--icon : app running -> open the mic (like a key tap); app closed -> start it.
(no arg, used by Windows for the Copilot key): keyhook normally handles the key itself, so only start the app if it
is still closed after a moment - never a second tap, never a second copy."""
import os, socket, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
APP = [HERE + r"\.venv\Scripts\pythonw.exe", HERE + r"\borg_ui.py", "--open"]

def running():
    t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        t.bind(("127.0.0.1", 9878)); return False
    except OSError:
        return True
    finally:
        t.close()

def tap():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(b"down", ("127.0.0.1", 9878)); time.sleep(0.1); s.sendto(b"up", ("127.0.0.1", 9878))

def start():
    subprocess.Popen(APP, cwd=HERE, creationflags=0x00000008 | 0x00000200)

if "--icon" in sys.argv:
    tap() if running() else start()
else:
    time.sleep(3)                      # give keyhook time to start the app itself
    if not running():
        start()
