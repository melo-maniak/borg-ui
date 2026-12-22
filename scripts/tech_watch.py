"""Free weekly tech watcher (no AI tokens). Writes only NEW items to context/research/watch/<date>.md.
Run: .venv/Scripts/python.exe scripts/tech_watch.py"""
import json, time, datetime, pathlib, subprocess, sys, re, xml.etree.ElementTree as ET
import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "context" / "research" / "watch"
STATE = OUT / "state.json"
UA = {"User-Agent": "BorgTechWatch/1.0 (personal use)"}
KEYWORDS = ("audio", "music", "speech", "tts", "whisper", "voice", "agent", "unreal", "game", "midi", "local", "gguf",
            "ollama", "small", "token", "claude", "mcp", "ableton", "stem", "ocr")

def get(url, **kw):
    r = requests.get(url, headers=UA, timeout=20, **kw); r.raise_for_status(); return r

def hf_models():
    for m in get("https://huggingface.co/api/models", params={"sort": "trendingScore", "limit": 25}).json():
        yield "hf:" + m["id"], f"[{m['id']}](https://huggingface.co/{m['id']}) - {m.get('pipeline_tag') or '?'}, {m.get('likes', 0)} likes"

def hf_papers():
    for p in get("https://huggingface.co/api/daily_papers").json()[:30]:
        pp = p.get("paper", p); t = pp.get("title", "?").replace("\n", " ")
        yield "paper:" + pp.get("id", t), f"[{t}](https://huggingface.co/papers/{pp.get('id','')}) - {pp.get('upvotes', 0)} upvotes"

def arxiv():
    q = "cat:cs.SD OR cat:eess.AS OR (cat:cs.AI AND abs:agent AND abs:tool)"
    xml = get("http://export.arxiv.org/api/query", params={"search_query": q, "sortBy": "submittedDate", "max_results": 20}).text
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for e in ET.fromstring(xml).findall("a:entry", ns):
        i = e.find("a:id", ns).text; t = " ".join(e.find("a:title", ns).text.split())
        yield "arxiv:" + i.rsplit("/", 1)[-1].split("v")[0], f"[{t}]({i})"

def hn():
    since = int(time.time()) - 8 * 86400
    for h in get("https://hn.algolia.com/api/v1/search", params={"tags": "story", "numericFilters": f"points>300,created_at_i>{since}", "hitsPerPage": 40}).json()["hits"]:
        yield "hn:" + h["objectID"], f"[{h['title']}]({h.get('url') or 'https://news.ycombinator.com/item?id=' + h['objectID']}) - {h['points']} pts (tip: verify official source)"

def reddit():
    """r/LocalLLaMA top of the week via the public Atom feed (fix 2026-12-05 night: the .json pages answer 403 now).
    One polite request (descriptive User-Agent), one retry after a 429 'slow down'. Still blocked -> clear one-line
    reason in the digest instead of a crash. A free Reddit API app (his account) would make it reliable."""
    import xml.etree.ElementTree as ET
    h = {"User-Agent": "windows:borg-techwatch:v1.1 (personal weekly digest)"}
    url = "https://www.reddit.com/r/LocalLLaMA/top.rss"
    r = None
    for attempt in range(2):
        r = requests.get(url, headers=h, params={"t": "week", "limit": 25}, timeout=20)
        if r.status_code == 429 and attempt == 0:
            time.sleep(min(30, int(r.headers.get("retry-after") or 20))); continue
        break
    if r.status_code != 200 or "<entry>" not in r.text:
        raise RuntimeError(f"Reddit refused anonymous reading (HTTP {r.status_code}) - skipped this week. "
                           "Reliable fix: a free Reddit API app on his account (ask first).")
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for e in ET.fromstring(r.content).findall("a:entry", ns):
        rid = (e.findtext("a:id", "", ns) or "").split("_")[-1]
        title = e.findtext("a:title", "", ns)
        link = (e.find("a:link", ns).get("href") if e.find("a:link", ns) is not None else "")
        yield "rd:" + rid, f"[{title}]({link}) (tip: verify official source)"

def ollama():
    html = get("https://ollama.com/library", params={"sort": "newest"}).text
    for name in dict.fromkeys(re.findall(r'href="/library/([\w.\-]+)"', html)):
        yield "ollama:" + name, f"[{name}](https://ollama.com/library/{name})"

def installed():
    out = ""
    try:
        out = subprocess.run(["uv", "pip", "list", "--python", sys.executable, "--format=json"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        pass
    if not out.strip():
        out = subprocess.run([sys.executable, "-m", "pip", "list", "--format=json"], capture_output=True, text=True).stdout
    return {p["name"]: p["version"] for p in json.loads(out or "[]")}

def osv(pkgs):
    qs = [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in pkgs.items()]
    r = requests.post("https://api.osv.dev/v1/querybatch", json={"queries": qs}, timeout=30).json()
    for (n, v), res in zip(pkgs.items(), r.get("results", [])):
        for vuln in res.get("vulns", []) or []:
            yield f"osv:{n}:{v}:{vuln['id']}", f"**{n} {v}** has known issue [{vuln['id']}](https://osv.dev/vulnerability/{vuln['id']}) - consider upgrading"

def pypi(pkgs):
    for n, v in pkgs.items():
        try:
            latest = get(f"https://pypi.org/pypi/{n}/json").json()["info"]["version"]
        except Exception:
            continue
        if latest != v:
            yield f"pypi:{n}:{latest}", f"{n}: installed {v}, newest {latest}"

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    first = not seen
    pkgs = installed()
    sources = [("Hugging Face trending models", hf_models), ("Hugging Face daily papers", hf_papers),
               ("arXiv (audio / agents)", arxiv), ("Ollama library (newest)", ollama), ("Hacker News 300+ pts", hn),
               ("r/LocalLLaMA top week", reddit), ("Security (OSV) for our packages", lambda: osv(pkgs)),
               ("Package updates (PyPI)", lambda: pypi(pkgs))]
    lines, total = [f"# Tech watch {datetime.date.today()} (only new since last run)", ""], 0
    for title, fn in sources:
        try:
            items = [(k, t) for k, t in fn() if k not in seen]
        except Exception as e:
            lines += [f"## {title}", f"- source failed: {e}", ""]; continue
        hot = [t for k, t in items if any(w in t.lower() for w in KEYWORDS)]
        rest = [t for k, t in items if t not in hot]
        seen.update(k for k, _ in items); total += len(items)
        if items:
            lines += [f"## {title} ({len(items)} new)"] + [f"- (relevant) {t}" for t in hot] + [f"- {t}" for t in rest[:10]] + [""]
    if first:
        lines.insert(1, "_First run: everything counts as new. Next runs show only changes._")
    f = OUT / f"{datetime.date.today()}.md"
    if f.exists():                      # never overwrite an earlier digest of the same day (lost one 2026-12-05 night)
        f = OUT / f"{datetime.date.today()}_{time.strftime('%H%M')}.md"
    f.write_text("\n".join(lines), encoding="utf-8")
    STATE.write_text(json.dumps(sorted(seen)), encoding="utf-8")
    print(f"{total} new items -> {f}")

if __name__ == "__main__":
    main()
