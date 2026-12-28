import pytest

from candide.core.missing_library import Missing, asked_of_pkg_config, command_for, header_of_a_library, missing_library, named_in, placed_in, program_of_a_test, wrapped_library

MESON = ["Run-time dependency fmt found: NO (tried pkg-config and cmake)", "", '\x1b[31mmeson.build:9:9: ERROR: Dependency "fmt" not found (tried pkg-config and cmake)\x1b[0m']
CMAKE = """CMake Error at CMakeLists.txt:3 (find_package):
  By not providing "FindQt6Svg.cmake" in CMAKE_MODULE_PATH this project has
  asked CMake to find a package configuration file provided by
  "Qt6Svg", but CMake did not find one.""".splitlines()
MODULE = """-- Could NOT find Doxygen (missing: DOXYGEN_EXECUTABLE)
CMake Error at /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:233 (message):
  Could NOT find HDF5 (missing: HDF5_LIBRARIES HDF5_INCLUDE_DIRS C) (found
  version "")""".splitlines()


BROWSERS = "Error: Executable doesn't exist at /home/a/.cache/ms-playwright/x\n\u2551 Please run the following command to download new browsers: \u2551\n\u2551                 \u2551\n\u2551     {}      \u2551\n\u2551 <3 Playwright Team"


@pytest.mark.parametrize(
    ("lines", "library", "manager", "command"),
    [
        (MESON, Missing("fmt", "pkgconfig"), "dnf", "sudo dnf install fmt-devel"),
        (MESON, Missing("fmt", "pkgconfig"), "apt", "sudo apt install libfmt-dev"),
        (MESON, Missing("fmt", "pkgconfig"), "winget", None),
        (["*** Error: Couldn't find a riscv64 version of GCC/binutils."], Missing("riscv64-linux-gnu-gcc", "compiler"), "dnf", "sudo dnf install /usr/bin/riscv64-linux-gnu-gcc"),
        (["*** Error: Couldn't find a riscv64 version of GCC/binutils."], Missing("riscv64-linux-gnu-gcc", "compiler"), "apt", "sudo apt install gcc-riscv64-linux-gnu"),
        (["*** Error: Couldn't find a riscv64 version of GCC/binutils."], Missing("riscv64-linux-gnu-gcc", "compiler"), "brew", "brew install riscv64-elf-gcc"),
        (["meson.build:1:0: ERROR: Unknown compiler(s): [['x86_64-linux-gnu-g++']]"], Missing("x86_64-linux-gnu-g++", "compiler"), "apt", "sudo apt install g++-x86-64-linux-gnu"),
        (["/usr/bin/env: \u2018python\u2019: No such file or directory"], Missing("python", "command"), "apt", "sudo apt install python-is-python3"),
        (["make[1]: /opt/arm/bin/arm-none-eabi-gcc: No such file or directory"], Missing("/opt/arm/bin/arm-none-eabi-gcc", "compiler"), "dnf", None),
        (["make: arm-none-eabi-gcc: No such file or directory"], Missing("arm-none-eabi-gcc", "compiler"), "dnf", "sudo dnf install arm-none-eabi-gcc-cs arm-none-eabi-gcc-cs-c++ arm-none-eabi-newlib"),
        (["What stopped Meson: No such file or directory: '/usr/bin/python'"], Missing("python", "command"), "dnf", "sudo dnf install python-unversioned-command"),
        (["flex -o a.c a.l", "make[2]: flex: No such file or directory", "make[2]: *** [Makefile:82: a.c] Error 127"], Missing("flex", "command"), "dnf", "sudo dnf install flex"),
        (["  libbpf_internal.h:20:10: fatal error: libelf.h: No such file or directory"], Missing("libelf", "header"), "dnf", "sudo dnf install elfutils-libelf-devel"),
        (['meson.build:4:9: ERROR: Dependency "libcap" not found (tried pkg-config)'], Missing("libcap", "pkgconfig"), "apt", "sudo apt install libcap-dev"),
        (["/usr/bin/ld: cannot find -lasound: No such file or directory"], Missing("asound", "library"), "pacman", "sudo pacman -S alsa-lib"),
        (["/usr/bin/ld: cannot find -lpcap: No such file or directory"], Missing("pcap", "library"), "brew", "brew install libpcap"),
        (["nasm not found or too old. Please install/update nasm or use --disable-x86asm"], Missing("nasm", "program"), "dnf", "sudo dnf install nasm"),
        (["Found no assembler", "Minimum version is nasm-2.13"], Missing("nasm", "program"), "brew", "brew install nasm"),
        (["Package libkmod was not found in the pkg-config search path."], Missing("libkmod", "pkgconfig"), "dnf", "sudo dnf install 'pkgconfig(libkmod)'"),
        (['  Could not find a package configuration file provided by "ECM" (requested'], Missing("ECM", "cmake"), "dnf", "sudo dnf install extra-cmake-modules"),
        (['  Could not find a package configuration file provided by "FFmpeg" (requested'], Missing("FFmpeg", "cmake"), "dnf", "sudo dnf install ffmpeg-free-devel"),
        (["  Failed to find the glu.h header file."], Missing("glu", "header"), "dnf", "sudo dnf install mesa-libGLU-devel"),
        (["a.c:1:10: fatal error: GL/glu.h: No such file or directory"], Missing("glu", "header"), "apt", "sudo apt install libglu1-mesa-dev"),
        (["/bin/sh: line 1: hash: latexmk: not found"], Missing("latexmk", "command"), "dnf", "sudo dnf install latexmk"),
        ([each.replace("Qt6Svg", "ament_cmake") for each in CMAKE], Missing("ament_cmake", "ros"), "dnf", None),
        ([each.replace("Qt6Svg", "std_msgs") for each in CMAKE], Missing("std_msgs", "ros"), "apt", None),
        (MESON, Missing("fmt", "pkgconfig"), None, None),
        (['  Could not find a package configuration file provided by "Zephyr" with any of'], Missing("Zephyr", "cmake"), "dnf", None),
        (CMAKE, Missing("Qt6Svg", "cmake"), "dnf", "sudo dnf install 'cmake(Qt6Svg)'"),
        (CMAKE, Missing("Qt6Svg", "cmake"), "brew", "brew install qt"),
        (MODULE, Missing("HDF5", "cmake"), "brew", "brew install hdf5"),
        (["/usr/bin/ld: cannot find -lz: No such file or directory", "collect2: error: ld returned 1 exit status"], Missing("z", "library"), "apt", "sudo apt install zlib1g-dev"),
        (["ld.lld: error: unable to find library -lboost_system"], Missing("boost_system", "library"), "dnf", "sudo dnf install boost-devel"),
        (["ld: library 'png' not found"], Missing("png", "library"), "brew", "brew install libpng"),
        (["/usr/bin/ld: cannot find -lcfitsio: No such file"], Missing("cfitsio", "library"), "dnf", "sudo dnf install /usr/lib64/libcfitsio.so"),
        (["/usr/bin/ld: cannot find -lcfitsio: No such file"], Missing("cfitsio", "library"), "apt", None),
        (["meson.build:23:44: ERROR: Fortran static library 'quadmath' not found"], Missing("quadmath", "static"), "dnf", "sudo dnf install libquadmath-static"),
        (["meson.build:23:44: ERROR: C static library 'z' not found"], Missing("z", "static"), "dnf", "sudo dnf install /usr/lib64/libz.a"),
        (["meson.build:23:44: ERROR: C static library 'z' not found"], Missing("z", "static"), "apt", "sudo apt install zlib1g-dev"),
        (["meson.build:2:1: ERROR: C++ shared library 'cfitsio' not found"], Missing("cfitsio", "library"), "dnf", "sudo dnf install /usr/lib64/libcfitsio.so"),
        (["meson.build:2:1: ERROR: C++ shared or static library 'png' not found"], Missing("png", "library"), "brew", "brew install libpng"),
        (["src/a.c:3:10: fatal error: curl/curl.h: No such file or directory"], Missing("curl", "header"), "dnf", "sudo dnf install libcurl-devel"),
        (["a.cpp:1:10: fatal error: 'Eigen/Dense' file not found"], Missing("eigen3", "header"), "apt", "sudo apt install libeigen3-dev"),
        (["Program shiboken6 found: NO", "", "a/meson.build:14:11: ERROR: Program 'shiboken6' not found or not executable"], Missing("shiboken6", "program"), "dnf", "sudo dnf install /usr/bin/shiboken6"),
        (["meson.build:4:0: ERROR: Program 'shiboken6' not found or not executable"], Missing("shiboken6", "program"), "apt", None),
        (["error[E0463]: can't find crate for `core`", "  = note: the `thumbv6m-none-eabi` target may not be installed"], Missing("thumbv6m-none-eabi", "rust target"), None, "rustup target add thumbv6m-none-eabi"),
        ([BROWSERS.format("pnpm exec playwright install")], Missing("Playwright", "browsers", ("pnpm exec playwright install",)), None, "pnpm exec playwright install"),
        ([BROWSERS.format("playwright install chromium")], Missing("Playwright", "browsers", ("playwright install chromium",)), "dnf", "playwright install chromium"),
        ([BROWSERS.format("npx playwright install; id")], Missing("Playwright", "browsers", ("npx playwright install",)), None, "npx playwright install"),
        ([BROWSERS.format("sh -c id")], None, None, None),
        (["CMake Error: The following required packages were not found:", "", "   - wayland-nothing>=0.2.7"], Missing("wayland-nothing", "pkgconfig"), "dnf", "sudo dnf install 'pkgconfig(wayland-nothing)'"),
        (["  Xinerama headers not found; install libxinerama development package"], Missing("xinerama", "pkgconfig"), "dnf", "sudo dnf install libXcursor-devel libXi-devel libXinerama-devel libXrandr-devel"),
        (["  XKB headers not found; install X11 development package"], Missing("X11", "pkgconfig"), "apt", "sudo apt install libx11-dev"),
        (["a.c:1:10: fatal error: X11/extensions/Xrandr.h: No such file or directory"], Missing("xrandr", "header"), "pacman", "sudo pacman -S libxcursor libxi libxinerama libxrandr"),
        (["  GnuTLS not found! Please install gnutls development packages or set", "  LWS_GNUTLS_LIBRARIES"], Missing("gnutls", "pkgconfig"), "apt", "sudo apt install libgnutls28-dev"),
        (["./autogen.sh: line 15: aclocal: command not found"], Missing("aclocal", "program"), "dnf", "sudo dnf install autoconf automake libtool"),
        (["autogen.sh: 3: autoreconf: not found"], Missing("autoreconf", "program"), "apt", "sudo apt install autoconf automake libtool"),
        (["Can't exec \"libtoolize\": No such file or directory at /usr/bin/autoreconf line 1"], Missing("libtoolize", "program"), "brew", "brew install autoconf automake libtool"),
        (["configure: error: Package requirements (libevent >= 2) were not met:", "", "No package 'libevent' found"], Missing("libevent", "pkgconfig"), "dnf", "sudo dnf install libevent-devel"),
        (["--   No package 'optional' found", "ld: failed"], None, "dnf", None),
        (["[err] /home/a/.cache/ms-playwright/chromium-1/chrome: error while loading shared libraries: libatk-1.0.so.0: cannot open"], Missing("Playwright", "browsers"), "apt", "npx playwright install-deps"),
        (["./app: error while loading shared libraries: libmine.so.1: cannot open"], None, "dnf", None),
        (["Error: Command failed: openssl req -x509", "/bin/sh: line 1: openssl: command not found"], Missing("openssl", "command"), "dnf", "sudo dnf install openssl"),
        (["/usr/bin/ld.bfd: cannot find -lstdc++: No such file or directory"], Missing("stdc++", "static"), "dnf", "sudo dnf install libstdc++-static"),
        (["/usr/bin/ld: cannot find /usr/lib64/libasan.so.8.0.0: No such file or directory"], Missing("libasan.so.8.0.0", "runtime"), "dnf", "sudo dnf install /usr/lib64/libasan.so.8.0.0"),
        (["error: command 'swig' failed: No such file or directory"], Missing("swig", "command"), "dnf", "sudo dnf install swig"),
        (["error: command 'x86_64-linux-gnu-gcc' failed: No such file or directory"], Missing("x86_64-linux-gnu-gcc", "command"), "apt", "sudo apt install build-essential"),
        (["         Package 'pangocairo' was not found", "Traceback (most recent call last):"], Missing("pangocairo", "pkgconfig"), "dnf", "sudo dnf install pango-devel"),
        (["  = note: mold: fatal: library not found: pq", "collect2: error: ld returned 1 exit status"], Missing("pq", "library"), "dnf", "sudo dnf install /usr/lib64/libpq.so"),
        (["meson.build:17:3: ERROR: C header 'acme/thing.h' not found"], Missing("acme/thing.h", "include"), "dnf", "sudo dnf install /usr/include/acme/thing.h"),
        (["meson.build:17:3: ERROR: C header 'acme/thing.h' not found"], Missing("acme/thing.h", "include"), "apt", None),
        (["meson.build:7:3: ERROR: C++ header 'openssl/err.h' not found"], Missing("openssl", "header"), "apt", "sudo apt install libssl-dev"),
        (["meson.build:1:0: ERROR: Unknown compiler(s): [['cython'], ['cython3']]"], Missing("cython", "program"), "dnf", "sudo dnf install /usr/bin/cython"),
        (["  The system library `tss2-sys` required by crate `tss-esapi-sys` was not found."], Missing("tss2-sys", "pkgconfig"), "dnf", "sudo dnf install 'pkgconfig(tss2-sys)'"),
        (["meson.build:1:0: ERROR: Could not execute Vala compiler: valac"], Missing("valac", "command"), "dnf", "sudo dnf install vala"),
        (["/bin/sh: 1: dtc: not found"], Missing("dtc", "command"), "apt", "sudo apt install device-tree-compiler"),
        (["sh: xxd: command not found"], Missing("xxd", "command"), "brew", None),
        (["sh: line 1: vitest: command not found", "sh: line 1: jq: command not found"], Missing("jq", "command"), "pacman", "sudo pacman -S jq"),
        (['Failed at builder: "Could not find `protoc`. If `protoc` is installed, try setting the `PROTOC`'], Missing("protoc", "command"), "dnf", "sudo dnf install protobuf-compiler"),
        (["  Unable to find libclang: \"couldn't find any valid shared libraries matching: ['libclang.so']\""], Missing("libclang", "command"), "apt", "sudo apt install libclang-dev"),
        (["  failed to execute command: No such file or directory (os error 2)", "  is `cmake` not installed?"], Missing("cmake", "command"), "pacman", "sudo pacman -S cmake"),
        (["error: linker `flip-link` not found"], Missing("flip-link", "program"), None, "cargo install --locked flip-link"),
        (["error: linker `cc` not found"], Missing("cc", "compiler"), "apt", "sudo apt install gcc"),
        (["error: linker `arm-none-eabi-gcc` not found"], Missing("arm-none-eabi-gcc", "compiler"), "brew", "brew install --cask gcc-arm-embedded"),
        (["error: could not execute process `probe-rs run --chip RP2040 target/thumbv6m-none-eabi/debug/app` (never executed)"], Missing("probe-rs", "program"), "apt", "cargo install --locked probe-rs-tools"),
        (["meson.build:4:0: ERROR: Program 'swig' not found or not executable"], Missing("swig", "program"), "brew", "brew install swig"),
        (["CMake Error at CMakeLists.txt:5 (find_program):", "  Could not find FLEX using the following names: flex, flex++"], Missing("flex", "program"), "apt", "sudo apt install flex"),
        (["meson.build:4:0: ERROR: Program 'tools/gen.py' not found or not executable"], None, "dnf", None),
        (["meson.build:1:0: ERROR: Unknown compiler(s): [['/opt/rtems/bin/sparc-rtems-gcc']]"], Missing("/opt/rtems/bin/sparc-rtems-gcc", "compiler"), "dnf", None),
        (["meson.build:1:0: ERROR: Unknown compiler(s): [['arm-none-eabi-g++']]"], Missing("arm-none-eabi-g++", "compiler"), "brew", "brew install --cask gcc-arm-embedded"),
        (["meson.build:1:0: ERROR: Unknown compiler(s): [['x; true']]"], Missing("x; true", "compiler"), "dnf", None),
        (["meson.build:1:0: ERROR: Unknown compiler(s): [['cc'], ['gcc'], ['clang']]"], None, "dnf", None),
        (["  The CMAKE_C_COMPILER:", "", "    aarch64-linux-gnu-gcc", "", "  is not a full path and was not found in the PATH."], Missing("aarch64-linux-gnu-gcc", "compiler"), "dnf", "sudo dnf install /usr/bin/aarch64-linux-gnu-gcc"),
        (["  The CMAKE_CXX_COMPILER:", "", "    /opt/my tools/x-g++", "", "  is not a full path to an existing compiler tool."], Missing("/opt/my tools/x-g++", "compiler"), "dnf", None),
        (["The following required packages were not found:", "", "   - gtk4", ""], Missing("gtk4", "pkgconfig"), "pacman", "sudo pacman -S gtk4"),
    ],
)
def test_the_library_a_build_lacks_and_how_to_get_it(lines, library, manager, command):
    assert missing_library(lines) == library
    assert (library and command_for(library, manager)) == command


@pytest.mark.parametrize(
    ("manager", "command"),
    [
        ("dnf", "sudo dnf install qt6-qtbase-devel 'cmake(Qt6Svg)' 'cmake(Qt6Quick)' 'cmake(Qt6Qml)'"),
        ("apt", "sudo apt install qt6-base-dev qt6-svg-dev qt6-declarative-dev"),
        ("brew", "brew install qt"),
    ],
)
def test_the_parts_of_qt_that_have_packages_of_their_own_come_with_it(manager, command):
    library = missing_library([
        "Run-time dependency qt6 (modules: Core, Svg, Quick, Qml) found: NO  (tried pkg-config and config-tool)",
        'meson.build:9:9: ERROR: Dependency "qt6" not found (tried pkg-config and config-tool)',
    ])
    assert command_for(library, manager) == command


@pytest.mark.parametrize(("said", "library", "command"), [
    ("Error: pg_config executable not found.", "libpq", "sudo apt install libpq-dev"),
    ("Exception: Can not find valid pkg-config name.", "mysqlclient", "sudo apt install default-libmysqlclient-dev pkg-config"),
    ("Error: Please make sure the libxml2 and libxslt development packages are installed.", "libxslt", "sudo apt install libxml2-dev libxslt1-dev"),
    ("The headers or library files could not be found for jpeg,\na required dependency", "libjpeg", "sudo apt install libjpeg-dev"),
    ("Modules/common.h:15:10: fatal error: lber.h: No such file or directory", "openldap", "sudo apt install libldap-dev libsasl2-dev"),
    ("error: command 'gcc' failed: No such file or directory", "gcc", "sudo apt install gcc"),
    ("error: command '/usr/bin/x86_64-linux-gnu-g++' failed: No such file or directory", "gcc-c++", "sudo apt install g++"),
    ("/bin/sh: line 1: krb5-config: command not found", "krb5", "sudo apt install libkrb5-dev"),
    ("__main__.ConfigurationError: Could not run curl-config: [Errno 2] No such file or directory: 'curl-config'", "curl", "sudo apt install libcurl4-openssl-dev"),
    ("FileNotFoundError: [Errno 2] No such file or directory: 'gdal-config'", "gdal", "sudo apt install libgdal-dev"),
    ("cccolutils.c:18:10: fatal error: krb5.h: No such file or directory", "krb5", "sudo apt install libkrb5-dev"),
    ("hint: This error likely indicates that you need to install a library that provides `a/odd.h` for `odd@1.5`", "a/odd.h", None),
    ("error: command 'gcc' failed with exit code 1", None, None),
    ("error: [Errno 2] No such file or directory: 'data.json'", None, None),
])
def test_the_library_that_a_package_of_python_is_compiled_with(said, library, command):
    found = wrapped_library([f"         {line}" for line in said.splitlines()])
    assert (found and found.name) == library and (found and command_for(found, "apt")) == command


@pytest.mark.parametrize("name", ["x; rm -rf ~", "$(id)", "a b", "-y", "x'"])
def test_a_name_that_a_shell_would_read_is_not_offered(name):
    assert missing_library([f'ERROR: Dependency "{name}" not found']) is None


def test_a_header_of_the_project_is_no_library():
    assert missing_library(["src/a.c:3:10: fatal error: config.h: No such file or directory"]) is None


@pytest.mark.parametrize("name", ["-lx; true", "$(id)"])
def test_nothing_of_a_linkers_line_reaches_a_shell(name):
    library = missing_library([f"ld: cannot find -l{name}: No such file"])
    assert library is None or command_for(library, "dnf") in (None, "sudo dnf install /usr/lib64/libx.so")


def test_a_build_that_fails_otherwise_lacks_no_library():
    assert missing_library(["a.cpp:3: error: expected ;", "-- Could NOT find Doxygen (missing: DOXYGEN_EXECUTABLE)"]) is None


def test_the_file_that_names_a_compiler_that_is_not_there():
    files = {"cross/sparc.ini": "prefix = 'sparc-rtems'\nc = prefix + '-gcc'", "a b.cmake": "set(CMAKE_C_COMPILER /opt/x-gcc)", "other.ini": "[binaries]"}
    assert named_in("meson setup b --cross-file=other.ini --cross-file=cross/sparc.ini", "/opt/bin/sparc-rtems-gcc", files.get) == "cross/sparc.ini"
    assert named_in("cmake -S . '-DCMAKE_TOOLCHAIN_FILE=a b.cmake'", "/opt/x-gcc", files.get) == "a b.cmake"
    assert named_in("meson setup b --cross-file=gone.ini", "x-gcc", files.get) == "" and named_in("meson setup b", "gcc", files.get) == ""


_QT = """CMake Error at CMakeLists.txt:3 (find_package):
  but it set Qt6_FOUND to FALSE so package "Qt6" is considered to be NOT
  FOUND.  Reason given by package:

  Failed to find required Qt component "Core5Compat".

  Expected Config file at
  "{}/cmake/Qt6Core5Compat/Qt6Core5CompatConfig.cmake"
  does NOT exist
"""


@pytest.mark.parametrize(("manager", "command"), [
    ("dnf", "'cmake(Qt6Core5Compat)'"), ("apt", "qt6-5compat-dev"), ("pacman", "qt6-5compat"), ("brew", "qt"),
])
def test_the_part_of_qt_that_is_not_there_comes_from_its_package(manager, command):
    library = missing_library(_QT.format("/usr/lib/x86_64-linux-gnu").splitlines())
    assert library.name == "Qt6Core5Compat" and command_for(library, manager).endswith(f" {command}")


def test_no_package_adds_a_part_to_the_qt_of_its_own_installer():
    library = missing_library(_QT.format("/home/me/Qt/6.12.0/gcc_64/lib").splitlines())
    assert library.lacking_in == "/home/me/Qt/6.12.0/gcc_64" and command_for(library, "dnf") is None


def test_a_program_that_goes_by_several_names_is_offered_by_the_first():
    library = missing_library(["meson.build:6:6: ERROR: Program 'moc-qt5 moc' not found or not executable"])
    assert library == Missing("moc-qt5", "program") and command_for(library, "dnf") == "sudo dnf install /usr/bin/moc-qt5"


def test_the_file_of_the_project_that_says_a_folder_that_is_not_there():
    texts = {"src/a.c": "/path/to/toolchain", "CMakeLists.txt": "# /path", "cmake/arm.cmake": "set(TOOLCHAIN_DIR /path/to/toolchain)\nset(BIN ${TOOLCHAIN_DIR}/bin)"}
    assert placed_in(texts, "/path/to/toolchain/bin/arm-none-eabi-as", texts.get) == "cmake/arm.cmake"
    assert placed_in(texts, "arm-none-eabi-as", texts.get) == placed_in(texts, "/path/gcc", texts.get) == ""


MODULE_OF_CURL = ["CMake Error at /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:290 (message):", "  Could NOT find Libqsl (missing: LIBQSL_LIBRARY)",
    "Call Stack (most recent call first):", "  /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:654 (_FPHSA_FAILURE_MESSAGE)",
    "  CMake/FindLibqsl.cmake:66 (find_package_handle_standard_args)", "  CMakeLists.txt:1376 (find_package)"]  # fmt: skip


@pytest.mark.parametrize(("module", "command"), [
    ('set(_libqsl_pc_requires "libqsl")\nif(X)\n  pkg_check_modules(_libqsl ${_libqsl_pc_requires})', "sudo dnf install 'pkgconfig(libqsl)'"),
    ("pkg_check_modules(QSL QUIET IMPORTED_TARGET libqsl>=0.21 other)", "sudo dnf install 'pkgconfig(libqsl)'"),
    ("  pkg_search_module(QSL REQUIRED libqsl)", "sudo dnf install 'pkgconfig(libqsl)'"),
    ("pkg_check_modules(QSL ${unknown})", "sudo dnf install 'cmake(Libqsl)'"),
    ("pkg_check_modules(QSL x;id)", "sudo dnf install 'cmake(Libqsl)'"),
    ("find_path(A b.h)", "sudo dnf install 'cmake(Libqsl)'"),
    ("find_path(A b.h)\nfind_library(LIBQSL_LIBRARY\n    NAMES qsl\n    HINTS ${X}/lib)", "sudo dnf install /usr/lib64/libqsl.so"),
    ("find_library(QSL_MATH m)", "sudo dnf install 'cmake(Libqsl)'"),
    ("find_library(LIBQSL_LIBRARY ${names})", "sudo dnf install 'cmake(Libqsl)'"),
    (None, "sudo dnf install 'cmake(Libqsl)'"),
])  # fmt: skip
def test_what_a_module_of_cmake_looks_for_goes_by_its_other_name(module, command):
    asked = []
    found = asked_of_pkg_config(missing_library(MODULE_OF_CURL), MODULE_OF_CURL, lambda path: asked.append(path) or module)
    assert command_for(found, "dnf") == command and asked == ["CMake/FindLibqsl.cmake"]


def test_a_library_whose_package_is_known_needs_no_other_name():
    lines = [line.replace("Libqsl", "CURL") for line in MODULE_OF_CURL]
    assert command_for(asked_of_pkg_config(missing_library(lines), lines, lambda _path: "pkg_check_modules(A b)"), "dnf") == "sudo dnf install libcurl-devel"


@pytest.mark.parametrize(("line", "own", "found"), [
    ("#include <btrfs/version.h>", ["drivers/btrfs/version.go", "main.go"], Missing("btrfs/version.h", "include")),
    ("#include <btrfs/version.h>", ["include/btrfs/tree.h"], None),  # one that the project makes, say
    ('#include "btrfs/version.h"', [], None),
])
def test_a_header_in_angle_brackets_is_a_librarys(line, own, found):
    assert header_of_a_library(["a.go:6:11: fatal error: btrfs/version.h: No such file or directory", f"    6 | // {line}", "      |  ^~~~"], own) == found


@pytest.mark.parametrize("program", ["/p/.vscode-test/vscode-linux-x64-1.151.1/code", "/home/a/.cache/puppeteer/chrome/linux-1/chrome-linux64/chrome"])
def test_a_browser_that_was_fetched_for_the_tests(program):
    lacks = missing_library([f"{program}: error while loading shared libraries: libatk-1.0.so.0: cannot open shared object file: No such file"])
    assert lacks == Missing(program.rpartition("/")[2], "browsers")
    assert "gtk3" in command_for(lacks, "dnf") and command_for(lacks, "apt") is None
    assert missing_library(["./app: error while loading shared libraries: libmine.so: cannot open shared object file"]) is None


@pytest.mark.parametrize("line", [
    "FileNotFoundError: [Errno 2] No such file or directory: 'openssl'", "Error: spawn openssl ENOENT", "Error: Could not find openssl on your system on this path: openssl",
    '    a_test.go:12: exec: "openssl": executable file not found in $PATH',
])
def test_the_program_that_a_test_did_not_find(line):
    assert program_of_a_test([line], lambda _name: None) == Missing("openssl", "command")
    assert program_of_a_test([line], lambda _name: "/usr/bin/openssl") is None
