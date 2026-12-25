import json

from candide.plugins.github_model import Draft
from candide.plugins.review_kept import Kept, KeptReviews

DRAFT = Draft("a.txt", "RIGHT", 3, "Nice")


def test_two_windows_that_save_at_the_same_instant_keep_both(tmp_path):
    one, other = KeptReviews(tmp_path), KeptReviews(tmp_path)
    inside = lambda: other.write("a/b#2", "h", Kept(drafts=[DRAFT]))

    class Late(dict):
        def items(self):  # while the first is being written
            inside()
            return super().items()

    one.write("a/b#1", "h", Kept(drafts=[DRAFT], typed=Late()))
    assert one.read("a/b#1").drafts == one.read("a/b#2").drafts == [DRAFT]


def test_what_was_kept_in_one_file_is_found_again(tmp_path):
    old = {"a/b#1": {"head": "h1", "drafts": [{"path": "a.txt", "side": "RIGHT", "line": 3, "body": "Nice"}], "seen": {"x": "1"}}, "no": 3}
    (tmp_path / "review_drafts.json").write_text(json.dumps(old))
    kept = KeptReviews(tmp_path)
    assert kept.read("a/b#1") == Kept("h1", [DRAFT], {"x": "1"})
    kept.write("a/b#1", "h1", Kept())
    assert KeptReviews(tmp_path).read("a/b#1") == Kept() and not list(tmp_path.glob("review_drafts.json*"))


def test_reviews_that_are_gone_are_forgotten(tmp_path):
    kept = KeptReviews(tmp_path)
    for key in ("a", "b"):
        kept.write(key, "h", Kept(seen={"x": "1"}))
    kept.forget(lambda key: key == "a")
    assert kept.read("a") == Kept() and kept.read("b").seen == {"x": "1"}
