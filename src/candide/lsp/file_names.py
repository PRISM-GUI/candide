"""The name of a file as a language server has it: from the address it is told. Pure."""

from pygls.uris import from_fs_path, to_fs_path


def as_a_server_names(path: str) -> str:
    """On Windows the drive of an address is `c:`, whatever the case of the path's: clangd compares names letter by letter."""
    return to_fs_path(from_fs_path(path) or "") or path
