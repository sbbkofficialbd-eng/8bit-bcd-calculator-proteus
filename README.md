# 8-Bit (2-Digit BCD) Digital Calculator — Standalone Proteus Builder

A standalone, zero-dependency Python 3.9+ project that verifies a 64-IC `74LS` 8-bit (2-digit BCD) digital calculator netlist and procedurally generates ready-to-run **Proteus 8 Professional** (`.pdsprj`) schematics and PCB-ready projects—no AI agent harness or external Python packages required.

## Quick Start (Just Python + Proteus)

1. **Prerequisites:**
   - **Python 3.9+**
   - **Proteus 8 Professional** (8.6 – 8.17) installed (default path `C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional\DATA\LIBRARY`, or set `PROTEUS_HOME` / `PROTEUS_LIBRARY_DIR`).

2. **Build the Proteus `.pdsprj` simulations (one command):**
   ```powershell
   python build_calculator.py
   ```
   Optional flags:
   - `python build_calculator.py --verify` — runs `sim/verify_all.py` first, then builds the two `.pdsprj` files.
   - `python build_calculator.py --open` — opens `PhaseA_Simulation.pdsprj` in Proteus after building.

3. **Open in Proteus:**
   Generated files are placed in `proteus_autobuild/output/`:
   - `PhaseA_Simulation.pdsprj` — Combinational ALU (`ADD`, `SUB`, `MUL`) + Keypad + 7-Segment Display
   - `Full_Calculator_ABC_Simulation.pdsprj` — Full sequential calculator (64 ICs, 2 Hz clock, 2-bit FSM, `74LS173` registers, Negative `N` flag, State/Op LEDs)

4. **Verify Netlist & Logic (Optional):**
   ```powershell
   python sim/verify_all.py
   ```
   Runs ERC and the DIP pin-level simulator across 20,111 combinational test cases (`ENC:11`, `ADD:10,000`, `SUB:10,000`, `MUL:100`) and 18 synchronous clock-by-clock button sequences, and syncs `build/design_data.json` to `proteus_autobuild/design_data.json`.

## Hardware Architecture (64 DIP ICs)

- **Logic Family:** `74LS` TTL (`+5 V` / `GND`) using only standard allowable ICs (`74LS00`, `02`, `04`, `08`, `14`, `32`, `47`, `74`, `85`, `86`, `139`, `147`, `153`, `157`, `173`, `283`, `NE555`).
- **Operations (`OP1, OP0`):**
  - `0, 0` → `ADD` (`A + B`)
  - `0, 1` → `MUL` (`A × B`, single-digit inputs `0..9 × 0..9`)
  - `1, 0` → `SUB` (`|A − B|`, sets mandatory Negative flag `N` when `A < B`)
- **FSM State & Display Selector (`ST1, ST0`):**
  - `0, 0` → Enter Operand `A`
  - `0, 1` → Enter Operand `B`
  - `1, 0` → Display Result `C`
- **Phase Breakdown:**
  - **Phase A (40 ICs, Sheets 1–3):** `74LS147` keypad encoder, `74LS153` display selector, `74LS47` 7-seg drivers, `74LS85`/`74LS157`/`74LS283` swap-and-9's-complement BCD adder/subtractor, `4×4` binary multiplier + 7-bit Double Dabble Bin→BCD, `74LS157` result MUX.
  - **Phase B (19 ICs, Sheet 4):** `NE555` astable clock, `74LS14` Schmitt trigger debounce, `74LS74` 2-FF edge detector & FSM, `74LS173` input/operand/opcode/result registers.
  - **Phase C (5 ICs, Sheet 5):** Mandatory Negative (`N`) flag latch + `74LS139` State & Operator LED decoder.
