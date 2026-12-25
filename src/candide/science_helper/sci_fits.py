"""FITS files, read here: images and binary tables (https://fits.gsfc.nasa.gov/fits_standard.html).
The file is not trusted: every count and size is held against what there is."""

import re

from sci_base import MOST_VARIABLES, Reader, Refused, Since, text

_BLOCK, _CARD = 2880, 80
_MOST_PARTS, _MOST_HEADER = 1000, 2000  # HDUs, and blocks of one header
_PIXELS = {8: "u1", 16: ">i2", 32: ">i4", 64: ">i8", -32: ">f4", -64: ">f8"}
_CELLS = {"L": "S1", "X": "u1", "B": "u1", "I": ">i2", "J": ">i4", "K": ">i8", "A": "S1", "E": ">f4", "D": ">f8", "C": ">c8", "M": ">c16", "P": ">i8", "Q": ">c16"}
_DRAWN = "BIJKED"  # and A, a text
_OF_THE_FORMAT = re.compile(r"SIMPLE|XTENSION|BITPIX|NAXIS\d*|EXTEND|PCOUNT|GCOUNT|COMMENT|HISTORY|BSCALE|BZERO|BLANK|")
_SECONDS = {"s": 1.0, "sec": 1.0, "d": 86400.0, "day": 86400.0, "h": 3600.0, "min": 60.0, "ms": 1e-3}


class _Column:
    """An image, or a column of a table: where its numbers are, and what the header says of them."""

    def __init__(self, kind, offset, shape, strides, attributes, header, part, scale=1.0, zero=0.0):
        self.kind, self.offset, self.shape, self.strides = kind, offset, shape, strides
        self.attributes, self.header, self.part, self.scale, self.zero = attributes, header, part, scale, zero


class Fits(Reader):
    package = "numpy"

    def __init__(self, path):
        import numpy as np

        super().__init__()
        self._bytes = np.memmap(path, dtype="u1", mode="r")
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
        elif header["XTENSION"] == "BINTABLE":
            self._add_table(named, part, header, notes, at)

    def _add_image(self, named, part, header, at):
        kind, shape = _PIXELS[header["BITPIX"]], _sizes(header)
        strides = tuple(int(kind[-1]) * _product(shape[:number]) for number in range(len(shape)))  # its first axis goes fastest: x
        about = {"units": header.get("BUNIT", ""), "_FillValue": header.get("BLANK"), "long_name": header.get("OBJECT", "")}
        self._columns[named] = _Column(kind, at, shape, strides, about, header, part, _number(header, "BSCALE", 1.0), _number(header, "BZERO", 0.0))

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
            offset += size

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
        return np.ndarray(each.shape, each.kind, self._bytes, each.offset, each.strides)[start:stop]

    def scaled(self, name):
        each = self._columns[name]
        return each.scale, each.zero

    def dimension(self, name, number):
        each = self._columns[name]
        if each.header.get("XTENSION") != "BINTABLE":
            return ("x", "y", "plane")[number] if number < 3 else "axis %d" % (number + 1), None
        if number or len(each.shape) > 1 and each.shape[0] == 1:
            return "", None
        time = next((other for other, column in self._columns.items() if column.part == each.part and other.rpartition("/")[2].upper() == "TIME"), None)
        return "row", time if time != name else None

    def _find_since(self, name):
        """A table's TIME counts from MJDREF, in TIMEUNIT.
        simplify: its clock (TIMESYS) is taken for UTC, up to 70 s off; a table of leap seconds when that matters."""
        header = self._columns[name].header
        days = _number(header, "MJDREF", _number(header, "MJDREFI", 0.0) + _number(header, "MJDREFF", 0.0))
        unit = text(self.attribute(name, "units")) or text(header.get("TIMEUNIT"))
        if name.rpartition("/")[2].upper() == "TIME" and days and unit.lower() in _SECONDS:
            step = _SECONDS[unit.lower()]
            return Since(step, (days - 40587) * 86400.0 + _number(header, "TIMEZERO", 0.0) * step)
        return super()._find_since(name)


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


def _sizes(header):
    count = header.get("NAXIS", 0)
    sizes = tuple(header.get("NAXIS%d" % (number + 1), -1) for number in range(count)) if isinstance(count, int) and 0 <= count <= 32 else (-1,)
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
