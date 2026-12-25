from candide.agents.events import Option, OptionValue
from candide.agents.known_options import KnownOptions

MODEL = Option("m", "Model", "model", "opus", (OptionValue("opus", "Opus"), OptionValue("haiku", "Haiku")))
MODE = Option("mode", "Mode", "mode", "ask", (OptionValue("ask", "Ask"), OptionValue("yolo", "Allow all")))


def test_the_model_an_agent_offered_is_known_the_next_time_but_not_its_mode(tmp_path):
    known = KnownOptions(tmp_path / "known.json")
    known.heard("claude", (MODEL, MODE))
    known.heard("claude", ())  # it ended
    assert known.choose("claude", "m", "haiku") == "model"
    (model,) = KnownOptions(tmp_path / "known.json").of("claude")
    assert model.value == "haiku" and model.values == MODEL.values
    assert known.of("vibe") == ()


def test_what_any_session_was_offered_holds_until_it_was_heard_here(tmp_path):
    shared = tmp_path / "shared" / "offers.json"
    known = KnownOptions(tmp_path / "known.json", before=KnownOptions(shared))
    assert known.of("claude") == ()
    KnownOptions(shared).heard("claude", (MODEL, MODE))  # another window, since
    KnownOptions(shared).heard("vibe", (MODEL,))
    assert known.of("claude") == (MODEL,) == known.of("vibe")
    known.choose("claude", "m", "haiku")
    assert known.of("claude")[0].value == "haiku" and KnownOptions(shared).of("claude") == (MODEL,)


def test_a_file_that_makes_no_sense_is_dropped(tmp_path):
    (tmp_path / "known.json").write_text('{"claude": 3}')
    assert KnownOptions(tmp_path / "known.json").of("claude") == ()
