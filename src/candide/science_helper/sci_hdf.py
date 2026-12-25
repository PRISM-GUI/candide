"""HDF5 and NetCDF 4 files, with h5py."""

from sci_base import MOST_VARIABLES, Reader, text


class Hdf(Reader):
    package = "h5py"

    def __init__(self, path):
        import h5py

        super().__init__()
        self._file = h5py.File(path, "r")
        self._names = {}

        def keep(name, node):
            if len(self._names) >= MOST_VARIABLES:
                return True
            is_empty_scale = "not a netCDF variable" in str(getattr(node, "attrs", {}).get("NAME", ""))
            if isinstance(node, h5py.Dataset) and not is_empty_scale:
                self._names[name] = None

        self._file.visititems(keep)

    def names(self):
        return self._names

    def about(self):
        return {name: text(value) for name, value in self._file.attrs.items()}

    def attributes(self, name):
        return self._file[name].attrs

    def shape(self, name):
        return tuple(self._file[name].shape or ())

    def type(self, name):
        return "text" if self.kind(name) in "OSU" else str(self._file[name].dtype)

    def kind(self, name):
        return self._file[name].dtype.kind

    def values(self, name, start=None, stop=None):
        data = self._file[name]
        return data[start:stop] if data.shape else data[()]

    def dimension(self, name, number):
        dimensions = self._file[name].dims
        for scale in dimensions[number].values() if number < len(dimensions) else ():
            found = scale.name.lstrip("/")
            if found != name:
                return (found, found) if found in self._names else ("", None)
        return "", None
