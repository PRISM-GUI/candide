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


def test_a_file_that_makes_no_sense_is_dropped(tmp_path):
    (tmp_path / "known.json").write_text('{"claude": 3}')
    assert KnownOptions(tmp_path / "known.json").of("claude") == ()
