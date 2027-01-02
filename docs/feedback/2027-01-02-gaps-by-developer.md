# Candide Review: What's Missing by Developer Persona

> Analysis of the Candide IDE codebase, documentation, backlog, and unfinished work.
> Date: 2026-03-05

---

## What Candide Has Today (The Foundation)

| Area | Details |
|------|---------|
| **Editing** | LSP-based completion, errors, rename, quick fixes for Python, C/C++, Rust, Fortran, Go, JS/TS, VHDL, Verilog, QML, LaTeX, and more |
| **Build** | Meson, CMake, Makefiles, SCons, just, Zig, Cargo, Go, npm, uv, PlatformIO, Zephyr, Arduino |
| **Tests** | Per-test rows, coverage, breaking-commit finder |
| **Debug** | gdb, lldb-dap, debugpy, delve, js-debug; inline values, memory view, crash dumps, ASAN/UBSAN/TSAN/valgrind/Miri |
| **Profile** | Flame graphs, line-level time, trends over weeks |
| **Git/GitHub** | Full integration: staging, conflicts, history, issues, PRs, CI runs |
| **Agents** | Claude Code, opencode, Mistral Vibe as peers with Keep/Drop review |
| **Data** | CSV, Parquet, HDF5, NetCDF, CDF, FITS as tables/plots; Jupyter notebooks; `# %%` scripts |
| **FPGA** | VHDL, Verilog, Amaranth, Migen, LiteX: simulate, waves, prove, block diagram, chip view, flash |
| **Microcontrollers** | STM32, ESP32, Pico, Arduino: build, flash, debug, serial, MicroPython |
| **Extensibility** | TOML files for languages/boards/build systems; Python plugins |

---

## 1. Young Dev

### What's there
- First-steps window (theme, keys)
- Project summary on start tab
- "Set Up Tools" offers for missing pieces
- Offers above files for missing dependencies
- Arduino/FPGA beginner paths (board asked, libraries in one click, first test bench written)
- Project templates for boards

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Guided learning / tutorials** | No interactive walkthrough. A young dev doesn't know what a language server is or why completion stopped working. |
| **Error message translation** | Compiler and LSP errors shown as-is. Beginners need plain-language help for template walls and cryptic messages. |
| **Simplified mode** | No general "simple mode" toggle to hide advanced panels (Debug, Profile, Trends, Module Map) until needed. |
| **Common mistakes library** | No "did you mean...?" for frequent beginner errors (forgotten import, wrong indentation, mismatched brackets). |
| **Learning project templates** | Templates exist for boards but not for "my first Python project" with explanatory comments. |

---

## 2. Senior C++/Qt Dev

### What's there
- clangd integration, Meson/CMake builds
- Assembly view with optimizer remarks, structure layout, macro expansion
- clang-tidy with fixes, ASAN/UBSAN/TSAN/valgrind
- Interface-changes-since-release, symbol graph, module map
- QML language server (qmlls), "Run File" for QML pages
- Profiling with line-level time

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Qt Widgets tooling** | No Qt Designer integration, no `.ui` file editing, no signal/slot navigation, no QRC editor, no Qt Linguist support. Only QML is covered. |
| **C++20 modules** | No mention of `.ixx`, `import`/`export` support. clangd support is nascent. |
| **Conan/vcpkg integration** | The industry-standard C++ package managers are not mentioned. Meson wraps only. |
| **Include-what-you-use** | No IWYU integration for finding unnecessary includes. |
| **Build cache visualization** | ccache/sccache stats panel showing hit rates not present. |
| **CMake multi-config** | Visual Studio configurations never tried (noted in unfinished.md). |
| **Sanitizer suppressions UI** | Suppressions files respected but no UI to manage them. |

---

## 3. Senior Embedded Dev

### What's there
- STM32/ESP32/Pico/Arduino build+flash+debug
- OpenOCD, SVD register view, FreeRTOS tasks
- HardFault analysis with lines, stack usage analysis
- "What fills the flash/RAM" analysis
- STM32CubeMX/CubeIDE and Keil µVision project import
- Zephyr, PlatformIO, ESP-IDF, MicroPython
- board.toml for custom boards, serial monitor with curves
- Instruction-level stepping

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Real board testing** | Almost everything tried on emulators only. "No program was loaded into a real board yet." The entire embedded story is unproven on real hardware. |
| **RTT and SWO logging** | Explicitly listed as "Left" in the backlog. Serial-only today. |
| **ESP32 debugging** | ESP32, ESP32-S2, ESP32-C2 and Arduino are not debugged: they need a probe Candide does not know. |
| **Multi-core debugging** | No support for ESP32-S3 dual-core or STM32H7 dual-core. |
| **RTOS awareness beyond FreeRTOS** | Zephyr, ThreadX, RTX task lists not available. Only FreeRTOS. |
| **Device tree editor** | Zephyr overlays checked for errors but no graphical devicetree editor. |
| **Power profiling** | No integration with Nordic PPK, ST energy profiling, etc. |
| **Bootloader/OTA workflows** | No dual-bank OTA, bootloader jumping, or firmware update workflows. |
| **On-target unit testing** | PlatformIO native tests run on host, but on-target testing (Unity on board) not integrated. |
| **Logic analyzer integration** | No sigrok/PulseView integration for capturing traces alongside code. |

---

## 4. Senior FPGA Dev

### What's there
- VHDL, Verilog, Amaranth, Migen, LiteX
- Simulation (GHDL, Verilator), waves viewer with cursors/compare/radix
- cocotb test benches, formal verification (SymbiYosys)
- Block diagram, schematic view, state machine viewer
- Chip floorplan after P&R with critical path
- Board support (ULX3S, Tang Nano, GateMate, iCE40)
- LiteX SoC diagram, VHDL libraries

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Real board loading** | "Nothing was loaded into a real board yet, nor written to a flash." Everything is simulated/emulated. |
| **Mixed-language test benches** | VHDL test bench cannot use a Verilog module (and vice versa). Cross-language simulation is limited. |
| **SystemVerilog assertions** | `\|->`, `\|=>` and sequences not read by free tools. SVA support limited to what SymbiYosys/GHDL handle. |
| **Constrained random verification** | No SystemVerilog randomization, covergroups, or UVM support. |
| **Timing constraints editor** | No SDC/XDC file editor with syntax checking. |
| **IP catalog / reuse** | No IP core catalog or reuse workflow (like Vivado IP catalog or LibreCores). |
| **High-level synthesis** | No HLS support (Vivado HLS, LegUp, etc.). |
| **Vendor tool integration** | Only open-source tools (Yosys, nextpnr, GHDL). No Vivado, Quartus, or Diamond. |
| **HDL coverage** | No code coverage or functional coverage for HDL (unlike C++/Python). |
| **Waveform history** | Only last two runs kept. After two tries, the run before both is gone. |

---

## 5. Senior Python Dev

### What's there
- basedpyright/ty/pyright/pylsp, ruff/black, uv integration
- pytest with coverage, debugpy, profiling (line-level)
- Notebooks, `# %%` cells, variables panel, console
- Package management, type error reporting, venv management
- maturin for Rust extensions

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Web framework project support** | Django/Flask/FastAPI served via "Run File" but no project-level integration: no route listing, template debugging, ORM panel, migration management. |
| **Async debugging** | No specialized asyncio support. Debugging async code with debugpy is painful and Candide doesn't help. |
| **Dependency visualization** | No dependency tree panel, no "why is this package installed?", no security vulnerability scanning (pip-audit, safety). |
| **Python version management** | pyenv/rye integration not mentioned. Only uv. |
| **Jupyter enterprise features** | No JupyterHub support, no remote kernel connection, no nbconvert/export options. |
| **py-spy integration** | The standard for production Python profiling not mentioned. |
| **Packaging/publishing UI** | No UI for building wheels, uploading to PyPI, managing `__version__`, handling setuptools/hatchling/flit. |
| **Sphinx integration** | `.rst` preview exists but no autodoc workflow, no doc coverage reporting. |
| **Task runners** | No invoke/nox/tox integration. `just` supported but Python-specific task runners are not. |

---

## 6. Young Data Scientist

### What's there
- Jupyter notebooks, `# %%` scripts
- CSV/Parquet/HDF5/NetCDF/CDF/FITS as tables with plots
- SQL-like filtering on tables
- Variables panel, console
- Plotly/Altair support, LaTeX for papers

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Guided data exploration** | No "profile this dataset" button showing distributions, missing values, correlations (like pandas-profiling/ydata-profiling). |
| **Plot gallery / chart builder** | No drag-and-drop chart builder. Every plot requires code. |
| **Data cleaning assistants** | No UI for missing values, outlier detection, or dtype conversion. All code-based. |
| **Model training tracking** | No MLflow/W&B integration for experiment tracking. |
| **GPU monitoring** | Monitor panel shows processes but no GPU utilization, memory, or temperature. |
| **Dataset versioning** | No DVC integration or dataset version tracking. |
| **Interactive plotting** | Plotly figures drawn without hover, zoom, or pan. Static images only for most plot types. |
| **SQL query builder** | SQL filtering exists but no visual query builder for joining multiple tables. |
| **Jupyter widgets** | No ipywidgets support (JavaScript widgets don't show), no ipyleaflet. |

---

## 7. Senior Data Scientist

### What's there
- All of the young DS features plus:
- DuckDB/SQLite database browser
- PDF reading, LaTeX with PDF beside text
- Trends/charts over time, profiling
- Git integration for notebooks
- Agents that can read/run notebook cells

### What's missing

| Gap | Why it matters |
|-----|---------------|
| **Experiment tracking** | No MLflow, Weights & Biases, or DVC integration. Senior DS work revolves around tracking experiments. |
| **Model registry / deployment** | No model registry, model serving, or A/B testing framework integration. |
| **Feature store** | No Feast, Tecton, or other feature store integration. |
| **Distributed computing** | No Dask, Ray, or Spark integration. No cluster computing workflow. |
| **GPU profiling** | No NVIDIA Nsight, no PyTorch profiler integration, no CUDA debugging. |
| **Deep learning tooling** | No TensorBoard integration, no model architecture visualization, no gradient/activation inspection. |
| **Data pipeline orchestration** | No Airflow/Prefect/Dagster integration. |
| **A/B testing statistics** | No statistical testing toolbox, no power analysis tools. |
| **Collaborative notebooks** | No real-time notebook sharing (CRDT/ycpp foundation exists but not used for notebooks). |
| **AutoML** | No AutoGluon, H2O, or other AutoML integration. |
| **Model interpretability** | No SHAP/LIME integration for model explanation. |
| **Lakehouse formats** | No native support for Iceberg, Delta Lake, or Hudi. Parquet only. |

---

## Cross-Cutting Gaps Summary

| Gap | Affects |
|-----|---------|
| **Real hardware testing** (boards never tested on real devices) | Embedded, FPGA |
| **No visual/data-first tools** (everything is code-first) | Young dev, young DS |
| **No ML/experiment tracking ecosystem** | Data scientists |
| **No Qt Widgets tooling** (only QML) | C++/Qt dev |
| **No C++ package manager integration** (Conan/vcpkg) | C++ dev |
| **No RTT/SWO, limited RTOS support** | Embedded |
| **No vendor FPGA tool integration** | FPGA |
| **No Python web framework project support** | Python dev |
| **No async/await debugging aids** | Python dev |
| **Interactive plots are static** | Data scientists |
| **No guided learning / tutorials** | Young dev, young DS |

---

## Methodology

This review was based on:
- `README.md` — overview of current features
- `docs/manual/features.md` — complete feature list
- `docs/manual/*.md` — detailed manual pages (languages, debugging, data, FPGA, microcontrollers, exploring)
- `docs/backlog.md` — planned and completed work
- `docs/unfinished.md` — known limitations and untested paths
- `src/candide/plugins/` — 170+ plugin files showing actual implementation breadth
- `AGENTS.md` — architecture and review rules
