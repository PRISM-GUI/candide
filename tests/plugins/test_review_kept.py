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


OTHER = Draft("b.txt", "RIGHT", 7, "Look here")


def _two_windows(tmp_path, kept):
    KeptReviews(tmp_path).write("a", "h", kept)
    one, other = KeptReviews(tmp_path), KeptReviews(tmp_path)
    return one, one.read("a"), other, other.read("a")


def test_a_review_open_in_two_windows_keeps_what_both_wrote(tmp_path):
    old = Draft("old.txt", "RIGHT", 1, "Old")
    one, mine, other, theirs = _two_windows(tmp_path, Kept(drafts=[old], seen={"x": "1", "y": "1"}))
    mine.drafts.append(DRAFT)
    mine.seen["z"] = "1"
    mine.typed["a", "RIGHT", 1] = "half"
    one.write("a", "h", mine)
    theirs.drafts = [OTHER]  # and the old one deleted
    del theirs.seen["y"]
    theirs.typed["a", "RIGHT", 1] = "other half"
    theirs.typed["b", "RIGHT", 1] = "more"
    now = other.write("a", "h", theirs)
    assert now == KeptReviews(tmp_path).read("a")
    assert now.drafts == [DRAFT, OTHER] and now.seen == {"x": "1", "z": "1"}
    assert now.typed == {("a", "RIGHT", 1): "other half", ("b", "RIGHT", 1): "more"}  # it holds the other text


def test_two_texts_typed_at_one_place_are_both_there(tmp_path):
    one, mine, other, theirs = _two_windows(tmp_path, Kept())
    mine.typed["a", "RIGHT", 1], theirs.typed["a", "RIGHT", 1] = "mine", "theirs"
    mine = one.write("a", "h", mine)
    theirs = other.write("a", "h", theirs)
    assert theirs.typed == {("a", "RIGHT", 1): "mine\n\ntheirs"}
    del theirs.typed["a", "RIGHT", 1]
    assert other.write("a", "h", theirs).typed == {} == one.write("a", "h", mine).typed


def test_a_draft_changed_in_two_windows_is_there_twice_and_one_sent_stays_away(tmp_path):
    one, mine, other, theirs = _two_windows(tmp_path, Kept(drafts=[DRAFT]))
    mine.drafts, theirs.drafts = [Draft("a.txt", "RIGHT", 3, "Nicer")], [Draft("a.txt", "RIGHT", 3, "Better")]
    one.write("a", "h", mine)
    assert [draft.body for draft in other.write("a", "h", theirs).drafts] == ["Nicer", "Better"]
    one, mine, other, theirs = _two_windows(tmp_path, Kept(drafts=[DRAFT]))
    mine.drafts = []
    one.write("a", "h", mine)
    assert other.write("a", "h", theirs).drafts == []


def test_a_comment_on_another_version_than_the_other_windows_waits_as_typed(tmp_path):
    one, mine, other, theirs = _two_windows(tmp_path, Kept())
    mine.drafts.append(DRAFT)
    one.write("a", "h1", mine)
    theirs.drafts.append(OTHER)
    now = other.write("a", "h2", theirs)
    assert (now.head, now.drafts, now.typed) == ("h1", [DRAFT], {("b.txt", "RIGHT", 7): "Look here"})
