"""Fields a window gets while it runs, because their number depends on what it shows."""


def late_field(model, descriptor, name: str):
    """The cache on the model returns the same handle when the name comes again."""
    descriptor.__set_name__(type(model), name)
    return descriptor.__get__(model)
