"""What the two files of a STM32CubeIDE project say: its chip, the settings of its configurations, its sources, and
what is left out."""

import time

import pytest

from candide.plugins.cube_ide import CubeError, CubeProject, read_cube_project

P = "com.st.stm32cube.ide.mcu.gnu.managedbuild."


def option(name: str, value: str = "", values: tuple[str, ...] = ()) -> str:
    """One option of a tool chain, with the values of a list option when it has some."""
    listed = "".join(f'<listOptionValue value="{each}"/>' for each in values)
    said = f' value="{value}"' if value else ""
    return f'<option id="{name}" name="{name}" superClass="{P}{name}"{said} valueType="enumerated">{listed}</option>'


def tool(name: str, *options: str) -> str:
    """One tool of a tool chain, a compiler or the linker."""
    return f'<tool id="{name}" name="{name}" superClass="{P}{name}">{"".join(options)}</tool>'


def configuration(name: str, tools: str = "", entries: str = "", others: str = "", chip: str = "STM32F407VGTx", fpu: str = "fpv4-sp-d16") -> str:
    """One <cconfiguration> of a .cproject: the project's own folderInfo with its tools, the folders whose settings
    are their own, and the source entries."""
    chain = "".join([option("option.target_mcu", chip), option("option.fpu", f"{P}option.fpu.value.{fpu}") if fpu else ""])
    return (
        f'<cconfiguration id="{name}"><storageModule moduleId="cdtBuildSystem"><configuration artifactName="${{ProjName}}" name="{name}">'
        f'<folderInfo id="{name}" name="/" resourcePath=""><toolChain id="{name}.chain" superClass="{P}toolchain.exe.debug">{chain}{tools}</toolChain></folderInfo>'
        f"{others}<sourceEntries>{entries}</sourceEntries></configuration></storageModule></cconfiguration>"
    )


def cproject(*configurations: str) -> str:
    """The .cproject of a project that has these configurations."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?><cproject><storageModule moduleId="cdtBuildSystem">'
        + "".join(configurations)
        + "</storageModule></cproject>"
    )


def project_file(name: str = "firmware", cpp: bool = False, links: str = "") -> str:
    """The .project of a project of that name, written in C++ when asked, with these linked resources."""
    natures = (
        "org.eclipse.cdt.core.cnature",
        "org.eclipse.cdt.managedbuilder.core.managedBuildNature",
        *(("org.eclipse.cdt.core.ccnature",) if cpp else ()),
    )
    linked = f"<linkedResources>{links}</linkedResources>" if links else ""
    return f'<?xml version="1.0" encoding="UTF-8"?><projectDescription><name>{name}</name><buildSpec/><natures>{"".join(f"<nature>{one}</nature>" for one in natures)}</natures>{linked}</projectDescription>'


def read(cproject_text: str, project_text: str = "") -> CubeProject:
    """The project these two files describe; a plain one stands for the .project when it is not given."""
    return read_cube_project(cproject_text, project_text or project_file())


def test_the_chip_and_the_settings_of_the_compiler():
    compiler = tool(
        "tool.c.compiler",
        option("tool.c.compiler.option.definedsymbols", "", ("USE_HAL_DRIVER", "STM32F407xx")),
        option("tool.c.compiler.option.includepaths", "", ("../Core/Inc",)),
        option("tool.c.compiler.option.otherflags", "", ("-fstack-usage", "-Wextra '-DA=b c'", "-DB='")),
        option("tool.c.compiler.option.optimization.level", f"{P}tool.c.compiler.option.optimization.level.value.o2"),
        option("tool.c.compiler.option.languagestandard", f"{P}tool.c.compiler.option.languagestandard.value.gnu17"),
    )
    project = read(cproject(configuration("Debug", compiler)))
    assert (project.name, project.chip, project.cpu) == ("firmware", "STM32F407VGTx", "cortex-m4")
    assert (project.fpu, project.floatabi, project.nano) == ("fpv4-sp-d16", "soft", True)
    assert project.debug.c.defines == ("USE_HAL_DRIVER", "STM32F407xx")
    assert project.debug.c.includes == ("Core/Inc",)
    assert (project.debug.c.flags, project.debug.c.level, project.debug.c.standard) == (
        ("-fstack-usage", "-Wextra", "-DA=b c", "-DB='"),
        "o2",
        "gnu17",
    )
    assert project.cpp is False and project.release is None and project.unread == ()


def test_the_folders_of_every_form():
    forms = (
        "../Core/Inc",
        "&quot;../Drivers/Inc&quot;",
        "..\\Drivers\\HAL\\Inc",
        "${workspace_loc:/${ProjName}/Middlewares/Inc}",
        "${workspace_loc:/firmware/App/Inc}",
        "${ProjDirPath}/USB/Inc",
        "${workspace_loc:/firmware}",
        "../Core/Inc",
    )
    compiler = tool("tool.c.compiler", option("tool.c.compiler.option.includepaths", "", forms))
    project = read(cproject(configuration("Debug", compiler)))
    assert project.debug.c.includes == ("Core/Inc", "Drivers/Inc", "Drivers/HAL/Inc", "Middlewares/Inc", "App/Inc", "USB/Inc", "")
    assert project.unread == ()


def test_a_variable_that_begins_as_another_is_not_taken_for_it():
    forms = ("${ProjDirPathSuffix}/Inc", "${workspace_locExtra:/firmware/Inc}")
    compiler = tool("tool.c.compiler", option("tool.c.compiler.option.includepaths", "", forms))
    project = read(cproject(configuration("Debug", compiler)))
    assert project.debug.c.includes == ()
    assert project.unread == (
        "The include folder ${ProjDirPathSuffix}/Inc is not a path Candide knows",
        "The include folder ${workspace_locExtra:/firmware/Inc} is not a path Candide knows",
    )


def test_a_folder_that_is_not_on_this_computer_is_left_out():
    forms = ("C:\\Users\\me\\Drivers\\Inc", "/opt/include", "${workspace_loc:/other/Inc}", "${FOO}/Inc")
    compiler = tool("tool.c.compiler", option("tool.c.compiler.option.includepaths", "", forms))
    project = read(cproject(configuration("Debug", compiler)))
    assert project.debug.c.includes == ()
    assert project.unread == (
        "The include folder C:\\Users\\me\\Drivers\\Inc is on another computer",
        "The include folder /opt/include is on another computer",
        "The include folder ${workspace_loc:/other/Inc} is in another project of the workspace",
        "The include folder ${FOO}/Inc is not a path Candide knows",
    )


def test_a_folder_written_as_on_the_computer_of_its_author_is_found_in_the_project():
    forms = ("&quot;C:\\Users\\me\\firmware\\Drivers\\DSP\\Inc&quot;", "${workspace_loc:/its_old_name/USB/Inc}", "D:/elsewhere/Inc")
    compiler = tool("tool.c.compiler", option("tool.c.compiler.option.includepaths", "", forms))
    has = {"Drivers/DSP/Inc", "DSP/Inc", "Inc", "USB/Inc"}
    project = read_cube_project(cproject(configuration("Debug", compiler)), project_file(), has.__contains__)
    assert project.debug.c.includes == ("Drivers/DSP/Inc", "USB/Inc")
    assert project.unread == (
        r"""The include folder "C:\Users\me\firmware\Drivers\DSP\Inc" is on another computer: Drivers/DSP/Inc is taken for it""",
        "The include folder ${workspace_loc:/its_old_name/USB/Inc} is in another project of the workspace: USB/Inc is taken for it",
        "The include folder D:/elsewhere/Inc is on another computer",  # one name alone may be anything
    )


def test_the_script_and_the_libraries_of_the_linker():
    linker = tool(
        "tool.c.linker",
        option("tool.c.linker.option.script", "../STM32F407VGTX_FLASH.ld"),
        option("tool.c.linker.option.otherflags", "", ("-Wl,--print-memory-usage",)),
        option("tool.c.linker.option.libraries", "", ("m", "stdc++")),
        option("tool.c.linker.option.directories", "", ("../Drivers/CMSIS",)),
    )
    project = read(cproject(configuration("Debug", linker)))
    assert project.debug.link.script == "STM32F407VGTX_FLASH.ld"
    assert project.debug.link.flags == ("-Wl,--print-memory-usage",)
    assert project.debug.link.libraries == ("m", "stdc++")
    assert project.debug.link.directories == ("Drivers/CMSIS",)
    assert project.debug.link.gc_sections is True and project.debug.link.systemcalls == "nosys"


def test_a_script_two_folders_up():
    linker = tool("tool.c.linker", option("tool.c.linker.option.script", "../../ld/x.ld"))
    assert read(cproject(configuration("Debug", linker))).debug.link.script == "../ld/x.ld"


def test_what_the_tool_chain_says():
    toolchain = "".join(
        [
            option("option.floatabi", f"{P}option.floatabi.value.hard"),
            option("option.runtimelibrary_c", f"{P}option.runtimelibrary_c.value.newlib_standard_c"),
            option("option.nanoprintffloat", "true"),
            option("option.nanoscanffloat", "true"),
            option("option.converthex", "true"),
            option("option.convertbinary", "true"),
            tool("tool.c.linker", option("tool.c.linker.option.gcsections", "false")),
        ]
    )
    project = read(cproject(configuration("Debug", toolchain)))
    assert (project.floatabi, project.nano) == ("hard", False)
    assert (project.printf_float, project.scanf_float, project.hex, project.binary) == (True, True, True, True)
    assert project.debug.link.gc_sections is False


def test_a_chip_without_a_floating_point_unit():
    project = read(cproject(configuration("Debug", fpu="")))
    assert (project.fpu, project.floatabi) == ("", "soft")
    other = read(cproject(configuration("Debug", option("option.floatabi", f"{P}option.floatabi.value.softfp"))))
    assert (other.fpu, other.floatabi) == ("fpv4-sp-d16", "softfp")


@pytest.mark.parametrize(
    "chip, cpu",
    [
        ("STM32F030F4Px", "cortex-m0"),
        ("STM32F103C8Tx", "cortex-m3"),
        ("STM32F205RETx", "cortex-m3"),
        ("STM32F407VGTx", "cortex-m4"),
        ("STM32F746NGHx", "cortex-m7"),
        ("STM32L053R8Tx", "cortex-m0plus"),
        ("STM32L152RETx", "cortex-m3"),
        ("STM32L476RGTx", "cortex-m4"),
        ("STM32L562RETx", "cortex-m33"),
        ("STM32G071RBTx", "cortex-m0plus"),
        ("STM32G431RBTx", "cortex-m4"),
        ("STM32U031C8Tx", "cortex-m0plus"),
        ("STM32U575ZITx", "cortex-m33"),
        ("STM32H563ZITx", "cortex-m33"),
        ("STM32H743ZITx", "cortex-m7"),
        ("STM32H7S3L8Hx", "cortex-m7"),
        ("STM32WB55RGVx", "cortex-m4"),
        ("STM32WL55JCIx", "cortex-m4"),
        ("STM32WL33K8Tx", "cortex-m0plus"),
        ("STM32WBA55CGUx", "cortex-m33"),
        ("STM32N657X0Hx", "cortex-m55"),
        ("STM32C031C6Tx", "cortex-m0plus"),
    ],
)
def test_the_core_of_the_chip(chip, cpu):
    assert read(cproject(configuration("Debug", chip=chip))).cpu == cpu


def test_the_small_core_of_a_chip_that_has_two():
    assert read(cproject(configuration("Debug", chip="STM32H745ZITx", fpu="fpv4-sp-d16"))).cpu == "cortex-m4"
    assert read(cproject(configuration("Debug", chip="STM32H757XIHx", fpu="fpv4-sp-d16"))).cpu == "cortex-m4"
    assert read(cproject(configuration("Debug", chip="STM32H745ZITx", fpu="fpv5-d16"))).cpu == "cortex-m7"


def test_a_chip_candide_does_not_know_is_refused():
    with pytest.raises(CubeError, match="STM32X999RIx"):
        read(cproject(configuration("Debug", chip="STM32X999RIx")))
    with pytest.raises(CubeError, match="names no chip"):
        read(cproject(configuration("Debug", chip="")))


def test_a_file_candide_does_not_read():
    for text, why in (
        ('<?xml version="1.0"?><!DOCTYPE cproject><cproject/>', "<!DOCTYPE"),
        ('<?xml version="1.0"?><cproject><!ENTITY x "y"></cproject>', "<!ENTITY"),
        ("<cproject><wrong></cproject>", "not XML"),
        ("<cproject>" + " " * (8 << 20) + "</cproject>", "over 8 MB"),
    ):
        with pytest.raises(CubeError, match=why):
            read_cube_project(text, project_file())


def test_a_project_of_another_ide_is_refused():
    text = (
        '<?xml version="1.0"?><cproject><storageModule><cconfiguration><configuration name="Debug">'
        '<folderInfo resourcePath=""><toolChain><option superClass="ilg.gnuarmeclipse.managedbuild.cross.option.target_mcu" value="STM32F407VGTx"/></toolChain></folderInfo>'
        "</configuration></cconfiguration></storageModule></cproject>"
    )
    with pytest.raises(CubeError, match="Only projects of STM32CubeIDE are read"):
        read_cube_project(text, project_file())


def test_the_source_folders_and_what_they_leave_out():
    entries = '<entry kind="sourcePath" name="Core"/><entry kind="sourcePath" name="Drivers/CMSIS" excluding="Device/**/backup|Device/ST/a.c"/>'
    project = read(cproject(configuration("Debug", entries=entries)))
    assert project.sources.folders == ("Core", "Drivers/CMSIS")
    assert project.sources.excluded_files == ("Drivers/CMSIS/Device/ST/a.c",)
    assert project.sources.excluded_folders == ("Drivers/CMSIS/Device/**/backup",)


@pytest.mark.parametrize(
    "entries", ["", '<entry kind="outputPath" name="Debug"/>', '<entry kind="sourcePath" name=""/>'], ids=["none", "output only", "empty name"]
)
def test_the_whole_project_is_the_source_folder(entries):
    project = read(cproject(configuration("Debug", entries=entries), configuration("Release")))
    assert project.sources.folders == ("",)
    assert project.sources.excluded_folders == ("Debug", "Release", "build", "build-*", "cmake")


LINKS = (
    "<link><name>Drivers/hal.c</name><type>1</type><locationURI>PARENT-6-PROJECT_LOC/Drivers/x/hal.c</locationURI></link>"
    "<link><name>App</name><type>2</type><locationURI>PARENT-2-PROJECT_LOC/App</locationURI></link>"
    "<link><name>Core/main.c</name><type>1</type><locationURI>PROJECT_LOC/Core/main.c</locationURI></link>"
    "<link><name>Other</name><type>2</type><locationURI>virtual:/virtual</locationURI></link>"
)


def test_the_files_and_the_folders_the_project_borrows():
    project = read(cproject(configuration("Debug", entries='<entry kind="sourcePath" name=""/>')), project_file(links=LINKS))
    assert project.sources.files == ("../../../../../../Drivers/x/hal.c", "Core/main.c")
    assert project.sources.folders == ("", "../../App")
    assert project.unread == ()


def test_a_link_the_build_does_not_look_into_is_nothing():
    project = read(cproject(configuration("Debug", entries='<entry kind="sourcePath" name="Core"/>')), project_file(links=LINKS))
    assert project.sources.files == ("Core/main.c",)
    assert project.sources.folders == ("Core",)


def test_a_link_an_entry_leaves_out_is_nothing():
    entries = '<entry kind="sourcePath" name="" excluding="Drivers/hal.c|App"/>'
    project = read(cproject(configuration("Debug", entries=entries)), project_file(links=LINKS))
    assert project.sources.files == ("Core/main.c",)
    assert project.sources.folders == ("",)


def test_a_link_candide_cannot_place_is_said():
    links = "<link><name>x.c</name><type>1</type><locationURI>file:/C:/x/x.c</locationURI></link>"
    project = read(cproject(configuration("Debug", entries='<entry kind="sourcePath" name=""/>')), project_file(links=links))
    assert project.sources.files == ()
    assert project.unread == ("The link x.c is left out: Candide does not know where file:/C:/x/x.c is",)


def test_what_is_left_out_is_said():
    others = '<folderInfo id="own" name="Core/main.c" resourcePath="Core/main.c"/>'
    text = cproject(configuration("Debug", others=others), configuration("Release"), configuration("USBH-HS_Debug"))
    project = read(text)
    assert (project.debug.name, project.release.name) == ("Debug", "Release")
    assert project.unread == ("The settings of its own for Core/main.c are left out", "The other configurations (USBH-HS_Debug) are left out")


def test_a_configuration_alone_is_the_one_built():
    project = read(cproject(configuration("USBH-HS_Release")))
    assert (project.debug.name, project.release) == ("USBH-HS_Release", None)


def test_a_define_each_configuration_has_its_own():
    debug = tool("tool.c.compiler", option("tool.c.compiler.option.definedsymbols", "", ("DEBUG", "USE_HAL_DRIVER")))
    release = tool("tool.c.compiler", option("tool.c.compiler.option.definedsymbols", "", ("USE_HAL_DRIVER", "NDEBUG")))
    project = read(cproject(configuration("Debug", debug), configuration("Release", release)))
    assert project.debug.c.defines == ("DEBUG", "USE_HAL_DRIVER")
    assert project.release.c.defines == ("USE_HAL_DRIVER", "NDEBUG")
    assert project.release.c.level == "os" and project.debug.c.level == "o0"


def test_a_project_written_in_cpp():
    compiler = tool(
        "tool.cpp.compiler", option("tool.cpp.compiler.option.languagestandard", f"{P}tool.cpp.compiler.option.languagestandard.value.gnupp17")
    )
    linker = tool("tool.cpp.linker", option("tool.cpp.linker.option.script", "../STM32F407VGTX_FLASH.ld"))
    project = read(cproject(configuration("Debug", compiler + linker)), project_file(cpp=True))
    assert project.cpp is True
    assert project.debug.cxx.standard == "gnu++17" and project.debug.c.standard == "gnu11"
    assert project.debug.link.script == "STM32F407VGTX_FLASH.ld"


def test_the_script_of_the_other_linker_when_the_own_has_none():
    cpp = tool("tool.cpp.linker", option("tool.cpp.linker.option.otherflags", "", ("-Wl,--print-memory-usage",)))
    c = tool("tool.c.linker", option("tool.c.linker.option.script", "../x.ld"), option("tool.c.linker.option.libraries", "", ("m",)))
    project = read(cproject(configuration("Debug", cpp + c)), project_file(cpp=True))
    assert project.debug.link.script == "x.ld"
    assert project.debug.link.libraries == ()
    assert project.debug.link.flags == ("-Wl,--print-memory-usage",)


def test_a_pattern_of_many_stars_is_quick():
    entries = f'<entry kind="sourcePath" name="" excluding="{"**/" * 40}{"*a" * 12}b|{"/".join(["*"] * 60)}"/>'
    link = f"<link><name>{'d/' * 80}{'a' * 200}.c</name><type>1</type><locationURI>PARENT-1-PROJECT_LOC/x.c</locationURI></link>"
    began = time.monotonic()
    read(cproject(configuration("Debug", entries=entries)), project_file(links=link))
    assert time.monotonic() - began < 1


@pytest.mark.parametrize(("pattern", "path", "taken"), [
    ("Core/*/old", "Core/a/old/x.c", True), ("Core/*/old", "Core/a/b/old/x.c", False), ("Core/**/old", "Core/a/b/old/x.c", True),
    ("Core/**", "Core/x.c", True), ("a[1]", "a[1]/x.c", True), ("a[1]", "a1/x.c", False), ("Core/x.c", "Core/x.cpp", False),
])  # fmt: skip
def test_what_a_pattern_takes_out(pattern, path, taken):
    entries = f'<entry kind="sourcePath" name="" excluding="{pattern}"/>'
    link = f"<link><name>{path}</name><type>1</type><locationURI>PARENT-1-PROJECT_LOC/x.c</locationURI></link>"
    assert (read(cproject(configuration("Debug", entries=entries)), project_file(links=link)).sources.files == ()) is taken


def test_what_the_other_configuration_says_otherwise_is_told():
    def linker(script):
        return tool("tool.c.linker", option("tool.c.linker.option.script", f"../{script}.ld"))

    project = read(cproject(configuration("Debug", linker("a")), configuration("Release", linker("b"))))
    assert project.unread == ("The linker scripts of Release are not those of Debug, which are used for both",)


@pytest.mark.parametrize("up", ["9" * 9, "9" * 5000])
def test_a_link_too_far_up_is_said(up):
    link = f"<link><name>Core/x.c</name><type>1</type><locationURI>PARENT-{up}-PROJECT_LOC/x.c</locationURI></link>"
    project = read(cproject(configuration("Debug")), project_file(links=link))
    assert project.sources.files == () and "is left out" in project.unread[0]
