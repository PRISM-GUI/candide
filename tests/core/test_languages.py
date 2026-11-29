from candide.core.languages import Languages


def test_python_files_map_to_python():
    languages = Languages.load_builtin()

    assert languages.for_path("a.py").name == "python"
    assert languages.for_path("src/b.pyi").name == "python"


def test_unknown_files_map_to_none():
    assert Languages.load_builtin().for_path("a.rs") is None
