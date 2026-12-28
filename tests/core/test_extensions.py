import pytest

from candide.core import extensions
from candide.core.languages import Languages


@pytest.fixture
def own(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path))

    def write(kind, name, text):
        (tmp_path / kind).mkdir(parents=True, exist_ok=True)
        (tmp_path / kind / f"{name}.toml").write_text(text, encoding="utf-8")

    return write


def test_a_language_of_the_user_is_one_like_ours(own):
    own("languages", "zig", 'patterns = ["*.zig"]\nrun = ["zig", "run", "{path}"]\n[[servers]]\nname = "zls"\ncommand = ["zls"]\n')
    languages = Languages.load_builtin()
    zig = languages.for_path("src/main.zig")
    assert (zig.name, zig.display_name, zig.run) == ("zig", "Zig", ["zig", "run", "{path}"])
    assert zig.servers[0].trusted_only  # nobody checked what it does in a folder that is not trusted
    assert languages.for_path("a.py").name == "python" and languages.wrong == []


def test_one_of_the_user_takes_the_place_of_ours(own):
    own("languages", "yaml", 'patterns = ["*.yaml", "*.eyaml"]\n')
    languages = Languages.load_builtin()
    assert [language.name for language in languages.all()].count("yaml") == 1
    assert languages.for_path("a.eyaml").name == "yaml" and languages.for_path("a.yaml").servers == []


@pytest.mark.parametrize("text, why", [("patterns = [", ""), ('pattern = ["*.x"]', "pattern"), ("", "patterns")])
def test_a_file_that_cannot_be_used_is_named_and_the_others_stay(own, text, why):
    own("languages", "mine", text)
    languages = Languages.load_builtin()
    ((file, said),) = languages.wrong
    assert file == "languages/mine.toml" and why in said and "\n" not in said
    assert languages.for_path("a.py").name == "python"


def test_boards_too(own):
    from candide.plugins import mcu_boards

    text = extensions.files_of("boards/mcu")["pico"].read_text(encoding="utf-8")
    own("boards/mcu", "mine", text.replace("title =", "title = \"Mine\" #", 1))
    assert mcu_boards.read_board("mine").title == "Mine" and "pico" in mcu_boards.names()
