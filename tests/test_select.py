"""
Tests for sz.core.select.
"""

from pathlib import Path

from sz.core.filters import RegexNameFilter
from sz.core.model import Entry, EntryKind
from sz.core.scanner import Scanner
from sz.core.select import collect_matches, filter_tree_by_kind, kind_matches


def write(path: Path, size: int) -> None:
    """
    Write a file of exactly ``size`` bytes.

    Parameters
    ----------
    path : Path
        File to create.
    size : int
        Number of bytes to write.
    """
    path.write_bytes(b"x" * size)


def build_projects(root: Path) -> None:
    """
    Create two projects, each with a populated .venv directory.

    Parameters
    ----------
    root : Path
        Directory to populate.
    """
    for project, venv_size in (("alpha", 1000), ("beta", 400)):
        proj = root / project
        (proj / ".venv" / "lib").mkdir(parents=True)
        write(proj / ".venv" / "lib" / "pkg.so", venv_size)
        write(proj / ".venv" / "pyvenv.cfg", 50)
        write(proj / "main.py", 30)


def scan(root: Path) -> Entry:
    """
    Scan a tree to full depth in apparent-size mode.

    Returns
    -------
    Entry
        The scanned root.
    """
    return Scanner(max_depth=None, apparent_size=True).scan(root)


def test_collect_matches_reports_full_recursive_sizes(tmp_path):
    build_projects(tmp_path)
    root = scan(tmp_path)

    matches = collect_matches(root, RegexNameFilter(r"^\.venv$"), EntryKind.DIR)
    names = [m.name for m in matches]
    assert names == [".venv", ".venv"]

    # The regression: each .venv reports its full recursive size (pkg.so +
    # pyvenv.cfg), not just the size of one file.
    sizes = {m.path.parent.name: m.size for m in matches}
    assert sizes["alpha"] == 1050
    assert sizes["beta"] == 450


def test_collect_matches_sorted_largest_first(tmp_path):
    build_projects(tmp_path)
    root = scan(tmp_path)
    matches = collect_matches(root, RegexNameFilter(r"^\.venv$"), EntryKind.DIR)
    assert [m.size for m in matches] == [1050, 450]


def test_collect_matches_kind_dir_excludes_files(tmp_path):
    build_projects(tmp_path)
    root = scan(tmp_path)
    # pyvenv.cfg would match the regex, but kind=DIR keeps only directories.
    matches = collect_matches(root, RegexNameFilter("venv"), EntryKind.DIR)
    assert all(m.is_dir for m in matches)
    assert all(m.name == ".venv" for m in matches)


def test_collect_matches_without_name_returns_all_of_kind(tmp_path):
    build_projects(tmp_path)
    root = scan(tmp_path)
    files = collect_matches(root, None, EntryKind.FILE)
    assert {f.name for f in files} == {"pkg.so", "pyvenv.cfg", "main.py"}


def test_filter_tree_by_kind_keeps_dirs_and_ancestors(tmp_path):
    build_projects(tmp_path)
    root = scan(tmp_path)
    view = filter_tree_by_kind(root, EntryKind.DIR)

    def all_dirs(entry):
        for child in entry.children:
            assert child.is_dir
            all_dirs(child)

    all_dirs(view)
    # The top level still shows the project directories with full sizes.
    assert {c.name: c.size for c in view.children} == {"alpha": 1080, "beta": 480}


def test_kind_matches():
    d = Entry(path=Path("/d"), size=0, is_dir=True)
    f = Entry(path=Path("/f"), size=0, is_dir=False)
    assert kind_matches(d, EntryKind.ALL)
    assert kind_matches(d, EntryKind.DIR)
    assert not kind_matches(d, EntryKind.FILE)
    assert kind_matches(f, EntryKind.FILE)
    assert not kind_matches(f, EntryKind.DIR)
