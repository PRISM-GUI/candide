import hashlib
import io

import pytest

from candide.core import chip_files
from candide.core.download import DownloadError

REPOSITORY = "cmsis-svd/cmsis-svd-data"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
NAME = "STMicro/STM32F7x6.svd"
DATA = b'<?xml version="1.0"?><device><peripherals/></device>'
SHA1 = hashlib.sha1(b"blob %d\0" % len(DATA) + DATA).hexdigest()
URL = f"https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/data/{NAME}"


def _announced(monkeypatch, size: int = len(DATA), sha1: str = SHA1):
    """The collection's list, with one file for an STM32F746NG and nothing else."""
    files = {NAME: [size, sha1]}
    monkeypatch.setattr(chip_files, "_index", lambda: {"repository": REPOSITORY, "commit": COMMIT, "files": files})


class Answer:
    """What the network answered: the bytes, and the address they came from."""

    def __init__(self, data: bytes, address: str) -> None:
        self._data, self._address = io.BytesIO(data), address

    def read(self, size: int) -> bytes:
        return self._data.read(size)

    def geturl(self) -> str:
        return self._address

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        return False


def _answers(data: bytes, address: str = URL, asked: list[str] | None = None):
    def open_url(url: str, timeout: float) -> Answer:
        if asked is not None:
            asked.append(url)
        return Answer(data, address)

    return open_url


@pytest.mark.parametrize(
    ("chip", "name"),
    [("stm32f746ng", NAME), ("esp32s3", "Espressif/esp32s3.svd"), ("esp32", "Espressif/esp32.svd"), ("rp2040", "RaspberryPi/rp2040.svd")],
)
def test_the_file_of_a_chip_is_among_those_the_collection_lists(chip: str, name: str):
    found = chip_files.listed(chip)
    assert found is not None and found.name == name


@pytest.mark.parametrize("chip", ["atmega328p", ""])
def test_a_chip_that_is_not_listed_has_no_file(chip: str):
    assert chip_files.listed(chip) is None


def test_the_file_names_where_it_is_and_what_it_is():
    found = chip_files.listed("stm32f746ng")
    commit = chip_files._index()["commit"]

    assert found.file_name == "STM32F7x6.svd" and len(found.sha1) == 40
    assert found.url == f"https://raw.githubusercontent.com/{REPOSITORY}/{commit}/data/{NAME}"


def test_a_file_fetched_is_kept_and_the_next_time_needs_no_network(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path))
    _announced(monkeypatch)
    asked: list[str] = []

    path = chip_files.fetch("stm32f746ng", open_url=_answers(DATA, asked=asked))

    assert path == tmp_path / "chips" / "STM32F7x6.svd" and path.read_bytes() == DATA
    assert asked == [URL] and chip_files.kept("stm32f746ng") == path
    assert chip_files.fetch("stm32f746ng", open_url=_answers(DATA, asked=asked)) == path
    assert asked == [URL]


def test_a_kept_file_of_another_size_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path))
    _announced(monkeypatch)
    folder = tmp_path / "chips"
    folder.mkdir()
    (folder / "STM32F7x6.svd").write_bytes(DATA + b" ")

    assert chip_files.kept("stm32f746ng") is None


@pytest.mark.parametrize(
    ("data", "address"),
    [
        (DATA.replace(b"device", b"devicf"), URL),
        (DATA + b" ", URL),
        (DATA[:-1], URL),
        (DATA, URL.replace("https://", "http://")),
    ],
    ids=["another byte", "one too many", "one missing", "not https"],
)
def test_what_is_not_as_announced_is_not_kept(tmp_path, monkeypatch, data: bytes, address: str):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path))
    _announced(monkeypatch)

    with pytest.raises(DownloadError, match="not what was announced: nothing was kept"):
        chip_files.fetch("stm32f746ng", open_url=_answers(data, address))

    assert not (tmp_path / "chips").exists()


def test_a_network_that_fails_says_which_chip(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path))
    _announced(monkeypatch)

    def open_url(url: str, timeout: float) -> Answer:
        raise OSError("no route to the host")

    with pytest.raises(DownloadError, match="cannot get the registers of the stm32f746ng: no route to the host"):
        chip_files.fetch("stm32f746ng", open_url=open_url)

    assert not (tmp_path / "chips").exists()


def test_a_chip_that_is_not_listed_says_so_and_asks_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path))
    _announced(monkeypatch)

    with pytest.raises(DownloadError, match="no register file of the atmega328p is known"):
        chip_files.fetch("atmega328p", open_url=_answers(DATA))
