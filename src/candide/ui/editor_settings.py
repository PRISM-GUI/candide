"""What the settings say of every editor: a file's, a notebook's cell."""


def follow_settings(document, settings, prose: bool) -> None:
    """`prose`: its indented lines are lists and quotes, no blocks of code."""
    document.set_close_pairs(settings.close_pairs)
    document.set_indent_guides(settings.indent_guides and not prose)
    document.set_spaces_shown(settings.spaces_shown)
