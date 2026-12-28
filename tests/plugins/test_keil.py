"""What the .uvprojx of a project of Keil µVision says: its chip, its processor, the memories of the chip, its files, and what is
left out."""

import pytest

from candide.plugins.keil import KeilError
from candide.plugins.keil_startup import Memory
from plugins.keil_help import CPU_M4, file, group, read, rte, uvprojx


def test_the_name_the_chip_and_the_processor():
    project = read(uvprojx())
    assert (project.name, project.device, project.cpu) == ("blinky", "STM32F103C8", "cortex-m3")
    assert (project.fpu, project.floatabi) == ("", "soft")
    assert (project.rom, project.ram) == (Memory(0x08000000, 0x10000), Memory(0x20000000, 0x5000))
    assert (project.defines, project.includes, project.sources, project.cpp, project.notes) == (("STM32F10X_MD",), (), (), False, ())


def test_the_output_name_is_the_name_when_it_is_there():
    assert read(uvprojx(name="Target 1", output="blinky")).name == "blinky"


@pytest.mark.parametrize(
    "cpu",
    [
        'IRAM(0x20000000,0x20000) IROM(0x08000000,0x100000) CPUTYPE("Cortex-M3") CLOCK(12000000) ELITTLE',
        'IRAM(0x20000000-0x2001FFFF) IROM(0x8000000-0x80FFFFF) CLOCK(25000000) CPUTYPE("Cortex-M3")',
    ],
)
def test_both_writings_of_the_cpu_say_the_same_memories(cpu):
    project = read(uvprojx(cpu=cpu))
    assert (project.rom, project.ram) == (Memory(0x08000000, 0x100000), Memory(0x20000000, 0x20000))


def test_the_memories_the_user_set_are_used_when_umfTarg_says_so():
    on_chip = (
        "<OnChipMemories>"
        "<OCR_RVCT4><StartAddress>0x8004000</StartAddress><Size>0x10000</Size></OCR_RVCT4>"
        "<OCR_RVCT9><StartAddress>0x20000000</StartAddress><Size>0x4000</Size></OCR_RVCT9>"
        "</OnChipMemories>"
    )
    project = read(uvprojx(umf="1", on_chip=on_chip))
    assert (project.rom, project.ram) == (Memory(0x08004000, 0x10000), Memory(0x20000000, 0x4000))


def test_a_memory_the_user_left_empty_is_the_one_of_the_cpu():
    on_chip = "<OnChipMemories><OCR_RVCT4><StartAddress>0x8004000</StartAddress><Size>0x0</Size></OCR_RVCT4></OnChipMemories>"
    assert read(uvprojx(umf="1", on_chip=on_chip)).rom == Memory(0x08000000, 0x10000)


def test_a_scatter_file_is_not_read_and_it_is_said():
    project = read(uvprojx(umf="0", scatter="STM32F103.sct"))
    assert project.notes == ("The scatter file STM32F103.sct is not read: the memories the chip has are used",)


@pytest.mark.parametrize(
    ("cpu", "rvds", "said"),
    [
        (CPU_M4, "2", ("fpv4-sp-d16", "hard")),
        ('IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) FPU3(DFPU) CPUTYPE("Cortex-M7")', "3", ("fpv5-d16", "hard")),
        ('IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) FPU2 CPUTYPE("Cortex-M7")', "2", ("fpv5-sp-d16", "hard")),
        ('IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) FPU3(SFPU) CPUTYPE("Cortex-M33")', "3", ("fpv5-sp-d16", "hard")),
        ('IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) CPUTYPE("Cortex-M7")', "2", ("fpv5-sp-d16", "hard")),
        (CPU_M4, "0", ("", "soft")),
        ('IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) FPU2 CPUTYPE("Cortex-M3")', "2", ("", "soft")),
    ],
)
def test_the_floating_point_unit_the_project_uses(cpu, rvds, said):
    assert (read(uvprojx(cpu=cpu, rvds=rvds)).fpu, read(uvprojx(cpu=cpu, rvds=rvds)).floatabi) == said


@pytest.mark.parametrize(
    ("said", "cpu"),
    [("Cortex-M0", "cortex-m0"), ("Cortex-M0+", "cortex-m0plus"), ("Cortex-M3", "cortex-m3"), ("Cortex-M23", "cortex-m23"), ("Cortex-M33", "cortex-m33")],
)
def test_the_cores_the_project_names(said, cpu):
    assert read(uvprojx(cpu=f'IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) CPUTYPE("{said}")')).cpu == cpu


def test_a_chip_that_is_no_cortex_m_is_refused():
    with pytest.raises(KeilError, match=r"The project is for a AT89C51, not an ARM Cortex-M"):
        read(uvprojx(device="AT89C51", cpu="CLOCK(12000000)"))


def test_a_processor_of_another_kind_is_refused():
    with pytest.raises(KeilError, match=r"for a Cortex-A7, not an ARM Cortex-M"):
        read(uvprojx(cpu='IROM(0x8000000,0x100000) IRAM(0x20000000,0x20000) CPUTYPE("Cortex-A7")'))


def test_the_defines_and_the_folders_it_includes():
    project = read(uvprojx(defines="USE_HAL_DRIVER, HSE_VALUE=8000000   DEBUG", includes="..\\Core\\Inc;..\\Drivers\\Inc;"), ("Core/Inc", "Drivers/Inc"))
    assert project.defines == ("USE_HAL_DRIVER", "HSE_VALUE=8000000", "DEBUG", "STM32F10X_MD")
    assert project.includes == ("Core/Inc", "Drivers/Inc")
    assert project.notes == ()


def test_a_folder_or_a_file_of_the_project_that_is_not_there_is_said():
    project = read(
        uvprojx(includes="..\\Core\\Inc;C:\\Keil_v5\\ARM\\Inc", groups=[group("USER", [file("led.c", "1", "..\\USER\\led.c")])]),
        ("Core/Inc",),
    )
    assert project.includes == ("Core/Inc",)
    assert project.notes == (
        "The file ..\\USER\\led.c is not in the project",
        "The include folder C:\\Keil_v5\\ARM\\Inc is not in the project",
    )


def test_at_most_twenty_of_each_kind_are_named():
    many = [group("USER", [file(f"f{one}.c", "1", f"..\\USER\\f{one}.c") for one in range(25)])]
    project = read(uvprojx(groups=many), ())
    assert len(project.notes) == 21
    assert project.notes[-1] == "and 5 more"


def test_a_file_of_keils_own_packages_is_not_named_by_itself():
    of_a_package = group("StdPeriph", [file("misc.c", "1", "C:\\Keil_v5\\ARM\\PACK\\Keil\\STM32F1xx_DFP\\2.0.0\\Device\\src\\misc.c")])
    assert read(uvprojx(groups=[of_a_package]), ()).notes == ()


def test_the_options_of_arms_compiler_are_not_passed_on():
    project = read(uvprojx(misc="--c99 -Otime --split_sections --gnu --diag_suppress=1 -O2 --no_dwarf4"))
    assert project.notes == (
        "--diag_suppress=1 is an option of ARM's compiler, and is not passed on",
        "--no_dwarf4 is an option of ARM's compiler, and is not passed on",
    )


def test_the_sources_by_their_kind():
    files = [
        group(
            "USER",
            [
                file("main.c", "1", "..\\USER\\main.c"),
                file("app.cpp", "8", "..\\USER\\app.cpp"),
                file("startup.s", "2", "..\\USER\\startup.s"),
                file("notes.txt", "5", "..\\USER\\notes.txt"),
                file("splash.bmp", "9", "..\\USER\\splash.bmp"),
                file("math.a", "4", "..\\USER\\math.a"),
            ],
        )
    ]
    project = read(uvprojx(groups=files), ("USER/main.c", "USER/app.cpp", "USER/startup.s", "USER/notes.txt", "USER/splash.bmp", "USER/math.a"))
    assert project.sources == ("USER/main.c", "USER/app.cpp", "USER/startup.s")
    assert project.cpp is True
    assert project.notes == ("The library math.a was made for ARM's linker: it is left out",)


def test_what_a_group_or_a_file_leaves_out_is_not_built():
    files = [
        group("USER", [file("main.c", "1", "..\\USER\\main.c"), file("old.c", "1", "..\\USER\\old.c", built=False)]),
        group("BACKUP", [file("copy.c", "1", "..\\BACKUP\\copy.c")], built=False),
    ]
    assert read(uvprojx(groups=files), ("USER/main.c", "USER/old.c", "BACKUP/copy.c")).sources == ("USER/main.c",)


def test_the_sources_of_keils_own_packages_are_taken():
    where = "MDK-ARM/RTE/Device/STM32F103ZE/startup_stm32f10x_hd.s"
    project = read(uvprojx(rte_part=rte(sources=["RTE\\Device\\STM32F103ZE\\startup_stm32f10x_hd.s"])), (where,))
    assert project.sources == (where,)


def test_a_source_of_keils_own_packages_that_is_not_there_is_nothing():
    project = read(uvprojx(rte_part=rte(sources=["RTE\\Device\\STM32F103ZE\\startup_stm32f10x_hd.s"])))
    assert project.sources == () and project.notes == ()


def test_the_parts_of_keils_own_packages_are_said():
    parts = [("Device", "Startup", ""), ("Device", "StdPeriph Drivers", "GPIO"), ("CMSIS", "CORE", "")]
    parts += [("Device", "Startup", f"S{one}") for one in range(9)]
    project = read(uvprojx(rte_part=rte(components=parts)))
    assert project.notes == (
        "It uses parts of Keil's own packages, which are not in the project: "
        "Device Startup, Device StdPeriph Drivers GPIO, Device Startup S0, Device Startup S1, Device Startup S2, "
        "Device Startup S3, Device Startup S4, Device Startup S5 and 3 more",
    )


@pytest.mark.parametrize(
    ("device", "said"),
    [
        ("STM32F103T4", "STM32F10X_LD"),
        ("STM32F103C8", "STM32F10X_MD"),
        ("STM32F103R8", "STM32F10X_MD"),
        ("STM32F100RB", "STM32F10X_MD_VL"),
        ("STM32F103RC", "STM32F10X_HD"),
        ("STM32F103VE", "STM32F10X_HD"),
        ("STM32F107VC", "STM32F10X_CL"),
        ("STM32F103ZF", "STM32F10X_XL"),
    ],
)
def test_the_family_of_an_stm32f1_chip_is_defined(device, said):
    assert read(uvprojx(device=device)).defines == (said,)


def test_a_define_of_the_project_says_the_family_already():
    assert read(uvprojx(device="STM32F103C8", defines="STM32F10X_HD")).defines == ("STM32F10X_HD",)


def test_another_chip_gets_no_family():
    assert read(uvprojx(device="STM32F407VG")).defines == ()


def test_the_other_targets_are_named():
    project = read(uvprojx(others=("Debug", "Release")))
    assert project.notes == ("The other targets are left out: Debug, Release",)


def test_a_file_that_is_no_project_of_keil_is_refused():
    with pytest.raises(KeilError, match="not a project of Keil"):
        read("<Project><Targets/></Project>")


def test_a_doctype_or_an_entity_is_refused():
    with pytest.raises(KeilError, match="holds <!DOCTYPE"):
        read("<!DOCTYPE x><Project/>")
    with pytest.raises(KeilError, match="holds <!ENTITY"):
        read('<!ENTITY a "b"><Project/>')


def test_a_project_file_of_over_8_mb_is_refused():
    with pytest.raises(KeilError, match="over 8 MB"):
        read(" " * ((8 << 20) + 1))
