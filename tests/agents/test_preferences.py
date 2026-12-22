from candide.agents.preferences import Preferences


def test_the_model_and_effort_are_kept_for_each_agent(tmp_path):
    file = tmp_path / "settings" / "agent-options.json"
    Preferences(file).picked("claude", "model", "opus")
    Preferences(file).picked("claude", "thought_level", "high")
    Preferences(file).picked("vibe", "model", "devstral")
    assert Preferences(file).of("claude") == {"model": "opus", "thought_level": "high"}
    assert Preferences(file).of("vibe") == {"model": "devstral"} and Preferences(file).of("other") == {}


def test_what_an_agent_may_do_alone_is_never_kept(tmp_path):
    file = tmp_path / "agent-options.json"
    Preferences(file).picked("claude", "mode", "bypassPermissions")
    assert not file.exists()


def test_a_broken_file_is_no_preference(tmp_path):
    file = tmp_path / "agent-options.json"
    for text in ("{", "[1]", '{"claude": 3}'):
        file.write_text(text)
        assert Preferences(file).of("claude") == {}
