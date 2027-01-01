"""Files and pictures of a prompt, handed to another process."""

import json

from candide.agents.attachments import Attached, handed, images_of, paths_of, taken_in
from candide.agents.events import PromptImage, WentWith


def test_a_file_goes_as_its_path_and_a_pasted_picture_as_itself(tmp_path):
    picture = tmp_path / "shot.png"
    picture.write_bytes(b"one")
    given = [
        Attached("notes.txt", path=tmp_path / "notes.txt"),
        Attached("Picture 1", PromptImage("image/png", b"two")),
        Attached("shot.png", PromptImage("image/png", b"one"), picture),
    ]
    said = json.loads(json.dumps(handed(given)))
    assert "data" not in said[2]  # read there
    assert handed([Attached("shot.png", path=picture)]) == [said[2]]  # as the next window knows it
    got = taken_in(said)
    assert got == given
    assert paths_of(got) == [(tmp_path / "notes.txt", "")] and [each.data for each in images_of(got)] == [b"two", b"one"]
    assert given[0].told == WentWith("notes.txt", str(tmp_path / "notes.txt")) and given[1].told == WentWith("Picture 1")


def test_a_picture_goes_as_its_path_to_an_agent_that_takes_none_or_when_it_cannot_be_read(tmp_path):
    there, gone = tmp_path / "there.png", tmp_path / "gone.png"
    there.write_bytes(b"one")
    said = handed([Attached(path.name, PromptImage("image/png", b"one"), path) for path in (there, gone)])
    assert [each.path for each in taken_in(said, takes_images=False) if each.image is None] == [there, gone]
    assert [each.image is None for each in taken_in(said)] == [False, True]
