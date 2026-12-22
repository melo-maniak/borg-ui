"""Tiny Copilot-key catcher. Does nothing heavy, so it never slows your keyboard.
On Copilot key (F23) it tells borg_core via UDP 127.0.0.1:9878. Runs on its own (one copy only) and keeps the key
even when the app is closed: then a press starts the app and opens the mic once it is ready."""
import ctypes, ctypes.wintypes as wt, os, socket, sys, threading, time

VK_F23 = 0x86
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


class KBD(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


held = False
# 2026-12-05 B26: no voice keys any more - every key except the Copilot key passes straight through untouched.


HERE = os.path.dirname(os.path.abspath(__file__))
APP = [HERE + r"\.venv\Scripts\pythonw.exe", HERE + r"\borg_ui.py"]
launching = False


def app_running():
    t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        t.bind(("127.0.0.1", 9878)); return False      # port free -> app not running
    except OSError:
        return True
    finally:
        t.close()


def launch_app():
    """App closed: start it, wait until it listens, then press for the user (tap = open the mic)."""
    global launching
    import subprocess
    try:
        subprocess.Popen(APP, cwd=HERE, creationflags=0x00000008 | 0x00000200)
        for _ in range(150):
            time.sleep(0.2)
            if app_running():
                time.sleep(1.5); send(b"down"); time.sleep(0.1); send(b"up"); break
    finally:
        launching = False


def send(msg):
    try:
        sock.sendto(msg, ("127.0.0.1", 9878))
    except OSError:
        pass


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.CallNextHookEx.argtypes = (wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.CallNextHookEx.restype = ctypes.c_long


@HOOKPROC
def hook(n, wparam, lparam):
    if n == 0:
        k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
        if k.vkCode == VK_F23:
            global held
            down = wparam in (0x100, 0x104)
            if down and not held:  # ignore Windows auto-repeat while the key is held
                held = True
                user32.keybd_event(0xE8, 0, 0, 0); user32.keybd_event(0xE8, 0, 2, 0)  # keep Start menu closed
                global launching
                if launching:
                    pass
                elif app_running():
                    send(b"down")
                else:
                    launching = True; threading.Thread(target=launch_app, daemon=True).start()
            elif not down and held:
                held = False
                if not launching:
                    send(b"up")
            return 1
    return user32.CallNextHookEx(None, n, wparam, lparam)


def watch_parent(pid):
    h = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if h:
        kernel32.WaitForSingleObject(h, 0xFFFFFFFF)
    import os
    os._exit(0)


if __name__ == "__main__":
    st = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        st.bind(("127.0.0.1", 9880))          # one copy only: if the port is taken, a listener already runs
    except OSError:
        sys.exit(0)
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x80)   # HIGH priority: the hook must never lag, or Windows lets the key through
    user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
    user32.SetWindowsHookExW(13, hook, None, 0)
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))
