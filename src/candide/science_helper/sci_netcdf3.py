"""NetCDF 3 files, read here: https://docs.unidata.ucar.edu/nug/current/file_format_specifications.html
The file is not trusted: every count and size is held against what there is."""

import os
import struct

from sci_base import MOST_VARIABLES, Reader, Refused, joined, text

_MOST_HEADER = 16 << 20
_MOST_AXES = 32
_TYPES = {1: "i1", 2: "S1", 3: ">i2", 4: ">i4", 5: ">f4", 6: ">f8", 7: "u1", 8: ">u2", 9: ">u4", 10: ">i8", 11: ">u8"}
_NAMED = {"i": "int", "u": "uint", "f": "float"}
_CUT = "its beginning is damaged or cut short"


class _Header:
    def __init__(self, data):
        self._data, self._at = data, 4
        self._is_wide = data[3] == 5  # version 5: counts of 8 bytes
        self._offset = ">i" if data[3] == 1 else ">q"

    def _unpack(self, form):
        size = struct.calcsize(form)
        if self._at + size > len(self._data):
            raise Refused(_CUT)
        self._at += size
        return struct.unpack_from(form, self._data, self._at - size)[0]

    def count(self):
        return self._unpack(">Q" if self._is_wide else ">I")

    def offset(self):
        return self._unpack(self._offset)

    def bytes(self, size):
        """`size` bytes, and those that fill the last four."""
        end = self._at + size
        if end > len(self._data):
            raise Refused(_CUT)
        found, self._at = self._data[self._at : end], end + -size % 4
        return found

    def name(self):
        return self.bytes(self.count()).decode("utf-8", "replace")

    def type(self):
        kind = self._unpack(">i")
        if kind not in _TYPES:
            raise Refused(_CUT)
        return _TYPES[kind]

    def each(self, read):
        """A list: its mark, 0 when there is none, its length, and that many read by `read`."""
        self._unpack(">i")
        count = self.count()
        if count > MOST_VARIABLES:
            raise Refused("it says to have %d variables or attributes" % count)
        return [read() for _number in range(count)]

    def attribute(self):
        import numpy as np

        name, kind, count = self.name(), self.type(), self.count()
        data = self.bytes(count * int(kind[-1]))
        return name, data if kind == "S1" else np.frombuffer(data, dtype=kind)

    def variable(self):
        name, count = self.name(), self.count()
        if count > _MOST_AXES:
            raise Refused(_CUT)
        axes = [self.count() for _number in range(count)]
        attributes, kind, _size, offset = dict(self.each(self.attribute)), self.type(), self.count(), self.offset()
        return name, axes, attributes, kind, offset


class _Variable:
    def __init__(self, axes, attributes, kind, offset, shape, grows):
        self.axes, self.attributes, self.kind, self.offset, self.shape, self.grows = axes, attributes, kind, offset, shape, grows

    def row_bytes(self):
        return _product(self.shape[1:] if self.grows else self.shape) * int(self.kind[-1])


class NetCdf3(Reader):
    package = "numpy"

    def __init__(self, path):
        import numpy as np

        super().__init__()
        with open(path, "rb") as file:
            header = _Header(file.read(_MOST_HEADER))
        self._bytes, self._size = np.memmap(path, dtype="u1", mode="r"), os.path.getsize(path)
        rows = header.count()
        self._axes = header.each(lambda: (header.name(), header.count()))
        self._about = dict(header.each(header.attribute))
        self._variables = {name: self._placed(rest, rows) for name, *rest in header.each(header.variable)}
        growing = [each for each in self._variables.values() if each.grows]
        # A single one that grows is not filled up to four bytes.
        self._step = growing[0].row_bytes() if len(growing) == 1 else sum(each.row_bytes() + -each.row_bytes() % 4 for each in growing)
        for each in growing:
            each.shape = (min(rows, self._rows_there(each)), *each.shape[1:])

    def _placed(self, said, rows):
        axes, attributes, kind, offset = said
        if any(axis >= len(self._axes) for axis in axes) or offset < 0:
            raise Refused(_CUT)
        sizes = [self._axes[axis][1] for axis in axes]
        grows = bool(sizes) and sizes[0] == 0
        return _Variable(axes, attributes, kind, offset, (rows if grows else sizes[0], *sizes[1:]) if sizes else (), grows)

    def _rows_there(self, variable):
        last = self._size - variable.offset - variable.row_bytes()
        return 0 if last < 0 or not self._step else last // self._step + 1

    def names(self):
        return self._variables

    def about(self):
        return {name: text(value) for name, value in self._about.items()}

    def attributes(self, name):
        return self._variables[name].attributes

    def shape(self, name):
        return self._variables[name].shape

    def type(self, name):
        kind = self._variables[name].kind.lstrip(">")
        return "text" if kind == "S1" else "%s%d" % (_NAMED[kind[0]], 8 * int(kind[1]))

    def kind(self, name):
        return "S" if self._variables[name].kind == "S1" else self._variables[name].kind.lstrip(">")[0]

    def values(self, name, start=None, stop=None):
        import numpy as np

        each = self._variables[name]
        inner = _strides(each.shape, int(each.kind[-1]))
        step = self._step if each.grows else inner[0] if inner else 0
        if not each.grows and each.offset + each.row_bytes() > self._size:
            raise Refused("%s is cut short" % name)
        if 0 in each.shape:
            return np.zeros(each.shape, dtype=each.kind)
        whole = np.ndarray(each.shape, each.kind, self._bytes, each.offset, (step, *inner[1:]) if inner else ())
        return whole[start:stop] if inner else whole[()]

    def dimension(self, name, number):
        axes = self._variables[name].axes
        found = self._axes[axes[number]][0] if number < len(axes) else ""
        return found, found if found in self._variables and found != name else None

    def cells(self, name):
        return self.shape(name)[:-1] if self.kind(name) == "S" else self.shape(name)

    def words(self, name, start=None, stop=None):
        letters = self.values(name, start, stop)
        return joined(letters) if getattr(letters, "shape", ()) else [text(letters)]


def _product(sizes):
    product = 1
    for size in sizes:
        product *= size
    return product


def _strides(shape, size):
    return tuple(_product(shape[number + 1 :]) * size for number in range(len(shape)))
