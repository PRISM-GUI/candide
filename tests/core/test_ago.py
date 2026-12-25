import pytest

from candide.core.ago import ago

DAY = 86400


@pytest.mark.parametrize(
    "passed, said",
    [(-5, "just now"), (59, "just now"), (60, "1 minute ago"), (7200, "2 hours ago"), (DAY, "1 day ago"), (21 * DAY, "3 weeks ago"), (70 * DAY, "2 months ago"), (800 * DAY, "2 years ago")],
)
def test_ago(passed, said):
    assert ago(1_000_000_000 - passed, 1_000_000_000) == said
