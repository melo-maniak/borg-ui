r"""Build context\code_map.md: a cheap table of contents of the app code.
Helpers read this map instead of whole files, then open only the line ranges they need.
Run: .venv\Scripts\python.exe scripts\code_map.py   (no AI tokens, ~1 s)"""
import ast, hashlib, pathlib, datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "context" / "code_map.md"
SKIP = ("demo_", "make_icon", "crop")


def first_line(node):
    d = ast.get_docstring(node)
    return (" - " + d.strip().splitlines()[0][:90]) if d else ""


def walk(nodes, depth, lines):
    for n in nodes:
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = "class " if isinstance(n, ast.ClassDef) else ""
            lines.append(f"{'  ' * depth}- {kind}{n.name} L{n.lineno}-{n.end_lineno}{first_line(n)}")
            if isinstance(n, ast.ClassDef):
                walk(n.body, depth + 1, lines)


def main():
    files = sorted(ROOT.glob("*.py")) + sorted((ROOT / "scripts").glob("*.py"))
    out = [f"# Code map (auto, {datetime.datetime.now():%Y-%m-%d %H:%M}) - regenerate after edits",
           "Format: name Lstart-end. Open only those lines (read_file offset_line/limit). hash = first 8 of sha1;",
           "if a file's hash is unchanged since you approved a part, do not reread it.", ""]
    for f in files:
        if f.name.startswith(SKIP):
            continue
        src = f.read_text(encoding="utf-8-sig", errors="replace")
        h = hashlib.sha1(src.encode("utf-8", "replace")).hexdigest()[:8]
        rel = f.relative_to(ROOT)
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            out.append(f"## {rel} ({src.count(chr(10))} lines, hash {h}) SYNTAX ERROR line {e.lineno}")
            continue
        out.append(f"## {rel} ({src.count(chr(10))} lines, hash {h}){first_line(tree)}")
        walk(tree.body, 0, out)
        out.append("")
    OUT.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {OUT} ({len(out)} lines)")


if __name__ == "__main__":
    main()
