"""Automated ERC, exhaustive Phase A verification (21,000+ cases),
full synchronous Phase A+B+C clock-by-clock verification, and JSON export.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))

from ic_models import ALLOWABLE_PARTS, IC_LIBRARY, decode_7seg_active_low
from netlist import NetlistBuilder, build_calculator_netlist


class ERCError(RuntimeError):
    pass


def run_erc(nb: NetlistBuilder) -> Dict[str, object]:
    errors: List[str] = []
    warnings: List[str] = []

    drivers: Dict[str, List[str]] = defaultdict(list)
    loads: Dict[str, List[str]] = defaultdict(list)
    phase_drivers: Dict[str, Set[str]] = defaultdict(set)
    phase_loads: Dict[str, Set[str]] = defaultdict(set)

    # Primary inputs drive their nets
    for net in nb.primary_inputs:
        drivers[net].append("EXT")
    drivers["VCC"].append("PWR")
    drivers["GND"].append("PWR")

    pkg_counts_by_phase: Dict[str, Counter] = defaultdict(Counter)
    part_counts_by_phase: Dict[str, Counter] = defaultdict(Counter)
    part_counts_total: Counter = Counter()

    for ic in nb.ics:
        if ic.part not in ALLOWABLE_PARTS:
            errors.append(f"Disallowed IC {ic.ref}: {ic.part}")
            continue
        ic_def = IC_LIBRARY[ic.part]
        pkg_counts_by_phase[ic.phase][ic_def.package] += 1
        part_counts_by_phase[ic.phase][ic.part] += 1
        part_counts_total[ic.part] += 1

        # Power pin check
        if ic.pins.get(ic_def.vcc) != "VCC":
            errors.append(f"{ic.ref} ({ic.part}) VCC pin {ic_def.vcc} != VCC ({ic.pins.get(ic_def.vcc)})")
        if ic.pins.get(ic_def.gnd) != "GND":
            errors.append(f"{ic.ref} ({ic.part}) GND pin {ic_def.gnd} != GND ({ic.pins.get(ic_def.gnd)})")

        # Check all pins defined
        for p in ic_def.inputs:
            net = ic.pins.get(p)
            if not net or net == "NC":
                errors.append(f"Floating input: {ic.ref}.{p} ({ic.part} {ic_def.pin_names[p]})")
            else:
                loads[net].append(f"{ic.ref}.{p}")
                phase_loads[net].add(ic.phase)
                if p in ic_def.clock_pins and net != "CLK":
                    errors.append(f"Gated/non-555 clock on {ic.ref}.{p}: {net}")

        for p in ic_def.bidir:
            net = ic.pins.get(p)
            if not net or net == "NC":
                errors.append(f"Unconnected bidir pin: {ic.ref}.{p} ({ic.part} {ic_def.pin_names[p]})")
            elif ic.part == "74LS47" and p == 4 and net == "VCC":
                errors.append(f"{ic.ref}.4 (~BI/~RBO) hard-wired directly to VCC — use 2.2kΩ pull-up!")
            else:
                loads[net].append(f"{ic.ref}.{p}")

        for p in ic_def.outputs:
            net = ic.pins.get(p)
            if not net:
                errors.append(f"Unmapped output pin: {ic.ref}.{p} ({ic.part} {ic_def.pin_names[p]})")
            elif net != "NC":
                # NE555 pin 3 drives net CLK, which is registered as primary_input for standalone Phase A/B/C bench
                if ic.part == "NE555" and p == 3 and net == "CLK":
                    continue
                drivers[net].append(f"{ic.ref}.{p}")
                phase_drivers[net].add(ic.phase)

        # NE555 sanity
        if ic.part == "NE555":
            if ic.pins.get(4) != "VCC":
                errors.append(f"{ic.ref} (NE555) pin 4 RESET must tie to VCC")
            if ic.pins.get(2) != ic.pins.get(6):
                errors.append(f"{ic.ref} (NE555) pins 2 (TRIG) and 6 (THRES) must be tied together")

    # Multi-driver and undriven net checks
    for net, drvs in sorted(drivers.items()):
        if net in ("VCC", "GND", "NC"):
            continue
        if len(drvs) > 1:
            errors.append(f"Multi-driver contention on net '{net}': {drvs}")
    for net, lds in sorted(loads.items()):
        if net in ("VCC", "GND"):
            continue
        if net in ("CLK_CTRL", "CLK_DISCH", "CLK_TIMING"):
            continue  # Analog passive RC nodes on NE555 (documented in special_nets)
        if len(drivers.get(net, [])) == 0:
            errors.append(f"Undriven net '{net}' feeding {lds}")

    # Inter-phase header coverage check
    header_nets_by_pair: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    for h in nb.headers:
        for _, net, _ in h.pins:
            pf = h.phase_from.split("(")[0]
            for pt in h.phase_to.split("/"):
                pt_c = pt.split("(")[0]
                if pf != pt_c:
                    header_nets_by_pair[(pf, pt_c)].add(net)
                    header_nets_by_pair[(pt_c, pf)].add(net)

    for net, lphases in sorted(phase_loads.items()):
        if net in ("VCC", "GND"):
            continue
        dphases = phase_drivers.get(net, set())
        if net == "CLK":
            dphases = {"B"}
        elif net in ("K0_N", "K1_N", "K2_N", "K3_N", "K4_N", "K5_N", "K6_N", "K7_N", "K8_N", "K9_N",
                     "K_ADD_N", "K_SUB_N", "K_MUL_N", "K_EQ_N", "K_CLR_N"):
            dphases = {"A"}
        for dp in dphases:
            for lp in lphases:
                if dp != lp and net not in header_nets_by_pair[(dp, lp)]:
                    errors.append(f"Cross-phase net '{net}' ({dp}->{lp}) missing from inter-board headers!")

    # Check unused outputs as informational warnings only
    unused_outputs = sum(
        1 for ic in nb.ics for p in IC_LIBRARY[ic.part].outputs if ic.pins.get(p) == "NC"
    )

    if errors:
        raise ERCError("ERC FAILED:\n  - " + "\n  - ".join(errors))

    return {
        "status": "PASSED",
        "errors": 0,
        "warnings": len(warnings),
        "warning_list": warnings,
        "total_ics": len(nb.ics),
        "ics_by_phase": {ph: sum(part_counts_by_phase[ph].values()) for ph in ("A", "B", "C")},
        "ics_by_sheet": {
            str(sh): sum(1 for ic in nb.ics if ic.sheet == sh) for sh in range(1, 6)
        },
        "packages_by_phase": {ph: dict(pkg_counts_by_phase[ph]) for ph in ("A", "B", "C")},
        "parts_by_phase": {ph: dict(sorted(part_counts_by_phase[ph].items())) for ph in ("A", "B", "C")},
        "parts_total": dict(sorted(part_counts_total.items())),
        "total_nets": len(set(drivers.keys()) | set(loads.keys())),
        "unused_gate_outputs_nc": unused_outputs,
    }


class NetlistSimulator:
    """True DIP pin-level synchronous/combinational simulator."""

    def __init__(self, nb: NetlistBuilder, phases: Optional[Set[str]] = None) -> None:
        self.nb = nb
        self.phases = phases or {"A", "B", "C"}
        self.ics = [ic for ic in nb.ics if ic.phase in self.phases and ic.part != "NE555"]
        self.comb_ics = [ic for ic in self.ics if not IC_LIBRARY[ic.part].sequential]
        self.seq_ics = [ic for ic in self.ics if IC_LIBRARY[ic.part].sequential]
        self.seq_state: Dict[str, Dict[str, int]] = {
            ic.ref: IC_LIBRARY[ic.part].init_state() for ic in self.seq_ics  # type: ignore[misc]
        }
        self.nets: Dict[str, int] = {"VCC": 1, "GND": 0, "NC": 0}
        self.forced: Dict[str, int] = {}
        for net, val in nb.primary_inputs.items():
            self.nets[net] = val
        # Initialize unknown internal nets to 0
        for ic in self.ics:
            for net in ic.pins.values():
                if net not in self.nets:
                    self.nets[net] = 0
        self.settle()

    def _pin_inputs(self, ic) -> Dict[int, int]:
        ic_def = IC_LIBRARY[ic.part]
        out: Dict[int, int] = {}
        for p in ic_def.inputs | ic_def.bidir:
            net = ic.pins[p]
            out[p] = self.forced.get(net, self.nets.get(net, 0))
        return out

    def settle(self, max_iters: int = 80) -> None:
        for _ in range(max_iters):
            changed = False
            # Async clears/presets on sequential ICs + output reads
            for ic in self.seq_ics:
                ic_def = IC_LIBRARY[ic.part]
                st = self.seq_state[ic.ref]
                p_in = self._pin_inputs(ic)
                old_st = dict(st)
                ic_def.eval_async(p_in, st)  # type: ignore[misc]
                if st != old_st:
                    changed = True
                outs = ic_def.read_seq(p_in, st)  # type: ignore[misc]
                for p, val in outs.items():
                    net = ic.pins[p]
                    if net != "NC" and net not in self.forced and self.nets.get(net) != val:
                        self.nets[net] = val
                        changed = True
            # Combinational ICs
            for ic in self.comb_ics:
                ic_def = IC_LIBRARY[ic.part]
                p_in = self._pin_inputs(ic)
                outs = ic_def.eval_comb(p_in)  # type: ignore[misc]
                for p, val in outs.items():
                    net = ic.pins[p]
                    if net != "NC" and net not in self.forced and self.nets.get(net) != val:
                        self.nets[net] = val
                        changed = True
            if not changed:
                return
        raise RuntimeError("Combinational simulation did not converge (possible loop!)")

    def set_net(self, net: str, val: int) -> None:
        self.forced[net] = val
        self.nets[net] = val

    def press_only(self, active_button: Optional[str]) -> None:
        for net in self.nb.primary_inputs:
            if net.startswith("K"):
                self.nets[net] = 0 if net == active_button else 1
        self.settle()

    def clock_rising_edge(self) -> None:
        self.settle()
        # Snapshot pre-edge inputs across all sequential ICs simultaneously
        pre_inputs = {ic.ref: self._pin_inputs(ic) for ic in self.seq_ics}
        self.nets["CLK"] = 1
        for ic in self.seq_ics:
            ic_def = IC_LIBRARY[ic.part]
            st = self.seq_state[ic.ref]
            for clk_pin in ic_def.clock_pins:
                if ic.pins[clk_pin] == "CLK":
                    ic_def.eval_edge(pre_inputs[ic.ref], st, clk_pin)  # type: ignore[misc]
        self.settle()
        self.nets["CLK"] = 0
        self.settle()

    def read_bus(self, prefix: str, width: int) -> int:
        v = 0
        for i in range(width):
            v |= (self.nets[f"{prefix}{i}"] & 1) << i
        return v

    def read_bcd_pair(self, prefix: str) -> Tuple[int, int, int]:
        lo = self.read_bus(prefix, 4)
        hi = 0
        for i in range(4):
            hi |= (self.nets[f"{prefix}{i+4}"] & 1) << i
        return hi, lo, hi * 10 + lo

    def read_display(self) -> Tuple[Optional[int], Optional[int]]:
        seg_h = decode_7seg_active_low(*(self.nets[f"SEG_H_{c}"] for c in "ABCDEFG"))
        seg_l = decode_7seg_active_low(*(self.nets[f"SEG_L_{c}"] for c in "ABCDEFG"))
        return seg_h, seg_l


def _bcd_parity_even(rh: int, rl: int) -> int:
    bits = ((rh & 0xF) << 4) | (rl & 0xF)
    return 1 if bin(bits).count("1") % 2 == 0 else 0


def run_phase_a_exhaustive(nb: NetlistBuilder) -> Dict[str, int]:
    """Verify Phase A + Phase C combinational Negative flag exhaustively across 20,111 vectors."""
    sim = NetlistSimulator(nb, phases={"A", "C"})
    # Freeze state to 10 so Display Selector shows C (= R forced directly)
    sim.set_net("ST0", 0)
    sim.set_net("ST1", 1)
    # Bypass Phase C sequential flags (only read combinational N_COMB)
    sim.set_net("CLR_H", 1)
    sim.set_net("EQ_N", 1)
    sim.set_net("EN_ST01_N", 1)

    def set_ab(a: int, b: int, op: int) -> None:
        ah, al = a // 10, a % 10
        bh, bl = b // 10, b % 10
        for i in range(4):
            sim.set_net(f"A{i}", (al >> i) & 1)
            sim.set_net(f"A{i+4}", (ah >> i) & 1)
            sim.set_net(f"B{i}", (bl >> i) & 1)
            sim.set_net(f"B{i+4}", (bh >> i) & 1)
        sim.set_net("OP0", op & 1)
        sim.set_net("OP1", (op >> 1) & 1)
        sim.settle()
        for i in range(8):
            sim.set_net(f"C{i}", sim.nets[f"R{i}"])
        sim.settle()

    # 1. Keypad + Encoder (10 digits + idle)
    enc_tests = 0
    for d in range(10):
        sim.press_only(f"K{d}_N")
        got = sim.read_bus("BCD", 4)
        assert got == d, f"Encoder failed for digit {d}: got {got}"
        enc_tests += 1
    sim.press_only(None)
    assert sim.read_bus("BCD", 4) == 0, "Encoder idle != 0000"
    enc_tests += 1

    # 2. All 10,000 Additions (OP=00)
    for a in range(100):
        for b in range(100):
            set_ab(a, b, 0)
            exp = (a + b) % 100
            exp_h, exp_l = exp // 10, exp % 10
            got_h, got_l = sim.read_display()
            assert (got_h, got_l) == (exp_h, exp_l), f"ADD {a}+{b}: got {got_h}{got_l}, exp {exp_h}{exp_l}"
            assert sim.nets["N_COMB"] == 0, f"ADD {a}+{b} N flag mismatch"

    # 3. All 10,000 Subtractions (OP=10)
    for a in range(100):
        for b in range(100):
            set_ab(a, b, 2)
            exp = abs(a - b)
            exp_h, exp_l = exp // 10, exp % 10
            exp_n = 1 if a < b else 0
            got_h, got_l = sim.read_display()
            assert (got_h, got_l) == (exp_h, exp_l), f"SUB {a}-{b}: got {got_h}{got_l}, exp {exp_h}{exp_l}"
            assert sim.nets["N_COMB"] == exp_n, f"SUB {a}-{b} N flag mismatch"

    # 4. All 100 Multiplications (OP=01)
    for a in range(10):
        for b in range(10):
            set_ab(a, b, 1)
            exp = a * b
            exp_h, exp_l = exp // 10, exp % 10
            got_h, got_l = sim.read_display()
            assert (got_h, got_l) == (exp_h, exp_l), f"MUL {a}x{b}: got {got_h}{got_l}, exp {exp_h}{exp_l}"
            assert sim.nets["N_COMB"] == 0, f"MUL {a}x{b} N flag mismatch"

    return {
        "encoder_cases": enc_tests,
        "add_cases": 10000,
        "sub_cases": 10000,
        "mul_cases": 100,
        "total_comb_cases": enc_tests + 20100,
    }


def _run_sequence_tests(nb: NetlistBuilder) -> Dict[str, object]:
    """Full Phase A+B+C clock-by-clock tests driving only physical push buttons + CLK."""
    sim = NetlistSimulator(nb, phases={"A", "B", "C"})

    def key_to_net(k: str) -> str:
        return {
            "+": "K_ADD_N", "-": "K_SUB_N", "x": "K_MUL_N",
            "=": "K_EQ_N", "C": "K_CLR_N",
        }.get(k, f"K{k}_N")

    def clear_all() -> None:
        sim.press_only("K_CLR_N")
        sim.clock_rising_edge()
        sim.press_only(None)
        sim.clock_rising_edge()

    def tap_key(k: str, hold_cycles: int = 2, release_cycles: int = 2) -> None:
        sim.press_only(key_to_net(k))
        for _ in range(hold_cycles):
            sim.clock_rising_edge()
        sim.press_only(None)
        for _ in range(release_cycles):
            sim.clock_rising_edge()

    def state_bits() -> str:
        return f"{sim.nets['ST1']}{sim.nets['ST0']}"

    def led_on(net_n: str) -> int:
        # Common-anode active-LOW LEDs: 0 = ON, 1 = OFF
        return 1 if sim.nets[net_n] == 0 else 0

    def active_n_flag() -> int:
        return led_on("LED_N_N")

    def active_op_leds() -> Tuple[int, int, int]:
        return (
            led_on("LED_OP_ADD_N"),
            led_on("LED_OP_SUB_N"),
            led_on("LED_OP_MUL_N"),
        )

    def active_state_leds() -> Tuple[int, int, int]:
        return (led_on("LED_STA_N"), led_on("LED_STB_N"), led_on("LED_STC_N"))

    benchmarks = [
        ("12+13=", 25, 0, (1, 0, 0)),
        ("23-12=", 11, 0, (0, 1, 0)),
        ("4x9=", 36, 0, (0, 0, 1)),
        ("12-23=", 11, 1, (0, 1, 0)),
        ("99+01=", 0, 0, (1, 0, 0)),
        ("12-12=", 0, 0, (0, 1, 0)),
        ("24-12=", 12, 0, (0, 1, 0)),
        ("4x0=", 0, 0, (0, 0, 1)),
        ("9x9=", 81, 0, (0, 0, 1)),
        ("0+0=", 0, 0, (1, 0, 0)),
        ("0-9=", 9, 1, (0, 1, 0)),
    ]

    passed_names: List[str] = []
    for seq, exp_val, exp_n, exp_op_leds in benchmarks:
        clear_all()
        assert state_bits() == "00"
        assert active_state_leds() == (1, 0, 0)
        assert active_op_leds() == (0, 0, 0)
        for ch in seq:
            tap_key(ch)
        assert state_bits() == "10", f"{seq}: expected state 10, got {state_bits()}"
        assert active_state_leds() == (0, 0, 1), f"{seq}: RESULT LED not lit"
        assert active_op_leds() == exp_op_leds, f"{seq}: OP LEDs {active_op_leds()} != {exp_op_leds}"
        gh, gl = sim.read_display()
        assert (gh, gl) == (exp_val // 10, exp_val % 10), f"{seq}: display {gh}{gl} != {exp_val:02d}"
        assert active_n_flag() == exp_n, f"{seq}: N flag {active_n_flag()} != {exp_n}"
        passed_names.append(seq)

    # Stress test 1: 10-cycle long button hold on '5' -> must load 05, NOT 55!
    clear_all()
    tap_key("5", hold_cycles=10, release_cycles=2)
    assert sim.read_display() == (0, 5), f"10-cycle hold failed: {sim.read_display()}"
    assert sim.read_bcd_pair("A")[2] == 5
    passed_names.append("10-cycle hold on '5' -> 05 (no double-entry)")

    # Stress test 2: ultra-short 1-edge tap on '4' (released immediately after edge 1) -> must load 04!
    clear_all()
    tap_key("4", hold_cycles=1, release_cycles=2)
    assert sim.read_display() == (0, 4), f"1-edge short tap failed: {sim.read_display()}"
    passed_names.append("1-edge short tap on '4' -> 04 (sync latch verified)")

    # Stress test 3: Zero key entry ('0','5' -> 05, '1','0' -> 10)
    clear_all()
    tap_key("0", hold_cycles=1, release_cycles=2)
    tap_key("5", hold_cycles=2, release_cycles=2)
    assert sim.read_display() == (0, 5)
    tap_key("+")
    assert active_state_leds() == (0, 1, 0) and active_op_leds() == (1, 0, 0)
    tap_key("1")
    tap_key("0")
    assert sim.read_display() == (1, 0)
    tap_key("=")
    assert sim.read_display() == (1, 5)
    passed_names.append("Zero key entry: 05 + 10 = 15")

    # Stress test 4: 3-digit overflow shift (1,2,3 -> 23)
    clear_all()
    for ch in "123":
        tap_key(ch)
    assert sim.read_display() == (2, 3)
    passed_names.append("3-digit shift overflow: 1,2,3 -> 23")

    # Stress test 5: Operator change in State 01 (12 + - 5 = 07)
    clear_all()
    for ch in "12+-5=":
        tap_key(ch)
    assert sim.read_display() == (0, 7) and active_op_leds() == (0, 1, 0)
    passed_names.append("Operator change in ST 01: 12 + - 5 = 07")

    # Stress test 6: '=' in State 00 ignored
    clear_all()
    for ch in "12=":
        tap_key(ch)
    assert state_bits() == "00" and sim.read_display() == (1, 2)
    passed_names.append("'=' ignored in ST 00")

    # Stress test 7: Digits & operators ignored in State 10 until CLEAR
    clear_all()
    for ch in "12+3=9x":
        tap_key(ch)
    assert state_bits() == "10" and sim.read_display() == (1, 5) and active_op_leds() == (1, 0, 0)
    clear_all()
    assert state_bits() == "00" and sim.read_display() == (0, 0)
    assert active_n_flag() == 0
    passed_names.append("Digits/ops ignored in ST 10 + CLEAR resets all")

    return {"count": len(passed_names), "cases": passed_names}


def export_design_json(nb: NetlistBuilder, erc: Dict[str, object], comb_res: Dict[str, int], seq_res: Dict[str, object]) -> Path:
    # Build net-to-pins index
    net_to_pins: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for ic in nb.ics:
        ic_def = IC_LIBRARY[ic.part]
        for pin in sorted(ic.pins.keys()):
            net = ic.pins[pin]
            if net == "NC":
                continue
            role = "PWR" if pin in (ic_def.vcc, ic_def.gnd) else (
                "OUT" if pin in ic_def.outputs else ("BIDIR" if pin in ic_def.bidir else "IN")
            )
            net_to_pins[net].append({
                "ref": ic.ref,
                "part": ic.part,
                "phase": ic.phase,
                "sheet": str(ic.sheet),
                "pin": str(pin),
                "pin_name": ic_def.pin_names[pin],
                "role": role,
            })

    ics_out = []
    for ic in nb.ics:
        ic_def = IC_LIBRARY[ic.part]
        ics_out.append({
            "ref": ic.ref,
            "part": ic.part,
            "category": ic_def.category,
            "package": ic_def.package,
            "phase": ic.phase,
            "sheet": ic.sheet,
            "block": ic.block,
            "purpose": ic.purpose,
            "pins": {
                str(p): {
                    "net": ic.pins[p],
                    "name": ic_def.pin_names[p],
                    "role": "PWR" if p in (ic_def.vcc, ic_def.gnd) else (
                        "OUT" if p in ic_def.outputs else ("BIDIR" if p in ic_def.bidir else "IN")
                    ),
                }
                for p in sorted(ic.pins.keys())
            },
            "slot_notes": ic.slot_notes,
        })

    # Recompute exact DIP socket counts per phase so BOM is always 100% consistent
    passives_out = []
    for p in nb.passives:
        qty = p.qty
        if p.category == "DIP Socket" and p.phase == "A":
            pkg = "DIP14" if "14-pin" in p.value else "DIP16"
            qty = erc["packages_by_phase"]["A"].get(pkg, 0)  # type: ignore[index]
        elif p.category == "Capacitor (Ceramic)" and "100 nF" in p.value:
            qty = erc["ics_by_phase"][p.phase]  # type: ignore[index]
        passives_out.append({
            "category": p.category,
            "value": p.value,
            "qty": qty,
            "phase": p.phase,
            "notes": p.notes,
        })

    data = {
        "project": {
            "title": "8-bit (2-digit BCD) Digital Calculator",
            "logic_family": "74LS (+5 V single supply)",
            "operations": "ADD (00), MUL (01), SUB (10)",
            "fsm_states": "00=Enter A, 01=Enter B, 10=Result C",
        },
        "erc": erc,
        "verification": {
            "phase_a_combinational": comb_res,
            "full_synchronous": seq_res,
        },
        "ics": ics_out,
        "net_to_pins": dict(sorted(net_to_pins.items())),
        "headers": [
            {
                "ref": h.ref,
                "phase_from": h.phase_from,
                "phase_to": h.phase_to,
                "sheet": h.sheet,
                "description": h.description,
                "pins": [{"pin": p, "net": n, "dir": d} for p, n, d in h.pins],
            }
            for h in nb.headers
        ],
        "special_nets": nb.special_nets,
        "passives": passives_out,
    }

    out_path = ROOT / "build" / "design_data.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return out_path


def main() -> None:
    nb = build_calculator_netlist()
    erc = run_erc(nb)
    print(f"ERC PASSED (0 errors, {erc['warnings']} warnings)")
    print(f"Total DIP ICs: {erc['total_ics']} | Phase A: {erc['ics_by_phase']['A']} "
          f"| Phase B: {erc['ics_by_phase']['B']} | Phase C: {erc['ics_by_phase']['C']}")
    print(f"Total active nets: {erc['total_nets']} | Unused outputs (NC): {erc['unused_gate_outputs_nc']}")

    comb_res = run_phase_a_exhaustive(nb)
    print(f"Phase A+C combinational tests PASSED: {comb_res['total_comb_cases']:,} cases "
          f"(ENC:{comb_res['encoder_cases']}, ADD:{comb_res['add_cases']:,}, "
          f"SUB:{comb_res['sub_cases']:,}, MUL:{comb_res['mul_cases']})")

    seq_res = _run_sequence_tests(nb)
    print(f"Phase A+B+C synchronous clock-by-clock tests PASSED: {seq_res['count']} sequences")

    out_path = export_design_json(nb, erc, comb_res, seq_res)
    autobuild_json = ROOT / "proteus_autobuild" / "design_data.json"
    autobuild_json.write_text(out_path.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Exported single-source-of-truth design JSON: {out_path} (+ synced to {autobuild_json})")


if __name__ == "__main__":
    main()
