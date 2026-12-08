"""The gate invariant (trim spec §5.3): a product reads a line's record only
through `nsgeo.model.gate`, so a trimmed trace can reach none of them."""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGES = Path(__file__).resolve().parents[3]
SOURCES = {
    "nsgeo_qgis": PACKAGES / "nsgeo-qgis" / "nsgeo_qgis",
    "nsgeo": PACKAGES / "nsgeo-core" / "src" / "nsgeo",
}
#: Where a record is legitimately read: the gate, the model that owns the
#: cached load, the readers, and the loader that feeds the profile (its
#: profiles go to `session.set_profiles`, which builds the record by the gate).
ALLOWED = (
    "nsgeo/model/gate.py",
    "nsgeo/model/survey.py",
    "nsgeo/io/",
    "nsgeo_qgis/loader.py",
)


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_bypass(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id == "read_samples"
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr == "load":
        # Any zero-argument load, whatever the receiver: a line reached through a session,
        # a list, a loop name or a fresh `Line.open(...)` is a bypass all the same.
        return not call.args and not call.keywords
    if func.attr == "from_profile":
        return _name(func.value) == "Radargram"
    return func.attr == "read_samples"


def _bypasses(tree: ast.AST) -> list[int]:
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_bypass(n)]


def _all_bypasses() -> list[str]:
    out = []
    for root_name, root in SOURCES.items():
        for path in sorted(root.rglob("*.py")):
            rel = f"{root_name}/{path.relative_to(root).as_posix()}"
            if any(rel == a or (a.endswith("/") and rel.startswith(a)) for a in ALLOWED):
                continue
            for lineno in _bypasses(ast.parse(path.read_text(encoding="utf-8"))):
                out.append(f"{rel}:{lineno}")
    return out


def test_no_product_reads_a_line_around_the_gate():
    found = _all_bypasses()
    assert not found, "products reading a line around the gate:\n" + "\n".join(found)


def test_the_detector_sees_every_shape_of_a_bypass():
    shapes = [
        "self.session.line_for_key(key).load()",
        "lines[0].load()",
        "ln.load()",
        "Line.open(p).load()",
        "read_samples(path)",
        "io.read_samples(path)",
        "Radargram.from_profile(p)",
    ]
    for source in shapes:
        assert _bypasses(ast.parse(source)) == [1], source
    for fine in ("np.load(path)", "json.load(f)", "line.loaded()", "rg.compact(keep)"):
        assert _bypasses(ast.parse(fine)) == [], fine
