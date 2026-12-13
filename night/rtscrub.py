"""D110 ruling 2: what the night runtime mirror (/opt/lab) drops besides comments and docstrings (veil/code.py).

The mirror is code that runs: identifiers, RPC names and string literals code reads stay. What goes is text that only
describes, and says simulator:

    xml_text(text)          -> an .urdf/.xml file without its <!-- comments --> (ElementTree ignores them: same tree)
    blank_doc_dicts(src, names) -> Python source whose module-level dict literals `names` keep their keys and have
                               every string value replaced by "" (openyam_bench.protocol OPS / ERROR_CODES: nothing in
                               the mirror reads the values; the bench server, not mirrored, tests `op in OPS` = keys)
    scrub(rel, text)        -> the mirror's text for a vendor file (rel = path under vendor/), or None to keep as is

Part of the runtime key (night/sandbox.py runtime_key hashes this file): a change makes a NEW rt dir; the old ones stay.
"""
from __future__ import annotations

import ast
import re

DOC_DICTS = {"openyam_bench/protocol.py": ("OPS", "ERROR_CODES")}
_XML_LINE_COMMENT = re.compile(r"^[ \t]*<!--.*?-->[ \t]*\n", re.S | re.M)
_XML_COMMENT = re.compile(r"[ \t]*<!--.*?-->", re.S)


def xml_text(text: str) -> str:
    return _XML_COMMENT.sub("", _XML_LINE_COMMENT.sub("", text))


def blank_doc_dicts(src: str, names: tuple[str, ...]) -> str:
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    offs = [0]
    for line in lines:
        offs.append(offs[-1] + len(line))
    spans = []
    for node in tree.body:
        tgt = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else \
            node.target if isinstance(node, ast.AnnAssign) else None
        if not (isinstance(tgt, ast.Name) and tgt.id in names and isinstance(node.value, ast.Dict)):
            continue
        for v in node.value.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str) and v.value:
                a = offs[v.lineno - 1] + len(lines[v.lineno - 1].encode()[:v.col_offset].decode(errors="ignore"))
                b = offs[v.end_lineno - 1] + len(lines[v.end_lineno - 1].encode()[:v.end_col_offset].decode(errors="ignore"))
                spans.append((a, b))
    out = src
    for a, b in sorted(spans, reverse=True):
        out = out[:a] + '""' + out[b:]
    compile(out, "<rtscrub>", "exec")
    return out


def scrub(rel: str, text: str) -> str | None:
    if rel.endswith((".urdf", ".xml")):
        return xml_text(text)
    names = DOC_DICTS.get(rel)
    if names:
        return blank_doc_dicts(text, names)
    return None
