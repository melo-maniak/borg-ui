"""Tiny JSON-lines client for borgd's AF_UNIX socket on Windows (ctypes winsock)."""
import ctypes, json, os
ws = ctypes.WinDLL("ws2_32")
ws.socket.restype = ctypes.c_size_t; ws.socket.argtypes = [ctypes.c_int]*3
for f in ("connect", "send", "recv", "closesocket", "setsockopt"):
    getattr(ws, f).argtypes = [ctypes.c_size_t] + {"connect": [ctypes.c_void_p, ctypes.c_int], "send": [ctypes.c_char_p, ctypes.c_int, ctypes.c_int],
        "recv": [ctypes.c_void_p, ctypes.c_int, ctypes.c_int], "closesocket": [], "setsockopt": [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]}[f]
_d = ctypes.create_string_buffer(512); ws.WSAStartup(0x0202, _d)
SOCK = os.path.expandvars(r"%LOCALAPPDATA%\borg\borgd.sock")
class _Addr(ctypes.Structure): _fields_ = [("fam", ctypes.c_ushort), ("path", ctypes.c_char * 108)]

def rpc(method, params=None, timeout_ms=30000):
    s = ws.socket(1, 1, 0)
    if s == ctypes.c_size_t(-1).value: raise OSError("socket failed %d" % ws.WSAGetLastError())
    try:
        t = ctypes.c_uint32(timeout_ms); ws.setsockopt(s, 0xffff, 0x1006, ctypes.byref(t), 4)
        a = _Addr(1, SOCK.encode())
        if ws.connect(s, ctypes.byref(a), ctypes.sizeof(a)) != 0: raise OSError("borgd not reachable (%d)" % ws.WSAGetLastError())
        line = (json.dumps({"id": 1, "method": method, "params": params or {}}) + "\n").encode()
        ws.send(s, line, len(line), 0); buf = ctypes.create_string_buffer(65536); out = b""
        while not out.endswith(b"\n"):
            n = ws.recv(s, buf, 65536, 0)
            if n <= 0: break
            out += buf.raw[:n]
        m = json.loads(out)
        if "error" in m: raise RuntimeError(m["error"])
        return m.get("result")
    finally: ws.closesocket(s)

if __name__ == "__main__":
    import sys
    print(json.dumps(rpc(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}))[:4000])
