# IUT EEE 4308 — Proteus 8 Pro Auto-Builder (Windows)

Generates real, ready-to-simulate **Proteus 8.6–8.17 `.pdsprj` files** directly from the verified 94-IC DIP pin-level netlist (`design_data.json`) using your locally installed Labcenter `.LIB` libraries — **zero `pip install`, zero manual wiring, zero pixel clicking.**

## What Gets Generated (`output\`)

| File | Contents | Purpose |
| :--- | :--- | :--- |
| **`PhaseA_Simulation.pdsprj`** | All 59 Phase A ICs (Sheets 1–4, incl. Bonus Divider), 16 keys + `10kΩ` pull-ups, `2× 7SEG-COM-ANODE` + `14× 330Ω` + `2× 2.2kΩ`, `20` `LOGICSTATE` inputs, `LOGICPROBE` outputs, `C0..7` looped back to `R0..7` | **Phase A Demo & Verification** (due `08/01/2027`) |
| **`PhaseA_PCB_Ready.pdsprj`** | All 59 Phase A ICs (NO `LOGICSTATE`/`LOGICPROBE`), 16 keys + pull-ups, `2× 7-seg` + resistors, `59× 100nF` decoupling caps, `6× CONN-SIL` inter-board headers (`J_A2B_CTRL`, `J_OP_A`, `J_OP_B`, `J_REG_C`, `J_CTRL_IN`, `J_RES_OUT`) | **Proteus ARES PCB Layout** |
| **`Full_Calculator_ABC_Simulation.pdsprj`** | All 94 ICs (Phases A+B+C), `NE555` RC astable (`~1.5 Hz` sim clock), 16 keys, `2× 7-seg`, 14 status/op/clock LEDs + `330Ω`, 5 diagnostic probes | **Full Calculator End-to-End Sim** |
| **`Sheet1..4_*.pdsprj`** *(optional)* | Individual module testbenches (`--target sheets`) | **Modular Lab Report Screenshots** |

---

## 3-Step Quick Start on Windows

1. **Extract** `proteus_autobuild.zip` anywhere on your laptop (e.g., `Desktop\proteus_autobuild\`).
2. **Double-click `BUILD_PROTEUS_PROJECT.bat`** (or in PowerShell run:
   ```powershell
   .\BUILD_PROTEUS_PROJECT.ps1 -Target all -Open
   ```
   Optional standalone Sheet 1–4 testbenches:
   ```powershell
   python build_proteus.py --target sheets
   ```
   *(No extra packages needed; Python 3.9+ stdlib only. Install Pillow via `pip install pillow` only if you want offline PNG previews via `--preview`.)*
3. **Press `F12` (Play)** in Proteus 8 Pro!

---

## Quick Phase A Testbench Verification (`PhaseA_Simulation.pdsprj`)

Because `C0..7` is looped back to `R0..7`, set `ST1=1, ST0=1` (Result C state; `00`=Operand A, `01`=Operand B, `11`=Result C, `10`=unused/GND) on the `LS_ST1`, `LS_ST0` toggles and test:

| Test | `A7..A0` (BCD) | `B7..B0` (BCD) | `OP1, OP0` | Expected 7-Seg (`DS1 DS2`) | Expected Flags |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **27 + 15** | `0010 0111` | `0001 0101` | `0, 0` | **`42`** | `LP_CARRY=0` |
| **99 + 01** | `1001 1001` | `0000 0001` | `0, 0` | **`00`** | `LP_CARRY=1` |
| **15 − 42** | `0001 0101` | `0100 0010` | `0, 1` | **`27`** | `LP_ALTB=1` (`A<B`) |
| **7 × 8** | `0000 0111` | `0000 1000` | `1, 0` | **`56`** | — |
| **85 ÷ 9** | `1000 0101` | `0000 1001` | `1, 1` | **`09`** | (Bonus divider) |

*(In `Full_Calculator_ABC_Simulation.pdsprj`, just press Play and click the real keypad buttons: e.g. `2` `7` `+` `1` `5` `=` — wait ~1–2 clock pulses per press because of the NE555 ~1.5 Hz simulation clock.)*

### Transferring `PhaseA_PCB_Ready.pdsprj` to Proteus ARES
1. Open `output\PhaseA_PCB_Ready.pdsprj` in Proteus 8 Pro.
2. Run **Tools → Electrical Rule Check** and **Tools → Design Explorer** (verify packages: `DIL14`/`DIL16`, resistors, caps, `CONN-SIL*`).
3. Switch to **PCB Layout (ARES)** to place parts, draw the board outline, place ground plane/tracks, and run DRC.

---

## Troubleshooting

- **"No Proteus .LIB library directories found"** — Set the path explicitly in PowerShell and re-run:
  ```powershell
  $env:PROTEUS_HOME = "C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional"
  python build_proteus.py --inspect-libs
  ```
  (Or set `$env:PROTEUS_LIBRARY_DIR` directly to the folder containing `TTL.LIB` and `DEVICE.LIB`.)
- **Missing connector or part name** — Run `python build_proteus.py --inspect-libs` to see which exact `.LIB` symbol resolved or failed.
- **Proteus 8.6–8.17 compatibility** — Generated files use `FILEVER 814` with `$MKRORIGIN` first, padded non-inline property blocks, `EMPTY_CDB` auto-rebuild, and explicit `VCC=5V`/`GND=0V` rails in `SCRIPTS/PWRRAILS.DAT`. If a Proteus 8.13+ dialog asks to migrate/rebuild `ROOT.CDB`, click **Yes / OK** — it preserves every component and net terminal cleanly.
- **Multi-element gates (`U2:A..F`)** — Every multi-element TTL package (`74LS00`, `02`, `04`, `08`, `14`, `32`, `74`, `86`, and `139`/`153` if split in your `.LIB`) is placed cleanly with all unused gate inputs tied to `GND` (zero floating pins).

## Optional: Local Antigravity Desktop MCP Config

This bundle uses the MIT-licensed `ROOT.DSN` binary engine from [`zagorneanuadrian/proteus-mcp`](https://github.com/zagorneanuadrian/proteus-mcp) (built on `Xedygen/proteus-mcp`, see `engine\NOTICE.md` & `engine\LICENSE`). If you also want an AI agent on your Windows desktop to inspect/tweak the generated `.pdsprj` directly via MCP, clone `zagorneanuadrian/proteus-mcp` locally and run its `Setup_Antigravity.cmd`.
