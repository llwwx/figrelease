"""Count modules, physical lines, and logical SLOC (no blanks/comments/docstrings)."""

from __future__ import annotations

import ast
import io
import sys
import tokenize
from pathlib import Path


def sloc(path: Path) -> int:
    src = path.read_text(encoding="utf-8")
    doc_lines: set[int] = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(getattr(first, "value", None), ast.Constant)
                and isinstance(first.value.value, str)
            ):
                doc_lines.update(range(first.lineno, first.end_lineno + 1))
    code: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type not in (
            tokenize.COMMENT,
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENDMARKER,
        ):
            code.update(range(tok.start[0], tok.end[0] + 1))
    return len(code - doc_lines)


def count(pkg: Path) -> dict:
    files = sorted(pkg.glob("*.py"))
    return {
        "modules": len(files),
        "lines": sum(len(f.read_text(encoding="utf-8").splitlines()) for f in files),
        "sloc": sum(sloc(f) for f in files),
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p, count(Path(p)))
