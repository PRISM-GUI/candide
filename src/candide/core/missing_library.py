"""The library, or the program, that Meson, CMake, the compiler or the linker looked for and did not find, and the command that installs it here."""

from __future__ import annotations

import itertools
import pathlib
import re
import shlex
from collections.abc import Callable, Iterable
from typing import NamedTuple

from candide.core.ansi import strip_ansi
from candide.core.setup import INSTALLS, install

# The name goes into a command: only one that a shell takes as it is.
_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
# In the output with each run of spaces and line ends made one space: CMake wraps its sentences.
_SAID = (
    ("pkgconfig", re.compile(r'ERROR: Dependency "([^"]+)" not found')),
    ("cmake", re.compile(r'package configuration file provided by "([^"]+)"')),
    ("cmake", re.compile(r"CMake Error at \S*FindPackageHandleStandardArgs\.cmake:\d+ \(message\): Could NOT find (\S+)")),
    ("pkgconfig", re.compile(r"The following required packages were not found: - ([^\s<>=!]+)")),
    ("pkgconfig", re.compile(r"configure: error: Package requirements \(.{1,2000}?\) were not met: No package '([^']+)' found")),
    ("pkgconfig", re.compile(r"Package '?([^'\s]+)'? was not found\b")),  # pkgconf 2, of one or in its search path
    ("pkgconfig", re.compile(r"The system library `([^`]+)` required by crate")),
    ("pkgconfig", re.compile(r"\w (?:headers )?not found[;!] (?:Please )?install (?:lib)?(\w+) development package")),  # GLFW's, libwebsockets'
    ("program", re.compile(r"ERROR: Unknown compiler\(s\): \[\['(cython)'")),
    ("compiler", re.compile(r"ERROR: Unknown compiler\(s\): \[\['([^']+)'\]\]")),
    ("compiler", re.compile(r"The CMAKE_\w+_COMPILER: (\S[^:]*?) is not a full path (?:to an existing compiler tool|and was not found)")),
    ("program", re.compile(r"ERROR: Program '([^' ]+)[^']*' not found")),
    ("program", re.compile(r"Could not find \S+ using the following names: ([^\s,]+)")),
    ("rust target", re.compile(r"the `([^`]+)` target may not be installed")),
    ("compiler", re.compile(r"error: linker `([^`]+)` not found")),
    ("compiler", re.compile(r"\bg?make(?:\[\d+\])?: ((?:/[\w./+-]{1,300}/)?[\w.+-]{1,60}-(?:gcc|g\+\+|as|ld|ar)): No such file or directory")),
    ("program", re.compile(r"error: could not execute process `(\S+)[^`]*` \(never executed\)")),
    ("program", re.compile(r"(?:: |Can't exec \")((?:aclocal|auto(?:make|conf|reconf|header)|libtoolize)(?:-[\d.]+)?)(?:: (?:command )?not found|\": No such file)")),
    ("program", re.compile(r"\b([ny]asm) not found or too old|Found no assembler Minimum version is (?P<other>nasm)")),  # the configure of FFmpeg and of x264
    ("static", re.compile(r"ERROR: \S+ static library '([^']+)' not found")),
    ("library", re.compile(r"ERROR: \S+ (?:shared (?:or static )?)?library '([^']+)' not found")),
    ("library", re.compile(r"(?:cannot find -l|unable to find library -l|library not found for -l|mold: fatal: library not found: |\bld: library ')([\w.+-]+)")),
    ("runtime", re.compile(r"cannot find /usr/lib64/([\w.+-]+\.so[\d.]*): No such file")),  # libasan's, which gcc of Fedora names whole
    ("header", re.compile(r"Failed to find the ([\w./]+\.h) header")),  # freeglut's
    ("header", re.compile(r"fatal error: '?([\w./+-]+)'?(?:: No such file or directory| file not found)")),
)
# What the packages of Python say when they are compiled and the library they wrap is not there: the library, by its name below.
_WRAPPED = (
    ("libpq", re.compile(r"pg_config executable not found")),
    ("mysqlclient", re.compile(r"Can not find valid pkg-config name|mysql_config: (?:command )?not found")),
    ("krb5", re.compile(r"krb5-config: (?:command )?not found")),
    ("curl", re.compile(r"Could not run curl-config|curl-config: (?:command )?not found")),
    ("gdal", re.compile(r"gdal-config: (?:command )?not found|A GDAL API version must be specified|No such file or directory: '(?:\S*/)?gdal-config'")),
    ("libxslt", re.compile(r"libxml2 and libxslt development packages")),
    ("libjpeg", re.compile(r"library files could not be found for jpeg,")),
    ("gcc", re.compile(r"command '(?:\S*/)?(?:\S+-)?gcc' failed: No such file or directory|No such file or directory: '(?:\S+-)?gcc'")),
    ("gcc-c++", re.compile(r"command '(?:\S*/)?(?:\S+-)?g\+\+' failed: No such file or directory|No such file or directory: '(?:\S+-)?g\+\+'")),
)
_NOT_STARTED = re.compile(  # by Python, node, the npm package pem, and Go
    r"FileNotFoundError: \[Errno 2\] No such file or directory: '([\w.+-]{1,60})'|\bspawn ([\w.+-]{1,60}) ENOENT\b"
    r"|Could not find ([\w.+-]{1,60}) on your system on this path|exec: \"([\w.+-]{1,60})\": executable file not found in ",
    re.ASCII,
)
NEVER_STARTED = "(never executed)"  # cargo, of a program that is not there
_MANAGERS = ("dnf", "apt", "pacman", "brew")
_PACKAGES = {
    "qt6": ("qt6-qtbase-devel", "qt6-base-dev", "qt6-base", "qt"),
    "qt5": ("qt5-qtbase-devel", "qtbase5-dev", "qt5-base", "qt@5"),
    "boost": ("boost-devel", "libboost-all-dev", "boost", "boost"),
    "hdf5": ("hdf5-devel", "libhdf5-dev", "hdf5", "hdf5"),
    "netcdf": ("netcdf-devel", "libnetcdf-dev", "netcdf", "netcdf"),
    "mpi": ("openmpi-devel", "libopenmpi-dev", "openmpi", "open-mpi"),
    "zlib": ("zlib-ng-compat-devel", "zlib1g-dev", "zlib", "zlib"),
    "openssl": ("openssl-devel", "libssl-dev", "openssl", "openssl@3"),
    "lua": ("lua-devel", "liblua5.4-dev", "lua", "lua"),
    "curl": ("libcurl-devel", "libcurl4-openssl-dev", "curl", "curl"),
    "eigen3": ("eigen3-devel", "libeigen3-dev", "eigen", "eigen"),
    "fftw3": ("fftw-devel", "libfftw3-dev", "fftw", "fftw"),
    "blas": ("openblas-devel", "libopenblas-dev", "openblas", "openblas"),
    "gtest": ("gtest-devel", "libgtest-dev", "gtest", "googletest"),
    "gmock": ("gmock-devel", "libgmock-dev", "gtest", "googletest"),
    "catch2": ("catch2-devel", "catch2", "catch2", "catch2"),
    "doctest": ("doctest-devel", "doctest-dev", "doctest", "doctest"),
    "fmt": ("fmt-devel", "libfmt-dev", "fmt", "fmt"),
    "spdlog": ("spdlog-devel", "libspdlog-dev", "spdlog", "spdlog"),
    "nlohmann_json": ("json-devel", "nlohmann-json3-dev", "nlohmann-json", "nlohmann-json"),
    "yaml-cpp": ("yaml-cpp-devel", "libyaml-cpp-dev", "yaml-cpp", "yaml-cpp"),
    "tbb": ("tbb-devel", "libtbb-dev", "onetbb", "tbb"),
    "pybind11": ("pybind11-devel", "pybind11-dev", "pybind11", "pybind11"),
    "sdl2": ("sdl2-compat-devel", "libsdl2-dev", "sdl2-compat", "sdl2-compat"),
    "sdl3": ("SDL3-devel", "libsdl3-dev", "sdl3", "sdl3"),
    "glfw3": ("glfw-devel", "libglfw3-dev", "glfw", "glfw"),
    "gl": ("mesa-libGL-devel", "libgl-dev", "libglvnd", None),
    "glu": ("mesa-libGLU-devel", "libglu1-mesa-dev", "glu", None),
    "x11": ("libX11-devel", "libx11-dev", "libx11", None),
    "xrandr": (  # of a program that opens windows by itself, as with GLFW: it lacks the next when it has the first
        "libXcursor-devel libXi-devel libXinerama-devel libXrandr-devel", "libxcursor-dev libxi-dev libxinerama-dev libxrandr-dev",
        "libxcursor libxi libxinerama libxrandr", None,
    ),
    "autotools": ("autoconf automake libtool", "autoconf automake libtool", "autoconf automake libtool", "autoconf automake libtool"),
    "vulkan": ("vulkan-loader-devel", "libvulkan-dev", "vulkan-icd-loader", "vulkan-loader"),
    "glib-2.0": ("glib2-devel", "libglib2.0-dev", "glib2", "glib"),
    "gtk4": ("gtk4-devel", "libgtk-4-dev", "gtk4", "gtk4"),
    "freetype2": ("freetype-devel", "libfreetype-dev", "freetype2", "freetype"),
    "libpng": ("libpng-devel", "libpng-dev", "libpng", "libpng"),
    "sqlite3": ("sqlite-devel", "libsqlite3-dev", "sqlite", "sqlite"),
    "protobuf": ("protobuf-devel", "libprotobuf-dev", "protobuf", "protobuf"),
    "libzstd": ("libzstd-devel", "libzstd-dev", "zstd", "zstd"),
    "liblz4": ("lz4-devel", "liblz4-dev", "lz4", "lz4"),
    "liblzma": ("xz-devel", "liblzma-dev", "xz", "xz"),
    "bzip2": ("bzip2-devel", "libbz2-dev", "bzip2", "bzip2"),
    "libusb-1.0": ("libusb1-devel", "libusb-1.0-0-dev", "libusb", "libusb"),
    "python3": ("python3-devel", "python3-dev", "python", None),
    "libpq": ("libpq-devel", "libpq-dev", "postgresql-libs", None),  # Homebrew's is not on the PATH, where pg_config is looked for
    "mysqlclient": ("mariadb-connector-c-devel pkgconf-pkg-config", "default-libmysqlclient-dev pkg-config", "mariadb-libs pkgconf", "mysql pkgconf"),
    "libxslt": ("libxml2-devel libxslt-devel", "libxml2-dev libxslt1-dev", "libxml2 libxslt", None),
    "libjpeg": ("libjpeg-turbo-devel", "libjpeg-dev", "libjpeg-turbo", "jpeg-turbo"),
    "libffi": ("libffi-devel", "libffi-dev", "libffi", "libffi"),
    "openldap": ("openldap-devel cyrus-sasl-devel", "libldap-dev libsasl2-dev", "libldap libsasl", None),
    "portaudio": ("portaudio-devel", "portaudio19-dev", "portaudio", "portaudio"),
    "cairo": ("cairo-devel", "libcairo2-dev", "cairo", "cairo"),
    "graphviz": ("graphviz-devel", "libgraphviz-dev", "graphviz", "graphviz"),
    "krb5": ("krb5-devel", "libkrb5-dev", "krb5", "krb5"),
    "gdal": ("gdal-devel", "libgdal-dev", "gdal", "gdal"),
    "geos": ("geos-devel", "libgeos-dev", "geos", "geos"),
    "libelf": ("elfutils-libelf-devel", "libelf-dev", "libelf", "libelf"),
    "ncurses": ("ncurses-devel", "libncurses-dev", "ncurses", "ncurses"),
    "readline": ("readline-devel", "libreadline-dev", "readline", "readline"),
    "uuid": ("libuuid-devel", "uuid-dev", "util-linux-libs", None),
    "libpcap": ("libpcap-devel", "libpcap-dev", "libpcap", "libpcap"),
    "alsa": ("alsa-lib-devel", "libasound2-dev", "alsa-lib", None),
    "libpulse": ("pulseaudio-libs-devel", "libpulse-dev", "libpulse", "pulseaudio"),
    "libsystemd": ("systemd-devel", "libsystemd-dev", "systemd-libs", None),
    "libudev": ("systemd-devel", "libudev-dev", "systemd-libs", None),
    "libevent": ("libevent-devel", "libevent-dev", "libevent", "libevent"),
    "expat": ("expat-devel", "libexpat1-dev", "expat", "expat"),
    "gmp": ("gmp-devel", "libgmp-dev", "gmp", "gmp"),
    "mpfr": ("mpfr-devel", "libmpfr-dev", "mpfr", "mpfr"),
    "gsl": ("gsl-devel", "libgsl-dev", "gsl", "gsl"),
    "libarchive": ("libarchive-devel", "libarchive-dev", "libarchive", "libarchive"),
    "libgit2": ("libgit2-devel", "libgit2-dev", "libgit2", "libgit2"),
    "pam": ("pam-devel", "libpam0g-dev", "pam", None),
    "libcap": ("libcap-devel", "libcap-dev", "libcap", None),
    "libseccomp": ("libseccomp-devel", "libseccomp-dev", "libseccomp", None),
    "libselinux": ("libselinux-devel", "libselinux1-dev", None, None),
    "dbus-1": ("dbus-devel", "libdbus-1-dev", "dbus", "dbus"),
    "jansson": ("jansson-devel", "libjansson-dev", "jansson", "jansson"),
    "libuv": ("libuv-devel", "libuv1-dev", "libuv", "libuv"),
    "libzmq": ("zeromq-devel", "libzmq3-dev", "zeromq", "zeromq"),
    "libtiff-4": ("libtiff-devel", "libtiff-dev", "libtiff", "libtiff"),
    "libwebp": ("libwebp-devel", "libwebp-dev", "libwebp", "webp"),
    "sndfile": ("libsndfile-devel", "libsndfile1-dev", "libsndfile", "libsndfile"),
    "opencv4": ("opencv-devel", "libopencv-dev", "opencv", "opencv"),
    "pixman-1": ("pixman-devel", "libpixman-1-dev", "pixman", "pixman"),
    "pango": ("pango-devel", "libpango1.0-dev", "pango", "pango"),
    "wayland-client": ("wayland-devel", "libwayland-dev", "wayland", None),
    "xkbcommon": ("libxkbcommon-devel", "libxkbcommon-dev", "libxkbcommon", "libxkbcommon"),
    "cunit": ("CUnit-devel", "libcunit1-dev", None, "cunit"),
    "check": ("check-devel", "check", "check", "check"),
    "cmocka": ("libcmocka-devel", "libcmocka-dev", "cmocka", "cmocka"),
    "capnp": ("capnproto-devel", "libcapnp-dev", "capnproto", "capnp"),
    "grpc++": ("grpc-devel", "libgrpc++-dev", "grpc", "grpc"),
    "absl": ("abseil-cpp-devel", "libabsl-dev", "abseil-cpp", "abseil"),
    "ecm": ("extra-cmake-modules", "extra-cmake-modules", "extra-cmake-modules", "extra-cmake-modules"),
    "xcb": ("libxcb-devel", "libxcb1-dev", "libxcb", "libxcb"),
    "libfido2": ("libfido2-devel", "libfido2-dev", "libfido2", "libfido2"),
    "libdrm": ("libdrm-devel", "libdrm-dev", "libdrm", None),
    "libbpf": ("libbpf-devel", "libbpf-dev", "libbpf", None),
    "harfbuzz": ("harfbuzz-devel", "libharfbuzz-dev", "harfbuzz", "harfbuzz"),
    "dav1d": ("libdav1d-devel", "libdav1d-dev", "dav1d", "dav1d"),
    "soxr": ("soxr-devel", "libsoxr-dev", "libsoxr", "libsoxr"),
    "wolfssl": (None, "libwolfssl-dev", "wolfssl", "wolfssl"),
    "valgrind": ("valgrind-devel", "valgrind", "valgrind", None),
    "libv4l2": ("libv4l-devel", "libv4l-dev", "v4l-utils", None),
    "sqlcipher": ("sqlcipher-devel", "libsqlcipher-dev", "sqlcipher", "sqlcipher"),
    "libpcre2-8": ("pcre2-devel", "libpcre2-dev", "pcre2", "pcre2"),
    "libpcsclite": ("pcsc-lite-devel", "libpcsclite-dev", "pcsclite", None),
    "nettle": ("nettle-devel", "nettle-dev", "nettle", "nettle"),
    "libnghttp2": ("libnghttp2-devel", "libnghttp2-dev", "libnghttp2", "libnghttp2"),
    "metis": ("metis-devel", "libmetis-dev", None, "metis"),
    "luajit": ("luajit-devel", "libluajit-5.1-dev", "luajit", "luajit"),
    "libssh2": ("libssh2-devel", "libssh2-1-dev", "libssh2", "libssh2"),
    "libpsl": ("libpsl-devel", "libpsl-dev", "libpsl", "libpsl"),
    "libidn2": ("libidn2-devel", "libidn2-dev", "libidn2", "libidn2"),
    "libbfd": ("binutils-devel", "binutils-dev", "binutils", None),
    "libdw": ("elfutils-devel", "libdw-dev", "libelf", None),
    "cereal": ("cereal-devel", "libcereal-dev", "cereal", "cereal"),
    "lame": ("lame-devel", "libmp3lame-dev", "lame", "lame"),
    "hwloc": ("hwloc-devel", "libhwloc-dev", "hwloc", "hwloc"),
    "gnutls": ("gnutls-devel", "libgnutls28-dev", "gnutls", "gnutls"),
    "gsm": ("gsm-devel", "libgsm1-dev", "gsm", None),
    "glew": ("glew-devel", "libglew-dev", "glew", "glew"),
    "libcares": ("c-ares-devel", "libc-ares-dev", "c-ares", "c-ares"),
    "libbrotlidec": ("brotli-devel", "libbrotli-dev", "brotli", "brotli"),
    "libutf8proc": ("utf8proc-devel", "libutf8proc-dev", "libutf8proc", "utf8proc"),
    "unibilium": ("unibilium-devel", "libunibilium-dev", "unibilium", "unibilium"),
    "tree-sitter": ("libtree-sitter-devel", "libtree-sitter-dev", "tree-sitter", "tree-sitter"),
    "libavcodec": ("ffmpeg-free-devel", "libavcodec-dev libavformat-dev libavutil-dev libswscale-dev", "ffmpeg", "ffmpeg"),
    "libcamera": ("libcamera-devel", "libcamera-dev", "libcamera", None),
    "subid": ("shadow-utils-subid-devel", "libsubid-dev", "shadow", None),
    "libvirt": ("libvirt-devel", "libvirt-dev", "libvirt", "libvirt"),
    "gcc": ("gcc", "gcc", "gcc", None),
    "gcc-c++": ("gcc-c++", "g++", "gcc", None),
}
_ALSO = {
    "png": "libpng", "opengl": "gl", "libcurl": "curl", "libssl": "openssl", "libcrypto": "openssl", "lapack": "blas", "openblas": "blas",
    "zstd": "libzstd", "lz4": "liblz4", "libusb": "libusb-1.0", "freetype": "freetype2", "sqlite": "sqlite3", "python": "python3", "glfw": "glfw3",
    "alsa-lib": "alsa", "ncursesw": "ncurses", "libexpat": "expat", "zeromq": "libzmq", "opencv": "opencv4", "wayland-server": "wayland-client", "pangocairo": "pango",
    "ffmpeg": "libavcodec", "libavformat": "libavcodec", "libavutil": "libavcodec", "libswscale": "libavcodec", "pulseaudio": "libpulse",
    "pcap": "libpcap", "wayland": "wayland-client", "gssapi": "krb5", "gss": "krb5", "fftw": "fftw3", "libz": "zlib", "libbz2": "bzip2",
    "libopcodes": "libbfd", "bfd": "libbfd", "pixman": "pixman-1", "drm": "libdrm", "bpfobject": "libbpf", "ldap": "openldap", "libldap": "openldap",
    "cares": "libcares", "c-ares": "libcares", "brotli": "libbrotlidec", "pcre2": "libpcre2-8", "pcsc": "libpcsclite", "v4l": "libv4l2",
    "utf8proc": "libutf8proc", "treesitter": "tree-sitter", "nghttp2": "libnghttp2", "elf": "libelf", "systemd": "libsystemd", "udev": "libudev",
    "webp": "libwebp", "tiff": "libtiff-4", "sndfile1": "sndfile", "libsndfile": "sndfile", "seccomp": "libseccomp", "selinux": "libselinux",
    "cap": "libcap", "libxcb": "xcb", "zmq": "libzmq",
    "xinerama": "xrandr", "xcursor": "xrandr", "xi": "xrandr", "xext": "xrandr",
}


# By the name the linker knows them by, where it is another; and by a header, or its folder.
_LINKED = {
    "z": "zlib", "ssl": "openssl", "crypto": "openssl", "sdl2main": "sdl2", "gtest_main": "gtest", "gmock_main": "gmock", "lzma": "liblzma", "bz2": "bzip2",
    "usb-1.0": "libusb-1.0", "gtk-4": "gtk4", "glfw": "glfw3", "cblas": "blas", "fftw3f": "fftw3", "fftw3l": "fftw3",
    "elf": "libelf", "ncursesw": "ncurses", "curses": "ncurses", "tinfo": "ncurses", "pcap": "libpcap", "asound": "alsa", "pulse": "libpulse",
    "systemd": "libsystemd", "udev": "libudev", "event": "libevent", "event_core": "libevent", "gmpxx": "gmp", "gslcblas": "gsl", "archive":
    "libarchive", "git2": "libgit2", "cap": "libcap", "seccomp": "libseccomp", "selinux": "libselinux", "uv": "libuv", "zmq": "libzmq", "tiff":
    "libtiff-4", "webp": "libwebp", "wayland-client": "wayland-client",
}
_HEADERS = {
    "glu.h": "glu", "GL/glu.h": "glu", "zlib.h": "zlib", "png.h": "libpng", "curl": "curl", "openssl": "openssl", "fftw3.h": "fftw3", "hdf5.h": "hdf5", "netcdf.h": "netcdf", "mpi.h": "mpi",
    "SDL2": "sdl2", "SDL3": "sdl3", "GLFW": "glfw3", "GL": "gl", "X11": "x11", "vulkan": "vulkan", "Eigen": "eigen3", "boost": "boost", "gtest": "gtest",
    "gmock": "gmock", "catch2": "catch2", "doctest": "doctest", "fmt": "fmt", "spdlog": "spdlog", "nlohmann": "nlohmann_json", "yaml-cpp": "yaml-cpp",
    "tbb": "tbb", "oneapi": "tbb", "pybind11": "pybind11", "glib.h": "glib-2.0", "gtk": "gtk4", "ft2build.h": "freetype2", "sqlite3.h": "sqlite3",
    "google": "protobuf", "zstd.h": "libzstd", "lz4.h": "liblz4", "lzma.h": "liblzma", "bzlib.h": "bzip2", "libusb-1.0": "libusb-1.0", "Python.h": "python3",
    "cblas.h": "blas", "libpq-fe.h": "libpq", "mysql.h": "mysqlclient", "mysql": "mysqlclient", "libxml": "libxslt", "libxslt": "libxslt",
    "jpeglib.h": "libjpeg", "ffi.h": "libffi", "lber.h": "openldap", "ldap.h": "openldap", "portaudio.h": "portaudio", "cairo.h": "cairo",
    "graphviz": "graphviz", "geos_c.h": "geos", "krb5.h": "krb5", "gssapi": "krb5",
    "libelf.h": "libelf", "gelf.h": "libelf", "ncurses.h": "ncurses", "curses.h": "ncurses", "readline": "readline", "uuid": "uuid", "pcap.h":
    "libpcap", "pcap": "libpcap", "alsa": "alsa", "pulse": "libpulse", "systemd": "libsystemd", "libudev.h": "libudev", "event2": "libevent",
    "expat.h": "expat", "gmp.h": "gmp", "gmpxx.h": "gmp", "mpfr.h": "mpfr", "gsl": "gsl", "archive.h": "libarchive", "archive_entry.h":
    "libarchive", "git2.h": "libgit2", "security": "pam", "sys/capability.h": "libcap", "seccomp.h": "libseccomp", "selinux": "libselinux", "dbus":
    "dbus-1", "jansson.h": "jansson", "uv.h": "libuv", "zmq.h": "libzmq", "tiffio.h": "libtiff-4", "webp": "libwebp", "sndfile.h": "sndfile",
    "opencv2": "opencv4", "pixman.h": "pixman-1", "pango": "pango", "wayland-client.h": "wayland-client", "xkbcommon": "xkbcommon", "CUnit":
    "cunit", "check.h": "check", "cmocka.h": "cmocka", "capnp": "capnp", "grpcpp": "grpc++", "absl": "absl",
    "libavcodec": "libavcodec", "libavformat": "libavcodec", "shadow/subid.h": "subid", "libvirt": "libvirt", "bpf": "libbpf", "xcb": "xcb", "drm": "libdrm", "GL/glew.h": "glew",
}
_OF_WINDOWS = re.compile(r"X11/(?:extensions|Xcursor)/")
_AUTOTOOLS = re.compile(r"(?:aclocal|auto(?:make|conf|reconf|header)|libtoolize)(?:-[\d.]+)?")
# The programs whose package has their name everywhere.
_PROGRAMS = frozenset(("doxygen", "bison", "flex", "nasm", "yasm", "gperf", "swig", "patchelf", "valgrind", "graphviz", "gettext", "cmake"))
# Those that the scripts of a build or of tests start, known when a shell does not find them. Of any other, as one that npm brings, it is not told.
_OF_A_SCRIPT = {
    **{name: (name,) * 4 for name in (*_PROGRAMS, "openssl", "git", "jq", "curl", "wget", "unzip", "zip", "perl", "ruby", "make", "m4", "bc", "gawk", "rsync", "ccache")},
    **{name: ("gcc", "build-essential", "gcc", "gcc") for name in ("gcc", "cc", "x86_64-linux-gnu-gcc", "aarch64-linux-gnu-gcc")},
    **{name: ("gcc-c++", "build-essential", "gcc", "gcc") for name in ("g++", "c++", "x86_64-linux-gnu-g++", "aarch64-linux-gnu-g++")},
    "podman": ("podman",) * 4,
    "poetry": ("poetry", "python3-poetry", "python-poetry", "poetry"),
    "tox": ("tox", "tox", "python-tox", "tox"),
    "nox": ("nox", "nox", "python-nox", "nox"),
    "hatch": ("hatch", "hatch", "python-hatch", "hatch"),
    "pre-commit": ("pre-commit",) * 4,
    "twine": ("twine",) * 4,
    "skopeo": ("skopeo",) * 4,
    "buildah": ("buildah",) * 3 + (None,),
    "dtc": ("dtc", "device-tree-compiler", "dtc", "dtc"),
    "latexmk": ("latexmk", "latexmk", "texlive-binextra", "texlive"),
    "ninja": ("ninja-build", "ninja-build", "ninja", "ninja"),
    "pkg-config": ("pkgconf-pkg-config", "pkg-config", "pkgconf", "pkgconf"),
    "valac": ("vala", "valac", "vala", "vala"),
    "python": ("python-unversioned-command", "python-is-python3", "python", None),  # the name without a number, which a script asks for
    "protoc": ("protobuf-compiler", "protobuf-compiler", "protobuf", "protobuf"),
    "libclang": ("clang-devel", "libclang-dev", "clang", "llvm"),  # what bindgen loads
    "xxd": ("xxd", "xxd", "tinyxxd", None),
}
_OF_MESON = re.compile(r"ERROR: (?:C(?:\+\+)? header '([\w./+-]{1,200})' not found|Could not execute Vala compiler: valac)")
_LACKS_HEADER = re.compile(r"fatal error: '?([\w./+-]{1,200})'?(?:: No such file or directory| file not found)")
_HEADER_PATH = re.compile(r"(?!.*\.\.)[\w+][\w.+-]*(?:/[\w+][\w.+-]*)*")
_OF_XV6 = "Couldn't find a riscv64 version of GCC/binutils"  # and of those who took its Makefile
_OF_ROS = re.compile(r"ament_\w+|rcl(?:cpp|py|c)?(?:_\w+)?|ros(?:idl|2|bag2)_?\w*|\w+_(?:msgs|interfaces)")
_OF_MAKE = re.compile(r"\bg?make(?:\[\d+\])?: ([\w.+-]{1,60}): No such file or directory")  # which starts a plain command without a shell
_OF_UV = re.compile(r"install a library that provides `([\w./+-]{1,200})`")
_OF_A_FOLDER = re.compile(r"No such file or directory: '/(?:usr/(?:local/)?)?bin/([\w.+-]{1,60})'")  # what Meson says when it starts one
_OF_ENV = re.compile(r"\benv: [\u2018'\"]?([\w.+-]{1,60})[\u2019'\"]?: No such file or directory")
_CROSS = re.compile(r"([a-z0-9_]+-linux-gnu\w*)-(gcc|g\+\+)")
_OF_SETUPTOOLS = re.compile(r"\berror: command '([\w.+-]{1,60})' failed: No such file or directory")
_NO_COMMAND = re.compile(r"\b(?:ba|da)?sh: (?:(?:line )?\d+: )?(?:hash: )?([\w.+-]{1,60}): (?:command )?not found\b")
# What the build scripts of Rust's crates look for: prost, bindgen and cmake say so.
_OF_A_CRATE = re.compile(r"Could not find `(protoc)`|Unable to find (libclang):|\bis `([\w.+-]{1,60})` not installed\?")
# The programs that link or start what Rust makes for a board or for the web, and the crate that cargo installs each from.
_IN_NO_PACKAGE = {  # of any system: the page that says how to get it, "" for what the project itself fetches
    "zephyr": "https://docs.zephyrproject.org/latest/develop/getting_started/index.html", "cmsis": "",
}
_OF_CARGO = {
    "flip-link": "flip-link", "probe-rs": "probe-rs-tools", "elf2uf2-rs": "elf2uf2-rs", "espflash": "espflash", "ldproxy": "ldproxy",
    "cargo-embed": "probe-rs-tools", "wasm-bindgen-test-runner": "wasm-bindgen-cli", "bootimage": "bootimage",
}
_OF_GCC = frozenset(("quadmath", "gfortran", "stdc++", "asan", "tsan", "ubsan"))  # in a folder that has its version
_PARTS = re.compile(r"dependency (\S+) \(modules: ([^)]+)\) found: NO")
# Qt's parts that come in packages of their own; Homebrew has all in one, and Fedora's say which part they bring.
_QT_PARTS = {
    "Svg": "qt6-svg", "SvgWidgets": "qt6-svg", "Qml": "qt6-declarative", "Quick": "qt6-declarative", "QuickWidgets": "qt6-declarative",
    "Core5Compat": "qt6-5compat", "SerialPort": "qt6-serialport", "WebSockets": "qt6-websockets", "Help": "qt6-tools", "LinguistTools": "qt6-tools",
    "Multimedia": "qt6-multimedia", "MultimediaWidgets": "qt6-multimedia", "Charts": "qt6-charts",
}


_QT_LACKS = re.compile(r'Failed to find (?:required )?Qt component "\w+"\. Expected Config file at "([^"]*)/lib(?:64|/[\w-]+)?/cmake/(Qt\d\w+)/\2Config\.cmake"')
_OF_A_MANAGER = ("/usr", "/opt/homebrew", "/opt/local")  # the prefixes whose Qt comes from packages: another is Qt's own installer's


_SAYS_TOOLS = re.compile(r"\.cmake$|(?:^|/)CMakeLists\.txt$|\.ini$")
_MOST_FILES = 200
_GIVEN = re.compile(r"(?:--(?:cross|native)-file=|-DCMAKE_TOOLCHAIN_FILE=)(.+)")


# A module that looks for a library, in the lines that say where CMake was; what it asks pkg-config for, and a variable it gives.
_MODULE = re.compile(r"(\S*\bFind\w+\.cmake):\d+ \(find_package_handle_standard_args\)", re.IGNORECASE)
_ASKED = re.compile(
    r"^\s*pkg_(?:check_modules|search_module)\s*\(\s*\w+(?:\s+(?:QUIET|REQUIRED|IMPORTED_TARGET|GLOBAL|NO_CMAKE_PATH|NO_CMAKE_ENVIRONMENT_PATH))*\s+\"?([^\s\"<>=)]+)",
    re.MULTILINE,
)
_LACKING = re.compile(r"Could NOT find \S+ \(missing: ([^)]{1,500})\)")
_FIND_LIBRARY = re.compile(r"^\s*find_library\s*\(\s*(\w+)\s+(?:NAMES\s+)?\"?([a-z][\w.+-]*)", re.MULTILINE)
_SET = re.compile(r"^\s*set\s*\(\s*(\w+)\s+\"?([\w.+-]+)\"?\s*\)", re.MULTILINE)


# The browsers of Playwright, which its packages do not bring: it says itself, in a frame, how the project gets its own version of them.
_BROWSERS = re.compile(r"to download new browsers:[ \u2551]+((?:(?:npx|pnpm exec|yarn|yarn dlx|npm exec|bunx|bun x) )?playwright install(?: [a-z][a-z-]*)*)")
_NOT_LINKED = re.compile(r"ms-playwright\S*: error while loading shared libraries: ")
# Those that Puppeteer, @vscode/test-electron or Electron's own package fetched.
_FETCHED = re.compile(r"[/\\](?P<name>chrome|chromium|chrome-headless-shell|electron|code|code-insiders)(?:-wrapper)?: error while loading shared libraries: lib")
_OF_A_BROWSER = (  # what Chromium is linked with
    "alsa-lib at-spi2-atk at-spi2-core atk cairo cups-libs dbus-libs libX11 libXcomposite libXdamage libXext libXfixes libXrandr libdrm libxkbcommon"
    " mesa-libgbm nspr nss pango"
)
_OF_ELECTRON = f"{_OF_A_BROWSER} gtk3 libxkbfile"


class Missing(NamedTuple):
    name: str
    kind: str  # what tells the build of it: "pkgconfig" or "cmake"; "library", "static", "runtime", "header", "include", "program", "command", "compiler", "ros", "rust target" or "browsers" when it is the one not found
    parts: tuple[str, ...] = ()  # of it that the build uses, when it says so; of "browsers", the command that gets them, () when they lack libraries
    lacking_in: str = ""  # the folder of the Qt that has not this part of it, when no package can add it there


def program_of_a_test(lines: Iterable[str], where: Callable[[str], str | None]) -> Missing | None:
    """The program that a test was to start and `where`, as shutil.which, does not find: a file may have the same words when it is not there."""
    found = (next(filter(None, match.groups())) for line in lines if (match := _NOT_STARTED.search(strip_ansi(line))))
    return next((Missing(name, "command") for name in dict.fromkeys(found) if name in _OF_A_SCRIPT and where(name) is None), None)


def wrapped_library(lines: Iterable[str]) -> Missing | None:
    """What a package of Python that is compiled here lacks."""
    said = " ".join(" ".join(map(strip_ansi, lines)).split())
    known = next((name for name, words in _WRAPPED if words.search(said)), None)
    if known or (found := missing_library([said])) is not None:
        return Missing(known, "header") if known else found
    header = _OF_UV.search(said)
    return _own_header(header[1]) if header and _HEADER_PATH.fullmatch(header[1]) else None


def missing_library(lines: Iterable[str]) -> Missing | None:
    said = " ".join(" ".join(map(strip_ansi, lines)).split())
    if (browsers := _BROWSERS.search(said)) is not None or _NOT_LINKED.search(said):
        return Missing("Playwright", "browsers", (browsers[1],) if browsers else ())
    if fetched := _FETCHED.search(said):
        return Missing(fetched["name"], "browsers")
    if (qt := _QT_LACKS.search(said)) is not None:
        return Missing(qt[2], "cmake", lacking_in="" if qt[1].startswith(_OF_A_MANAGER) else qt[1])
    if (own := _OF_MESON.search(said)) is not None:
        return _own_header(own[1]) if own[1] else Missing("valac", "command")
    if _OF_XV6 in said:
        return Missing("riscv64-linux-gnu-gcc", "compiler")
    found = next(((kind, match[1] or match["other"]) for kind, words in _SAID if (match := words.search(said))), None)
    if found is None:
        of_a_crate = (next(filter(None, names)) for names in _OF_A_CRATE.findall(said))
        name = next((name for name in (*of_a_crate, *_NO_COMMAND.findall(said), *_OF_ENV.findall(said), *_OF_A_FOLDER.findall(said), *_OF_MAKE.findall(said), *_OF_SETUPTOOLS.findall(said)) if name in _OF_A_SCRIPT), None)
        return Missing(name, "command") if name else None
    if found[0] == "header":  # the project's own may be missing too: only one that is known
        header = _own_header(found[1])
        return header if header.kind == "header" else None
    if found[1] in _OF_CARGO:
        return Missing(found[1], "program")
    if found[0] == "cmake" and _OF_ROS.fullmatch(found[1]):
        return Missing(found[1], "ros")
    if found[0] == "compiler":
        return Missing(found[1], "compiler")
    if not _PLAIN.fullmatch(found[1]):
        return None
    if found == ("library", "stdc++"):  # the other one comes with the compiler
        return Missing("stdc++", "static")
    parts = next((each[2] for each in _PARTS.finditer(said) if each[1] == found[1]), "")
    return Missing(found[1], found[0], tuple(filter(_PLAIN.fullmatch, parts.split(", "))))


def _own_header(path: str) -> Missing:
    """Of a library that is known, else the file itself."""
    known = "xrandr" if _OF_WINDOWS.match(path) else _HEADERS.get(path) or _HEADERS.get(path.partition("/")[0])
    return Missing(known, "header") if known else Missing(path, "include")


def header_of_a_library(lines: Iterable[str], own: Iterable[str]) -> Missing | None:
    """Of `#include <btrfs/version.h>`, a file that is not there. In the angle brackets of a library's, though many write their own so:
    not one in a folder of which the project has headers, `own`."""
    said = " ".join(" ".join(map(strip_ansi, lines)).split())
    lacking = next((path for path in _LACKS_HEADER.findall(said) if f"#include <{path}>" in said and "/" in path and _HEADER_PATH.fullmatch(path)), "")
    folder = lacking.partition("/")[0]
    if not lacking or any(f"/{folder}/" in f"/{path}" and path.endswith((".h", ".hpp", ".hh", ".h.in", ".in")) for path in own):
        return None
    return _own_header(lacking)


def asked_of_pkg_config(library: Missing, lines: Iterable[str], read: Callable[[str], str | None]) -> Missing:
    """By the name that pkg-config, and so its package, knows it by: what CMake looks for with a module of its own, as FindLibpsl.cmake,
    has the name of the module, which no package brings. The module says the other, or the library's own."""
    said = " ".join(" ".join(map(strip_ansi, lines)).split())
    if library.kind != "cmake" or _known(library.name) or (module := _MODULE.search(said)) is None:
        return library
    text = read(module[1]) or ""
    asked = _ASKED.search(text)
    if asked is None:
        lacking = next((each[1] for each in _LACKING.finditer(said) if each[1]), "").split()
        return next((Missing(each[2], "library") for each in _FIND_LIBRARY.finditer(text) if each[1] in lacking), library)
    name = next((each[2] for each in _SET.finditer(text) if asked[1] == f"${{{each[1]}}}"), asked[1]) if asked[1].startswith("$") else asked[1]
    return Missing(name, "pkgconfig") if _PLAIN.fullmatch(name) else library


def _known(name: str) -> bool:
    return _ALSO.get(name.lower(), name.lower()) in _PACKAGES


def is_an_autotool(program: str) -> bool:
    return _AUTOTOOLS.fullmatch(program) is not None


def page_of(library: Missing) -> str:
    """The page that says how to get what no package of a system has; "" for another library."""
    return _IN_NO_PACKAGE.get(library.name.lower(), "") if library.kind == "cmake" else ""


def command_for(library: Missing, manager: str | None) -> str | None:
    """None when its package is not known."""
    name = library.name.lower()
    if library.kind == "browsers":
        if library.name != "Playwright":
            return INSTALLS["dnf"].format(_OF_ELECTRON) if manager == "dnf" else None
        with_libraries = INSTALLS["dnf"].format(_OF_A_BROWSER) if manager == "dnf" else "npx playwright install-deps" if manager == "apt" else None
        return library.parts[0] if library.parts else with_libraries
    if library.kind == "rust target":
        return f"rustup target add {library.name}"
    if library.name in _OF_CARGO:
        return f"cargo install --locked {_OF_CARGO[library.name]}"
    if manager not in _MANAGERS or library.lacking_in or library.kind == "ros" or (library.kind == "cmake" and name in _IN_NO_PACKAGE):
        return None
    if library.kind == "compiler":  # one whose folder is said must be there: a package puts it elsewhere
        return _compiler_command(library.name, manager)
    if library.kind == "include":
        return INSTALLS[manager].format(f"/usr/include/{library.name}") if manager == "dnf" and _HEADER_PATH.fullmatch(library.name) else None
    if library.kind == "runtime":
        return INSTALLS[manager].format(f"/usr/lib64/{library.name}") if manager == "dnf" else None
    if library.kind == "command":
        package = _OF_A_SCRIPT[library.name][_MANAGERS.index(manager)]
        return INSTALLS[manager].format(package) if package else None
    if library.kind == "program" and _AUTOTOOLS.fullmatch(library.name):
        return INSTALLS[manager].format(_PACKAGES["autotools"][_MANAGERS.index(manager)])
    if library.kind == "program":
        package = library.name if name in _PROGRAMS else f"/usr/bin/{library.name}" if manager == "dnf" else None
        return INSTALLS[manager].format(package) if package else None
    if library.kind == "static" and manager == "dnf":  # apart from the others, for Fedora only
        package = f"lib{library.name}-static" if library.name in _OF_GCC else f"/usr/lib64/lib{library.name}.a"
        return INSTALLS[manager].format(package)
    if library.kind in ("library", "static"):
        name = "boost" if name.startswith("boost_") else _LINKED.get(name, name)
    package = _PACKAGES.get(_ALSO.get(name, name), (None,) * len(_MANAGERS))[_MANAGERS.index(manager)]
    if package is None and manager != "dnf" and name.startswith("qt6"):
        package = next(iter(_qt_packages(Missing("qt6", library.kind, (library.name[len("qt6"):],)), manager)), None) or ("qt" if manager == "brew" else None)
    if package is None and manager == "dnf":  # Fedora's packages say which of these files they bring
        package = f"/usr/lib64/lib{library.name}.so" if library.kind == "library" else f"'{library.kind}({library.name})'"
    return INSTALLS[manager].format(" ".join([package, *_qt_packages(library, manager)])) if package else None


def _compiler_command(name: str, manager: str) -> str | None:
    if not _PLAIN.fullmatch(name):
        return None
    if name in ("cc", "gcc"):
        return command_for(Missing("gcc", "header"), manager)
    if name in ("arm-none-eabi-gcc", "arm-none-eabi-g++"):
        return getattr(install("arm-none-eabi-gcc", manager), "command", None)
    if manager in ("apt", "pacman") and (cross := _CROSS.fullmatch(name)):  # the name of its package there
        return INSTALLS[manager].format(f"{cross[2]}-{cross[1]}".replace("_", "-") if manager == "apt" else f"{cross[1]}-gcc")
    if name == "riscv64-linux-gnu-gcc" and manager == "brew":  # what xv6 takes as well
        return INSTALLS[manager].format("riscv64-elf-gcc")
    return INSTALLS[manager].format(f"/usr/bin/{name}") if manager == "dnf" else None


def named_in(command: str, compiler: str, read: Callable[[str], str | None]) -> str:
    """The machine file or toolchain file given to `command` that names the compiler, whole or by its last part."""
    last = re.split(r"[/\\]", compiler)[-1]
    try:
        given = [each[1] for word in shlex.split(command) if (each := _GIVEN.fullmatch(word))]
    except ValueError:  # an open quote
        return ""
    family = last.rpartition("-")[0] or last  # the file may put the name together: a prefix, then -gcc
    return next((path for path in given if family in (read(path) or "")), "")


def placed_in(files: Iterable[str], compiler: str, read: Callable[[str], str | None]) -> str:
    """The build file of the project that says the folder in which the compiler is not: a toolchain file that waits for this computer's."""
    folders = [str(folder) for folder in pathlib.PurePath(compiler).parents if len(folder.parts) > 2 and folder.parts[1] != "usr"]  # /usr/bin says nothing
    asked = [(path, read(path) or "") for path in itertools.islice(filter(_SAYS_TOOLS.search, files), _MOST_FILES)]
    # A build file writes a path the way its system writes one: on Windows both `\` and `/` name the same folder.
    return next((path for folder in folders for path, text in asked if folder in text or folder.replace("\\", "/") in text), "")


def _qt_packages(library: Missing, manager: str) -> list[str]:
    own = [part for part in library.parts if part in _QT_PARTS] if library.name == "qt6" else []
    if manager == "dnf":
        return [f"'cmake(Qt6{part})'" for part in own]
    ending = {"apt": "-dev", "pacman": ""}.get(manager)
    return [] if ending is None else list(dict.fromkeys(_QT_PARTS[part] + ending for part in own))
