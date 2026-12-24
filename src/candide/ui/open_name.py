from dataclasses import dataclass


@dataclass
class OpenName:
    """The name an open file has now: its document outlives a new one."""

    path: str
