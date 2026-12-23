"""The infrastructure tower's import graph, on small repositories made for each test.

Components
----------
- how: How are recovered links between modules checked?
- how_parent: apps.infra_tower.build.file_imports
"""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "apps" / "infra_tower"))
from build import file_imports, floors, written_imports  # noqa: E402


def make_repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    return root


def test_written_imports_include_relative_and_local_ones(tmp_path):
    f = tmp_path / "mod.py"
    f.write_text("import a.b\nfrom . import c\nfrom ..up import d\ndef g():\n    from e import h\n")
    assert sorted(written_imports(f, "pkg.sub.mod")) == ["a.b", "e.h", "pkg.sub.c", "pkg.up.d"]


@pytest.mark.slow
def test_links_a_src_layout_and_undocumented_code(tmp_path):
    repo = make_repo(tmp_path / "demo", {
        "src/pkg/__init__.py": "",
        "src/pkg/base.py": '"""Base."""\nX = 1\n',
        "src/pkg/top.py": '"""Top."""\nfrom pkg.base import X\n',
        "tests/test_top.py": "def test_top():\n    from pkg import top\n    assert top.X\n",
    })
    deps, *_ = file_imports([repo])
    assert deps["demo/src/pkg/top.py"] == {"demo/src/pkg/base.py"}
    assert deps["demo/tests/test_top.py"] == {"demo/src/pkg/top.py"}
    level = floors(deps)
    assert [level[f"demo/{f}"] for f in ("src/pkg/base.py", "src/pkg/top.py", "tests/test_top.py")] == [0, 1, 2]
