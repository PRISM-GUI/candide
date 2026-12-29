import gzip
import math
import pathlib
import struct
import subprocess
import sys

import pytest

from candide.core import science_file
from candide.core.science_file import MissingPackage, ScienceError, contents, series


def variables(root, path):
    return contents(root, path).variables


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
    assert list(grid.levels) == [0.5 + number for number in range(21)] and grid.grid.shape == (5, 20) and grid.grid[0, 0] == 19 and grid.said["is_log"]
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
    (b"", "it is no CDF, HDF5, NetCDF or FITS file"), (b"CDF\x01abcd", "its beginning is damaged"),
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


def save_cdf(path, **variables):
    """Each variable: its values, its attributes, and whether it is a time."""
    pycdfpp, np = pytest.importorskip("pycdfpp"), pytest.importorskip("numpy")
    cdf = pycdfpp.CDF()
    cdf.add_attribute("Mission", ["Themis"])
    cdf.add_attribute("TEXT", ["one", "two"])
    for name, (values, about, is_time) in variables.items():
        kind = {"data_type": pycdfpp.DataType.CDF_TIME_TT2000} if is_time else {}
        cdf.add_variable(name, values=np.asarray(values), attributes={key: [value] for key, value in about.items()}, **kind)
    assert pycdfpp.save(cdf, str(path))
    return path


def minutes(count, *left_out):
    np = pytest.importorskip("numpy")
    return np.delete(np.datetime64("2025-01-03T00:00", "ns") + np.arange(count) * np.timedelta64(60, "s"), left_out)


def test_energies_that_change_with_time_are_each_row_s_own(tmp_path):
    np = pytest.importorskip("numpy")
    low, high = 10.0 ** np.arange(4, -1, -0.5), 10.0 ** np.arange(5, 0, -0.5)
    flux = np.tile(np.arange(10.0), (6, 1))
    path = save_cdf(
        tmp_path / "a.cdf", Epoch=(minutes(6), {}, True), Energy=([low, low, high, high, low, high], {"UNITS": "eV", "SCALETYP": "log", "DEPEND_0": "Epoch"}, False),
        Flux=(flux, {"DEPEND_0": "Epoch", "DEPEND_1": "Energy"}, False),
    )
    drawn = series(tmp_path, path, "Flux")
    levels = list(drawn.levels)
    assert drawn.said["y_log"] and drawn.said["y_unit"] == "eV" and "change with time" in drawn.said["note"]
    assert (round(levels[0], 6), round(levels[-1], 6), len(levels)) == (-0.75, 5.25, 41) and drawn.grid.shape == (6, 40)

    def at(row, power):
        return drawn.grid[row, next(n for n in range(40) if levels[n] <= power < levels[n + 1])]

    assert [at(0, 4.0), at(2, 4.0), at(4, 0.0), at(5, 1.0)] == [0, 2, 8, 8]
    assert math.isnan(at(2, 0.0)) and math.isnan(at(0, 5.0))


def test_energies_that_stay_are_drawn_as_powers_of_ten_without_the_empty_ones(tmp_path):
    np = pytest.importorskip("numpy")
    energy = np.append(10.0 ** np.arange(9), 0.0)
    path = save_cdf(
        tmp_path / "a.cdf", Epoch=(minutes(6), {}, True), Energy=(np.tile(energy, (6, 1)), {"UNITS": "eV", "SCALETYP": "log"}, False),
        Flux=(np.ones((6, 10)), {"DEPEND_0": "Epoch", "DEPEND_1": "Energy"}, False),
    )
    drawn = series(tmp_path, path, "Flux")
    assert [round(edge, 6) for edge in drawn.levels] == [number - 0.5 for number in range(10)] and drawn.grid.shape == (6, 9)


def test_a_spectrogram_has_a_hole_where_no_row_was_measured(tmp_path):
    np = pytest.importorskip("numpy")
    path = save_cdf(tmp_path / "a.cdf", Epoch=(minutes(30, *range(10, 20)), {}, True), Flux=(np.ones((20, 10)), {"DEPEND_0": "Epoch"}, False))
    drawn = series(tmp_path, path, "Flux")
    assert drawn.grid.shape == (21, 10) and math.isnan(drawn.grid[10, 0]) and drawn.x[10] - drawn.x[9] == 60 and drawn.grid[11, 0] == 1


def test_a_themis_time_and_a_time_not_said(tmp_path):
    np = pytest.importorskip("numpy")
    seconds = 1735862400.0 + np.arange(6)
    path = save_cdf(
        tmp_path / "a.cdf", Epoch=(minutes(6)[:0], {}, True), tha_time=(seconds, {"UNITS": "sec"}, False),
        Field=(np.ones((6, 3)), {"DEPEND_0": "Epoch", "DEPEND_TIME": "tha_time"}, False), Lone=(np.ones(6), {}, False),
    )
    found = {each.name: each for each in variables(tmp_path, path)}
    assert found["tha_time"].type == "time" and found["Field"].against == found["Lone"].against == "tha_time"
    field, lone = series(tmp_path, path, "Field"), series(tmp_path, path, "Lone")
    assert field.said["is_time"] and list(field.x) == list(seconds) and field.said["note"] == ""
    assert lone.said["note"] == "tha_time is likely its time: the file does not say"
    assert contents(tmp_path, path).about == {"Mission": "Themis", "TEXT": "one two"}


def test_more_than_two_axes(tmp_path):
    np = pytest.importorskip("numpy")
    cube = np.arange(6 * 4 * 3 * 10, dtype="float64").reshape(6, 4, 3, 10)
    path = save_cdf(
        tmp_path / "a.cdf", Epoch=(minutes(6), {}, True), Phi=(np.arange(4.0) * 90, {"UNITS": "deg"}, False),
        Energy=(np.arange(1.0, 11), {"UNITS": "eV"}, False), Cube=(cube, {"DEPEND_0": "Epoch", "DEPEND_1": "Phi", "DEPEND_3": "Energy"}, False),
        Tensor=(np.arange(54.0).reshape(6, 3, 3), {"DEPEND_0": "Epoch"}, False),
    )
    drawn = series(tmp_path, path, "Cube")
    said = drawn.said
    assert (said["along"], said["up"], said["at"]) == (0, 3, {"1": None, "2": 0}) and drawn.grid[2, 5] == cube[2, :, 0, 5].mean()
    assert [axis["name"] for axis in said["axes"]] == ["Epoch", "Phi", "axis 3", "Energy"]
    assert said["axes"][0]["cells"][1] == [1, "2: 2025-01-03 00:01:00"] and said["axes"][1]["cells"][1] == [1, "2: 90 deg"] and said["axes"][2]["cells"][2] == [2, "3"]
    turned = series(tmp_path, path, "Cube", {"along": 3, "up": 1, "at": {"0": 5, "2": None}})
    assert (turned.said["x_name"], turned.said["y_name"], len(turned.curves)) == ("Energy", "Phi", 0)
    assert turned.grid.shape == (10, 4) and turned.grid[7, 2] == cube[5, 2, :, 7].mean()
    assert series(tmp_path, path, "Cube", {"along": 9, "up": -1, "at": {"1": 99, "7": 1}}).said["at"] == {"1": 3, "2": 0}
    tensor = series(tmp_path, path, "Tensor")
    assert [list(curve)[1] for curve in tensor.curves] == [9, 12, 15] and tensor.said["labels"] == ["1", "2", "3"]


def test_a_time_without_a_unit_in_an_hdf5_file_is_a_guess(tmp_path):
    h5py, np = pytest.importorskip("h5py"), pytest.importorskip("numpy")
    path = tmp_path / "a.h5"
    with h5py.File(path, "w") as file:
        file["run/time"] = 1735862400000 + np.arange(5) * 1000
        file["run/speed"] = np.arange(5.0)
        file["mjd"] = 60678.0 + np.arange(4)
        file["other/time"] = np.arange(6.0)  # since when?
        file["counts"] = 1735862400.0 + np.arange(7)  # no name of a time
        file["back/time"] = 1735862400.0 - np.arange(8)
        file["packed"] = np.arange(5, dtype="int16")
        file["packed"].attrs["scale_factor"], file["packed"].attrs["add_offset"] = 0.5, 10.0
    found = {each.name: each for each in variables(tmp_path, path)}
    assert {name for name, each in found.items() if each.type == "time?"} == {"run/time", "mjd"} and found["run/time"].is_drawn
    drawn = series(tmp_path, path, "run/speed")
    assert drawn.x[0] == 1735862400.0 and "run/time is a guess: milliseconds since 1970" in drawn.said["note"]
    assert list(series(tmp_path, path, "packed").curves[0]) == [10, 10.5, 11, 11.5, 12]


def test_times_written_as_text(tmp_path):
    h5py, np = pytest.importorskip("h5py"), pytest.importorskip("numpy")
    path, words = tmp_path / "a.h5", h5py.string_dtype()
    with h5py.File(path, "w") as file:
        zones = ["2025-01-03T00:00:00Z", "2025-01-03T02:01:00+02:00", "2025-01-02 19:02:00.5 -0500", "none", "2025-01-03T00:04"]
        file.create_dataset("a/when", data=zones, dtype=words)
        file["a/when"].attrs["_FillValue"] = "none"
        file["a/speed"] = np.arange(5.0)
        file["b/Times"] = np.array([list("2025-01-03_00:00:00"), list("2025-01-03_00:01:00")], dtype="S1")  # as WRF does
        file["b/speed"] = np.arange(2.0)
        file["names"] = np.array([b"2025 one", b"two", b"three"])
        file["heights"] = np.arange(3.0)
        file["c/day"] = np.array([b"2025-003", b"9999-12-31T23:59:59", b"2025-02-30", b"20250105T010203"])
        file["c/speed"] = np.arange(4.0)
    found = {each.name: each for each in variables(tmp_path, path)}
    assert {name for name, each in found.items() if each.type == "time"} == {"a/when", "b/Times", "c/day"}
    assert found["a/when"].is_support and not found["a/when"].is_drawn and found["heights"].against == ""
    start = 1735862400.0
    drawn = series(tmp_path, path, "a/speed")
    assert drawn.said["is_time"] and [x - start for x in drawn.x] == [0, 60, 120.5, 240] and "1 rows without a time" in drawn.said["note"]
    assert [x - start for x in series(tmp_path, path, "b/speed").x] == [0, 60]
    assert [x - start for x in series(tmp_path, path, "c/speed").x] == [0, 2 * 86400 + 3723]


def test_times_written_as_text_in_a_cdf_file(tmp_path):
    np = pytest.importorskip("numpy")
    written = np.array(["2025-01-03T00:00:00Z", "2025-01-03T00:00:02Z"])
    path = save_cdf(tmp_path / "a.cdf", When=(written, {}, False), Speed=(np.arange(2.0), {"DEPEND_0": "When"}, False))
    assert list(series(tmp_path, path, "Speed").x) == [1735862400.0, 1735862402.0]


@pytest.mark.parametrize(("unit", "start"), [
    ("seconds since 2025-01-03 01:00:00 +01:00", 0), ("seconds since 2025-01-03T00:00:00.250Z", 0.25), ("minutes since 2025-1-2 19:00 -5:00", 0),
    ("seconds since 2025-01-03 00:00:00 UTC", 0),
])
def test_the_zone_of_a_count(tmp_path, unit, start):
    h5py, np = pytest.importorskip("h5py"), pytest.importorskip("numpy")
    path = tmp_path / "a.h5"
    with h5py.File(path, "w") as file:
        file["time"], file["speed"] = np.arange(3), np.arange(3.0)
        file["time"].attrs["units"] = unit
    assert series(tmp_path, path, "speed").x[0] == 1735862400.0 + start


def netcdf3(rows=3, version=1):
    """time(time) growing, lat(2), wind(time, lat) packed, note(4 letters)."""

    def name(word):
        return struct.pack(">I", len(word)) + word.encode() + b"\0" * (-len(word) % 4)

    def attributes(**said):
        parts = [name(key) + struct.pack(">iI", 2, len(value)) + value.encode() + b"\0" * (-len(value) % 4) for key, value in said.items()]
        return (struct.pack(">iI", 12, len(parts)) + b"".join(parts)) if parts else struct.pack(">iI", 0, 0)

    def variable(word, axes, about, kind, size, at):
        return name(word) + struct.pack(f">I{len(axes)}I", len(axes), *axes) + about + struct.pack(">iI", kind, size) + struct.pack(">i" if version == 1 else ">q", at)

    def header(at):
        axes = struct.pack(">iI", 10, 3) + name("time") + struct.pack(">I", 0) + name("lat") + struct.pack(">I", 2) + name("letters") + struct.pack(">I", 4)
        parts = [
            variable("time", [0], attributes(units="hours since 2025-1-3"), 5, 4, at + 24), variable("lat", [1], attributes(units="degrees"), 6, 16, at),
            variable("wind", [0, 1], attributes(units="m/s"), 3, 4, at + 28), variable("note", [2], attributes(), 2, 4, at + 16),
        ]
        return b"CDF" + bytes([version]) + struct.pack(">I", rows) + axes + attributes(title="A test") + struct.pack(">iI", 11, len(parts)) + b"".join(parts)

    grown = b"".join(struct.pack(">f2h", row, row * 10, row * 10 + 1) for row in range(3))
    return header(len(header(0))) + struct.pack(">2d", -45, 45) + b"calm" + b"\0" * 4 + grown


@pytest.mark.parametrize("version", [1, 2])
def test_a_netcdf_3_file(tmp_path, version):
    pytest.importorskip("numpy")
    path = tmp_path / "a.nc"
    path.write_bytes(netcdf3(version=version))
    told = contents(tmp_path, path)
    found = {each.name: each for each in told.variables}
    assert told.about == {"title": "A test"} and found["time"].type == "time" and found["wind"].shape == [3, 2] and found["note"].type == "text"
    drawn = series(tmp_path, path, "wind")
    assert [list(curve) for curve in drawn.curves] == [[0, 10, 20], [1, 11, 21]] and drawn.said["labels"] == ["-45 degrees", "45 degrees"]
    assert drawn.x[1] == 1735862400.0 + 3600
    path.write_bytes(netcdf3(rows=0xFFFFFFFF, version=version)[:-8])  # still written to, and its last row is cut
    assert [list(curve) for curve in series(tmp_path, path, "wind").curves] == [[0, 10], [1, 11]]


def fits_header(**cards):
    said = [f"{name:8}= {value!r:>20}" if not isinstance(value, bool) else f"{name:8}= {'T' if value else 'F':>20}" for name, value in cards.items()]
    return "".join(card.ljust(80) for card in [*said, "END"]).ljust(2880).encode()


def fits_file(**changed):
    np = pytest.importorskip("numpy")
    picture = np.arange(200, dtype=">i2").reshape(10, 20)  # 20 along x
    table = np.zeros(5, dtype=[("t", ">f8"), ("rate", ">f4"), ("name", "S3"), ("bands", ">i2", 12)])
    table["t"], table["rate"], table["bands"] = np.arange(5) * 2, np.arange(5) / 2, np.arange(12)
    columns = {"TFIELDS": 4, "EXTNAME": "RATES", "MJDREFI": 60678, "MJDREFF": 0.5, "TIMEUNIT": "s", "TIMESYS": "UTC"}
    for number, (name, form, unit) in enumerate((("TIME", "D", ""), ("RATE", "E", "count/s"), ("NAME", "3A", ""), ("BANDS", "12I", "count")), 1):
        columns |= {f"TTYPE{number}": name, f"TFORM{number}": form, f"TUNIT{number}": unit}
    first = {"SIMPLE": True, "BITPIX": 16, "NAXIS": 2, "NAXIS1": 20, "NAXIS2": 10, "BZERO": 100, "TELESCOP": "Hubble"}
    second = {"XTENSION": "BINTABLE", "BITPIX": 8, "NAXIS": 2, "NAXIS1": table.itemsize, "NAXIS2": 5, "PCOUNT": 0, "GCOUNT": 1, **columns}
    first, second = ({name: changed.get(name, value) for name, value in each.items()} for each in (first, second))
    return fits_header(**first) + picture.tobytes().ljust(2880, b"\0") + fits_header(**second) + table.tobytes().ljust(2880, b"\0")


def test_a_fits_file(tmp_path):
    path = tmp_path / "a.fits"
    path.write_bytes(fits_file())
    told = contents(tmp_path, path)
    found = {each.name: each for each in told.variables}
    assert told.about == {"TELESCOP": "Hubble"} and list(found) == ["image", "RATES/TIME", "RATES/RATE", "RATES/NAME", "RATES/BANDS"]
    assert found["image"].shape == [20, 10] and found["RATES/RATE"].unit == "count/s" and found["RATES/NAME"].type == "text"
    picture = series(tmp_path, path, "image")
    assert picture.grid[3, 2] == 100 + 2 * 20 + 3 and (picture.said["x_name"], picture.said["y_name"]) == ("x", "y")
    rate, bands = series(tmp_path, path, "RATES/RATE"), series(tmp_path, path, "RATES/BANDS")
    assert rate.said["is_time"] and rate.x[1] == (60678.5 - 40587) * 86400 + 2 and list(rate.curves[0]) == [0, 0.5, 1, 1.5, 2]
    assert bands.grid.shape == (5, 12) and bands.grid[1, 11] == 11


def _part(data: bytes, **cards) -> bytes:
    return fits_header(**cards) + data.ljust(-(-len(data) // 2880) * 2880, b"\0")


def _table(rows: int, row: int, heap: int = 0, **cards) -> dict:
    return {"XTENSION": "BINTABLE", "BITPIX": 8, "NAXIS": 2, "NAXIS1": row, "NAXIS2": rows, "PCOUNT": heap, "GCOUNT": 1, **cards}


def test_a_fits_image_has_the_axes_its_header_gives_but_not_those_of_a_projected_sky(tmp_path):
    np = pytest.importorskip("numpy")
    picture = np.arange(200, dtype=">i2").reshape(10, 20).tobytes()
    size = {"SIMPLE": True, "BITPIX": 16, "NAXIS": 2, "NAXIS1": 20, "NAXIS2": 10}
    axes = {"CTYPE1": "FREQ", "CRVAL1": 1000.0, "CRPIX1": 1.0, "CDELT1": 2.0, "CUNIT1": "MHz", "CTYPE2": "HPLT-TAN", "CRVAL2": 0.0, "CRPIX2": 5.0, "CDELT2": -0.5, "CUNIT2": "arcsec"}
    path = tmp_path / "a.fits.gz"
    path.write_bytes(gzip.compress(_part(picture, **size, **axes)))
    found = {each.name: each for each in contents(tmp_path, path).variables}
    assert list(found) == ["image", "image/FREQ", "image/HPLT"] and found["image/FREQ"].is_support
    drawn = series(tmp_path, path, "image")
    assert (drawn.said["x_name"], drawn.said["x_unit"], drawn.said["y_name"], drawn.said["y_unit"]) == ("image/FREQ", "MHz", "image/HPLT", "arcsec")
    assert list(drawn.x[:2]) == [1000, 1002] and list(drawn.levels)[:2] == [-2.75, -2.25] and drawn.grid[0, 0] == 9 * 20  # its last row is the lowest

    for other in ({"CTYPE1": "RA---TAN"}, {"CROTA2": 12.0}, {"PC1_2": 0.1}):
        path.write_bytes(gzip.compress(_part(picture, **{**size, **axes, **other})))
        assert "image/FREQ" not in {each.name for each in contents(tmp_path, path).variables}
    path.write_bytes(path.read_bytes()[:60])
    with pytest.raises(ScienceError, match="cut short, or damaged"):
        contents(tmp_path, path)


def test_a_fits_table_with_rows_of_different_lengths(tmp_path):
    np = pytest.importorskip("numpy")
    table = np.array([[2, 0], [0, 0], [3, 4]], dtype=">i4").tobytes()
    cards = _table(3, 8, 10, TFIELDS=1, TTYPE1="SPECTRUM", TFORM1="1PI(3)", EXTNAME="ROWS", TSCAL1=0.5)
    path = tmp_path / "a.fits"
    empty = _part(b"", SIMPLE=True, BITPIX=8, NAXIS=0)
    path.write_bytes(empty + _part(table + np.array([1, 2, 3, 4, 5], dtype=">i2").tobytes(), **cards))
    drawn = series(tmp_path, path, "ROWS/SPECTRUM")
    said = [[None if value != value else value for value in curve] for curve in drawn.curves]
    assert said == [[0.5, None, 1.5], [1, None, 2], [None, None, 2.5]]
    for wrong in ([4, 4], [-1, 0], [1, 10**9]):
        path.write_bytes(empty + _part(np.array([wrong, [0, 0], [0, 0]], dtype=">i4").tobytes() + bytes(10), **cards))
        with pytest.raises(ScienceError, match="larger than its rows"):
            contents(tmp_path, path)


def test_a_fits_table_written_as_text(tmp_path):
    pytest.importorskip("numpy")
    rows = b" 1.50 one1.5D2" b" 2.50 two     " b" 3.50 sixN/A  "
    columns = {"TFIELDS": 3, "TBCOL1": 1, "TFORM1": "F5.2", "TTYPE1": "ENERGY", "TBCOL2": 7, "TFORM2": "A3", "TTYPE2": "NAME", "TBCOL3": 10, "TFORM3": "E5.1", "TTYPE3": "FLUX", "TNULL3": "N/A"}
    path = tmp_path / "a.fits"
    path.write_bytes(_part(b"", SIMPLE=True, BITPIX=8, NAXIS=0) + _part(rows, **{**_table(3, 14), "XTENSION": "TABLE", "EXTNAME": "T"}, **columns))
    assert {each.name: each.type for each in contents(tmp_path, path).variables} == {"T/ENERGY": "f8", "T/NAME": "text", "T/FLUX": "f8"}
    assert list(series(tmp_path, path, "T/ENERGY").curves[0]) == [1.5, 2.5, 3.5]
    first, *others = series(tmp_path, path, "T/FLUX").curves[0]
    assert first == 150 and all(value != value for value in others)


@pytest.mark.parametrize("clock, ahead", [("UTC", 0), ("TAI", 37), ("TT", 69.184)])
def test_a_fits_time_of_an_atomic_clock_is_brought_to_utc(tmp_path, clock, ahead):
    path = tmp_path / "a.fits"
    path.write_bytes(fits_file(TIMESYS=clock))
    drawn = series(tmp_path, path, "RATES/RATE")
    assert drawn.x[0] == pytest.approx((60678.5 - 40587) * 86400 - ahead, abs=1e-3)


def test_a_compressed_fits_image_is_read_by_astropy(tmp_path):
    np, fits = pytest.importorskip("numpy"), pytest.importorskip("astropy.io.fits")
    path = tmp_path / "a.fits"
    fits.HDUList([fits.PrimaryHDU(), fits.CompImageHDU(np.arange(200, dtype="int16").reshape(10, 20), name="SUN")]).writeto(path)
    assert [(each.name, each.shape) for each in contents(tmp_path, path).variables] == [("SUN", [20, 10])]
    assert series(tmp_path, path, "SUN").grid[3, 2] == 2 * 20 + 3


@pytest.mark.parametrize("changed", [
    {"NAXIS1": -5}, {"NAXIS1": 10**12}, {"NAXIS": 999}, {"NAXIS": "x"}, {"BITPIX": 7}, {"PCOUNT": -99999}, {"TFORM2": "900D"}, {"TFORM1": "?"}, {"TFIELDS": 10**9},
])
def test_a_fits_file_that_says_impossible_things(tmp_path, changed):
    path = tmp_path / "a.fits"
    path.write_bytes(fits_file(**changed))
    with pytest.raises(ScienceError):
        contents(tmp_path, path)


@pytest.mark.parametrize("name", ["a.fits", "a.nc"])
def test_a_file_cut_or_changed_anywhere_never_ends_the_reader(tmp_path, name):
    """In one process, for speed: many bytes of the headers wrong in turn, and many lengths."""
    pytest.importorskip("numpy")
    whole = fits_file() if name == "a.fits" else netcdf3()
    code = f"""
import sys, pathlib, time
sys.path.insert(0, {str(science_file.HELPER.parent)!r})
import read_science as r
path, whole = pathlib.Path({str(tmp_path / name)!r}), bytearray({whole!r})
places = [n for n, byte in enumerate(whole[:9000]) if byte not in (0, 32)]
places = places[::max(1, len(places) // 400)]
broken = [bytes(whole[:n]) for n in places] + [bytes(whole[:n]) + bytes([other]) + bytes(whole[n + 1:]) for n in places for other in (0, 255, 57)]
for data in broken:
    reader = None  # Windows writes no file that a reader still holds
    path.write_bytes(data)
    start = time.monotonic()
    try:
        reader = r._kind(data[:9])(str(path))
        for each in r._told(reader)["variables"]:
            if each["is_drawn"]:
                r._reduced(reader, each["name"], r._Picked(reader, each["name"], {{}}))
    except (r.Refused, MemoryError):
        pass
    assert time.monotonic() - start < 5
print("read", len(broken))
"""
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=170)
    assert done.stdout.startswith("read"), done.stderr[-1500:]


def test_of_too_many_rows_the_spikes_are_kept(tmp_path):
    h5py, np = pytest.importorskip("h5py"), pytest.importorskip("numpy")
    path, count = tmp_path / "a.h5", 5_000_003
    curve = np.zeros(count, dtype="float32")
    curve[1_234_567], curve[4_999_999], curve[2_000_000:2_000_100] = 9, -7, np.nan
    grid = np.zeros((600_001, 9), dtype="float32")
    grid[4], grid[-1] = 3, 5
    with h5py.File(path, "w") as file:
        file["curve"], file["grid"] = curve, grid
    drawn = series(tmp_path, path, "curve")
    (kept,) = drawn.curves
    assert len(kept) < 4_000_000 and "the lowest and the highest of each 3 rows" in drawn.said["note"]
    at = {x: y for x, y in zip(drawn.x, kept) if y}
    assert at.pop(1_234_567.0) == 9 and at.pop(4_999_999.0) == -7 and at and all(y != y for y in at.values())
    drawn = series(tmp_path, path, "grid")
    assert "the mean of each 2 rows" in drawn.said["note"] and list(drawn.x[:3]) == [0, 2, 4]
    assert (drawn.grid[2, 0], drawn.grid[3, 0], drawn.grid[-1, 0], len(drawn.grid)) == (1.5, 0, 5, 300_001)
