# 8-Bit (2-Digit BCD) Digital Calculator — Standalone Proteus Builder

A standalone, zero-dependency Python 3.9+ project that verifies a 64-IC `74LS` 8-bit (2-digit BCD) digital calculator netlist and procedurally generates ready-to-run **Proteus 8 Professional** (`.pdsprj`) simulation projects—no AI agent harness or external Python packages required.

---

## Quick Start (One Command)

```powershell
python build_calculator.py
```

This generates two simulation projects in `proteus_autobuild/output/`:
- `PhaseA_Simulation.pdsprj` — Combinational ALU (`ADD`, `SUB`, `MUL`) + Keypad + 7-Segment Display
- `Full_Calculator_ABC_Simulation.pdsprj` — Full sequential calculator (64 ICs, 2 Hz clock, 2-bit FSM, `74LS173` registers, Negative `N` flag, State/Op LEDs)

---

## Step-by-Step Guide for AI Agents

If you are an AI coding assistant operating on this repository, follow these exact steps:

1. **Verify Environment & Proteus Libraries:**
   ```powershell
   python --version
   python proteus_autobuild/build_proteus.py --inspect-libs
   ```
   If Proteus is installed in a non-default directory, set `PROTEUS_HOME` or `PROTEUS_LIBRARY_DIR` before running.
2. **Verify Netlist & Logic (Optional, ~30s):**
   ```powershell
   python sim/verify_all.py
   ```
   Expected result: `ERC PASSED (0 errors, 0 warnings)`, `20,111` combinational cases passed, `18` synchronous sequences passed, and `proteus_autobuild/design_data.json` synced.
3. **Build the 2 Simulation `.pdsprj` Files:**
   ```powershell
   python build_calculator.py
   ```
   Confirm `[OK]` with `single_use=0, outside=0, unreadable=0` for both:
   - `proteus_autobuild/output/PhaseA_Simulation.pdsprj`
   - `proteus_autobuild/output/Full_Calculator_ABC_Simulation.pdsprj`
4. **Control Encodings (Do Not Mix Up):**
   - **Operations (`OP1, OP0`):** `0, 0` = `ADD` | `0, 1` = `MUL` | `1, 0` = `SUB`
   - **FSM / Display State (`ST1, ST0`):** `0, 0` = Enter `A` | `0, 1` = Enter `B` | `1, 0` = Result `C`
5. **Do NOT** add external pip dependencies, modify `sim/netlist.py` without re-running `sim/verify_all.py`, or expect division/bonus flags (`DIV`, `Z`, `C`, `P`).

---

## Hardware Architecture (64 DIP ICs)

- **Logic Family:** `74LS` TTL (`+5 V` / `GND`) using only standard allowable ICs (`74LS00`, `02`, `04`, `08`, `14`, `32`, `47`, `74`, `85`, `86`, `139`, `147`, `153`, `157`, `173`, `283`, `NE555`).
- **Phase A (40 ICs, Sheets 1–3):** `74LS147` keypad encoder, `74LS153` display selector, `74LS47` 7-seg drivers, `74LS85`/`74LS157`/`74LS283` swap-and-9's-complement BCD adder/subtractor, `4×4` binary multiplier + 7-bit Double Dabble Bin→BCD, `74LS157` result MUX.
- **Phase B (19 ICs, Sheet 4):** `NE555` astable clock (replaced by `2Hz` digital clock in simulation), `74LS14` Schmitt trigger debounce, `74LS74` 2-FF edge detector & FSM, `74LS173` input/operand/opcode/result registers.
- **Phase C (5 ICs, Sheet 5):** Mandatory Negative (`N`) flag latch + `74LS139` State & Operator LED decoder.

---

## Step-by-Step Guide for Humans

Follow these steps to build and test the calculator on your Windows PC:

### Step 1: Check Prerequisites
1. Make sure **Python 3.9 or newer** is installed (`python --version` in PowerShell or Command Prompt).
2. Make sure **Proteus 8 Professional** (v8.6 – v8.17) is installed.
   - If Proteus is installed in a custom folder (not `C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional`), set an environment variable before running:
     ```powershell
     $env:PROTEUS_HOME = "D:\YourPath\Proteus 8 Professional"
     ```

### Step 2: Download & Generate the Proteus Files
1. Download or clone this repository and open a terminal inside the project folder.
2. Run:
   ```powershell
   python build_calculator.py
   ```
   *(Optional: run `python build_calculator.py --verify` to run the full 20,111-case logic verifier first, or `python build_calculator.py --open` to automatically open Proteus afterward.)*
3. Look inside `proteus_autobuild/output/` — you will see two files:
   - `PhaseA_Simulation.pdsprj`
   - `Full_Calculator_ABC_Simulation.pdsprj`

### Step 3: Test Phase A (Combinational ALU) in Proteus
1. Open `proteus_autobuild/output/PhaseA_Simulation.pdsprj` in Proteus 8 and click **Play (F12)**.
2. Set the **Display Selector** logic toggles to **`LS_ST1 = 1` and `LS_ST0 = 0`** so the 7-segment displays show the calculated result `C`.
3. Test the three operations using the `LS_A7..0`, `LS_B7..0`, and `LS_OP1..0` toggles (in BCD, 4 bits per digit):
   - **Addition (`OP1=0, OP0=0`):** Set `A = 27` (`0010 0111`), `B = 15` (`0001 0101`) → Display shows **`42`**.
   - **Multiplication (`OP1=0, OP0=1`):** Set `A = 07` (`0000 0111`), `B = 08` (`0000 1000`) → Display shows **`56`**.
   - **Subtraction (`OP1=1, OP0=0`):** Set `A = 15` (`0001 0101`), `B = 42` (`0100 0010`) → Display shows **`27`** and `LP_ALTB` = `1`.

### Step 4: Test the Full Calculator (Phase A + B + C) in Proteus
1. Open `proteus_autobuild/output/Full_Calculator_ABC_Simulation.pdsprj` in Proteus 8 and click **Play (F12)**.
2. Wait ~1 second per button click (the simulation clock runs at `2 Hz`) and click the on-screen keypad buttons:
   - Example 1: **`2` → `7` → `+` → `1` → `5` → `=`** → Display shows **`42`**, `ST_C` LED lights up, `ADD` LED lights up.
   - Example 2: **`1` → `2` → `-` → `2` → `3` → `=`** → Display shows **`11`**, **`N` (Negative) LED** lights up, `SUB` LED lights up.
   - Example 3: **`6` → `×` → `7` → `=`** → Display shows **`42`**, `MUL` LED lights up.
3. Click **`CLR`** at any time to reset all registers and start a new calculation.
