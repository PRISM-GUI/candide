import contextlib
import hashlib
import io
import json
import os
import pathlib
import tarfile

import pytest
from conftest import write_program

from candide.core import download, fpga_tools, tools
from candide.core.fpga_tools import DownloadError, Release, environment, install, latest, program, suite_dir

URL = "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-24/oss-cad-suite-linux-x64-20261224.tgz"


def _archive(*members):
    made = io.BytesIO()
    with tarfile.open(fileobj=made, mode="w:gz") as tar:
        for name, content in members:
            member = tarfile.TarInfo(name)
            if isinstance(content, bytes):
                member.size, member.mode = len(content), 0o755
                tar.addfile(member, io.BytesIO(content))
            else:
                member.type, member.linkname = content
                tar.addfile(member)
    return made.getvalue()


GOOD = _archive(("oss-cad-suite/bin/ghdl", b"#!/bin/sh\n"), ("oss-cad-suite/VERSION", b"20261224"))


class _Response(io.BytesIO):
    def __init__(self, data, url=URL):
        super().__init__(data)
        self.geturl = lambda: url


def _serving(data, **more):
    return lambda url, timeout: contextlib.closing(_Response(data, **more))


def _release(data):
    return Release(URL, len(data), hashlib.sha256(data).hexdigest())


def _left():
    return [path.name for path in suite_dir().parent.iterdir()] if suite_dir().parent.exists() else []


def _announced(**changes):
    asset = {"name": URL.rsplit("/", 1)[1], "browser_download_url": URL, "size": 700_000_000, "digest": "sha256:" + "a" * 64}
    return json.dumps({"assets": [{"name": "oss-cad-suite-linux-arm64-1.tgz"}, {**asset, **changes}]}).encode()


def test_the_release_for_this_computer_is_found():
    assert latest(_serving(_announced()), "linux", "x86_64") == Release(URL, 700_000_000, "a" * 64)
    with pytest.raises(DownloadError, match="not made for this computer"):
        latest(_serving(_announced()), "darwin", "x86_64")


@pytest.mark.parametrize("said", [
    b"", b"[]", b'{"assets": []}', _announced(browser_download_url="https://example.org/x.tgz"), _announced(digest=None),
    _announced(size=10**12), _announced(size=0),
])
def test_a_release_announced_otherwise_is_refused(said):
    with pytest.raises(DownloadError):
        latest(_serving(said), "linux", "x86_64")


def test_it_is_installed_once_checked_and_replaces_an_older_one():
    said = []
    for version in (GOOD, _archive(("oss-cad-suite/bin/ghdl", b"newer"))):
        install(_release(version), said.append, open_url=_serving(version))
    assert (suite_dir() / "bin/ghdl").read_bytes() == b"newer"
    assert _left() == ["oss-cad-suite"]
    assert said[-1] == "Unpacking"


def test_what_is_not_what_was_announced_is_not_installed():
    wrong = [Release(URL, len(GOOD), "0" * 64), Release(URL, len(GOOD) - 1, _release(GOOD).sha256), Release(URL, len(GOOD) + 1, _release(GOOD).sha256)]
    for release in wrong:
        with pytest.raises(DownloadError, match="not what was announced"):
            install(release, print, open_url=_serving(GOOD))
    with pytest.raises(DownloadError, match="https"):
        install(_release(GOOD), print, open_url=_serving(GOOD, url="http://example.org/x"))
    assert _left() == []


@pytest.mark.parametrize("member", [
    ("../evil", b"x"), ("/tmp/candide-evil", b"x"), ("oss-cad-suite/bin/out", (tarfile.SYMTYPE, "../../../..")),
    ("oss-cad-suite/bin/hard", (tarfile.LNKTYPE, "../../etc/passwd")), ("oss-cad-suite/bin/dev", (tarfile.CHRTYPE, "")),
])
def test_an_archive_that_leaves_its_folder_is_refused(member):
    bad = _archive(("oss-cad-suite/bin/ghdl", b"x"), member)
    if member[0].startswith("/"):  # taken as inside the folder: nothing is written there
        install(_release(bad), print, open_url=_serving(bad))
        assert not os.path.exists("/tmp/candide-evil")
        return
    with pytest.raises(DownloadError):
        install(_release(bad), print, open_url=_serving(bad))
    assert _left() == []


def test_a_huge_or_a_strange_archive_is_refused(monkeypatch):
    strange = _archive(("other/bin/ghdl", b"x"))
    with pytest.raises(DownloadError, match="not laid out"):
        install(_release(strange), print, open_url=_serving(strange))
    monkeypatch.setattr(download, "MOST_UNPACKED", 3)
    with pytest.raises(DownloadError, match="far larger"):
        install(_release(GOOD), print, open_url=_serving(GOOD))


def test_it_stops_when_told_and_the_copy_in_use_stays():
    install(_release(GOOD), print, open_url=_serving(GOOD))
    with pytest.raises(DownloadError, match="stopped"):
        install(_release(GOOD), print, lambda: True, _serving(GOOD))
    assert (suite_dir() / "bin/ghdl").is_file() and _left() == ["oss-cad-suite"]


def test_without_room_nothing_is_downloaded(monkeypatch):
    monkeypatch.setattr(download.shutil, "disk_usage", lambda _place: type("Usage", (), {"free": 10}))
    with pytest.raises(DownloadError, match="free"):
        install(_release(GOOD), print, open_url=None)


@pytest.mark.skipif(os.name == "nt", reason="a script without .exe")
def test_the_users_own_program_comes_first(tmp_path, monkeypatch):
    install(_release(GOOD), print, open_url=_serving(GOOD))
    monkeypatch.setenv("PATH", str(tmp_path))
    assert program("ghdl", tmp_path / "project") == str(suite_dir() / "bin/ghdl")
    (tmp_path / "ghdl").write_text("#!/bin/sh\n")
    (tmp_path / "ghdl").chmod(0o755)
    assert program("ghdl", tmp_path / "project") == str(tmp_path / "ghdl")
    assert program("ghdl", tmp_path) == str(suite_dir() / "bin/ghdl")  # one of the project itself is passed over


def test_on_windows_the_programs_find_their_libraries():
    assert environment(True) == environment(False) == {}
    install(_release(GOOD), print, open_url=_serving(GOOD))
    assert environment(True)["PATH"].endswith(str(suite_dir() / "lib"))
    assert environment(False) == {}


@pytest.fixture
def a_mac(tmp_path, monkeypatch):
    monkeypatch.delenv("CANDIDE_DATA_DIR")
    monkeypatch.setattr(tools.sys, "platform", "darwin")
    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    return tmp_path / "home"


@pytest.mark.skipif(os.name == "nt", reason="a Mac's folders")
def test_the_tools_go_where_no_folder_has_a_space_and_an_older_copy_moves_there(a_mac):
    old = a_mac / "Library/Application Support/candide/oss-cad-suite/bin"
    old.mkdir(parents=True)
    write_program(old, "gowin_pack", "print('packed')")
    assert " " not in str(suite_dir().relative_to(a_mac))
    assert program("gowin_pack", a_mac / "project") == str(a_mac / ".local/share/candide/oss-cad-suite/bin/gowin_pack")
    assert not old.exists() and (suite_dir() / "bin" / "gowin_pack").is_file()


@pytest.mark.skipif(os.name == "nt", reason="a Mac's folders")
def test_with_a_space_in_the_home_folder_too_the_tools_stay_in_the_usual_place(a_mac, tmp_path, monkeypatch):
    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path / "Ada L")
    assert suite_dir() == tmp_path / "Ada L/Library/Application Support/candide/oss-cad-suite"


def test_the_folder_the_user_named_is_taken_as_it_is(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path / "a b"))
    assert suite_dir() == tmp_path / "a b" / "oss-cad-suite"


def test_the_tools_folder_comes_last_on_a_path_even_before_it_is_there():
    assert fpga_tools.after("/usr/bin").split(os.pathsep) == ["/usr/bin", str(fpga_tools.suite_dir() / "bin")]
