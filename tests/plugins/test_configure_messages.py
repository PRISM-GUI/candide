"""Errors of a build that cannot be set up, as Meson 1.11 and CMake 4.3 really say them."""

import pytest

from candide.core.ansi import strip_ansi
from candide.plugins.configure_messages import another_failed, configure_errors, configure_warnings, first_reason, says_where, with_the_error, with_the_log

MODULE = """\
CMake Error at /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:290 (message):
  Could NOT find ZLIB: Found unsuitable version "1.3.1", but required is at
  least "99" (found /usr/lib64/libz.so, )
Call Stack (most recent call first):
  /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:652 (_FPHSA_FAILURE_MESSAGE)
  /usr/share/cmake/Modules/FindZLIB.cmake:242 (find_package_handle_standard_args)
  CMakeLists.txt:3 (find_package)


-- Configuring incomplete, errors occurred!"""
PACKAGE = """\
\x1b[31mCMake Error at sub/CMakeLists.txt:5 (find_package):
  By not providing "FindNope.cmake" in CMAKE_MODULE_PATH this project has
  asked CMake to find a package configuration file provided by "Nope", but
  CMake did not find one.

  Could not find a package configuration file provided by "Nope" with any of
  the following names:

    Nope.cps

\x1b[0m
-- Configuring incomplete, errors occurred!"""
PARSE = """\
CMake Error at CMakeLists.txt:2:
  Parse error.  Function missing ending ")".  End of file reached.

"""


def _said(root, text, folder="b", source="."):
    facts = configure_errors(text.splitlines(), root, root / folder, root / source)
    return [(fact.location.path, fact.location.range.start.line + 1, fact.location.range.start.character, fact.message) for fact in facts]


def _files(root, *paths):
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).touch()


def test_meson_from_where_it_runs_and_from_the_build_folder(tmp_path):
    _files(tmp_path, "meson.build", "sub/meson.build")
    assert _said(tmp_path, 'sub/meson.build:1:4: ERROR: Dependency "nothere" not found (tried pkg-config and cmake)') == [
        ("sub/meson.build", 1, 4, 'Dependency "nothere" not found (tried pkg-config and cmake)')
    ]
    assert _said(tmp_path, '../meson.build:2:0: ERROR: Unknown function "foo".\n../meson.build:2:0: ERROR: Unknown function "foo".') == [
        ("meson.build", 2, 0, 'Unknown function "foo".')
    ]


def test_cmake_at_the_line_of_the_project_that_asked(tmp_path):
    _files(tmp_path, "pc/CMakeLists.txt", "pc/sub/CMakeLists.txt")
    assert _said(tmp_path, MODULE, source="pc") == [
        ("pc/CMakeLists.txt", 3, 0, 'Could NOT find ZLIB: Found unsuitable version "1.3.1", but required is at least "99" (found /usr/lib64/libz.so, )')
    ]
    ((path, line, _column, said),) = _said(tmp_path, PACKAGE, source="pc")
    assert (path, line) == ("pc/sub/CMakeLists.txt", 5) and said.endswith('provided by "Nope", but CMake did not find one.')
    assert _said(tmp_path, PARSE, source="pc") == [("pc/CMakeLists.txt", 2, 0, 'Parse error.  Function missing ending ")".  End of file reached.')]
    assert len(_said(tmp_path, f"{MODULE}\n{PARSE}", source="pc")) == 2


def test_nothing_at_a_file_that_is_not_the_projects(tmp_path):
    _files(tmp_path, "subprojects/s/meson.build")
    said = 'subprojects/s/meson.build:2:0: ERROR: no\n//server/share/meson.build:1:0: ERROR: no\n../../meson.build:1:0: ERROR: no\nmeson.build:1:0: ERROR: no'
    assert _said(tmp_path, said) == _said(tmp_path, MODULE) == []
    assert says_where(PACKAGE.splitlines()) and says_where(said.splitlines()) and not says_where(["CMake Error: CMAKE_C_COMPILER not set"])


LINKS = """\
CMake Error at cmake/Api.cmake:322 (target_link_libraries):
  Target "Insight" links to:

    Qt6::QmlPrivate

  but the target was not found.  Possible reasons include:

    * There is a typo in the target name.

Call Stack (most recent call first):
  cmake/Api.cmake:500 (add_depends)
  src/insight/CMakeLists.txt:1 (add_plugin)


-- Generating done (4.0s)"""
REASON = """\
CMake Error at cmake/deps.cmake:7 (find_package):
  Found package configuration file:

    /opt/Qt/lib/cmake/Qt6/Qt6Config.cmake

  but it set Qt6_FOUND to FALSE so package "Qt6" is considered to be NOT
  FOUND.  Reason given by package:

  Failed to find required Qt component "Core5Compat".

  Expected Config file at

Call Stack (most recent call first):
  CMakeLists.txt:3 (include)

"""


def test_what_a_function_of_the_project_was_given_is_told_where_it_is_called(tmp_path):
    _files(tmp_path, "cmake/Api.cmake", "cmake/deps.cmake", "src/insight/CMakeLists.txt", "CMakeLists.txt")
    assert _said(tmp_path, LINKS) == [("src/insight/CMakeLists.txt", 1, 0, 'Target "Insight" links to: Qt6::QmlPrivate but the target was not found.')]
    ((path, line, _column, said),) = _said(tmp_path, REASON)
    assert (path, line) == ("cmake/deps.cmake", 7) and said.endswith('Reason given by package: Failed to find required Qt component "Core5Compat".')
    own_mistake = LINKS.replace("(target_link_libraries)", "(set_target_properties)")
    assert _said(tmp_path, own_mistake)[0][:2] == ("cmake/Api.cmake", 322)


ZEPHYR_GAVE_UP = """\
error: Aborting due to Kconfig warnings

Parsing /home/me/zephyr/Kconfig
Loaded configuration '/home/me/zephyr/boards/st/nucleo_f446re/nucleo_f446re_defconfig'
Merged configuration '{root}/prj.conf'
CMake Error at /home/me/zephyr/cmake/modules/kconfig.cmake:496 (message):
  command failed with return code: 1
Call Stack (most recent call first):
  /home/me/zephyr/share/zephyr-package/cmake/ZephyrConfig.cmake:83 (include_boilerplate)
  CMakeLists.txt:4 (find_package)
"""
ZEPHYR_TREE = """\
-- Found devicetree overlay: {root}/boards/nucleo_f446re.overlay
devicetree error: {said}
CMake Error at /home/me/zephyr/cmake/modules/dts.cmake:333 (execute_process):
  execute_process failed command indexes:

    1: "Child return code: 1"

Call Stack (most recent call first):
  CMakeLists.txt:4 (find_package)
"""


def _application(root):
    (root / "boards").mkdir()
    (root / "CMakeLists.txt").write_text("\n" * 5)
    (root / "prj.conf").write_text("CONFIG_GPIO=y\nCONFIG_GPIOO=y\nCONFIG_MAIN_STACK_SIZE=1024\nCONFIG_MAIN_STACK_SIZE=abc\n")
    (root / "boards" / "nucleo_f446re.overlay").write_text("/ {\n\taliases {\n\t\tled9 = &no_such;\n\t};\n};\n&usart2 { my-speed = <3>; };\n")
    return root


def test_an_option_of_zephyr_that_does_not_exist_is_said_at_its_line(tmp_path):
    root = _application(tmp_path)
    said = f"{root}/prj.conf:2: warning: attempt to assign the value 'y' to the undefined symbol GPIOO\n\n" + ZEPHYR_GAVE_UP.format(root=root)
    assert _said(root, said) == [("prj.conf", 2, 0, "attempt to assign the value 'y' to the undefined symbol GPIOO")]


def test_an_option_of_zephyr_that_was_not_taken_is_said_at_the_line_that_counts(tmp_path):
    root = _application(tmp_path)
    invalid = "warning: the value 'abc' is invalid for MAIN_STACK_SIZE (defined at soc/a/Kconfig:10, kernel/Kconfig:150), which has type int -- assignment ignored"
    unmet = "warning: GPIO (defined at drivers/gpio/Kconfig:9) was assigned the value 'y' but got the value 'n'. Check these unsatisfied dependencies: X (=n)."
    assert _said(root, f"{invalid}\n\n{unmet}\n\n" + ZEPHYR_GAVE_UP.format(root=root)) == [
        ("prj.conf", 4, 0, "the value 'abc' is invalid for MAIN_STACK_SIZE, which has type int -- assignment ignored"),
        ("prj.conf", 1, 0, "GPIO was assigned the value 'y' but got the value 'n'. Check these unsatisfied dependencies: X (=n)."),
    ]


def test_an_option_that_zephyr_went_on_without_is_a_warning_at_its_line(tmp_path):
    root = _application(tmp_path)
    (root / "prj.conf").write_text("CONFIG_GPIO=y\nCONFIG_BT_PERIPHERAL=y\n")
    lines = f"""\
warning: BT_PERIPHERAL (defined at subsys/bluetooth/Kconfig:68) was assigned the value 'y' but got
the value 'n'. Check these unsatisfied dependencies: BT_HCI (=n), BT (=n). See
http://docs.zephyrproject.org/latest/kconfig.html#CONFIG_BT_PERIPHERAL and/or look up BT_PERIPHERAL
in the menuconfig/guiconfig interface.

Merged configuration '{root}/prj.conf'""".splitlines()
    (fact,) = configure_warnings(lines, root, root)
    assert (fact.location.path, fact.location.range.start.line, fact.data["severity"]) == ("prj.conf", 1, "warning")
    assert fact.message == "BT_PERIPHERAL was assigned the value 'y' but got the value 'n'. Check these unsatisfied dependencies: BT_HCI (=n), BT (=n)."
    assert configure_errors(lines, root, root / "b", root) == []


def test_a_mistake_in_the_overlay_of_the_devicetree_is_said_at_its_line(tmp_path):
    root = _application(tmp_path)
    tree = lambda said: _said(root, ZEPHYR_TREE.format(root=root, said=said))
    overlay = "boards/nucleo_f446re.overlay"
    assert tree(f"{root}/{overlay}:4 (column 2): parse error: expected ';' or ','") == [(overlay, 4, 1, "parse error: expected ';' or ','")]
    assert tree("/aliases: undefined node label 'no_such'") == [(overlay, 3, 0, "/aliases: undefined node label 'no_such'")]
    undeclared = "'my-speed' appears in /soc/serial@40004400 in /b/zephyr/zephyr.dts.pre, but is not declared in 'properties:' in /home/me/zephyr/dts/st,stm32-usart.yaml"
    assert tree(undeclared) == [(overlay, 6, 0, undeclared)]
    assert [each[:2] for each in tree("a thing of the board that no line names")] == [("CMakeLists.txt", 4)]  # what CMake says
    assert says_where(["devicetree error: x"])


def test_the_error_of_a_program_in_python_is_said_without_its_traceback():
    lines = ["CMake Error at /idf/tools/cmake/build.cmake:3 (message):", "  Traceback (most recent call last):", "", '    File "/idf/a.py", line 3, in <module>', "", "  idf.errors.FatalError: no component: x", "", "Call Stack (most recent call first):"]
    assert first_reason(lines) == "idf.errors.FatalError: no component: x"


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        (["-- Looking", "\x1b[31mCMake Error at CMakeLists.txt:195 (message):", "  Failed to find a Lua", "  5.1-compatible interpreter", "", "\x1b[0m", "CMake Error at b.cmake:1 (x):", "  other"], "Failed to find a Lua 5.1-compatible interpreter"),
        (["meson.build:3:0: ERROR: Problem encountered: Needs this"], "Needs this"),
        (["CMake Error at CMakeLists.txt:302 (add_subdirectory):", "  The source directory", "", "    /home/a/third_party/benchmark", "", "  does not contain a CMakeLists.txt file.", ""],
         "The source directory /home/a/third_party/benchmark does not contain a CMakeLists.txt file."),
        (["CMake Error: The source directory does not exist"], "The source directory does not exist"),
        (["CMake Warning at a.cmake:1 (message):", "  careful"], ""),
        ([], ""),
    ],
)
def test_the_first_reason_is_said_in_the_tools_own_words(lines, reason):
    assert first_reason(lines) == reason


LOG = """\
Running command: /usr/bin/python3 -c "import one"
--- stdout ---
--- stderr ---
not this one

Running command: /usr/bin/python3 ci/cache.py a+.cpp
b.cpp
--- stdout ---

--- stderr ---
Traceback (most recent call last):
    from typeguard import typechecked
\x1b[1;35mModuleNotFoundError\x1b[0m: \x1b[35mNo module named 'typeguard'\x1b[0m


meson.build:67:2: ERROR: Command `/usr/bin/python3 ci/cache.py a+.cpp
b.cpp` failed with status 1.
"""
SEE = "A full log can be found at /p/b/meson-logs/meson-log.txt"


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r\r\n"])  # on Windows, and there what a program printed
def test_what_a_command_of_meson_printed_before_it_failed_is_shown(ending):
    shown = with_the_log(SEE, lambda: LOG.replace("\n", ending))
    assert [strip_ansi(line) for line in shown] == [
        "What the command printed:", "Traceback (most recent call last):", "    from typeguard import typechecked", "ModuleNotFoundError: No module named 'typeguard'", "", SEE,
    ]
    said = ["meson.build:67:2: ERROR: Command `/usr/bin/python3 ci/cache.py a+.cpp", "b.cpp` failed with status 1.", "", *shown]
    assert first_reason(said) == "a command of meson.build failed: ModuleNotFoundError: No module named 'typeguard'"


@pytest.mark.parametrize("log", [
    "", "meson.build:1:2: ERROR: Unknown function", LOG.replace("Traceback", "\nRunning command: x\nTraceback"),
    "--- stderr ---\n\nmeson.build:1:2: ERROR: Command `x` failed with status 1.\n", "\n--- stderr ---\n\n\nmeson.build:1:2: ERROR: Command `x` failed with status 1.\n",
])
def test_nothing_is_added_when_the_log_does_not_tell(log):
    assert with_the_log(SEE, lambda: log) == [SEE] and with_the_log("a", lambda: LOG) == ["a"]


OF_ANOTHER = """[5/8] Performing configure step for 'glut'
FAILED: [code=1] glut-prefix/src/glut-stamp/glut-configure
cd /b/glut-build && /usr/bin/cmake -GNinja -S {source} -B /b/glut-build && /usr/bin/cmake -E touch /b/glut-configure
-- The C compiler identification is GNU 16.2.1
CMake Error at CMakeLists.txt:4 (message):
  Failed to find the glu.h header file.


-- Configuring incomplete, errors occurred!
ninja: build stopped: subcommand failed."""


def test_the_error_of_a_project_that_the_build_sets_up_is_at_that_projects_line(tmp_path):
    _files(tmp_path, "CMakeLists.txt", "ext/CMakeLists.txt")
    assert _said(tmp_path, OF_ANOTHER.format(source=tmp_path / "ext")) == [("ext/CMakeLists.txt", 4, 0, "Failed to find the glu.h header file.")]
    assert _said(tmp_path, OF_ANOTHER.format(source="/elsewhere/glut")) == []
    assert _said(tmp_path, OF_ANOTHER.replace(" -S {source}", "")) == []  # make does not show the command
    assert another_failed(OF_ANOTHER.splitlines()) == "glut, which the build sets up itself: Failed to find the glu.h header file."
    assert another_failed(["[1/2] Re-running CMake...", *OF_ANOTHER.splitlines()[4:]]) == another_failed(["Performing configure step for 'a'", "a.c:1:1: error: no"]) == ""


UNHANDLED = "ERROR: Unhandled python OSError. This is probably not a Meson bug, but an issue with your build environment."


def test_an_error_of_python_in_meson_is_said_with_what_it_was():
    info = {"error": True, "error_list": ["[Errno 2] No such file or directory: '/usr/bin/python'"]}
    said = with_the_error(UNHANDLED, lambda: info)

    assert said == [UNHANDLED, "What stopped Meson: No such file or directory: '/usr/bin/python'"]
    assert first_reason(said) == "No such file or directory: '/usr/bin/python'"


@pytest.mark.parametrize("info", [None, [], {}, {"error_list": "x"}, {"error_list": [1, None]}, {"error_list": [""]}])
def test_a_file_of_meson_that_does_not_say_it_adds_nothing(info):
    assert with_the_error(UNHANDLED, lambda: info) == [UNHANDLED]
    assert with_the_error("ERROR: other", lambda: info) == ["ERROR: other"]
