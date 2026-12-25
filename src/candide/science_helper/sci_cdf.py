"""CDF files, with pycdfpp."""

from sci_base import MOST_VARIABLES, Reader, text


class Cdf(Reader):
    package = "pycdfpp"

    def __init__(self, path):
        import pycdfpp

        super().__init__()
        self._reader = pycdfpp
        self._file = pycdfpp.load(path)
        self._names = dict.fromkeys([name for name, _variable in self._file.items()][:MOST_VARIABLES])
        self._times = {getattr(pycdfpp.DataType, name) for name in ("CDF_EPOCH", "CDF_EPOCH16", "CDF_TIME_TT2000")}

    def names(self):
        return self._names

    def about(self):
        return {name: text([each for each in attribute]) for name, attribute in self._file.attributes.items()}

    def attribute(self, name, asked):
        value = super().attribute(name, asked)
        return value.strip() if isinstance(value, str) else value

    def attributes(self, name):
        return _Values(self._file[name].attributes)

    def shape(self, name):
        shape = tuple(self._file[name].shape)
        return shape[1:] if len(shape) > 1 and shape[0] == 1 and self._file[name].is_nrv else shape

    def type(self, name):
        return self._file[name].type.name.replace("CDF_", "").lower()

    def kind(self, name):
        return "M" if self._file[name].type in self._times else "S" if "char" in self.type(name) else "f"

    def values(self, name, start=None, stop=None):
        return self._file[name].values.reshape(self.shape(name))[start:stop]

    def is_time(self, name):
        return self._file[name].type in self._times or super().is_time(name)

    def guess(self, name):
        return "" if self._file[name].type in self._times else super().guess(name)

    def seconds(self, name):
        import numpy as np

        if self._file[name].type not in self._times:
            return super().seconds(name)
        times = np.asarray(self._reader.to_datetime64(self._file[name])).ravel().astype("datetime64[ns]")
        seconds = times.astype("int64") / 1e9
        seconds[np.isnat(times)] = np.nan
        return seconds

    def cells(self, name):
        return self.shape(name)[:-1] if self.kind(name) == "S" else self.shape(name)

    def words(self, name, start=None, stop=None):
        import numpy as np

        return [str(word).strip() for word in np.asarray(self._file[name].values_encoded).ravel().tolist()][start:stop]


class _Values:
    """Attributes by name, each with its value alone."""

    def __init__(self, attributes):
        self._attributes = attributes

    def __contains__(self, name):
        return name in self._attributes

    def __iter__(self):
        return (name for name, _value in self._attributes.items())

    def __getitem__(self, name):
        return self._attributes[name].value
