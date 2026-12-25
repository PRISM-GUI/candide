"""FITS files, read here: images and tables (https://fits.gsfc.nasa.gov/fits_standard.html); a compressed image by astropy.
The file is not trusted: every count and size is held against what there is."""

import gzip
import re
import zlib

from sci_base import MOST_VARIABLES, Reader, Refused, Since, text

_BLOCK, _CARD = 2880, 80
_MOST_PARTS, _MOST_HEADER = 1000, 2000  # HDUs, and blocks of one header
_PIXELS = {8: "u1", 16: ">i2", 32: ">i4", 64: ">i8", -32: ">f4", -64: ">f8"}
_CELLS = {"L": "S1", "X": "u1", "B": "u1", "I": ">i2", "J": ">i4", "K": ">i8", "A": "S1", "E": ">f4", "D": ">f8", "C": ">c8", "M": ">c16", "P": ">i8", "Q": ">c16"}
_DRAWN = "BIJKED"  # and A, a text
_MOST_UNPACKED = 1_000_000_000  # bytes of a .gz
_MOST_PIXELS = 200_000_000  # of a compressed image
_MOST_VARYING = 50_000_000  # cells of a column whose rows differ in length
# Axes whose cells are not evenly apart: the sky, seen through a projection. The Sun is small enough for its own to be.
_PROJECTED = re.compile(r"(?!HP)[A-Z]{1,4}-+[A-Z]{3}")
_ATOMIC = {"TT": 32.184, "TDT": 32.184, "ET": 32.184, "TDB": 32.184, "TAI": 0.0, "IAT": 0.0}  # ahead of TAI, seconds
# Modified Julian days from which the atomic clocks are 10, 11, 12 ... seconds ahead of UTC (IERS, Bulletin C).
_LEAPS = (
    41317, 41499, 41683, 42048, 42413, 42778, 43144, 43509, 43874, 44239, 44786, 45151, 45516, 46247, 47161, 47892, 48257, 48804, 49169,
    49534, 50083, 50630, 51179, 53736, 54832, 56109, 57204, 57754,
)
_OF_THE_FORMAT = re.compile(r"SIMPLE|XTENSION|BITPIX|NAXIS\d*|EXTEND|PCOUNT|GCOUNT|COMMENT|HISTORY|BSCALE|BZERO|BLANK|")
_SECONDS = {"s": 1.0, "sec": 1.0, "d": 86400.0, "day": 86400.0, "h": 3600.0, "min": 60.0, "ms": 1e-3}


class _Column:
    """An image, or a column of a table: where its numbers are, and what the header says of them."""

    def __init__(self, kind, offset, shape, strides, attributes, header, part, scale=1.0, zero=0.0):
        self.kind, self.offset, self.shape, self.strides = kind, offset, shape, strides
        self.attributes, self.header, self.part, self.scale, self.zero = attributes, header, part, scale, zero


class _Made(_Column):
    """One that is worked out when it is asked for: `make` gives all its values."""

    def __init__(self, make, kind, shape, attributes, header, part, scale=1.0, zero=0.0):
        super().__init__(kind, 0, shape, None, attributes, header, part, scale, zero)
        self._make, self._values = make, None

    def values(self):
        if self._values is None:
            self._values = self._make()
        return self._values


class Fits(Reader):
    x_is_last = False
    package = "numpy"

    def __init__(self, path):
        import numpy as np

        super().__init__()
        self._path, self._on_a_clock = path, set()
        self._bytes = _unpacked(path) if path.lower().endswith(".gz") else np.memmap(path, dtype="u1", mode="r")
        self._columns, self._about = {}, {}
        at = 0
        for part in range(_MOST_PARTS):
            if at + _BLOCK > len(self._bytes):
                break
            header, notes, at = self._header(at)
            self._about = self._about or {name: text(value) for name, value in header.items() if not _OF_THE_FORMAT.fullmatch(name)}
            size = _data_size(header)
            if at + size > len(self._bytes):
                raise Refused("it is cut short")
            self._add(part, header, notes, at)
            at += size + -size % _BLOCK

    def _header(self, at):
        header, notes = {}, {}
        for _number in range(_MOST_HEADER):
            block = self._bytes[at : at + _BLOCK].tobytes().decode("latin-1")
            if len(block) < _BLOCK:
                raise Refused("a header of it has no end")
            at += _BLOCK
            for start in range(0, _BLOCK, _CARD):
                card = block[start : start + _CARD]
                name = card[:8].strip()
                if name == "END":
                    return header, notes, at
                if card[8:10] == "= ":
                    header.setdefault(name, _value(card[10:]))
                    notes.setdefault(name, _note(card[10:]))
        raise Refused("a header of it has no end")

    def _add(self, part, header, notes, at):
        if len(self._columns) >= MOST_VARIABLES or not _data_size(header):
            return
        named = text(header.get("EXTNAME")) or ("image" if not part else "part %d" % (part + 1))
        if any(name == named or name.startswith(named + "/") for name in self._columns):
            named = "%s (%d)" % (named, part + 1)
        if header.get("XTENSION", "IMAGE") == "IMAGE":
            self._add_image(named, part, header, at)
        elif header["XTENSION"] == "BINTABLE" and header.get("ZIMAGE") == "T":
            self._add_compressed(named, part, header)
        elif header["XTENSION"] == "BINTABLE":
            self._add_table(named, part, header, notes, at)
        elif header["XTENSION"] == "TABLE":
            self._add_text_table(named, part, header, notes, at)

    def _add_image(self, named, part, header, at):
        kind, shape = _PIXELS[header["BITPIX"]], _sizes(header)
        strides = tuple(int(kind[-1]) * _product(shape[:number]) for number in range(len(shape)))  # its first axis goes fastest: x
        about = {"units": header.get("BUNIT", ""), "_FillValue": header.get("BLANK"), "long_name": header.get("OBJECT", "")}
        self._columns[named] = _Column(kind, at, shape, strides, about, header, part, _number(header, "BSCALE", 1.0), _number(header, "BZERO", 0.0))
        self._add_axes(named, part, header, shape)

    def _add_compressed(self, named, part, header):
        def make():
            import numpy as np
            from astropy.io import fits

            with fits.open(self._path) as file:
                return np.asarray(file[part].data).T

        shape = _sizes(header, "ZNAXIS")
        if not shape or _product(shape) > _MOST_PIXELS:
            raise Refused("its sizes are damaged")
        about = {"units": header.get("BUNIT", ""), "long_name": header.get("OBJECT", "")}
        self._columns[named] = _Made(make, "f8", shape, about, header, part)
        self._add_axes(named, part, header, shape)

    def _add_axes(self, named, part, header, shape):
        """Where the cells of an image are, for the axes the header says are evenly divided."""
        import numpy as np

        turned = any(re.fullmatch(r"(PC|CD)0*(\d+)_0*(\d+)", name) and _is_across(name) and _number(header, name, 0.0) for name in header)
        if turned or any(_number(header, "CROTA%d" % (number + 1), 0.0) for number in range(len(shape))):
            return
        for number, count in enumerate(shape, 1):
            title, step = text(header.get("CTYPE%d" % number)), _number(header, "CD%d_%d" % (number, number), _number(header, "CDELT%d" % number, 0.0))
            step *= _number(header, "PC%d_%d" % (number, number), 1.0)
            if not title or not step or _PROJECTED.fullmatch(title.upper()):
                continue
            first = _number(header, "CRVAL%d" % number, 0.0) + (1 - _number(header, "CRPIX%d" % number, 0.0)) * step
            about = {"units": header.get("CUNIT%d" % number, ""), "VAR_TYPE": "support_data"}
            name = "%s/%s" % (named, title.partition("-")[0].strip() or title)
            self._columns.setdefault(name, _Made(lambda first=first, step=step, count=count: first + step * np.arange(count), "f8", (count,), about, header, part))

    def _add_table(self, named, part, header, notes, at):
        row, rows = _sizes(header)[:2]
        offset = 0
        for number in range(1, min(int(_number(header, "TFIELDS", 0)), 999) + 1):
            form = re.match(r"\s*(\d*)([LXBIJKAEDCMPQ])", str(header.get("TFORM%d" % number, "")))
            if form is None:
                raise Refused("column %d of %s is of an unknown type" % (number, named))
            count, letter = int(form[1] or 1), form[2]
            size = _column_bytes(count, letter)
            if offset + size > row:
                raise Refused("the columns of %s are larger than its rows" % named)
            if count and letter in _DRAWN + "A" and len(self._columns) < MOST_VARIABLES:
                self._add_column(named, part, header, notes, number, (count, letter), (rows, row), at + offset)
            elif count and letter in "PQ" and len(self._columns) < MOST_VARIABLES:
                self._add_varying(named, part, header, notes, number, letter, (rows, row), at, offset)
            offset += size

    def _add_varying(self, named, part, header, notes, number, letter, table, at, offset):
        """A column whose rows differ in length: each says how many numbers it has and where they are, after the table."""
        import numpy as np

        rows, row = table
        held = re.match(r"\s*\d*[PQ]([%s])" % _DRAWN, str(header["TFORM%d" % number]))
        if held is None or not rows:
            return
        kind, whole = np.dtype(_CELLS[held[1]]), ">i4" if letter == "P" else ">i8"
        counts, places = np.ndarray((rows, 2), whole, self._bytes, at + offset, (row, int(whole[-1]))).astype("int64").T
        heap = int(_number(header, "THEAP", rows * row))
        longest, end = int(counts.max()), _data_size(header)
        if counts.min() < 0 or places.min() < 0 or heap < 0 or longest > end or bool(((places > end) | (heap + places + counts * kind.itemsize > end)).any()):
            raise Refused("the columns of %s are larger than its rows" % named)
        if not longest or longest * rows > _MOST_VARYING:
            return

        def make():
            values = np.full((rows, longest), np.nan)
            for number, (count, place) in enumerate(zip(counts, places)):
                values[number, :count] = np.frombuffer(self._bytes, kind, count, at + heap + place) if count else ()
            return values

        self._keep(named, part, header, notes, number, make, "f8", (rows, longest))

    def _add_text_table(self, named, part, header, notes, at):
        """Its numbers are written out, each column at its place in the row."""
        import numpy as np

        row, rows = _sizes(header)[:2]
        for number in range(1, min(int(_number(header, "TFIELDS", 0)), 999) + 1):
            form = re.match(r"\s*([AIFED])(\d+)", str(header.get("TFORM%d" % number, "")))
            first = int(_number(header, "TBCOL%d" % number, 0)) - 1
            if form is None or first < 0 or not int(form[2]) or first + int(form[2]) > row:
                raise Refused("the columns of %s are larger than its rows" % named)
            if len(self._columns) >= MOST_VARIABLES:
                return
            words = np.ndarray((rows,), "S" + form[2], self._bytes, at + first, (row,))
            missing = text(header.get("TNULL%d" % number)).encode("latin-1", "replace") or None
            if form[1] == "A":
                self._keep(named, part, header, notes, number, words.copy, words.dtype.str.lstrip("|"), (rows,))
            else:
                self._keep(named, part, header, notes, number, lambda words=words, missing=missing: _written(words, missing), "f8", (rows,))

    def _keep(self, named, part, header, notes, number, make, kind, shape):
        title = text(header.get("TTYPE%d" % number)) or "column %d" % number
        about = {"units": header.get("TUNIT%d" % number, ""), "long_name": notes.get("TTYPE%d" % number, "")}
        scale, zero = _number(header, "TSCAL%d" % number, 1.0), _number(header, "TZERO%d" % number, 0.0)
        self._columns["%s/%s" % (named, title)] = _Made(make, kind, shape, about, header, part, scale, zero)

    def _add_column(self, named, part, header, notes, number, form, table, at):
        (count, letter), (rows, row) = form, table
        title = text(header.get("TTYPE%d" % number)) or "column %d" % number
        about = {
            "units": header.get("TUNIT%d" % number, ""), "_FillValue": header.get("TNULL%d" % number), "long_name": notes.get("TTYPE%d" % number, ""),
        }
        kind, shape, strides = _CELLS[letter], (rows,), (row,)
        if letter == "A":
            kind = "S%d" % count
        elif count > 1:
            shape, strides = (rows, count), (row, int(kind[-1]))
            if rows == 1:  # a whole spectrum in one cell
                shape, strides = shape[1:], strides[1:]
        scale, zero = _number(header, "TSCAL%d" % number, 1.0), _number(header, "TZERO%d" % number, 0.0)
        self._columns["%s/%s" % (named, title)] = _Column(kind, at, shape, strides, about, header, part, scale, zero)

    def names(self):
        return self._columns

    def about(self):
        return self._about

    def attributes(self, name):
        return self._columns[name].attributes

    def shape(self, name):
        return self._columns[name].shape

    def type(self, name):
        kind = self._columns[name].kind
        return "text" if kind.startswith("S") else kind.lstrip(">")

    def kind(self, name):
        each = self._columns[name]
        return "f" if each.scale != 1.0 or each.zero else each.kind.lstrip(">")[0]

    def values(self, name, start=None, stop=None):
        import numpy as np

        each = self._columns[name]
        if isinstance(each, _Made):
            return each.values()[start:stop]
        return np.ndarray(each.shape, each.kind, self._bytes, each.offset, each.strides)[start:stop]

    def scaled(self, name):
        each = self._columns[name]
        return each.scale, each.zero

    def dimension(self, name, number):
        each = self._columns[name]
        if each.header.get("ZIMAGE") == "T" or each.header.get("XTENSION") not in ("BINTABLE", "TABLE"):
            said = text(each.header.get("CTYPE%d" % (number + 1))).partition("-")[0].strip()
            place = "%s/%s" % (name, said)
            if said and place in self._columns and self._columns[place].shape == (each.shape[number],):
                return said, place
            return ("x", "y", "plane")[number] if number < 3 else "axis %d" % (number + 1), None
        if number or len(each.shape) > 1 and each.shape[0] == 1:
            return "", None
        time = next((other for other, column in self._columns.items() if column.part == each.part and other.rpartition("/")[2].upper() == "TIME"), None)
        return "row", time if time != name else None

    def _find_since(self, name):
        """A table's TIME counts from MJDREF, in TIMEUNIT."""
        header = self._columns[name].header
        days = _number(header, "MJDREF", _number(header, "MJDREFI", 0.0) + _number(header, "MJDREFF", 0.0))
        unit = text(self.attribute(name, "units")) or text(header.get("TIMEUNIT"))
        if name.rpartition("/")[2].upper() == "TIME" and days and unit.lower() in _SECONDS:
            step = _SECONDS[unit.lower()]
            self._on_a_clock.add(name)
            return Since(step, (days - 40587) * 86400.0 + _number(header, "TIMEZERO", 0.0) * step)
        return super()._find_since(name)

    def seconds(self, name):
        """An atomic clock (TIMESYS) is ahead of UTC, by one second more after each leap second."""
        import numpy as np

        seconds = super().seconds(name)
        ahead = _ATOMIC.get(text(self._columns[name].header.get("TIMESYS")).upper())
        if ahead is None or name not in self._on_a_clock:
            return seconds
        seconds = seconds - ahead
        since = [(day - 40587) * 86400.0 + 10 + number for number, day in enumerate(_LEAPS)]
        passed = np.searchsorted(since, seconds, side="right")
        return seconds - np.where(passed > 0, 9.0 + passed, 0.0)


def _unpacked(path):
    import numpy as np

    try:
        with gzip.open(path) as file:
            data = file.read(_MOST_UNPACKED + 1)
    except (EOFError, zlib.error, gzip.BadGzipFile):
        raise Refused("it is cut short, or damaged")
    if len(data) > _MOST_UNPACKED:
        raise Refused("it is over 1 GB once unpacked")
    return np.frombuffer(data, dtype="u1")


def _written(words, missing):
    """Numbers written out, FORTRAN's 1.5D3 too; an empty cell is not a number."""
    import numpy as np

    def number(word):
        word = word.strip()
        try:
            return float(word.replace(b"D", b"E")) if word and word != missing else np.nan
        except ValueError:
            return np.nan

    return np.array([number(word) for word in words.tolist()], dtype="float64")


def _is_across(name):
    first, second = (int(number) for number in re.findall(r"\d+", name))
    return first != second


def _data_size(header):
    sizes = _sizes(header)
    if header.get("BITPIX") not in _PIXELS:
        raise Refused("it says no size of its numbers")
    if not sizes:
        return 0
    groups, more = int(_number(header, "GCOUNT", 1)), int(_number(header, "PCOUNT", 0))
    if groups < 0 or more < 0:
        raise Refused("its sizes are damaged")
    return abs(header["BITPIX"]) // 8 * groups * (more + _product(sizes))


def _column_bytes(count, letter):
    if letter == "X":  # bits
        return (count + 7) // 8
    return count * int(re.search(r"\d+$", _CELLS[letter])[0])


def _sizes(header, said="NAXIS"):
    count = header.get(said, 0)
    sizes = tuple(header.get("%s%d" % (said, number + 1), -1) for number in range(count)) if isinstance(count, int) and 0 <= count <= 32 else (-1,)
    if any(not isinstance(size, int) or size < 0 for size in sizes):
        raise Refused("its sizes are damaged")
    return sizes


def _product(sizes):
    product = 1
    for size in sizes:
        product *= size
    return product


def _number(header, name, otherwise):
    value = header.get(name, otherwise)
    return value if isinstance(value, (int, float)) and abs(value) < 1e300 else otherwise


def _value(said):
    said = said.strip()
    if said.startswith("'"):
        found = re.match(r"'((?:[^']|'')*)'", said)
        return found[1].replace("''", "'").rstrip() if found else said[1:]
    said = said.partition("/")[0].strip()
    for read in (int, lambda number: float(number.replace("D", "E"))):
        try:
            return read(said)
        except ValueError:
            pass
    return said


def _note(said):
    return re.sub(r"^\s*('(?:[^']|'')*'|[^/]*)", "", said).lstrip("/ ").strip()
