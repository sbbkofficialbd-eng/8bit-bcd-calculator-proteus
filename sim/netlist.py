"""Single-source-of-truth DIP pin-level netlist for an 8-bit (2-digit BCD)
Digital Calculator (Phase A + Phase B + Phase C).

Operations: ADD (00), MUL (01), SUB (10) with mandatory Negative (N) flag.
All ICs are strictly allowable 74LS logic + NE555.
No physical IC package is shared across Phase A, Phase B, and Phase C.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ic_models import IC_LIBRARY


@dataclass
class ICInstance:
    ref: str
    part: str
    phase: str  # "A", "B", "C"
    sheet: int  # 1..6
    block: str
    purpose: str
    pins: Dict[int, str] = field(default_factory=dict)  # pin -> net name ("NC" if unconnected)
    slot_notes: Dict[str, str] = field(default_factory=dict)


@dataclass
class HeaderDef:
    ref: str
    phase_from: str
    phase_to: str
    sheet: int
    description: str
    pins: List[Tuple[int, str, str]]  # (pin_num, net_name, direction_note)


@dataclass
class DiscretePart:
    category: str
    value: str
    qty: int
    phase: str
    notes: str


class NetlistBuilder:
    def __init__(self) -> None:
        self.ics: List[ICInstance] = []
        self.ic_map: Dict[str, ICInstance] = {}
        self.headers: List[HeaderDef] = []
        self.primary_inputs: Dict[str, int] = {}
        self.passives: List[DiscretePart] = []
        self._counters: Dict[str, int] = {}
        self._pools: Dict[Tuple[str, int, str, str], List[Tuple[ICInstance, List[str]]]] = {}
        self.special_nets: Dict[str, str] = {}  # net -> description (e.g. pull-up resistor)
        self.named_probes: Dict[str, str] = {}  # logical probe -> net name

    def _next_ref(self, phase: str, sheet: int) -> str:
        prefix = f"U"
        n = self._counters.get(prefix, 0) + 1
        self._counters[prefix] = n
        return f"U{n}"

    def add_ic(
        self,
        part: str,
        phase: str,
        sheet: int,
        block: str,
        purpose: str,
        pins: Dict[int, str],
        ref: Optional[str] = None,
    ) -> ICInstance:
        ic_def = IC_LIBRARY[part]
        full_pins = dict(pins)
        # Automatically attach VCC and GND power pins
        full_pins[ic_def.vcc] = "VCC"
        full_pins[ic_def.gnd] = "GND"
        # Mark defined NC pins
        for p in ic_def.nc:
            full_pins.setdefault(p, "NC")
        if ref is None:
            ref = self._next_ref(phase, sheet)
        if ref in self.ic_map:
            raise ValueError(f"Duplicate IC ref: {ref}")
        inst = ICInstance(
            ref=ref,
            part=part,
            phase=phase,
            sheet=sheet,
            block=block,
            purpose=purpose,
            pins=full_pins,
        )
        self.ics.append(inst)
        self.ic_map[ref] = inst
        return inst

    def alloc_gate(
        self,
        part: str,
        phase: str,
        sheet: int,
        block: str,
        in_nets: Tuple[str, ...],
        out_nets: Tuple[str, ...],
        note: str,
        pool_tag: str = "default",
    ) -> Tuple[str, str]:
        ic_def = IC_LIBRARY[part]
        key = (phase, sheet, part, pool_tag)
        pool = self._pools.setdefault(key, [])
        slot_order = list(ic_def.slots.keys())
        target_ic: Optional[ICInstance] = None
        target_slot: Optional[str] = None
        for ic, used in pool:
            if len(used) < len(slot_order):
                target_ic = ic
                target_slot = slot_order[len(used)]
                used.append(target_slot)
                break
        if target_ic is None:
            target_ic = self.add_ic(
                part=part,
                phase=phase,
                sheet=sheet,
                block=block,
                purpose=f"{block} ({part} packed gates)",
                pins={},
            )
            target_slot = slot_order[0]
            pool.append((target_ic, [target_slot]))
        assert target_slot is not None
        in_pins, out_pins = ic_def.slots[target_slot]
        if len(in_pins) != len(in_nets) or len(out_pins) != len(out_nets):
            raise ValueError(f"Slot arity mismatch for {part}:{target_slot}")
        for pin, net in zip(in_pins, in_nets):
            target_ic.pins[pin] = net
        for pin, net in zip(out_pins, out_nets):
            target_ic.pins[pin] = net
        target_ic.slot_notes[target_slot] = note
        return target_ic.ref, target_slot

    def tie_unused_gate_inputs(self) -> None:
        """Tie every unused input pin of every pooled gate IC to GND, outputs to NC."""
        for (_, _, part, _), entries in self._pools.items():
            ic_def = IC_LIBRARY[part]
            for ic, used in entries:
                for slot, (in_pins, out_pins) in ic_def.slots.items():
                    if slot not in used:
                        for p in in_pins:
                            ic.pins.setdefault(p, "GND")
                        for p in out_pins:
                            ic.pins.setdefault(p, "NC")
                        ic.slot_notes[slot] = "UNUSED (inputs tied GND)"

    def add_adder4(
        self,
        phase: str,
        sheet: int,
        block: str,
        purpose: str,
        a: Tuple[str, str, str, str],
        b: Tuple[str, str, str, str],
        cin: str,
        s: Tuple[str, str, str, str],
        cout: str,
    ) -> ICInstance:
        return self.add_ic(
            part="74LS283",
            phase=phase,
            sheet=sheet,
            block=block,
            purpose=purpose,
            pins={
                5: a[0], 3: a[1], 14: a[2], 12: a[3],
                6: b[0], 2: b[1], 15: b[2], 11: b[3],
                7: cin,
                4: s[0], 1: s[1], 13: s[2], 10: s[3],
                9: cout,
            },
        )

    def add_mux157(
        self,
        phase: str,
        sheet: int,
        block: str,
        purpose: str,
        sel: str,
        a: Tuple[str, str, str, str],
        b: Tuple[str, str, str, str],
        y: Tuple[str, str, str, str],
    ) -> ICInstance:
        return self.add_ic(
            part="74LS157",
            phase=phase,
            sheet=sheet,
            block=block,
            purpose=purpose,
            pins={
                1: sel,
                15: "GND",
                2: a[0], 3: b[0], 4: y[0],
                5: a[1], 6: b[1], 7: y[1],
                11: a[2], 10: b[2], 9: y[2],
                14: a[3], 13: b[3], 12: y[3],
            },
        )

    def add_reg173(
        self,
        phase: str,
        sheet: int,
        block: str,
        purpose: str,
        clk: str,
        clr_h: str,
        g1_n: str,
        g2_n: str,
        d: Tuple[str, str, str, str],
        q: Tuple[str, str, str, str],
    ) -> ICInstance:
        return self.add_ic(
            part="74LS173",
            phase=phase,
            sheet=sheet,
            block=block,
            purpose=purpose,
            pins={
                1: "GND", 2: "GND",
                7: clk,
                15: clr_h,
                9: g1_n, 10: g2_n,
                14: d[0], 13: d[1], 12: d[2], 11: d[3],
                3: q[0], 4: q[1], 5: q[2], 6: q[3],
            },
        )

    def add_comp85(
        self,
        phase: str,
        sheet: int,
        block: str,
        purpose: str,
        a: Tuple[str, str, str, str],
        b: Tuple[str, str, str, str],
        i_lt: str,
        i_eq: str,
        i_gt: str,
        o_gt: str,
        o_eq: str,
        o_lt: str,
    ) -> ICInstance:
        return self.add_ic(
            part="74LS85",
            phase=phase,
            sheet=sheet,
            block=block,
            purpose=purpose,
            pins={
                10: a[0], 12: a[1], 13: a[2], 15: a[3],
                9: b[0], 11: b[1], 14: b[2], 1: b[3],
                2: i_lt, 3: i_eq, 4: i_gt,
                5: o_gt, 6: o_eq, 7: o_lt,
            },
        )


def build_calculator_netlist() -> NetlistBuilder:
    nb = NetlistBuilder()

    # Primary external button inputs (Active-LOW, 10k pull-up to VCC, push to GND)
    button_nets = [
        "K0_N", "K1_N", "K2_N", "K3_N", "K4_N",
        "K5_N", "K6_N", "K7_N", "K8_N", "K9_N",
        "K_ADD_N", "K_SUB_N", "K_MUL_N",
        "K_EQ_N", "K_CLR_N",
    ]
    for net in button_nets:
        nb.primary_inputs[net] = 1
        nb.special_nets[net] = "Push button to GND + 10kΩ pull-up to VCC"

    # Pull-up nets for 74LS47 open-collector bidirectional ~BI/~RBO pins
    nb.primary_inputs["BI_RBO_L"] = 1
    nb.primary_inputs["BI_RBO_H"] = 1
    nb.special_nets["BI_RBO_L"] = "2.2kΩ pull-up to VCC (never hard-wire pin 4 directly to VCC)"
    nb.special_nets["BI_RBO_H"] = "2.2kΩ pull-up to VCC (never hard-wire pin 4 directly to VCC)"

    # NE555 clock output net
    nb.primary_inputs["CLK"] = 0
    nb.special_nets["CLK"] = "NE555 pin 3 astable clock output (shared across all sequential ICs, never gated)"

    # =========================================================================
    # SHEET 1 (Phase A): Keypad, Decimal-to-BCD Encoder, Display Selector, Display
    # =========================================================================
    nb.add_ic(
        part="74LS147",
        phase="A",
        sheet=1,
        block="Decimal-to-BCD Encoder",
        purpose="Encodes active-LOW keys K1_N..K9_N to inverted BCD (K0_N bypasses to Phase B)",
        pins={
            11: "K1_N", 12: "K2_N", 13: "K3_N",
            1: "K4_N", 2: "K5_N", 3: "K6_N",
            4: "K7_N", 5: "K8_N", 10: "K9_N",
            9: "BCD0_N", 7: "BCD1_N", 6: "BCD2_N", 14: "BCD3_N",
            15: "NC",
        },
    )
    for bit in range(4):
        nb.alloc_gate(
            "74LS04", "A", 1, "Decimal-to-BCD Encoder",
            (f"BCD{bit}_N",), (f"BCD{bit}",),
            f"BCD{bit} = ~BCD{bit}_N",
            pool_tag="PA_INV",
        )

    # Display Selector: 4x 74LS153 (ST1,ST0): 00->A, 01->B, 10->C, 11->0 (GND)
    for pair_idx in range(4):
        b0 = pair_idx * 2
        b1 = b0 + 1
        nb.add_ic(
            part="74LS153",
            phase="A",
            sheet=1,
            block="Display Selector",
            purpose=f"Selects DISP{b0}, DISP{b1} from A/B/C/0 by FSM state (ST1, ST0)",
            pins={
                1: "GND", 15: "GND",
                14: "ST0", 2: "ST1",
                6: f"A{b0}", 5: f"B{b0}", 4: f"C{b0}", 3: "GND", 7: f"DISP{b0}",
                10: f"A{b1}", 11: f"B{b1}", 12: f"C{b1}", 13: "GND", 9: f"DISP{b1}",
            },
        )

    # Two 74LS47 BCD-to-7-Segment Drivers (Common Anode)
    nb.add_ic(
        part="74LS47",
        phase="A",
        sheet=1,
        block="Display Module",
        purpose="Drives ones-digit common-anode 7-segment display DS2 via 7x 330Ω resistors",
        pins={
            7: "DISP0", 1: "DISP1", 2: "DISP2", 6: "DISP3",
            3: "VCC", 4: "BI_RBO_L", 5: "VCC",
            13: "SEG_L_A", 12: "SEG_L_B", 11: "SEG_L_C", 10: "SEG_L_D",
            9: "SEG_L_E", 15: "SEG_L_F", 14: "SEG_L_G",
        },
    )
    nb.add_ic(
        part="74LS47",
        phase="A",
        sheet=1,
        block="Display Module",
        purpose="Drives tens-digit common-anode 7-segment display DS1 via 7x 330Ω resistors",
        pins={
            7: "DISP4", 1: "DISP5", 2: "DISP6", 6: "DISP7",
            3: "VCC", 4: "BI_RBO_H", 5: "VCC",
            13: "SEG_H_A", 12: "SEG_H_B", 11: "SEG_H_C", 10: "SEG_H_D",
            9: "SEG_H_E", 15: "SEG_H_F", 14: "SEG_H_G",
        },
    )

    # =========================================================================
    # SHEET 2 (Phase A): 2-Digit BCD Adder/Subtractor (Swap + Conditional 9's Comp)
    # =========================================================================
    nb.add_comp85(
        "A", 2, "Magnitude Comparator", "Low BCD digit compare (A_L vs B_L)",
        ("A0", "A1", "A2", "A3"), ("B0", "B1", "B2", "B3"),
        "GND", "VCC", "GND",
        "CMP_L_GT", "CMP_L_EQ", "CMP_L_LT",
    )
    nb.add_comp85(
        "A", 2, "Magnitude Comparator", "High BCD digit compare (A_H vs B_H, cascaded)",
        ("A4", "A5", "A6", "A7"), ("B4", "B5", "B6", "B7"),
        "CMP_L_LT", "CMP_L_EQ", "CMP_L_GT",
        "A_GT_B", "A_EQ_B", "A_LT_B",
    )
    nb.alloc_gate(
        "74LS08", "A", 2, "Operand Swap Control",
        ("OP1", "A_LT_B"), ("SWAP",),
        "SWAP = OP1 & A_LT_B (swaps A and B for subtraction when A < B)",
    )

    # 4x 74LS157 operand swap: X = SWAP ? B : A, Y = SWAP ? A : B
    nb.add_mux157(
        "A", 2, "Operand Swap MUX", "X_L = SWAP ? B_L : A_L",
        "SWAP",
        ("A0", "A1", "A2", "A3"), ("B0", "B1", "B2", "B3"),
        ("XL0", "XL1", "XL2", "XL3"),
    )
    nb.add_mux157(
        "A", 2, "Operand Swap MUX", "X_H = SWAP ? B_H : A_H",
        "SWAP",
        ("A4", "A5", "A6", "A7"), ("B4", "B5", "B6", "B7"),
        ("XH0", "XH1", "XH2", "XH3"),
    )
    nb.add_mux157(
        "A", 2, "Operand Swap MUX", "Y_L = SWAP ? A_L : B_L",
        "SWAP",
        ("B0", "B1", "B2", "B3"), ("A0", "A1", "A2", "A3"),
        ("YL0", "YL1", "YL2", "YL3"),
    )
    nb.add_mux157(
        "A", 2, "Operand Swap MUX", "Y_H = SWAP ? A_H : B_H",
        "SWAP",
        ("B4", "B5", "B6", "B7"), ("A4", "A5", "A6", "A7"),
        ("YH0", "YH1", "YH2", "YH3"),
    )

    # Conditional 9's complement on Y_L and Y_H (OP1=0 -> pass Y, OP1=1 -> 9-Y)
    for tag in ("L", "H"):
        y0, y1, y2, y3 = f"Y{tag}0", f"Y{tag}1", f"Y{tag}2", f"Y{tag}3"
        yc0, yc1, yc2, yc3 = f"YC{tag}0", f"YC{tag}1", f"YC{tag}2", f"YC{tag}3"
        nb.alloc_gate("74LS86", "A", 2, "Conditional 9's Complement", (y0, "OP1"), (yc0,), f"{yc0} = {y0} ^ OP1", pool_tag="S2_XOR")
        # yc1 == y1 directly!
        nb.alloc_gate("74LS08", "A", 2, "Conditional 9's Complement", ("OP1", y1), (f"C9_{tag}_M2",), f"C9_{tag}_M2 = OP1 & {y1}")
        nb.alloc_gate("74LS86", "A", 2, "Conditional 9's Complement", (y2, f"C9_{tag}_M2"), (yc2,), f"{yc2} = {y2} ^ (OP1 & {y1})", pool_tag="S2_XOR")
        nb.alloc_gate("74LS02", "A", 2, "Conditional 9's Complement", (y2, y1), (f"C9_{tag}_N21",), f"C9_{tag}_N21 = ~({y2} | {y1})")
        nb.alloc_gate("74LS08", "A", 2, "Conditional 9's Complement", ("OP1", f"C9_{tag}_N21"), (f"C9_{tag}_M3",), f"C9_{tag}_M3 = OP1 & ~({y2} | {y1})")
        nb.alloc_gate("74LS86", "A", 2, "Conditional 9's Complement", (y3, f"C9_{tag}_M3"), (yc3,), f"{yc3} = {y3} ^ (OP1 & ~({y2} | {y1}))", pool_tag="S2_XOR")

    # 2-digit BCD Adder (Low digit: cin=OP1, High digit: cin=C_BCD_L)
    nb.add_adder4(
        "A", 2, "BCD Adder (Low Digit)", "Binary sum X_L + YC_L + OP1",
        ("XL0", "XL1", "XL2", "XL3"), ("YCL0", "YL1", "YCL2", "YCL3"), "OP1",
        ("ZL0", "ZL1", "ZL2", "ZL3"), "KL",
    )
    nb.alloc_gate("74LS32", "A", 2, "BCD Correction (Low)", ("ZL2", "ZL1"), ("ZL21",), "ZL21 = ZL2 | ZL1")
    nb.alloc_gate("74LS08", "A", 2, "BCD Correction (Low)", ("ZL3", "ZL21"), ("ZL321",), "ZL321 = ZL3 & (ZL2 | ZL1)")
    nb.alloc_gate("74LS32", "A", 2, "BCD Correction (Low)", ("KL", "ZL321"), ("C_BCD_L",), "C_BCD_L = KL | (ZL3 & (ZL2 | ZL1))")
    nb.add_adder4(
        "A", 2, "BCD Adder (Low Digit)", "Correction +6 when C_BCD_L=1 (C4 LEFT NC!)",
        ("ZL0", "ZL1", "ZL2", "ZL3"), ("GND", "C_BCD_L", "C_BCD_L", "GND"), "GND",
        ("AS0", "AS1", "AS2", "AS3"), "NC",
    )

    nb.add_adder4(
        "A", 2, "BCD Adder (High Digit)", "Binary sum X_H + YC_H + C_BCD_L",
        ("XH0", "XH1", "XH2", "XH3"), ("YCH0", "YH1", "YCH2", "YCH3"), "C_BCD_L",
        ("ZH0", "ZH1", "ZH2", "ZH3"), "KH",
    )
    nb.alloc_gate("74LS32", "A", 2, "BCD Correction (High)", ("ZH2", "ZH1"), ("ZH21",), "ZH21 = ZH2 | ZH1")
    nb.alloc_gate("74LS08", "A", 2, "BCD Correction (High)", ("ZH3", "ZH21"), ("ZH321",), "ZH321 = ZH3 & (ZH2 | ZH1)")
    nb.alloc_gate("74LS32", "A", 2, "BCD Correction (High)", ("KH", "ZH321"), ("C_ADD_TENS",), "C_ADD_TENS = KH | (ZH3 & (ZH2 | ZH1))")
    nb.add_adder4(
        "A", 2, "BCD Adder (High Digit)", "Correction +6 when C_ADD_TENS=1 (C4 LEFT NC!)",
        ("ZH0", "ZH1", "ZH2", "ZH3"), ("GND", "C_ADD_TENS", "C_ADD_TENS", "GND"), "GND",
        ("AS4", "AS5", "AS6", "AS7"), "NC",
    )

    # =========================================================================
    # SHEET 3 (Phase A): 1x1 Multiplier + 7-bit Bin->BCD + Result MUX
    # =========================================================================
    for i in range(4):
        for j in range(4):
            out_net = "BIN0" if (i == 0 and j == 0) else f"PP_{i}_{j}"
            nb.alloc_gate(
                "74LS08", "A", 3, "4x4 Binary Multiplier",
                (f"A{j}", f"B{i}"), (out_net,),
                f"{out_net} = A{j} & B{i}",
                pool_tag="MUL_PP",
            )
    # BIN0 is PP_0_0 directly
    nb.add_adder4(
        "A", 3, "4x4 Binary Multiplier", "Partial product row 0 + row 1",
        ("PP_0_1", "PP_0_2", "PP_0_3", "GND"),
        ("PP_1_0", "PP_1_1", "PP_1_2", "PP_1_3"),
        "GND",
        ("BIN1", "MS1_1", "MS1_2", "MS1_3"), "MC1",
    )
    nb.add_adder4(
        "A", 3, "4x4 Binary Multiplier", "Accumulate partial product row 2",
        ("MS1_1", "MS1_2", "MS1_3", "MC1"),
        ("PP_2_0", "PP_2_1", "PP_2_2", "PP_2_3"),
        "GND",
        ("BIN2", "MS2_1", "MS2_2", "MS2_3"), "MC2",
    )
    nb.add_adder4(
        "A", 3, "4x4 Binary Multiplier", "Accumulate partial product row 3 (C4=NC, max 81)",
        ("MS2_1", "MS2_2", "MS2_3", "MC2"),
        ("PP_3_0", "PP_3_1", "PP_3_2", "PP_3_3"),
        "GND",
        ("BIN3", "BIN4", "BIN5", "BIN6"), "NC",
    )

    # 7-bit Binary (0..99) -> 2-digit BCD (Double Dabble)
    # Stage 1 (shares 2 spare NOT gates in Sheet 1 PA_INV and 1 spare XOR in Sheet 2 S2_XOR!)
    nb.alloc_gate("74LS32", "A", 3, "Bin-to-BCD (Stage 1)", ("BIN5", "BIN4"), ("DD_OR54",), "DD_OR54 = BIN5 | BIN4")
    nb.alloc_gate("74LS08", "A", 3, "Bin-to-BCD (Stage 1)", ("BIN6", "DD_OR54"), ("MD7",), "MD7 (c1) = BIN6 & (BIN5 | BIN4)", pool_tag="DD_AND")
    nb.alloc_gate("74LS04", "A", 1, "Bin-to-BCD (Stage 1, shared Sheet 1 74LS04)", ("DD_OR54",), ("DD_OR54_N",), "DD_OR54_N = ~DD_OR54 (shared w/ Encoder)", pool_tag="PA_INV")
    nb.alloc_gate("74LS08", "A", 3, "Bin-to-BCD (Stage 1)", ("BIN6", "DD_OR54_N"), ("DD_S12",), "DD_S12 = BIN6 & ~DD_OR54", pool_tag="DD_AND")
    nb.alloc_gate("74LS04", "A", 1, "Bin-to-BCD (Stage 1, shared Sheet 1 74LS04)", ("BIN6",), ("DD_BIN6_N",), "DD_BIN6_N = ~BIN6 (shared w/ Encoder)", pool_tag="PA_INV")
    nb.alloc_gate("74LS08", "A", 3, "Bin-to-BCD (Stage 1)", ("BIN5", "DD_BIN6_N"), ("DD_S11",), "DD_S11 = BIN5 & ~BIN6", pool_tag="DD_AND")
    nb.alloc_gate("74LS86", "A", 2, "Bin-to-BCD (Stage 1, shared Sheet 2 74LS86)", ("BIN4", "MD7"), ("DD_S10",), "DD_S10 = BIN4 ^ MD7 (shared w/ 9's Comp)", pool_tag="S2_XOR")

    # Stages 2, 3, 4: Add-3 when input nibble >= 5 (g = x3 | (x2 & (x1 | x0)))
    dd_stages = [
        (2, ("BIN3", "DD_S10", "DD_S11", "DD_S12"), ("DD_V2_0", "DD_V2_1", "DD_V2_2", "MD6")),
        (3, ("BIN2", "DD_V2_0", "DD_V2_1", "DD_V2_2"), ("DD_V3_0", "DD_V3_1", "DD_V3_2", "MD5")),
        (4, ("BIN1", "DD_V3_0", "DD_V3_1", "DD_V3_2"), ("MD1", "MD2", "MD3", "MD4")),
    ]
    for st_num, (x0, x1, x2, x3), (o0, o1, o2, o3) in dd_stages:
        o10 = f"DD{st_num}_OR10"
        a210 = f"DD{st_num}_AND"
        g = f"DD{st_num}_G"
        nb.alloc_gate("74LS32", "A", 3, f"Bin-to-BCD (Stage {st_num})", (x1, x0), (o10,), f"{o10} = {x1} | {x0}")
        nb.alloc_gate("74LS08", "A", 3, f"Bin-to-BCD (Stage {st_num})", (x2, o10), (a210,), f"{a210} = {x2} & ({x1} | {x0})", pool_tag="DD_AND")
        nb.alloc_gate("74LS32", "A", 3, f"Bin-to-BCD (Stage {st_num})", (x3, a210), (g,), f"{g} = 1 iff nibble >= 5")
        nb.add_adder4(
            "A", 3, f"Bin-to-BCD (Stage {st_num})", f"Double-Dabble Stage {st_num}: +3 if >=5 (C4=NC)",
            (x0, x1, x2, x3), (g, g, "GND", "GND"), "GND",
            (o0, o1, o2, o3), "NC",
        )
    # MD0 is BIN0 directly

    # Final Result MUX (OP0=0 -> AS[7:0], OP0=1 -> MD[7:0])
    nb.add_mux157(
        "A", 3, "Final Result MUX", "Selects R[3:0] (OP0=0: Add/Sub, OP0=1: Mul)",
        "OP0",
        ("AS0", "AS1", "AS2", "AS3"),
        ("BIN0", "MD1", "MD2", "MD3"),
        ("R0", "R1", "R2", "R3"),
    )
    nb.add_mux157(
        "A", 3, "Final Result MUX", "Selects R[7:4] (OP0=0: Add/Sub, OP0=1: Mul)",
        "OP0",
        ("AS4", "AS5", "AS6", "AS7"),
        ("MD4", "MD5", "MD6", "MD7"),
        ("R4", "R5", "R6", "R7"),
    )

    # =========================================================================
    # SHEET 4 (Phase B): Clock, CSG, Debounce/Edge Detector, FSM, Registers
    # =========================================================================
    nb.add_ic(
        part="NE555",
        phase="B",
        sheet=4,
        block="Clock Module",
        purpose="Astable 555 timer (R1=1kΩ, R2=1kΩ+100kΩ POT, C=10µF, 0.7Hz–48Hz)",
        pins={
            2: "CLK_TIMING", 6: "CLK_TIMING", 7: "CLK_DISCH",
            4: "VCC", 5: "CLK_CTRL", 3: "CLK",
        },
    )
    nb.special_nets["CLK_TIMING"] = "Pin 2 & 6 tied together -> 10µF electrolytic cap to GND"
    nb.special_nets["CLK_DISCH"] = "Pin 7: R1 (1kΩ) to VCC; R2 (1kΩ + 100kΩ POT) to CLK_TIMING"
    nb.special_nets["CLK_CTRL"] = "Pin 5: 10nF ceramic cap to GND"
    nb.alloc_gate("74LS14", "B", 4, "Clock LED Driver", ("CLK",), ("CLK_LED_N",), "Drives common-anode Clock LED (330Ω) ON when CLK=1")

    # Control Signal Generator: invert active-LOW keys via 74LS14
    for src, dst, desc in [
        ("K0_N", "K0_H", "Active-HIGH Digit 0 key"),
        ("K_ADD_N", "ADD_H", "Active-HIGH + key"),
        ("K_SUB_N", "SUB_H", "Active-HIGH − key"),
        ("K_MUL_N", "MUL_H", "Active-HIGH × key"),
    ]:
        nb.alloc_gate("74LS14", "B", 4, "Control Signal Generator", (src,), (dst,), desc)

    # Debounced EQ and CLR (330Ω + 10µF RC to GND before Schmitt trigger!)
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Polarity (EQ)", ("K_EQ_N",), ("EQ_H",), "EQ_H = ~K_EQ_N (add 330Ω+10µF RC at input!)")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Polarity (EQ)", ("EQ_H",), ("EQ_N",), "EQ_N = ~EQ_H (active-LOW load enable for Reg C & Flags)")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Polarity (CLR)", ("K_CLR_N",), ("CLR_H",), "CLR_H = ~K_CLR_N (active-HIGH CLR for 74LS173; add 330Ω+10µF RC!)")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Polarity (CLR)", ("CLR_H",), ("CLR_N",), "CLR_N = ~CLR_H (active-LOW ~CLR for 74LS74)")

    # dig_raw = BCD0 | BCD1 | BCD2 | BCD3 | K0_H
    nb.alloc_gate("74LS32", "B", 4, "Control Signal Generator", ("BCD0", "BCD1"), ("DIG_01",), "DIG_01 = BCD0 | BCD1")
    nb.alloc_gate("74LS32", "B", 4, "Control Signal Generator", ("BCD2", "BCD3"), ("DIG_23",), "DIG_23 = BCD2 | BCD3")
    nb.alloc_gate("74LS32", "B", 4, "Control Signal Generator", ("DIG_01", "DIG_23"), ("DIG_03",), "DIG_03 = BCD0|1|2|3")
    nb.alloc_gate("74LS32", "B", 4, "Control Signal Generator", ("DIG_03", "K0_H"), ("DIG_RAW",), "DIG_RAW = any digit 0..9 pressed")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Schmitt (DIG)", ("DIG_RAW",), ("DIG_CLEAN_N",), "DIG_CLEAN_N = ~DIG_RAW (add 330Ω+10µF RC at input!)")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Schmitt (DIG)", ("DIG_CLEAN_N",), ("DIG_CLEAN",), "DIG_CLEAN = clean active-HIGH dig_pressed")

    # op_raw = ADD_H | SUB_H | MUL_H
    nb.alloc_gate("74LS32", "B", 4, "Control Signal Generator", ("ADD_H", "SUB_H"), ("OP_AS",), "OP_AS = ADD_H | SUB_H")
    nb.alloc_gate("74LS32", "B", 4, "Control Signal Generator", ("OP_AS", "MUL_H"), ("OP_RAW",), "OP_RAW = any operator pressed")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Schmitt (OP)", ("OP_RAW",), ("OP_PRESSED_N",), "OP_PRESSED_N = ~OP_RAW (add 330Ω+10µF RC at input!)")
    nb.alloc_gate("74LS14", "B", 4, "Debounce & Schmitt (OP)", ("OP_PRESSED_N",), ("OP_PRESSED",), "OP_PRESSED = clean active-HIGH op_pressed")

    # Edge Detector (2-FF rising-edge detector: prevents double-entry on held keys!)
    nb.add_ic(
        part="74LS74",
        phase="B",
        sheet=4,
        block="Edge Detector",
        purpose="2-FF rising-edge detector on DIG_CLEAN (1 pulse per press regardless of hold length)",
        pins={
            1: "CLR_N", 2: "DIG_CLEAN", 3: "CLK", 4: "VCC", 5: "ED1", 6: "ED1_N",
            13: "CLR_N", 12: "ED1", 11: "CLK", 10: "VCC", 9: "ED2", 8: "ED2_N",
        },
    )
    nb.alloc_gate("74LS00", "B", 4, "Edge Detector", ("ED1", "ED2_N"), ("DIG_PULSE_N",), "DIG_PULSE_N = ~(ED1 & ~ED2) active-LOW 1-clock pulse")

    # BCD Input Sync Latch (captures BCD on edge 1 so ultra-short taps never lose data!)
    nb.add_reg173(
        "B", 4, "BCD Sync Latch", "Captures BCD[3:0] on edge 1 when DIG_CLEAN=1 & ED1=0 (holds for edge 2)",
        clk="CLK", clr_h="CLR_H", g1_n="DIG_CLEAN_N", g2_n="ED1",
        d=("BCD0", "BCD1", "BCD2", "BCD3"),
        q=("SBCD0", "SBCD1", "SBCD2", "SBCD3"),
    )

    # 2-Bit Synchronous FSM (00=Enter A, 01=Enter B, 10=Result)
    nb.alloc_gate("74LS08", "B", 4, "FSM Next-State Logic", ("ST0_N", "OP_PRESSED"), ("ST0N_OP",), "ST0N_OP = ~ST0 & OP_PRESSED")
    nb.alloc_gate("74LS08", "B", 4, "FSM Next-State Logic", ("ST0", "EQ_N"), ("ST0_EQN",), "ST0_EQN = ST0 & ~EQ_H")
    nb.alloc_gate("74LS32", "B", 4, "FSM Next-State Logic", ("ST0N_OP", "ST0_EQN"), ("D0_PRE",), "D0_PRE = (~ST0 & OP_PRESSED) | (ST0 & ~EQ_H)")
    nb.alloc_gate("74LS08", "B", 4, "FSM Next-State Logic", ("ST1_N", "D0_PRE"), ("FSM_D0",), "D0 = ~ST1 & ((~ST0 & OP_PRESSED) | (ST0 & ~EQ_H))")
    nb.alloc_gate("74LS08", "B", 4, "FSM Next-State Logic", ("ST0", "EQ_H"), ("ST0_EQ",), "ST0_EQ = ST0 & EQ_H")
    nb.alloc_gate("74LS32", "B", 4, "FSM Next-State Logic", ("ST1", "ST0_EQ"), ("FSM_D1",), "D1 = ST1 | (ST0 & EQ_H)")
    nb.add_ic(
        part="74LS74",
        phase="B",
        sheet=4,
        block="FSM State Register",
        purpose="2-bit synchronous state register (00=Enter A, 01=Enter B, 10=Result)",
        pins={
            1: "CLR_N", 2: "FSM_D0", 3: "CLK", 4: "VCC", 5: "ST0", 6: "ST0_N",
            13: "CLR_N", 12: "FSM_D1", 11: "CLK", 10: "VCC", 9: "ST1", 8: "ST1_N",
        },
    )

    # Active-LOW state decode enables for 74LS173 ~G2
    nb.alloc_gate("74LS32", "B", 4, "Register A/B Selector", ("ST1", "ST0"), ("EN_ST00_N",), "EN_ST00_N = ST1 | ST0 (LOW iff State 00)")
    nb.alloc_gate("74LS32", "B", 4, "Register A/B Selector", ("ST1", "ST0_N"), ("EN_ST01_N",), "EN_ST01_N = ST1 | ~ST0 (LOW iff State 01)")

    # Registers A (8-bit shift), B (8-bit shift), Opcode (2-bit: +:00, x:01, -:10), C (8-bit result)
    nb.add_reg173(
        "B", 4, "Register A (Low)", "Operand A ones BCD digit (loads SBCD on DIG_PULSE in State 00)",
        clk="CLK", clr_h="CLR_H", g1_n="DIG_PULSE_N", g2_n="EN_ST00_N",
        d=("SBCD0", "SBCD1", "SBCD2", "SBCD3"), q=("A0", "A1", "A2", "A3"),
    )
    nb.add_reg173(
        "B", 4, "Register A (High)", "Operand A tens BCD digit (shifts A_L -> A_H on DIG_PULSE in State 00)",
        clk="CLK", clr_h="CLR_H", g1_n="DIG_PULSE_N", g2_n="EN_ST00_N",
        d=("A0", "A1", "A2", "A3"), q=("A4", "A5", "A6", "A7"),
    )
    nb.add_reg173(
        "B", 4, "Register B (Low)", "Operand B ones BCD digit (loads SBCD on DIG_PULSE in State 01)",
        clk="CLK", clr_h="CLR_H", g1_n="DIG_PULSE_N", g2_n="EN_ST01_N",
        d=("SBCD0", "SBCD1", "SBCD2", "SBCD3"), q=("B0", "B1", "B2", "B3"),
    )
    nb.add_reg173(
        "B", 4, "Register B (High)", "Operand B tens BCD digit (shifts B_L -> B_H on DIG_PULSE in State 01)",
        clk="CLK", clr_h="CLR_H", g1_n="DIG_PULSE_N", g2_n="EN_ST01_N",
        d=("B0", "B1", "B2", "B3"), q=("B4", "B5", "B6", "B7"),
    )
    nb.add_reg173(
        "B", 4, "Opcode Register", "Stores 2-bit opcode (+:00, x:01, -:10) when OP pressed & ST1=0",
        clk="CLK", clr_h="CLR_H", g1_n="OP_PRESSED_N", g2_n="ST1",
        d=("MUL_H", "SUB_H", "GND", "GND"), q=("OP0", "OP1", "NC", "NC"),
    )
    nb.add_reg173(
        "B", 4, "Register C (Low)", "Result ones BCD digit (captures R[3:0] on EQ in State 01)",
        clk="CLK", clr_h="CLR_H", g1_n="EQ_N", g2_n="EN_ST01_N",
        d=("R0", "R1", "R2", "R3"), q=("C0", "C1", "C2", "C3"),
    )
    nb.add_reg173(
        "B", 4, "Register C (High)", "Result tens BCD digit (captures R[7:4] on EQ in State 01)",
        clk="CLK", clr_h="CLR_H", g1_n="EQ_N", g2_n="EN_ST01_N",
        d=("R4", "R5", "R6", "R7"), q=("C4", "C5", "C6", "C7"),
    )

    # =========================================================================
    # SHEET 5 (Phase C): Mandatory Negative Flag (N) + State & Operator LEDs
    # =========================================================================
    nb.alloc_gate("74LS04", "C", 5, "Opcode Decode", ("OP0",), ("OP0_N",), "OP0_N = ~OP0")

    # Negative Flag (Mandatory): N_COMB = (OP1 & ~OP0) & A_LT_B
    nb.alloc_gate("74LS08", "C", 5, "Negative Flag (Mandatory)", ("OP1", "OP0_N"), ("IS_SUB",), "IS_SUB = OP1 & ~OP0")
    nb.alloc_gate("74LS08", "C", 5, "Negative Flag (Mandatory)", ("IS_SUB", "A_LT_B"), ("N_COMB",), "N_COMB = IS_SUB & A_LT_B")

    # Latch N flag on "=" in State 01 so flag matches Register C!
    nb.add_reg173(
        "C", 5, "Flag Register (N)", "Latches Negative flag N on EQ in State 01 (same edge as Register C)",
        clk="CLK", clr_h="CLR_H", g1_n="EQ_N", g2_n="EN_ST01_N",
        d=("N_COMB", "GND", "GND", "GND"),
        q=("FLAG_N", "NC", "NC", "NC"),
    )

    # Invert flag to sink common-anode LED (active-LOW cathode via 330Ω)
    nb.alloc_gate("74LS04", "C", 5, "Flag LED Driver", ("FLAG_N",), ("LED_N_N",), "Negative flag LED (active-LOW CA)")

    # Disable operator LEDs in State 00: ST_IS_00 = ~(ST1 | ST0) (HIGH in 00, LOW in 01 & 10)
    nb.alloc_gate("74LS02", "C", 5, "State & Operator LEDs", ("ST1", "ST0"), ("ST_IS_00",), "ST_IS_00 = ~(ST1 | ST0) (active-LOW ~G2 for Op LEDs)")

    # State & Operator LEDs via single 74LS139 (active-LOW outputs directly sink CA LEDs!)
    nb.add_ic(
        part="74LS139",
        phase="C",
        sheet=5,
        block="State & Operator LEDs",
        purpose="Half A: State LEDs (ENTER A=00, ENTER B=01, RESULT=10). Half B: Operator LEDs (+=00, x=01, -=10) active in ST 01 & 10",
        pins={
            1: "GND", 2: "ST0", 3: "ST1",
            4: "LED_STA_N", 5: "LED_STB_N", 6: "LED_STC_N", 7: "NC",
            15: "ST_IS_00", 14: "OP0", 13: "OP1",
            12: "LED_OP_ADD_N", 11: "LED_OP_MUL_N", 10: "LED_OP_SUB_N", 9: "NC",
        },
    )

    # Tie all unused gate inputs on pooled ICs to GND
    nb.tie_unused_gate_inputs()

    # Inter-board CONN-SIL Headers
    nb.headers = [
        HeaderDef("J_A2B_CTRL", "A", "B", 1, "Keypad & BCD outputs from Phase A PCB -> Phase B Breadboard", [
            (1, "BCD0", "A→B"), (2, "BCD1", "A→B"), (3, "BCD2", "A→B"), (4, "BCD3", "A→B"),
            (5, "K0_N", "A→B"), (6, "K_ADD_N", "A→B"), (7, "K_SUB_N", "A→B"), (8, "K_MUL_N", "A→B"),
            (9, "K_EQ_N", "A→B"), (10, "K_CLR_N", "A→B"), (11, "GND", "PWR"),
        ]),
        HeaderDef("J_OP_A", "B", "A", 1, "Operand A (A0..A7) from Phase B Reg A -> Phase A PCB", [
            (1, "A0", "B→A"), (2, "A1", "B→A"), (3, "A2", "B→A"), (4, "A3", "B→A"),
            (5, "A4", "B→A"), (6, "A5", "B→A"), (7, "A6", "B→A"), (8, "A7", "B→A"),
            (9, "VCC", "PWR"), (10, "GND", "PWR"),
        ]),
        HeaderDef("J_OP_B", "B", "A", 1, "Operand B (B0..B7) from Phase B Reg B -> Phase A PCB", [
            (1, "B0", "B→A"), (2, "B1", "B→A"), (3, "B2", "B→A"), (4, "B3", "B→A"),
            (5, "B4", "B→A"), (6, "B5", "B→A"), (7, "B6", "B→A"), (8, "B7", "B→A"),
            (9, "VCC", "PWR"), (10, "GND", "PWR"),
        ]),
        HeaderDef("J_REG_C", "B", "A", 1, "Result C (C0..C7) from Phase B Reg C -> Phase A Display Selector", [
            (1, "C0", "B→A"), (2, "C1", "B→A"), (3, "C2", "B→A"), (4, "C3", "B→A"),
            (5, "C4", "B→A"), (6, "C5", "B→A"), (7, "C6", "B→A"), (8, "C7", "B→A"),
            (9, "VCC", "PWR"), (10, "GND", "PWR"),
        ]),
        HeaderDef("J_CTRL_IN", "B", "A", 1, "Opcode (OP0..1) & State (ST0..1) from Phase B -> Phase A PCB", [
            (1, "OP0", "B→A"), (2, "OP1", "B→A"), (3, "ST0", "B→A"), (4, "ST1", "B→A"),
            (5, "VCC", "PWR"), (6, "GND", "PWR"),
        ]),
        HeaderDef("J_RES_OUT", "A", "B/C", 1, "Arithmetic result R0..7 & raw borrow flag A_LT_B from Phase A PCB", [
            (1, "R0", "A→B/C"), (2, "R1", "A→B/C"), (3, "R2", "A→B/C"), (4, "R3", "A→B/C"),
            (5, "R4", "A→B/C"), (6, "R5", "A→B/C"), (7, "R6", "A→B/C"), (8, "R7", "A→B/C"),
            (9, "A_LT_B", "A→C"), (10, "VCC", "PWR"), (11, "GND", "PWR"),
        ]),
        HeaderDef("J_B2C", "B", "C", 5, "Control & clock signals from Phase B -> Phase C Breadboard", [
            (1, "CLK", "B→C"), (2, "CLR_H", "B→C"), (3, "EQ_N", "B→C"), (4, "EN_ST01_N", "B→C"),
            (5, "OP0", "B→C"), (6, "OP1", "B→C"), (7, "ST0", "B→C"), (8, "ST1", "B→C"),
            (9, "VCC", "PWR"), (10, "GND", "PWR"),
        ]),
    ]

    # Logical probes for test verification
    nb.named_probes = {
        "SEG_L": "74LS47 ones digit", "SEG_H": "74LS47 tens digit",
        "FLAG_N": "FLAG_N",
        "LED_N_N": "LED_N_N",
        "LED_STA_N": "LED_STA_N", "LED_STB_N": "LED_STB_N", "LED_STC_N": "LED_STC_N",
        "LED_OP_ADD_N": "LED_OP_ADD_N", "LED_OP_SUB_N": "LED_OP_SUB_N",
        "LED_OP_MUL_N": "LED_OP_MUL_N",
    }

    # Passive & electromechanical BOM items
    nb.passives = [
        DiscretePart("Push Button", "Momentary tactile 4-pin (6x6mm)", 15, "A", "Keypad matrix (digits 0-9, +, -, x, =, C)"),
        DiscretePart("7-Segment Display", "Common-Anode 0.56\" Red (7SEG-COM-ANODE)", 2, "A", "DS1 (tens) and DS2 (ones)"),
        DiscretePart("Resistor", "10 kΩ 1/4W", 15, "A", "Pull-ups for keypad push buttons"),
        DiscretePart("Resistor", "330 Ω 1/4W", 14, "A", "Current limiting for 7-segment display segments"),
        DiscretePart("Resistor", "2.2 kΩ 1/4W", 2, "A", "Pull-up for 74LS47 ~BI/~RBO pin 4"),
        DiscretePart("Capacitor (Ceramic)", "100 nF (104)", 40, "A", "Decoupling cap at VCC-GND of EVERY Phase A IC"),
        DiscretePart("DIP Socket", "14-pin DIP IC socket", 12, "A", "For DIP14 ICs on Phase A PCB"),
        DiscretePart("DIP Socket", "16-pin DIP IC socket", 28, "A", "For DIP16 ICs on Phase A PCB"),
        DiscretePart("Pin Header", "2.54mm male CONN-SIL (40-pin breakaway)", 3, "A", "For J_A2B_CTRL, J_OP_A/B, J_REG_C, J_CTRL_IN, J_RES_OUT"),
        DiscretePart("Copper-Clad PCB", "Single/Double-sided FR4 (Phase A only)", 1, "A", "Phase A arithmetic & display PCB"),
        DiscretePart("Resistor", "1 kΩ 1/4W", 2, "B", "555 R1 + series safety resistor for R2 POT"),
        DiscretePart("Potentiometer", "100 kΩ linear (POT-HG)", 1, "B", "555 frequency tuning (0.7 Hz – 48 Hz)"),
        DiscretePart("Capacitor (Electrolytic)", "10 µF 16V", 5, "B", "1x 555 timing cap + 4x RC debounce caps (DIG, OP, EQ, CLR)"),
        DiscretePart("Resistor", "330 Ω 1/4W", 5, "B", "4x RC debounce series R (<=470Ω for 74LS!) + 1x Clock LED"),
        DiscretePart("Capacitor (Ceramic)", "10 nF (103)", 1, "B", "555 pin 5 CTRL noise bypass to GND"),
        DiscretePart("Capacitor (Ceramic)", "100 nF (104)", 20, "B", "Decoupling cap at VCC-GND of EVERY Phase B IC"),
        DiscretePart("LED (5mm)", "Yellow/Red (Clock indicator)", 1, "B", "Common-anode clock pulse indicator"),
        DiscretePart("Solderable Breadboard", "Half-size 30-row protoboard", 2, "B", "Permanent Phase B solderable breadboard PCB"),
        DiscretePart("Power Supply Module", "MB102 YuRobot 5V/3.3V (jumpers set to 5V!)", 1, "B/C", "Single regulated 5V rail + shared GND across all boards"),
        DiscretePart("LED (5mm)", "Red (Negative Flag N)", 1, "C", "Mandatory Negative flag (common-anode)"),
        DiscretePart("LED (5mm)", "Green (3x State) + Amber/Blue (3x Operator)", 6, "C", "ENTER A/B/RESULT + +, -, x indicators"),
        DiscretePart("Resistor", "330 Ω 1/4W", 7, "C", "Current limiting for all 7 Phase C LEDs"),
        DiscretePart("Capacitor (Ceramic)", "100 nF (104)", 5, "C", "Decoupling cap at VCC-GND of EVERY Phase C IC"),
        DiscretePart("Solderable Breadboard", "Half-size 30-row protoboard", 1, "C", "Permanent Phase C solderable breadboard PCB"),
        DiscretePart("Jumper Wires", "Dupont M-F / M-M + 22AWG solid core hookup", 1, "All", "Inter-board header links + neat flat protoboard routing"),
    ]
    return nb
