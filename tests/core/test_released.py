import contextlib
import hashlib
import io
import json
import os
import sys
import tarfile
import zipfile

import pytest

from candide.core import download, released, server_choice, tools
from candide.core.download import DownloadError
from candide.core.languages import Languages, Server

SYSTEM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
FILE = "tool.exe" if os.name == "nt" else "tool"
API = "https://api.github.com/repos/maker/thing/releases/latest"


@pytest.fixture(autouse=True)
def machine(monkeypatch):
    monkeypatch.setattr(released.platform, "machine", lambda: "AMD64")


def _release(archive="thing-*.zip"):
    return {"repository": "maker/thing", f"{SYSTEM}-x86_64": archive}


def _zip(*members):
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as archive:
        for name, content in members:
            archive.writestr(name, content)
    return made.getvalue()


def _tar(name, content):
    made = io.BytesIO()
    with tarfile.open(fileobj=made, mode="w:gz") as archive:
        member = tarfile.TarInfo(name)
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return made.getvalue()


def _github(name, data, **changes):
    """Answers for GitHub: the newest release, then its file."""
    url = f"https://github.com/maker/thing/releases/download/v1/{name}"
    asset = {"name": name, "browser_download_url": url, "size": len(data), "digest": f"sha256:{hashlib.sha256(data).hexdigest()}"} | changes
    asked = []

    def open_url(address, timeout):
        asked.append(address)
        answer = io.BytesIO(json.dumps({"assets": [asset]}).encode() if address == API else data)
        answer.geturl = lambda: address
        return contextlib.closing(answer)

    open_url.asked = asked
    return open_url


@pytest.mark.parametrize("name, data", [
    ("thing-1.zip", _zip((FILE, b"one"))),
    ("thing-1.zip", _zip((f"thing-1/bin/{FILE}", b"one"), ("thing-1/libraries/x", b""))),
    ("thing-1.tar.gz", _tar(FILE, b"one")),
    ("thing-1.tar.gz", _tar(f"thing-1/{FILE}", b"one")),
], ids=["zip", "zip with folders", "tar", "tar with a folder"])
def test_a_program_is_found_wherever_its_maker_puts_it(name, data):
    release = _release(name.replace("1", "*"))
    assert released.program("tool", release) is None
    assert released.install("tool", release, open_url=_github(name, data))
    found = released.program("tool", release)
    assert found.read_bytes() == b"one" and os.access(found, os.X_OK)


def test_the_same_one_is_not_downloaded_again_and_a_newer_one_takes_its_place():
    first = _github("thing-1.zip", _zip((FILE, b"one"), ("old", b"")))
    assert released.install("tool", _release(), open_url=first)
    assert not released.install("tool", _release(), open_url=first)
    assert first.asked.count(API) == 2 and len(first.asked) == 3
    assert released.install("tool", _release(), open_url=_github("thing-2.zip", _zip((FILE, b"two"))))
    found = released.program("tool", _release())
    assert found.read_bytes() == b"two" and not (found.parent / "old").exists()


def test_an_install_that_cannot_take_the_place_leaves_the_old_one(tmp_path, monkeypatch):
    """The old copy is moved out of the way first: when the new one cannot come in, it has to come back."""
    folder = tmp_path / "tools" / "tool"
    folder.mkdir(parents=True)
    (folder / "kept").write_text("old")
    monkeypatch.setattr(download, "_download", lambda *_args: None)
    monkeypatch.setattr(download, "_unpack", lambda _archive, to, _stopped: to.mkdir(parents=True))
    replace = os.replace

    def refused(old, new):
        if new == folder and not str(old).endswith(".old"):
            raise PermissionError("a file is in use")
        replace(old, new)

    monkeypatch.setattr(os, "replace", refused)
    release = download.Release("https://github.com/maker/thing/releases/download/v1/thing-1.tar.gz", 1, "0" * 64)

    with pytest.raises(DownloadError, match="cannot install"):
        download.install_as(release, folder, lambda _new: None, lambda _said: None)

    assert (folder / "kept").read_text() == "old"


@pytest.mark.parametrize("name, data, changes", [
    ("thing-1.zip", _zip(("other", b"")), {}),
    ("thing-1.zip", _zip((FILE, b"one")), {"digest": f"sha256:{'0' * 64}"}),
    ("thing-1.zip", _zip((FILE, b"one")), {"digest": None}),
    ("thing-1.zip", _zip((FILE, b"one")), {"browser_download_url": "https://example.org/thing-1.zip"}),
    ("thing-1.zip", b"no archive", {}),
    ("another.zip", _zip((FILE, b"one")), {}),
], ids=["no program", "other sum", "no sum", "other place", "no archive", "none for us"])
def test_what_is_not_as_announced_is_not_installed(name, data, changes):
    with pytest.raises(DownloadError):
        released.install("tool", _release(), open_url=_github(name, data, **changes))
    assert released.program("tool", _release()) is None


def test_a_name_that_leaves_the_archive_stays_inside(tmp_path):
    released.install("tool", _release(), open_url=_github("thing-1.zip", _zip((FILE, b"one"), ("../../../evil", b""))))
    assert not list(tools.tools_dir().parent.glob("evil")) and not list(tools.tools_dir().parent.parent.glob("evil"))


def test_a_computer_nothing_is_made_for(monkeypatch):
    monkeypatch.setattr(released.platform, "machine", lambda: "riscv64")
    with pytest.raises(DownloadError, match="not made for this computer"):
        released.install("tool", _release(), open_url=None)
    assert not Server("tool", ["tool"], release=_release()).installable


def test_the_downloaded_program_is_the_one_started():
    server = Server("tool", ["tool", "--stdio"], release=_release())
    assert server.installable and not server_choice.installed(server)
    released.install("tool", server.release, open_url=_github("thing-1.zip", _zip((FILE, b"one"))))
    assert server_choice.command(server) == [str(released.program("tool", server.release)), "--stdio"]


def test_every_release_named_is_of_a_system_there_is():
    systems = {f"{system}-{machine}" for system in ("linux", "macos", "windows") for machine in ("x86_64", "arm64")}
    named = [each for language in Languages.load_builtin().all() for each in (*language.servers, *language.formatters) if each.release]
    assert {each.name for each in named} == {"slang-server", "verible", "vhdl_ls", "texlab", "neocmakelsp"}
    for each in named:
        assert each.release.keys() - {"repository"} <= systems and each.release["repository"].count("/") == 1
