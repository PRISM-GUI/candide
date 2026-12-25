from candide.core.location import Location, Position, Range


def contains(r: Range, p: Position) -> bool:
    return (
        (r.start.line, r.start.character)
        <= (p.line, p.character)
        <= (
            r.end.line,
            r.end.character,
        )
    )


def _holds(location: Location, caret: Location) -> bool:
    return location.path == caret.path and contains(location.range, caret.range.start)


def _first_not_holding(locations: list[Location], caret: Location) -> Location | None:
    for location in locations:
        if not _holds(location, caret):
            return location
    return None


def toggle_target(
    caret: Location,
    definitions: list[Location],
    declarations: list[Location],
) -> Location | None:
    if any(_holds(d, caret) for d in definitions):
        return _first_not_holding(declarations, caret)
    target = _first_not_holding(definitions, caret)
    if target is not None:
        return target
    return _first_not_holding(declarations, caret)


class History:
    """Where the user jumped from, for Back and Forward. Bounded: the oldest entries drop."""

    def __init__(self, limit: int = 50):
        self._limit = limit
        self._back: list[Location] = []
        self._forward: list[Location] = []

    def jumped(self, origin: Location) -> None:
        self._back.append(origin)
        if len(self._back) > self._limit:
            del self._back[: len(self._back) - self._limit]
        self._forward.clear()

    def back(self, current: Location | None) -> Location | None:
        """`current` is None on a page without a caret: Forward does not lead there."""
        if not self._back:
            return None
        if current is not None:
            self._forward.append(current)
        return self._back.pop()

    def forward(self, current: Location | None) -> Location | None:
        if not self._forward:
            return None
        if current is not None:
            self._back.append(current)
        return self._forward.pop()

    @property
    def can_back(self) -> bool:
        return bool(self._back)

    @property
    def can_forward(self) -> bool:
        return bool(self._forward)
