"""Borg UI - Copilot key listener.
The Copilot key sends Win+Shift+F23. We catch F23 with a low-level keyboard hook, swallow it
(so Microsoft Copilot doesn't open) and instead:
  1. turn on the blue glow   2. save an Ableton snapshot + screenshot   3. hand off to Borg (see trigger())
Run hidden at login with pythonw."""
import ctypes, ctypes.wintypes as wt, json, os, subprocess, sys, threading, time
from pathlib import Path

HERE = Path(__file__).parent
CTX = HERE / "context"; CTX.mkdir(exist_ok=True)
STATE = Path(os.environ.get("TEMP")) / "coach_state.txt"
LOG = HERE / "hotkey.log"
VK_F23, VK_LWIN, VK_RWIN, VK_SHIFT, VK_LSHIFT = 0x86, 0x5B, 0x5C, 0x10, 0xA0
WH_KEYBOARD_LL, WM_KEYDOWN, WM_SYSKEYDOWN = 13, 0x100, 0x104
user32, kernel32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
NOWIN = subprocess.CREATE_NO_WINDOW


def log(*a):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + " ".join(map(str, a)) + "\n")


class KBD(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


def tap(vk, up=False):
    user32.keybd_event(vk, 0, 2 if up else 0, 0)


def overlay_running():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | ? CommandLine -match 'overlay.ps1' | measure | % Count"],
                         capture_output=True, text=True, creationflags=NOWIN).stdout.strip()
    return out not in ("", "0")


def glow(state):
    STATE.write_text(state)
    if state != "off" and not overlay_running():
        subprocess.Popen(["powershell", "-STA", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                          "-File", str(HERE / "overlay.ps1"), "-State", state], creationflags=NOWIN)


def screenshot(path):
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
          "Add-Type 'using System.Runtime.InteropServices; public class D{[DllImport(\"user32.dll\")]public static extern bool SetProcessDPIAware();}';"
          "[D]::SetProcessDPIAware()|Out-Null; $b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
          "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; $g=[System.Drawing.Graphics]::FromImage($bmp);"
          "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); $bmp.Save('%s',[System.Drawing.Imaging.ImageFormat]::Png)" % path)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NOWIN, timeout=20)


def snapshot():
    sys.path.insert(0, str(HERE))
    import ableton_link as coach
    try:
        sel = coach.call("selection").get("result")
        ses = coach.call("session").get("result")
        return {"selection": sel, "session": ses}
    except Exception as e:
        return {"error": "Ableton not reachable: %s" % e}


def trigger():
    sys.path.insert(0, str(HERE))
    import handoff
    st = handoff.load()
    second = st.get("dictating") and time.time() - st.get("t", 0) <= 300
    log("Copilot key pressed", "(send)" if second else "(start)")
    snap = {}
    if not second:
        glow("listening")
        shot = CTX / "latest.png"
        try:
            screenshot(str(shot))
        except Exception as e:
            log("screenshot failed", e)
        snap = snapshot()
        snap["captured_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        snap["screenshot"] = str(shot)
        (CTX / "latest.json").write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
    try:
        handoff.run(snap)
    except Exception as e:
        log("handoff failed", repr(e))


busy = threading.Lock()


def fire():
    if busy.acquire(blocking=False):
        try:
            trigger()
        finally:
            busy.release()


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wt.WPARAM, wt.LPARAM)


@HOOKPROC
def hook(n, wparam, lparam):
    if n == 0:
        k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
        if k.vkCode == VK_F23:
            if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                # stop Win key release from opening Start, release fake Win+Shift
                tap(0xE8); tap(0xE8, True)
                threading.Thread(target=fire, daemon=True).start()
            return 1  # swallow: Copilot app doesn't open
    return user32.CallNextHookEx(None, n, wparam, lparam)


def main():
    user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
    h = user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook, None, 0)
    if not h:
        log("hook failed", ctypes.get_last_error()); return
    log("listening for Copilot key")
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    main()
