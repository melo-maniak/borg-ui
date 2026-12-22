"""Client for the Borg 0.28 daemon (borgd): JSON lines on its local pipe. Same surface as acp_client.ACP."""
import json, os, re, subprocess, sys, threading, time, uuid
from hotkey import log

PIPES = "\\\\.\\pipe\\"


def pipe():
    """borgd names its pipe after a hash of the socket path, so it differs per PC: find it by prefix."""
    return next((PIPES + n for n in os.listdir(PIPES) if n.startswith("borg-path-")), PIPES + "borg-path-missing")
BORGD = os.path.expandvars(r"%LOCALAPPDATA%\Borg\runtime\bin\borgd.exe")


def rpc(method, params, timeout=30):
    out = {}

    def go():
        end = time.time() + timeout
        while True:   # the pipe takes one caller at a time and refuses the rest at once: knock again (12-22: 24 of 60 calls lost with 3 callers)
            try:
                f = open(pipe(), "r+b", buffering=0); break
            except OSError:
                if time.time() > end:
                    return
                time.sleep(0.02)
        with f:   # one connection per call; write before read (a waiting read blocks the write)
            f.write((json.dumps({"id": 1, "method": method, "params": params}) + "\n").encode())
            buf = b""
            while b"\n" not in buf:
                c = f.read(4096)   # 64 KB reads hang on this pipe
                if not c:
                    break
                buf += c
            if buf.strip():   # mid-turn the daemon sometimes closes without a reply
                out["r"] = json.loads(buf.split(b"\n")[0])
    th = threading.Thread(target=go, daemon=True); th.start(); th.join(timeout)
    if "r" not in out:
        raise TimeoutError(f"borgd: no reply to {method}")
    if "error" in out["r"]:
        raise RuntimeError(out["r"]["error"])
    return out["r"]["result"]


def alive():
    """borgd.exe process running? A deaf pipe is not a crash (12-22: 1 call in 66 dropped, app said 'crashed')."""
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq borgd.exe", "/NH"], capture_output=True, text=True, creationflags=0x08000000)
    return "borgd.exe" in r.stdout.lower()


def up():
    """Daemon reachable? 3 tries; starts borgd only if its process is gone (never a 2nd one)."""
    for i in range(3):
        try:
            return bool(rpc("daemon.status", {}, 5).get("ok"))
        except Exception:
            if not alive() and os.path.exists(BORGD):
                subprocess.Popen([BORGD], creationflags=0x08000000 | 0x00000008); time.sleep(3)   # hidden + detached
            else:
                time.sleep(0.5)
    return False


def _text(h):
    """Assistant text of one history event: messages, text written before tool calls, SendUserMessage (skips thinking)."""
    out = ""
    for x in h.get("parts") or []:
        if x.get("type") == "text":
            out += x.get("text", "")
        elif x.get("tool_name") in ("SendUserMessage", "send_user_message"):
            out += json.loads(x.get("arguments") or "{}").get("message", "")
    return out


def _steps(h):
    """Tool calls and results of one history event as the app's step updates (thinking is never shown)."""
    for x in h.get("parts") or []:
        if x.get("type") == "tool_use" and x.get("tool_name") != "send_user_message":
            try:
                a = json.loads(x.get("arguments") or "{}")
            except ValueError:   # very long arguments come back cut
                a = {}
            yield {"sessionUpdate": "tool_call", "toolCallId": x.get("call_id"), "title": x.get("tool_name"), "status": "in_progress", "rawInput": a}
        elif x.get("type") == "tool_output":
            yield {"sessionUpdate": "tool_call_update", "toolCallId": x.get("call_id"), "status": "failed" if x.get("is_error") else "completed"}


class _P:   # stands in for the old Popen: the app calls .p.poll()
    def poll(self):
        return None if alive() or up() else 1


class BorgD:
    def __init__(self, cwd, model="claude-opus-5-6", effort="medium", permission="full-access"):
        self.cwd, self.model, self.effort = cwd, model, effort
        # shortcut: borgd 0.28.4 only accepts paths starting with "/" (tool_registry.normalize_path); "/Users/.." = same folder on drive C
        self.dcwd = "/" + cwd[3:].replace("\\", "/") if cwd[1:3] == ":\\" else cwd
        self.p, self.sid, self.bg_jobs, self.cur_step, self.bg_done = _P(), None, {}, None, []
        self.last_usage = self.last_result = self.busy_since = None

    def _new(self):
        for i in range(3):   # 1 of 4 starts timed out on session.configure (12-22)
            try:
                sid = rpc("session.create", {"cwd": self.dcwd, "provider": "claude", "model": self.model})["session_id"]
                rpc("session.configure", {"session_id": sid, "model": self.model, "effort": self.effort})
                rpc("settings.set", {"session_id": sid, "key": "access", "value": "full"})
                return sid
            except (TimeoutError, OSError):
                if i == 2:
                    raise

    def call(self, method, params, timeout=600):
        if method == "session/new":   # the app opens fresh chats this way
            return {"sessionId": self._new()}
        return rpc(method, params, timeout)

    def start(self, session_id=None):
        if not up():
            raise RuntimeError("borgd not reachable")
        known = {s["session_id"] for s in rpc("sessions.list", {"include_subagents": False})}
        self.sid = session_id if session_id in known else self._new()
        return self.sid

    def _busy(self):
        try:
            return next((s["busy"] for s in rpc("sessions.list", {"include_subagents": False}) if s["session_id"] == self.sid), False)
        except (TimeoutError, OSError, ValueError):
            return True   # one missed check is not "stuck" (12-22 15:22: it dropped a whole answer); idle_limit still ends a dead turn

    def _events(self, after):
        r = rpc("agent_mcp.call", {"session_id": self.sid, "name": "query_history",
                                   "arguments": {"start_sequence": after + 1, "limit": 200, "expand_payloads": True, "max_payload_bytes": 262144}})   # default cuts texts at 2 KB
        return json.loads(r.get("content") or "{}").get("hits", [])

    def _last(self):
        """Newest history sequence of this chat."""
        r = rpc("agent_mcp.call", {"session_id": self.sid, "name": "query_history", "arguments": {"newest_first": True, "limit": 1}})
        return max([h["sequence"] for h in json.loads(r.get("content") or "{}").get("hits", [])], default=0)

    def cancel(self):
        try:   # shortcut: no JSON cancel method in borgd 0.28.4, so ask the session's own interrupt tool
            rpc("agent_mcp.call", {"session_id": self.sid, "name": "interrupt_agent", "arguments": {"target": f"session:{self.sid}"}}, 10)
        except Exception:
            pass

    def prompt(self, text, on_text=None, on_event=None, idle_limit=360, hard_limit=1800):
        """Send one turn, then poll the chat's history until it is idle. Text arrives per finished message, not streamed."""
        # shortcut: borgd 0.28.4 rejects C:\ tool paths (only "/..." works), so rewrite them; drop once Sasha fixes it
        text = re.sub(r"\b[A-Za-z]:\\[^\s\"'<>|*?]*", lambda m: "/" + m.group()[3:].replace("\\", "/"), text)
        text += "\n(Tool paths on this Borg must start with / like /Users/you/borg-ui; C:\\ paths fail.)"
        self.prompting = True
        try:
            for i in range(3):   # read from the chat's own end: session.prompt's seq runs ahead of it (12-22: every 5.6 reply was skipped)
                try:
                    seq = start = self._last(); break
                except (TimeoutError, OSError, ValueError):
                    if i == 2:
                        raise
            sseq = rpc("session.prompt", {"session_id": self.sid, "message_id": str(uuid.uuid4()), "text": text,
                                          "attachments": [], "delivery": "queue"})["seq"]
            log(f"borgd seq: server {sseq}, chat {start}")
            out, t0, mine = [], time.time(), False; last = t0; self.busy_since = self.last_event_ts = t0; self.last_step = ""

            def take(h):
                txt = _text(h)   # 12-22: was messages only, so <say> before tool calls never reached the app
                if h.get("actor") == "assistant" and txt:
                    out.append(("\n\n" if out else "") + txt)
                    if on_text:
                        on_text(out[-1])
            while True:
                time.sleep(0.7)
                try:
                    hits = self._events(seq)
                except (TimeoutError, OSError, ValueError):
                    hits = None   # dropped poll: try again, still counts toward idle_limit
                for h in hits or []:
                    seq = max(seq, h["sequence"]); last = self.last_event_ts = time.time()
                    if h.get("actor") == "user" and text.strip() in (h.get("content") or ""):
                        mine = True
                    if not mine:   # a stopped turn still finishing: its words are not the answer to this question
                        self.last_step = "finishing the previous job"; continue
                    take(h)
                    for u in _steps(h):
                        self.last_step = u.get("title") or self.last_step
                        try:
                            if on_event:
                                on_event(u)
                        except Exception:
                            pass
                now = time.time()
                if hits == [] and now - t0 > 3 and not self._busy():
                    break
                if now - last > idle_limit or now - t0 > hard_limit:
                    self.cancel()
                    raise TimeoutError(f"Borg silent for {int(now - last)} s - cancelled")
            if not out:   # safety net: the last poll can race the final write
                try:
                    for h in self._events(start):
                        take(h)
                except (TimeoutError, OSError, ValueError):
                    pass
                log(f"borgd empty turn: re-read from {start}, found {len(out)} messages")
            return "".join(out)
        finally:
            self.prompting, self.busy_since, self.turn_end = False, None, time.time()


if __name__ == "__main__":
    assert _text({"parts": [{"type": "thinking", "text": "x"}, {"type": "text", "text": "<say>hi</say>"}, {"type": "tool_use", "tool_name": "exec", "arguments": "{}"}]}) == "<say>hi</say>"
    assert _text({"parts": [{"type": "tool_use", "tool_name": "SendUserMessage", "arguments": "{\"message\": \"yo\"}"}]}) == "yo"
    assert _text({"parts": [{"type": "tool_use", "tool_name": "send_user_message", "arguments": "{\"message\": \"yo\"}"}]}) == "yo"
    assert [u["title"] for u in _steps({"parts": [{"type": "thinking", "text": "x"}, {"type": "tool_use", "tool_name": "exec", "arguments": "{\"cmd"}]})] == ["exec"]
    assert up(), "borgd not reachable"
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex:   # app + health check + helper knock together
        assert all(ex.map(lambda _: rpc("daemon.status", {}, 10).get("ok"), range(80))), "calls lost"
    a = BorgD(os.path.dirname(os.path.abspath(__file__)))
    print("session", a.start((sys.argv[1:] or [None])[0]))   # pass an old chat id: the seq bug only shows in a chat with history
    r = a.prompt("Run the shell command: echo hi. Then read the first line of borgd_client.py. Then reply with exactly: borgd link ok", on_event=lambda u: print(" event:", u["title"]))
    print("reply:", r)
    assert "borgd link ok" in r
