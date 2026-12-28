"""A project of Keil µVision, made up for the tests: the text of its .uvprojx, as the real files have it."""

from __future__ import annotations

import pathlib
import posixpath
from collections.abc import Callable, Iterable

from candide.plugins.keil import KeilProject, read_keil_project

CPU_M3 = 'IRAM(0x20000000,0x5000) IROM(0x08000000,0x10000) CPUTYPE("Cortex-M3") CLOCK(12000000) ELITTLE'
CPU_M4 = 'IRAM(0x20000000-0x2001FFFF) IROM(0x8000000-0x80FFFFF) CLOCK(25000000) FPU2 CPUTYPE("Cortex-M4")'

# What a startup file of a chip is, in the language of ARM's assembler: its table, its stack and its heap.
STARTUP = """; the startup of the chip, as its maker writes it
Stack_Size      EQU     0x400
Heap_Size       EQU     0x200

                AREA    STACK, NOINIT, READWRITE, ALIGN=3
__initial_sp

                AREA    RESET, DATA, READONLY
__Vectors       DCD     __initial_sp
                DCD     Reset_Handler
                DCD     NMI_Handler
__Vectors_End

                AREA    |.text|, CODE, READONLY
Reset_Handler   PROC
                EXPORT  Reset_Handler             [WEAK]
                IMPORT  SystemInit
                IMPORT  __main
                LDR     R0, =SystemInit
                BLX     R0
                LDR     R0, =__main
                BX      R0
                ENDP
                ALIGN
                END
"""


def file(name: str, kind: str = "1", path: str = "", built: bool = True) -> str:
    """One <File> of a group: its name, its FileType and the path it has on the computer that made the project."""
    option = "" if built else "<FileOption><CommonProperty><IncludeInBuild>0</IncludeInBuild></CommonProperty></FileOption>"
    return f"<File><FileName>{name}</FileName><FileType>{kind}</FileType><FilePath>{path}</FilePath>{option}</File>"


def group(name: str, files: Iterable[str] = (), built: bool = True) -> str:
    """One <Group> of the project, with the files the build takes unless it says otherwise."""
    option = "" if built else "<GroupOption><CommonProperty><IncludeInBuild>0</IncludeInBuild></CommonProperty></GroupOption>"
    return f"<Group><GroupName>{name}</GroupName><Files>{''.join(files)}</Files>{option}</Group>"


def rte(sources: Iterable[str] = (), components: Iterable[tuple[str, str, str]] = ()) -> str:
    """The <RTE> part of a project: the sources of Keil's own packages it borrows, and the parts of its packages it uses."""
    files = "".join(f'<file category="source" name="part"><instance index="0">{one}</instance></file>' for one in sources)
    parts = "".join(f'<component Cclass="{one[0]}" Cgroup="{one[1]}" Csub="{one[2]}"/>' for one in components)
    return f"<RTE><files>{files}</files><components>{parts}</components></RTE>"


def uvprojx(
    name: str = "blinky",
    output: str = "",
    device: str = "STM32F103C8",
    cpu: str = CPU_M3,
    rvds: str = "0",
    defines: str = "",
    includes: str = "",
    misc: str = "",
    groups: Iterable[str] = (),
    others: Iterable[str] = (),
    rte_part: str = "",
    on_chip: str = "",
    umf: str = "",
    scatter: str = "",
) -> str:
    """The text of a .uvprojx: the target that is built, and the names of the other ones."""
    common = f"<Device>{device}</Device><Cpu>{cpu}</Cpu><OutputName>{output}</OutputName>"
    ads = (
        "<TargetArmAds>"
        "<Cads><VariousControls>"
        f"<Define>{defines}</Define><IncludePath>{includes}</IncludePath><MiscControls>{misc}</MiscControls>"
        "</VariousControls></Cads>"
        "<Aads><VariousControls><Define>ASM_ONLY=1</Define><IncludePath>..\\Asm</IncludePath><MiscControls>--c99</MiscControls></VariousControls></Aads>"
        f"<ArmAdsMisc>{on_chip}</ArmAdsMisc>"
        f"<LDads><umfTarg>{umf}</umfTarg><ScatterFile>{scatter}</ScatterFile></LDads>"
        "</TargetArmAds>"
    )
    target = (
        f"<Target><TargetName>{name}</TargetName><ToolsetNumber>0x4</ToolsetNumber>"
        f'<ToolsetName>ARM-ADS</ToolsetName><TargetOption><TargetCommonOption>{common}</TargetCommonOption>'
        f"<RvdsVP>{rvds}</RvdsVP>{ads}</TargetOption>"
        f"<Groups>{''.join(groups)}</Groups></Target>"
    )
    there = "".join(f"<Target><TargetName>{one}</TargetName></Target>" for one in others)
    return f'<?xml version="1.0" encoding="UTF-8"?><Project><SchemaVersion>2.1</SchemaVersion><Targets>{target}{there}</Targets>{rte_part}</Project>'


def finder(paths: Iterable[str] = (), folder: str = "MDK-ARM") -> Callable[[str], str | None]:
    """What read_keil_project is given: where the paths of a project are, from the folder of its file."""
    known = set(paths)

    def find(path: str) -> str | None:
        found = posixpath.normpath(posixpath.join(folder, path)) if folder else posixpath.normpath(path)
        return found if found in known else None

    return find


def read(text: str, paths: Iterable[str] = (), folder: str = "MDK-ARM") -> KeilProject:
    """The project a .uvprojx text says, for a project that has the paths given, its file in `folder`."""
    return read_keil_project(text, finder(paths, folder))


def write_project(folder: pathlib.Path, name: str = "blinky", said: dict | None = None) -> pathlib.Path:
    """A project of Keil µVision on the disk: its .uvprojx in MDK-ARM, with a C file, a header and a startup above it."""
    (folder / "MDK-ARM").mkdir(parents=True, exist_ok=True)
    (folder / "Core").mkdir(parents=True, exist_ok=True)
    (folder / "Core/main.c").write_text('#include "led.h"\n\nint main(void)\n{\n  while (1)\n  {\n  }\n}\n')
    (folder / "Core/led.h").write_text("#define LED_PIN 1U\n")
    (folder / "Core/startup_stm32f10x_md.s").write_text(STARTUP)
    settings = {
        "groups": [
            group(
                "Core",
                [
                    file("main.c", "1", "..\\Core\\main.c"),
                    file("startup_stm32f10x_md.s", "2", "..\\Core\\startup_stm32f10x_md.s"),
                ],
            )
        ],
        "includes": "..\\Core",
    } | (said or {})
    path = folder / "MDK-ARM" / f"{name}.uvprojx"
    path.write_text(uvprojx(name=name, **settings))
    return path
