"""Minimal ACP (JSON-RPC over stdio) client for Borg."""
import json, os, subprocess, threading, queue, sys, time

PIN = os.path.expandvars(r"%LOCALAPPDATA%\Borg\bin\borg-app-0.21.2.exe")   # pinned (user 12-22): borg 0.28+ has no "acp", updates must not break the app
BORG = PIN if os.path.exists(PIN) else (os.environ.get("BORG_AGENT_CLI") or os.path.expandvars(r"%LOCALAPPDATA%\Borg\bin\borg.exe"))


class ACP:
    def __init__(self, cwd, model="claude-opus-5-5", effort="medium", permission="full-access"):
        import winreg  # pick up keys saved in Windows after the key listener started
        try: os.environ["EXA_API_KEY"] = winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment"), "EXA_API_KEY")[0]
        except OSError: pass
        self.p = subprocess.Popen([BORG, "acp", "--provider", "claude", "--model", model, "--effort", effort,
                                   "--permission", permission], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, cwd=cwd, creationflags=0x08000000)
        self.model, self.effort = model, effort   # start values: new chats begin on these
        self.id = 0
        self.pending = {}
        self.updates = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: [None for _ in self.p.stderr], daemon=True).start()
        self.cwd = cwd

    def _read(self):
        for line in self.p.stdout:
            try:
                m = json.loads(line)
            except Exception:
                continue
            if "id" in m and ("result" in m or "error" in m):
                q = self.pending.pop(m["id"], None)
                if q:
                    q.put(m)
            elif m.get("method") == "session/update":
                if getattr(self, "loading", False):
                    continue    # bug 12-11: session/load replays old history - not live work (showed old tasks as 'background')
                try:
                    self._track((m.get("params") or {}).get("update") or {})
                except Exception:
                    pass
                if getattr(self, "prompting", False):
                    self.updates.put(m["params"])
                else:
                    # Background work (2026-12-05 night): Borg keeps working on a turn the app did not start (e.g. it
                    # continued after an app restart). Never mix these into the next prompt; just note "working" + step.
                    up = m["params"].get("update", {}) if isinstance(m.get("params"), dict) else {}
                    self.bg_last = time.time()
                    if up.get("sessionUpdate") == "tool_call":
                        _ri = up.get("rawInput") if isinstance(up.get("rawInput"), dict) else {}
                        self.bg_step = str(_ri.get("action") or up.get("title") or up.get("kind") or "")[:60]
            elif m.get("method") == "session/request_permission" and "id" in m:
                opts = m["params"].get("options", [])
                pick = next((o["optionId"] for o in opts if "allow" in o.get("kind", "")), opts[0]["optionId"] if opts else None)
                self._send({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": {"outcome": "selected", "optionId": pick}}})
            elif "id" in m and "method" in m:
                self._send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not supported"}})

    def _track(self, up):
        """Live activity (user 2026-12-06 'I need to SEE you working'): current step + its start time (cur_step), and
        jobs that went to the background (bg_jobs: watch_id -> (label, start)), cleared when a result says running false."""
        import re as _re
        if not hasattr(self, "bg_jobs"):
            self.bg_jobs, self._titles, self.cur_step = {}, {}, None
        k, tid = up.get("sessionUpdate"), up.get("toolCallId")
        if k == "tool_call":
            ri = up.get("rawInput") if isinstance(up.get("rawInput"), dict) else {}
            lab = str(ri.get("action") or up.get("title") or up.get("kind") or "working")[:60]
            self._titles[tid] = lab; self.cur_step = (lab, time.time(), tid)
            if len(self._titles) > 200:
                self._titles = dict(list(self._titles.items())[-100:])
        if k not in ("tool_call", "tool_call_update"):
            return
        st = up.get("status")
        if st in ("completed", "failed") and self.cur_step and self.cur_step[2] == tid:
            self.cur_step = None
        s = json.dumps(up)
        if _re.search(r'background\\*"\s*:\s*true', s):
            for w in _re.findall(r'watch_id\\*"\s*:\s*\\*"([0-9a-f-]{36})', s):
                seen = self.__dict__.setdefault("_bg_seen", set())   # bug 12-11: replayed old updates re-added a finished job after the doctor dropped it
                if w not in self.bg_jobs and w not in seen:
                    seen.add(w); self.bg_jobs[w] = (self._titles.get(tid, "a job"), time.time())
        for w in list(self.bg_jobs):
            if w in s and _re.search(r'running\\*"\s*:\s*false|exit_code|finished', s):
                lab = self.bg_jobs.pop(w, ("a job",))[0]
                if not getattr(self, "prompting", False):   # finished after my turn -> app wakes me to report (user 12-16)
                    self.__dict__.setdefault("bg_done", []).append(lab)
            elif time.time() - self.bg_jobs[w][1] > 600:
                self.bg_jobs.pop(w, None)       # safety: never show a stale job forever

    def _send(self, obj):
        self.p.stdin.write((json.dumps(obj) + "\n").encode()); self.p.stdin.flush()

    def call(self, method, params, timeout=600):
        self.id += 1
        q = queue.Queue(); self.pending[self.id] = q
        self._send({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params})
        r = q.get(timeout=timeout)
        if "error" in r:
            raise RuntimeError(r["error"])
        return r["result"]

    def start(self, session_id=None):
        self.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        if session_id:
            try:
                self.loading = True
                try:
                    self.call("session/load", {"sessionId": session_id, "cwd": self.cwd, "mcpServers": []})
                finally:
                    self.loading = False
                self.sid = session_id
                while not self.updates.empty():
                    self.updates.get()
                return self.sid
            except Exception:
                pass
        self.sid = self.call("session/new", {"cwd": self.cwd, "mcpServers": []})["sessionId"]
        return self.sid

    def cancel(self):
        try:
            self._send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self.sid}})
        except Exception:
            pass

    def prompt(self, text, on_text=None, on_event=None, idle_limit=360, hard_limit=1800):
        """Send one turn. Watchdog: if Borg is silent for idle_limit s (or the turn exceeds hard_limit s),
        cancel it and raise TimeoutError, so the app never waits forever."""
        done = queue.Queue()
        out = []
        while not self.updates.empty():       # nothing old may leak into this turn
            self.updates.get_nowait()
        self.prompting = True
        try:
            return self._prompt(text, done, out, on_text, on_event, idle_limit, hard_limit)
        finally:
            self.prompting = False
            self.turn_end = time.time()     # purple fix 2026-12-07: jobs left after a turn are dropped 3 min later

    def _prompt(self, text, done, out, on_text, on_event, idle_limit, hard_limit):

        def run():
            try:
                done.put(self.call("session/prompt", {"sessionId": self.sid, "prompt": [{"type": "text", "text": text}]},
                                   timeout=hard_limit + 60))
            except Exception as e:   # always signal the end, even on error/timeout
                done.put({"error": repr(e)})
        threading.Thread(target=run, daemon=True).start()
        t0 = last = time.time(); cancelled = None
        self.busy_since, self.last_event_ts, self.last_step = t0, t0, ""   # read by health.py (freeze doctor)
        while True:
            now = time.time()
            if done.empty() and cancelled is None and (now - last > idle_limit or now - t0 > hard_limit):
                self.cancel(); cancelled = now
            if cancelled is not None and done.empty() and now - cancelled > 15:
                self.busy_since = None
                raise TimeoutError(f"Borg silent for {int(now - last)} s - cancelled")
            try:
                u = self.updates.get(timeout=0.2)
                last = time.time()
                up = u.get("update", {})
                self.last_event_ts = last
                if up.get("sessionUpdate") == "tool_call":
                    _ri = up.get("rawInput") if isinstance(up.get("rawInput"), dict) else {}
                    self.last_step = str(_ri.get("action") or up.get("title") or up.get("kind") or "")[:60]
                _k = str(up.get("sessionUpdate", ""))
                if _k and _k not in getattr(self, "_kinds", set()):      # diagnosis: log each new update kind once
                    self._kinds = getattr(self, "_kinds", set()) | {_k}
                    try:
                        open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hotkey.log"), "a", encoding="utf-8").write(time.strftime("%H:%M:%S") + " acp update kind: " + _k + " " + json.dumps(up)[:200] + "\n")
                    except Exception:
                        pass
                if "usage" in up or "usage" in u or str(up.get("sessionUpdate", "")).startswith("usage"):
                    self.last_usage = up if "usage" in up or "sessionUpdate" in up else u
                if on_event:
                    try:
                        on_event(up)
                    except Exception:
                        pass
                if up.get("sessionUpdate") == "agent_message_chunk":
                    t = up.get("content", {}).get("text", "")
                    out.append(t)
                    if on_text:
                        on_text(t)
            except queue.Empty:
                if not done.empty():
                    break
        self.busy_since = None
        try:
            self.last_result = done.get_nowait()
        except Exception:
            self.last_result = None
        try:   # token log: one line per turn; result has no usage (only stopReason)
            _u = getattr(self, "last_usage", None) or {}
            open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tokens.log"), "a", encoding="utf-8").write(
                time.strftime("%Y-%m-%d %H:%M:%S") + "\tcontext=" + str(_u.get("used", "?")) + "\tsize=" + str(_u.get("size", "?")) + "\n")
        except Exception:
            pass
        if cancelled is not None:
            raise TimeoutError("Borg went silent - request cancelled by the watchdog")
        return "".join(out)


if __name__ == "__main__":
    a = ACP(os.path.dirname(os.path.abspath(__file__)))
    print("session", a.start())
    print("reply:", a.prompt("Reply with exactly: coach link ok"))
