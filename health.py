"""Free system check (no AI tokens): main Borg chat, helpers/doctors, usage limit, internet.
CLI: .venv/Scripts/python.exe health.py   -> prints a short report + writes context/health.json"""
import datetime, json, os, socket, subprocess, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CTX = HERE / "context"
HELPER_STALE = 300      # helper silent this long (s) = probably stuck


def usage():
    """[{label, pct, resets(datetime local)}] for the active Claude account, [] if unknown."""
    try:
        from acp_client import BORG
        r = subprocess.run([BORG, "accounts", "--json"], capture_output=True, timeout=30, creationflags=0x08000000)
        d = json.loads(r.stdout.decode("utf-8", "replace"))
        cl = next(p for p in d if p["provider"] == "claude")
        acc = next((a for a in cl["accounts"] if a.get("active")), cl["accounts"][0])
        out = []
        for w in (acc.get("usage") or {}).get("windows", []):
            lab = "5-hour" if w["label"].startswith("5") else "week" if w["label"].lower().startswith("week") else w["label"]
            try:
                dt = datetime.datetime.fromisoformat(w["resets_at"].replace("Z", "+00:00")).astimezone()
            except Exception:
                dt = None
            out.append({"label": lab, "pct": float(w.get("used_percent", 0)), "resets": dt})
        return out
    except Exception:
        return []


def internet():
    try:
        socket.create_connection(("api.anthropic.com", 443), timeout=3).close()
        return True
    except OSError:
        return False


def helpers(now=None):
    """Active helpers/doctors from context/helpers/*.json: [{name, step, silent_s, stuck}]"""
    now = now or time.time(); out = []
    try:      # closed tabs (user 12-09: closed "Demo" job kept a false "silent 30 min" doctor alarm)
        closed = json.loads((CTX / "helpers" / "closed.json").read_text(encoding="utf-8-sig"))
    except Exception:
        closed = {}
    for f in (CTX / "helpers").glob("*.json"):
        try:
            h = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not h.get("active"):
            continue
        cid = h.get("id") or f.stem
        if cid in closed and float(closed[cid]) >= float(h.get("ts", 0)):      # closed after its last update = not running
            continue
        s = now - float(h.get("ts", now))
        if s > 6 * 3600:        # ancient leftover, not running any more
            continue
        out.append({"name": h.get("display") or h.get("id"), "step": h.get("step", ""), "silent_s": int(s), "stuck": s > HELPER_STALE})
    return out


def limit_hit(u):
    return next((w for w in u if w["pct"] >= 100), None)


def diagnose_main(acp, u=None, net=None):
    """Why is the main chat quiet? Returns one plain sentence."""
    if acp is None:
        return "The Borg chat is not connected yet."
    p = getattr(acp, "p", None)
    if p is not None and p.poll() is not None:
        return "The Borg engine has stopped (crashed). Restarting the app fixes it."
    net = internet() if net is None else net
    if not net:
        return "The internet connection is down - Borg can't reach Claude."
    u = usage() if u is None else u
    w = limit_hit(u)
    if w:
        return f"Usage limit reached ({w['label']}), back at {w['resets'].strftime('%H:%M') if w['resets'] else '?'}."
    step = getattr(acp, "last_step", "") or "thinking"
    quiet = int(time.time() - getattr(acp, "last_event_ts", time.time()))
    return f"Borg is still working ('{step}'), quiet for {quiet} s. Engine alive, internet ok, usage ok."


def report(acp=None, u=None):
    u = usage() if u is None else u
    net, hs = internet(), helpers()
    lines = []
    for w in u:
        lines.append(f"{w['label']}: {w['pct']:.0f}% used" + (f" (resets {w['resets'].strftime('%a %H:%M')})" if w['resets'] else ""))
    lines.append("internet: ok" if net else "internet: DOWN")
    if acp is not None:
        lines.append("main chat: " + diagnose_main(acp, u, net))
    for h in hs:
        lines.append(f"helper {h['name']}: " + (f"STUCK? silent {h['silent_s'] // 60} min" if h["stuck"] else "ok") + f" - {h['step'][:60]}")
    if not hs:
        lines.append("helpers: none running")
    try:
        import logwatch          # auto bug filer: new error kinds in hotkey.log -> bugs.md (free)
        lines += logwatch.scan()
    except Exception:
        pass
    data = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "internet": net, "helpers": hs,
            "usage": [dict(w, resets=w["resets"].isoformat() if w["resets"] else None) for w in u], "lines": lines}
    try:
        (CTX / "health.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass
    return lines


if __name__ == "__main__":
    print("\n".join(report()))
