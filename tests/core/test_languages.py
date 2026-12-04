from candide.core.languages import Languages


def test_python_files_map_to_python():
    languages = Languages.load_builtin()

    assert languages.for_path("a.py").name == "python"
    assert languages.for_path("src/b.pyi").name == "python"


def test_unknown_files_map_to_none():
    assert Languages.load_builtin().for_path("a.rs") is None


def test_python_lists_its_servers_and_the_first_is_the_default():
    python = Languages.load_builtin().get("python")

    assert [server.name for server in python.servers] == [
        "basedpyright",
        "ty",
        "pyright",
        "pylsp",
    ]


def test_the_display_name_is_the_files_or_the_capitalised_name():
    languages = Languages.load_builtin()

    assert languages.get("python").display_name == "Python"
    assert languages.get("cpp").display_name == "C++"


def test_cpp_is_served_by_clangd_only():
    cpp = Languages.load_builtin().get("cpp")

    assert [server.name for server in cpp.servers] == ["clangd"]


def test_python_has_a_run_command_and_cpp_has_none():
    languages = Languages.load_builtin()

    assert languages.get("python").run == ["{python}", "-u", "{path}"]
    assert languages.get("cpp").run == []
