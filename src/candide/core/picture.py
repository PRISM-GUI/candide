"""A picture a command answers with: an agent sees it, instead of reading its bytes."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Picture:
    png: bytes  # a PNG file

    def __str__(self) -> str:
        return f"a picture ({len(self.png) // 1024 + 1} kB)"
