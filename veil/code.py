"""The Veil for Python source: strip comments and docstrings (code stays runnable), and build API references.

Jane reads code in two places: her own library (the previous night's ``rK.py``, written by someone who knew more than
Jane may) and the robot's building blocks her reflexes are written from. Comments and docstrings carry most of the
leaks (the leak list in docs/concepts/veil.md); identifiers and string literals are code and cannot be rewritten
without changing what runs on the robot, so what is left after the strip is reported, never silently changed.

    strip_source(src)                  -> src without comments, docstrings replaced by ""; compiles if src compiled
    api_reference(src, names, title)   -> markdown: signatures + veiled docstrings of the named defs/classes
    code_hits(src)                     -> veil.core lint hits left in the code after the strip (identifier debt)

Stdlib only.
"""
from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass

from veil.core import lint, scrub_text

REDACTED = "[redacted]"


# ---------------------------------------------------------------------------------------------------- strip
def _docstring_nodes(tree: ast.AST) -> list[ast.Constant]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.append(body[0].value)
    return out


def _offsets(src: str) -> list[int]:
    """Line number (1-based) -> absolute offset of the line start."""
    offs = [0, 0]
    for line in src.splitlines(keepends=True):
        offs.append(offs[-1] + len(line))
    return offs


def strip_source(src: str) -> str:
    """Remove every comment and replace every docstring with ``""``. Code, string literals and identifiers are kept,
    so the module still runs (``__doc__`` becomes empty). Raises SyntaxError if ``src`` does not parse."""
    tree = ast.parse(src)
    offs = _offsets(src)
    spans: list[tuple[int, int, str]] = []
    for c in _docstring_nodes(tree):
        a = offs[c.lineno] + _col(src, offs, c.lineno, c.col_offset)
        b = offs[c.end_lineno] + _col(src, offs, c.end_lineno, c.end_col_offset)
        spans.append((a, b, '""'))
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            (r, c), (r2, c2) = tok.start, tok.end
            a = offs[r] + c
            b = offs[r2] + c2
            spans.append((a, b, ""))
    out = src
    for a, b, rep in sorted(spans, key=lambda s: -s[0]):
        out = out[:a] + rep + out[b:]
    # trailing whitespace left where comments were
    out = "\n".join(line.rstrip() for line in out.splitlines()) + ("\n" if out.endswith("\n") else "")
    out = re.sub(r"\n{3,}", "\n\n", out)
    compile(out, "<veiled>", "exec")
    return out


def _col(src: str, offs: list[int], lineno: int, col_bytes: int) -> int:
    """ast col offsets are UTF-8 byte offsets; convert to a str index within the line."""
    line = src[offs[lineno]: offs[lineno + 1] if lineno + 1 < len(offs) else len(src)]
    return len(line.encode("utf-8")[:col_bytes].decode("utf-8", errors="ignore"))


def code_hits(src: str) -> list[tuple[int, str, str]]:
    """Vocabulary hits left in source (after strip_source): (line, word, the line)."""
    lines = src.splitlines()
    return [(h.line, h.word, lines[h.line - 1].strip() if 0 < h.line <= len(lines) else "") for h in lint(src)]


# ---------------------------------------------------------------------------------------------------- API reference
def veil_doc(doc: str | None) -> tuple[str, int]:
    """A docstring as Jane may read it: known leaks scrubbed, every line that still hits the vocabulary dropped.
    -> (text, dropped lines)."""
    if not doc:
        return "", 0
    keep, dropped = [], 0
    for line in scrub_text(doc).splitlines():
        if lint(line) or _OUTSIDE.search(line):
            dropped += 1
            continue
        keep.append(line)
    return "\n".join(keep).strip("\n"), dropped


_OUTSIDE = re.compile(r"/data/|/home/|physical-ai-lab|robo-novel|vla-bakeoff|\bs3://|\bPREREG|\bL3_BRIEF|\bHYPOTHES",
                      re.IGNORECASE)


@dataclass
class RefItem:
    name: str
    kind: str
    signature: str
    doc: str
    dropped: int
    clean_signature: bool


def _signature(node, src: str) -> str:
    seg = ast.get_source_segment(src, node) or ""
    head = []
    for line in seg.splitlines():
        head.append(line)
        if line.rstrip().endswith(":") and _balanced("\n".join(head)):
            break
    sig = " ".join(x.strip() for x in head)
    return re.sub(r"\s+", " ", sig).rstrip(":").strip()


def _balanced(s: str) -> bool:
    return s.count("(") == s.count(")") and s.count("[") == s.count("]")


def _items(tree: ast.Module, src: str, names: list[str] | None, prefix: str = "") -> list[RefItem]:
    out = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        full = prefix + node.name
        if names is not None and full not in names and not any(n.startswith(full + ".") for n in names):
            continue
        sig = _signature(node, src)
        if isinstance(node, ast.ClassDef):  # dataclass-style fields
            fields = [ast.get_source_segment(src, b) or "" for b in node.body if isinstance(b, ast.AnnAssign)]
            fields = [f.split("#")[0].rstrip() for f in fields if f and "\n" not in f]
            if fields:
                sig += "\n" + "\n".join("    " + f for f in fields)
        doc, dropped = veil_doc(ast.get_docstring(node))
        out.append(RefItem(full, "class" if isinstance(node, ast.ClassDef) else "def", sig, doc, dropped,
                           not lint(sig)))
        if isinstance(node, ast.ClassDef):
            sub = None if names is None or full in names else [n for n in names if n.startswith(full + ".")]
            if names is not None and full in names and not any(n.startswith(full + ".") for n in names):
                sub = None
            out += _items(ast.Module(body=node.body, type_ignores=[]), src, sub, full + ".")
    return out


def self_attributes(src: str, cls: str, method: str = "__init__") -> list[str]:
    """Instance attributes assigned as ``self.X = ...`` in ``cls.method`` (the routine's parameters reflexes read)."""
    tree = ast.parse(src)
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == method:
                    for n in ast.walk(fn):
                        tgts = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, (ast.AnnAssign, ast.AugAssign)) else []
                        for t in tgts:
                            for e in ([t] + list(getattr(t, "elts", []))):
                                if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == "self":
                                    if e.attr not in out:
                                        out.append(e.attr)
    return out


def api_reference(src: str, module: str, names: list[str] | None = None, title: str | None = None,
                  intro: str = "", attributes: dict[str, list[str]] | None = None) -> tuple[str, dict]:
    """Markdown reference of ``module``'s named top-level defs / classes (``Class.method`` selects methods; a bare
    class name includes all its methods). -> (markdown, stats). Lines that would leak are dropped and counted; a
    signature that itself hits the vocabulary is listed by name only (and counted as identifier debt)."""
    tree = ast.parse(src)
    items = _items(tree, src, names)
    L = [f"# {title or module}", ""]
    if intro:
        L += [intro, ""]
    L += [f"Module: `{module}`", ""]
    stats = {"items": 0, "doc_lines_dropped": 0, "signatures_withheld": []}
    for it in items:
        stats["items"] += 1
        stats["doc_lines_dropped"] += it.dropped
        level = "###" if "." in it.name else "##"
        if it.clean_signature:
            L += [f"{level} `{it.name}`", "", "```python", it.signature, "```", ""]
        else:
            stats["signatures_withheld"].append(it.name)
            L += [f"{level} `{it.name}`", "", "(signature not shown)", ""]
        if it.doc:
            L += [it.doc, ""]
    for cls, attrs in (attributes or {}).items():
        clean = [a for a in attrs if not lint(a)]
        if clean:
            L += [f"## `{cls}` instance attributes", "", ", ".join(f"`{a}`" for a in clean), ""]
    return "\n".join(L).rstrip() + "\n", stats
