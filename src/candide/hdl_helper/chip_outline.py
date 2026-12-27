"""The whole chip as nextpnr knows it, for Candide: nextpnr runs this file in place of a design, with the arguments that choose
the chip only, and it writes the place of every tile of the chip with the kind of what it holds, so that the Chip view can draw
the parts a design leaves empty. Standard library only: it runs inside nextpnr.

The file named by the environment variable CANDIDE_CHIP_OUTLINE gets:
{"tiles": {"logic": [[x, y], ...], "memory": [...], "arithmetic": [...], "pins": [...], "clocks": [...], "other": [...]}}
"""

import json
import os

VARIABLE = "CANDIDE_CHIP_OUTLINE"
# A tile is of the first kind that one of its bels is. A tile of logic that also holds a small memory made of its LUTs
# (TRELLIS_RAMW, RAM16SDP4) has none of the memory kinds' names in it: it stays logic.
KINDS = ("memory", "arithmetic", "logic", "pins", "clocks")
NAMES = {
    "memory": ("ICESTORM_RAM", "ICESTORM_SPRAM", "DP16KD", "BSRAM", "RAM", "RAM_HALF_L"),
    "arithmetic": ("ICESTORM_DSP", "MULT18X18D", "MULT18X18", "MULT9X9", "ALU54B", "PADD18", "DSP"),
    "logic": (
        "ICESTORM_LC", "TRELLIS_COMB", "TRELLIS_FF", "LUT4", "DFF", "ALU", "CPE_LT_L", "CPE_LT_U", "CPE_FF_L", "CPE_FF_U", "CPE_COMP",
        "CPE_BRIDGE",
    ),
    "pins": ("SB_IO", "TRELLIS_IO", "IOB", "GPIO", "IOSEL", "IO_I3C"),
    "clocks": ("SB_GB", "ICESTORM_PLL", "EHXPLLL", "DLLDELD", "BUFG", "DCS", "DQCE", "CLKIN", "GLBOUT", "PLL"),
}
OTHER = "other"


def kind_of(names):
    """The kind of a tile, from the names of what it holds; "other" when none of them is known."""
    for kind in KINDS:
        if any(name in NAMES[kind] for name in names):
            return kind
    return OTHER


def outline(tiles):
    """`tiles`: each tile of the chip with the names of its bels, by its place."""
    found = {kind: [] for kind in (*KINDS, OTHER)}
    for (x, y), names in tiles.items():
        found[kind_of(names)].append([x, y])
    return found


def main():
    tiles = {}
    for bel in ctx.getBels():  # noqa: F821 nextpnr's own
        place = ctx.getBelLocation(bel)  # noqa: F821
        tiles.setdefault((place.x, place.y), []).append(ctx.getBelType(bel))  # noqa: F821
    with open(os.environ[VARIABLE], "w", encoding="utf-8") as file:
        json.dump({"tiles": outline(tiles)}, file)


if "ctx" in globals():  # nextpnr runs this file; a test imports it
    main()
