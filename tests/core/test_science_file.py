import pathlib
import subprocess

import pytest

from candide.core import science_file
from candide.core.science_file import MissingPackage, ScienceError, series, variables


def write_cdf(path: pathlib.Path) -> None:
    pycdfpp, np = pytest.importorskip("pycdfpp"), pytest.importorskip("numpy")
    cdf = pycdfpp.CDF()
    times = np.datetime64("2025-01-03T00:00", "ns") + np.arange(6) * np.timedelta64(60, "s")
    times[3] = times[2]  # a time twice
    cdf.add_variable("Epoch", values=times, data_type=pycdfpp.DataType.CDF_TIME_TT2000, attributes={"VAR_TYPE": ["support_data"]})
    cdf.add_variable("Names", values=np.array(["Bx", "By"]), is_nrv=True, attributes={"VAR_TYPE": ["metadata"]})
    field = np.arange(12, dtype="float32").reshape(6, 2)
    field[1, 0] = -1e31
    about = {"DEPEND_0": ["Epoch"], "UNITS": ["nT"], "CATDESC": ["The field"], "LABL_PTR_1": ["Names"], "FILLVAL": [np.float32(-1e31)], "VAR_TYPE": ["data"]}
    cdf.add_variable("B", values=field, attributes=about)
    cdf.add_variable("Energy", values=np.arange(20, 0, -1, dtype="float32"), is_nrv=True, attributes={"UNITS": ["eV"], "VAR_TYPE": ["support_data"]})
    flux = np.tile(np.arange(20, dtype="float32"), (6, 1))
    bins = np.array([f"bin {number}" for number in range(9)])
    cdf.add_variable("Bins", values=bins, is_nrv=True, attributes={"VAR_TYPE": ["metadata"]})
    cdf.add_variable("Counts", values=np.ones((6, 9)), attributes={"DEPEND_0": ["Epoch"], "DEPEND_1": ["Bins"], "CatDesc": ["Counted"]})
    cdf.add_variable("Flux", values=flux, attributes={"DEPEND_0": ["Epoch"], "DEPEND_1": ["Energy"], "SCALETYP": ["log"], "VAR_TYPE": ["data"]})
    assert pycdfpp.save(cdf, str(path))


def test_a_cdf_file(tmp_path):
    path = tmp_path / "a.cdf"
    write_cdf(path)
    found = {each.name: each for each in variables(tmp_path, path)}
    field = found["B"]
    assert (field.unit, field.about, field.against, field.shape, field.is_support, field.is_drawn) == ("nT", "The field", "Epoch", [6, 2], False, True)
    assert found["Epoch"].type == "time" and found["Epoch"].is_support and not found["Names"].is_drawn and found["Flux"].across == "Energy"

    drawn = series(tmp_path, path, "B")
    assert drawn.said["is_time"] and drawn.said["labels"] == ["Bx", "By"] and "1 rows without a time of their own" in drawn.said["note"]
    assert [x - drawn.x[0] for x in drawn.x] == [0, 60, 120, 240, 300] and drawn.x[0] == 1735862400.0
    first, second = (list(curve) for curve in drawn.curves)
    assert first[0] == 0 and first[1] != first[1] and first[2:] == [4, 8, 10] and second == [1, 3, 5, 9, 11]

    grid = series(tmp_path, path, "Flux")  # its energies fall: turned round
    assert list(grid.levels) == list(range(1, 21)) and grid.grid.shape == (5, 20) and grid.grid[0, 0] == 19 and grid.said["is_log"]
    assert found["Counts"].about == "Counted" and series(tmp_path, path, "Counts").said["labels"] == [f"bin {number}" for number in range(9)]
    with pytest.raises(ScienceError, match="Epoch is no series of numbers"):
        series(tmp_path, path, "Epoch")
    with pytest.raises(ScienceError, match="no variable gone"):
        series(tmp_path, path, "gone")


def test_an_hdf5_file(tmp_path):
    h5py, np = pytest.importorskip("h5py"), pytest.importorskip("numpy")
    path = tmp_path / "a.h5"
    with h5py.File(path, "w") as file:
        file["run/time"] = np.arange(4)
        file["run/time"].attrs["units"] = "hours since 2025-1-3 12:00:00"
        file["run/time"].make_scale("time")
        file["run/speed"] = np.array([1, 2, 3, 4], dtype="int16")
        file["run/speed"].dims[0].attach_scale(file["run/time"])
        file["run/speed"].attrs["_FillValue"] = np.int16(3)
        file["note"] = "calm"
        file["alone"] = 3.0
    found = {each.name: each for each in variables(tmp_path, path)}
    assert set(found) == {"run/time", "run/speed", "note", "alone"} and found["run/speed"].against == "run/time"
    assert found["run/time"].type == "time" and not found["note"].is_drawn and not found["alone"].is_drawn
    drawn = series(tmp_path, path, "run/speed")
    assert drawn.x[0] == 1735862400.0 + 12 * 3600 and drawn.x[1] - drawn.x[0] == 3600
    (curve,) = drawn.curves
    assert list(curve)[:2] == [1, 2] and curve[2] != curve[2]


@pytest.mark.parametrize(("data", "why"), [
    (b"", "it is no CDF, HDF5 or NetCDF 4 file"), (b"CDF\x01abcd", "NetCDF 3 is not read"),
    (b"\xcd\xf3\x00\x01\x00\x00\xff\xff" + b"\xff" * 400, ""), (b"\x89HDF\r\n\x1a\n" + b"\0" * 50, ""),
])
def test_a_file_that_is_damaged_or_another_kind(tmp_path, data, why):
    pytest.importorskip("pycdfpp"), pytest.importorskip("h5py")
    (tmp_path / "a.cdf").write_bytes(data)
    with pytest.raises(ScienceError, match=why) as raised:
        variables(tmp_path, tmp_path / "a.cdf")
    assert not isinstance(raised.value, MissingPackage)


def test_without_the_package_it_is_named(tmp_path, monkeypatch):
    asked = []

    def run(argv, **_more):
        asked.append(argv[0])
        return subprocess.CompletedProcess(argv, 0, stdout=b'{"missing": "pycdfpp"}\n', stderr=b"")

    monkeypatch.setattr(science_file.subprocess, "run", run)
    monkeypatch.setattr(science_file, "environment_python", lambda _root: pathlib.Path("/project/python"))
    with pytest.raises(MissingPackage, match="Reading it needs pycdfpp") as raised:
        variables(tmp_path, tmp_path / "a.cdf")
    assert raised.value.package == "pycdfpp" and "/project/python" not in asked  # the folder is not trusted
