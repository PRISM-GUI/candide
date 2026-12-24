from candide.core.outside_moves import moves, stamps


def _write(root, files):
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name)


def _look(root):
    return stamps(root, [path.relative_to(root).as_posix() for path in root.rglob("*.py")])


def _moves(root, act):
    before = _look(root)
    act()
    return moves(before, _look(root), lambda folder: (root / folder).exists())


def test_files_and_folders(tmp_path):
    _write(tmp_path, ["a.py", "pkg/x.py", "pkg/in/y.py", "src/z.py", "src/stays.py", "lib/other.py"])

    def act():
        (tmp_path / "a.py").rename(tmp_path / "b.py")
        (tmp_path / "pkg").rename(tmp_path / "kit")
        (tmp_path / "src/z.py").rename(tmp_path / "lib/z.py")

    assert _moves(tmp_path, act) == [("a.py", "b.py"), ("pkg", "kit"), ("src/z.py", "lib/z.py")]


def test_what_only_looks_like_it(tmp_path):
    _write(tmp_path, ["a.py", "b.py"])

    def act():
        (tmp_path / "a.py").unlink()
        (tmp_path / "c.py").write_text("c")
        (tmp_path / "d.py").hardlink_to(tmp_path / "b.py")

    assert _moves(tmp_path, act) == []


def test_a_known_stamp_is_not_looked_at_again(tmp_path):
    _write(tmp_path, ["a.py"])
    known = _look(tmp_path)
    (tmp_path / "a.py").write_text("longer than before")
    assert stamps(tmp_path, ["a.py", "gone.py"], known) == known
    assert stamps(tmp_path, ["a.py"], {}) != known
