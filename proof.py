"""Proof receipt (user 2026-12-07 'how do I know you really did it?'). Free, no AI.
The app records every real tool call of a turn; this checks them against proof_rules.json and builds one receipt line.
Borg cannot write this line itself - it comes from the actions the app saw."""
import hashlib, json, re, subprocess, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = HERE / "proof_rules.json"
LOG = HERE / "context" / "receipts.log"
LOCK = HERE / "context" / "spec_lock.json"
APPROVE = re.compile(r"^\W*(yes|yeah|yep|ok(ay)?|go( ahead)?|start|do it|approved?)\b|^My answers:", re.I)


def spec_files():
    """newest spec.md first; only ones touched in the last 12 h count as the current job's spec."""
    return sorted((p for p in (HERE / "context" / "projects").glob("*/spec.md") if p.stat().st_mtime > time.time() - 43200),
                  key=lambda p: -p.stat().st_mtime)


def sha(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()


def spec_gate(msg, reply, job_done, snap):
    """Spec gate (user 12-15): the APP runs each spec line's check, so passing does not depend on Borg's word. -> (ok, warn)."""
    if not (job_done or "Spec check" in (reply or "")):
        return [], []
    specs = spec_files()
    if not specs:
        return [], ["spec gate: no spec.md for this job"]
    sp = specs[0]
    try:
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
    except Exception:
        lock = {}
    ok, warn = [], []
    if str(sp) not in lock:
        warn.append(f"spec gate: {sp.parent.name}/spec.md never approved by him")
    elif lock[str(sp)] != sha(sp):
        warn.append(f"spec gate: {sp.parent.name}/spec.md changed after his approval")
    n_rev = 0
    for ln in sp.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        m = re.match(r"\s*-\s*\[.\]\s*(.+)", ln)
        if not m:
            continue
        body = m.group(1); name = body.split("|")[0].strip()[:60]
        c = re.search(r"\|\s*check:\s*(.+)$", body)
        if c:
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-Command", c.group(1)], cwd=HERE, capture_output=True, text=True,
                                   timeout=60, creationflags=0x08000000)
                out = (r.stdout + r.stderr).strip().replace("\n", " ")[-150:]
                (ok if r.returncode == 0 else warn).append(f"spec: {name}" + ("" if r.returncode == 0 else f" FAILED ({out})"))
            except Exception as e:
                warn.append(f"spec: {name} FAILED ({e})")
        elif re.search(r"\|\s*review:", body):
            n_rev += 1
        else:
            warn.append(f"spec gate: '{name}' has no check: or review:")
    if n_rev:
        ok.append(f"{n_rev} spec line{'s' if n_rev > 1 else ''} for YOUR review")
    return ok, warn


def snapshot():
    """mtimes of the app's .py files at turn start (code edits are detected by file change, not by guessing commands)."""
    snap = {p.name: p.stat().st_mtime for p in HERE.glob("*.py")}
    for p in HERE.glob("*.py"):                  # keep the text too: the receipt shows WHICH lines changed (user 2026-12-07)
        try:
            snap["\0" + p.name] = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            pass
    snap["\0spec"] = {str(p): sha(p) for p in spec_files()}
    return snap


def changed_lines(name, snap, most=4):
    """'borg_ui.py:3760-3766, 3782' - line numbers in the NEW file, like a coding terminal shows."""
    import difflib
    old = (snap or {}).get("\0" + name)
    try:
        new = (HERE / name).read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return name
    if old is None:
        return f"{name} (new, {len(new)} lines)"
    rng = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        a, b = j1 + 1, max(j1 + 1, j2)
        rng.append(str(a) if a == b else f"{a}-{b}")
    if not rng:
        return name
    extra = f" +{len(rng) - most} more" if len(rng) > most else ""
    return f"{name}:" + ", ".join(rng[:most]) + extra + f" ({len(new)} lines)"


def act_text(up):
    ri = up.get("rawInput") if isinstance(up.get("rawInput"), dict) else {}
    return (str(up.get("title") or up.get("kind") or "") + " " + json.dumps(ri, ensure_ascii=False))


def check(msg, reply, acts, snap=None, job_done=False):
    """-> (receipt line, list of warnings). acts = list of action strings."""
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    alltxt = "\n".join(acts)
    changed = sorted(n for n, t in snapshot().items() if not n.startswith("\0") and snap is not None and t > snap.get(n, 0) + 0.5)
    ok, warn = [], []
    for r in rules:
        hit = (r.get("when_msg") and re.search(r["when_msg"], msg or "", re.I)) or \
              (r.get("when_reply") and re.search(r["when_reply"], reply or "", re.I)) or \
              (r.get("when_code_changed") and changed)
        if not hit:
            continue
        miss = [n["label"] for n in r["need"]
                if (not n.get("only_msg") or re.search(n["only_msg"], msg or "", re.I))
                and not re.search(n["rx"], alltxt, re.I)]
        (warn if miss else ok).append(r["name"] + (": no " + ", no ".join(miss) if miss else ""))
    files = []
    for f in re.findall(r"[\w.-]+\.(?:md|py|json|ps1|log)\b", alltxt):
        if f not in files:
            files.append(f)
    parts = [f"\U0001F9FE receipt: {len(acts)} action{'s' if len(acts) != 1 else ''}"]
    if files:
        parts.append("files: " + ", ".join(files[:6]) + (" +" + str(len(files) - 6) if len(files) > 6 else ""))
    if changed:
        parts.append("code changed: " + ", ".join(changed_lines(n, snap) for n in changed))
    if snap and APPROVE.search(msg or "") and snap.get("\0spec"):   # his yes locks the spec he saw (turn-start version)
        try:
            lock = json.loads(LOCK.read_text(encoding="utf-8")) if LOCK.exists() else {}
            lock.update(snap["\0spec"]); LOCK.write_text(json.dumps(lock, indent=1), encoding="utf-8")
            ok.append("spec locked")
        except Exception:
            pass
    try:
        o2, w2 = spec_gate(msg, reply, job_done, snap); ok += o2; warn += w2
    except Exception as e:
        warn.append(f"spec gate crashed: {e}")
    parts += ["\u2705 " + x for x in ok] + ["\u26a0 " + x for x in warn]
    line = " \u00b7 ".join(parts)
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M ") + line + " | msg: " + (msg or "")[:120].replace("\n", " ") + "\n")
    except Exception:
        pass
    return line, warn

def finish_gate(reply, n_bg, steps):
    """Finish guard (user 12-16): Borg must never stop mid-job silently. -> reason, or '' if the turn ended properly."""
    says = re.findall(r"<say>(.*?)</say>", reply or "", re.S)
    last = says[-1].strip() if says else ""
    if not (reply or "").strip():
        return "your turn ended with no reply at all"
    if n_bg and not re.search(r"background|when it finish|report back|minute", last, re.I):
        return f"{n_bg} job(s) still running in the background and you did not tell him"
    if steps and not all(x.get("done") or x.get("fail") for x in steps) and not last.endswith("?"):
        return "your step list is not finished"
    return ""


assert finish_gate("", 0, []) and finish_gate("<say>ok</say>", 1, []) and not finish_gate("<say>tests run in the background, 3 minutes</say>", 1, [])
assert finish_gate("<say>ok</say>", 0, [{"done": False}]) and not finish_gate("<say>Done.</say>", 0, [{"done": True}, {"fail": True}])
