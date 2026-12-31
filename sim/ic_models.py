"""Exact DIP pin-level simulation models for allowable 74LS ICs (IUT EEE 4308).

Every IC model defines:
  - package: DIP14 / DIP16 / DIP8
  - inputs: set of input pin numbers
  - outputs: set of output pin numbers
  - nc: set of no-connect / optional pins
  - bidir: set of bidirectional / open-collector pins (e.g. 74LS47 pin 4)
  - vcc, gnd: power pin numbers
  - sequential: bool
  - clock_pins: set of clock input pin numbers
  - pin_names: dict[int, str]
  - eval_comb(pin_in) -> dict[int, int] (for combinational outputs)
  - eval_async(pin_in, state) -> bool (updates async state, returns True if changed)
  - eval_clock_edge(pin_in, state, clk_pin) (rising-edge update)
  - read_outputs(pin_in, state) -> dict[int, int]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Set, Tuple

# Real TI SN74LS47 active-LOW segment patterns: (a, b, c, d, e, f, g) where 0 = ON, 1 = OFF
# Note: 74LS47 leaves 'a' off for digit 6, and 'd' off for digit 9 (exact datasheet behavior).
SEG74LS47_ON_BITS: Dict[int, Tuple[int, int, int, int, int, int, int]] = {
    0: (1, 1, 1, 1, 1, 1, 0),
    1: (0, 1, 1, 0, 0, 0, 0),
    2: (1, 1, 0, 1, 1, 0, 1),
    3: (1, 1, 1, 1, 0, 0, 1),
    4: (0, 1, 1, 0, 0, 1, 1),
    5: (1, 0, 1, 1, 0, 1, 1),
    6: (0, 0, 1, 1, 1, 1, 1),
    7: (1, 1, 1, 0, 0, 0, 0),
    8: (1, 1, 1, 1, 1, 1, 1),
    9: (1, 1, 1, 0, 0, 1, 1),
    # 10..15 non-BCD symbols from datasheet
    10: (0, 0, 0, 1, 1, 0, 1),
    11: (0, 0, 1, 1, 0, 0, 1),
    12: (0, 1, 0, 0, 0, 1, 1),
    13: (1, 0, 0, 1, 0, 1, 1),
    14: (0, 0, 0, 1, 1, 1, 1),
    15: (0, 0, 0, 0, 0, 0, 0),
}

ON_BITS_TO_DIGIT: Dict[Tuple[int, ...], int] = {
    v: k for k, v in SEG74LS47_ON_BITS.items() if k <= 9
}


def decode_7seg_active_low(a: int, b: int, c: int, d: int, e: int, f: int, g: int) -> Optional[int]:
    """Decode active-LOW 74LS47 outputs (0=ON, 1=OFF) back to decimal digit 0..9."""
    on = tuple(1 if x == 0 else 0 for x in (a, b, c, d, e, f, g))
    return ON_BITS_TO_DIGIT.get(on)


@dataclass(frozen=True)
class ICDef:
    part: str
    category: str
    package: str
    vcc: int
    gnd: int
    inputs: Set[int]
    outputs: Set[int]
    pin_names: Dict[int, str]
    nc: Set[int] = field(default_factory=set)
    bidir: Set[int] = field(default_factory=set)
    clock_pins: Set[int] = field(default_factory=set)
    sequential: bool = False
    eval_comb: Optional[Callable[[Dict[int, int]], Dict[int, int]]] = None
    init_state: Optional[Callable[[], Dict[str, int]]] = None
    eval_async: Optional[Callable[[Dict[int, int], Dict[str, int]], None]] = None
    eval_edge: Optional[Callable[[Dict[int, int], Dict[str, int], int], None]] = None
    read_seq: Optional[Callable[[Dict[int, int], Dict[str, int]], Dict[int, int]]] = None
    slots: Dict[str, Tuple[Tuple[int, ...], Tuple[int, ...]]] = field(default_factory=dict)


def _quad_2in(part: str, cat: str, op: Callable[[int, int], int]) -> ICDef:
    def ev(p: Dict[int, int]) -> Dict[int, int]:
        return {
            3: op(p[1], p[2]),
            6: op(p[4], p[5]),
            8: op(p[9], p[10]),
            11: op(p[12], p[13]),
        }

    return ICDef(
        part=part,
        category=cat,
        package="DIP14",
        vcc=14,
        gnd=7,
        inputs={1, 2, 4, 5, 9, 10, 12, 13},
        outputs={3, 6, 8, 11},
        pin_names={
            1: "1A", 2: "1B", 3: "1Y",
            4: "2A", 5: "2B", 6: "2Y",
            7: "GND",
            8: "3Y", 9: "3A", 10: "3B",
            11: "4Y", 12: "4A", 13: "4B",
            14: "VCC",
        },
        eval_comb=ev,
        slots={"A": ((1, 2), (3,)), "B": ((4, 5), (6,)), "C": ((9, 10), (8,)), "D": ((12, 13), (11,))},
    )


def _hex_inv(part: str, cat: str) -> ICDef:
    def ev(p: Dict[int, int]) -> Dict[int, int]:
        return {
            2: 1 ^ p[1],
            4: 1 ^ p[3],
            6: 1 ^ p[5],
            8: 1 ^ p[9],
            10: 1 ^ p[11],
            12: 1 ^ p[13],
        }

    return ICDef(
        part=part,
        category=cat,
        package="DIP14",
        vcc=14,
        gnd=7,
        inputs={1, 3, 5, 9, 11, 13},
        outputs={2, 4, 6, 8, 10, 12},
        pin_names={
            1: "1A", 2: "1Y", 3: "2A", 4: "2Y", 5: "3A", 6: "3Y", 7: "GND",
            8: "4Y", 9: "4A", 10: "5Y", 11: "5A", 12: "6Y", 13: "6A", 14: "VCC",
        },
        eval_comb=ev,
        slots={
            "A": ((1,), (2,)), "B": ((3,), (4,)), "C": ((5,), (6,)),
            "D": ((9,), (8,)), "E": ((11,), (10,)), "F": ((13,), (12,)),
        },
    )


def _ev_74ls02(p: Dict[int, int]) -> Dict[int, int]:
    return {
        1: 1 ^ (p[2] | p[3]),
        4: 1 ^ (p[5] | p[6]),
        10: 1 ^ (p[8] | p[9]),
        13: 1 ^ (p[11] | p[12]),
    }


def _ev_74ls47(p: Dict[int, int]) -> Dict[int, int]:
    lt_n = p[3]
    bi_n = p[4]
    rbi_n = p[5]
    val = (p[6] << 3) | (p[2] << 2) | (p[1] << 1) | p[7]
    if bi_n == 0:
        on = (0, 0, 0, 0, 0, 0, 0)
    elif lt_n == 0:
        on = (1, 1, 1, 1, 1, 1, 1)
    elif val == 0 and rbi_n == 0:
        on = (0, 0, 0, 0, 0, 0, 0)
    else:
        on = SEG74LS47_ON_BITS[val]
    # Active-LOW outputs: a=13, b=12, c=11, d=10, e=9, f=15, g=14
    return {
        13: 1 ^ on[0],
        12: 1 ^ on[1],
        11: 1 ^ on[2],
        10: 1 ^ on[3],
        9: 1 ^ on[4],
        15: 1 ^ on[5],
        14: 1 ^ on[6],
    }


def _ev_74ls85(p: Dict[int, int]) -> Dict[int, int]:
    a = (p[15] << 3) | (p[13] << 2) | (p[12] << 1) | p[10]
    b = (p[1] << 3) | (p[14] << 2) | (p[11] << 1) | p[9]
    if a > b:
        return {5: 1, 6: 0, 7: 0}
    if a < b:
        return {5: 0, 6: 0, 7: 1}
    # a == b: check cascade inputs I(A<B)=2, I(A=B)=3, I(A>B)=4
    i_lt, i_eq, i_gt = p[2], p[3], p[4]
    if i_eq:
        return {5: 0, 6: 1, 7: 0}
    if i_gt and not i_lt:
        return {5: 1, 6: 0, 7: 0}
    if i_lt and not i_gt:
        return {5: 0, 6: 0, 7: 1}
    if i_gt and i_lt:
        return {5: 0, 6: 0, 7: 0}
    return {5: 1, 6: 0, 7: 1}


def _ev_74ls139(p: Dict[int, int]) -> Dict[int, int]:
    out: Dict[int, int] = {}
    # Half A: ~1G=1, 1A=2(LSB), 1B=3(MSB), ~1Y0..3=4,5,6,7
    sel1 = (p[3] << 1) | p[2]
    for i, pin in enumerate((4, 5, 6, 7)):
        out[pin] = 0 if (p[1] == 0 and sel1 == i) else 1
    # Half B: ~2G=15, 2A=14(LSB), 2B=13(MSB), ~2Y0..3=12,11,10,9
    sel2 = (p[13] << 1) | p[14]
    for i, pin in enumerate((12, 11, 10, 9)):
        out[pin] = 0 if (p[15] == 0 and sel2 == i) else 1
    return out


def _ev_74ls147(p: Dict[int, int]) -> Dict[int, int]:
    # Active-LOW priority encoder, highest digit wins
    in_pins = {1: 11, 2: 12, 3: 13, 4: 1, 5: 2, 6: 3, 7: 4, 8: 5, 9: 10}
    val = 0
    for d in range(9, 0, -1):
        if p[in_pins[d]] == 0:
            val = d
            break
    # Active-LOW outputs: ~Q0=9, ~Q1=7, ~Q2=6, ~Q3=14
    return {
        9: 1 ^ ((val >> 0) & 1),
        7: 1 ^ ((val >> 1) & 1),
        6: 1 ^ ((val >> 2) & 1),
        14: 1 ^ ((val >> 3) & 1),
    }


def _ev_74ls153(p: Dict[int, int]) -> Dict[int, int]:
    sel = (p[2] << 1) | p[14]  # B=2(MSB), A=14(LSB)
    c1 = (p[6], p[5], p[4], p[3])
    c2 = (p[10], p[11], p[12], p[13])
    y1 = 0 if p[1] else c1[sel]
    y2 = 0 if p[15] else c2[sel]
    return {7: y1, 9: y2}


def _ev_74ls157(p: Dict[int, int]) -> Dict[int, int]:
    if p[15]:
        return {4: 0, 7: 0, 9: 0, 12: 0}
    s = p[1]
    return {
        4: p[3] if s else p[2],
        7: p[6] if s else p[5],
        9: p[10] if s else p[11],
        12: p[13] if s else p[14],
    }


def _ev_74ls283(p: Dict[int, int]) -> Dict[int, int]:
    a = (p[12] << 3) | (p[14] << 2) | (p[3] << 1) | p[5]
    b = (p[11] << 3) | (p[15] << 2) | (p[2] << 1) | p[6]
    s = a + b + p[7]
    return {
        4: (s >> 0) & 1,
        1: (s >> 1) & 1,
        13: (s >> 2) & 1,
        10: (s >> 3) & 1,
        9: (s >> 4) & 1,
    }


def _ls74_async(p: Dict[int, int], st: Dict[str, int]) -> None:
    # Half A: ~1CLR=1, ~1PRE=4
    if p[1] == 0 and p[4] == 1:
        st["q1"], st["q1n"] = 0, 1
    elif p[4] == 0 and p[1] == 1:
        st["q1"], st["q1n"] = 1, 0
    elif p[1] == 0 and p[4] == 0:
        st["q1"], st["q1n"] = 1, 1
    # Half B: ~2CLR=13, ~2PRE=10
    if p[13] == 0 and p[10] == 1:
        st["q2"], st["q2n"] = 0, 1
    elif p[10] == 0 and p[13] == 1:
        st["q2"], st["q2n"] = 1, 0
    elif p[13] == 0 and p[10] == 0:
        st["q2"], st["q2n"] = 1, 1


def _ls74_edge(p: Dict[int, int], st: Dict[str, int], clk_pin: int) -> None:
    if clk_pin == 3 and p[1] == 1 and p[4] == 1:
        d = p[2]
        st["q1"], st["q1n"] = d, 1 ^ d
    elif clk_pin == 11 and p[13] == 1 and p[10] == 1:
        d = p[12]
        st["q2"], st["q2n"] = d, 1 ^ d


def _ls74_read(p: Dict[int, int], st: Dict[str, int]) -> Dict[int, int]:
    return {5: st["q1"], 6: st["q1n"], 9: st["q2"], 8: st["q2n"]}


def _ls173_async(p: Dict[int, int], st: Dict[str, int]) -> None:
    # CLR=15 is ACTIVE-HIGH!
    if p[15] == 1:
        st["q1"] = st["q2"] = st["q3"] = st["q4"] = 0


def _ls173_edge(p: Dict[int, int], st: Dict[str, int], clk_pin: int) -> None:
    if clk_pin == 7 and p[15] == 0 and p[9] == 0 and p[10] == 0:
        st["q1"] = p[14]
        st["q2"] = p[13]
        st["q3"] = p[12]
        st["q4"] = p[11]


def _ls173_read(p: Dict[int, int], st: Dict[str, int]) -> Dict[int, int]:
    # ~M=1 and ~N=2 must both be LOW for outputs enabled; raise if disabled in our circuit.
    if p[1] != 0 or p[2] != 0:
        raise ValueError("74LS173 output enable (~M/~N) expected tied LOW in this design")
    return {3: st["q1"], 4: st["q2"], 5: st["q3"], 6: st["q4"]}


IC_LIBRARY: Dict[str, ICDef] = {
    "74LS00": _quad_2in("74LS00", "Basic Logic Gate (Quad 2-NAND)", lambda a, b: 1 ^ (a & b)),
    "74LS02": ICDef(
        part="74LS02",
        category="Basic Logic Gate (Quad 2-NOR)",
        package="DIP14",
        vcc=14,
        gnd=7,
        inputs={2, 3, 5, 6, 8, 9, 11, 12},
        outputs={1, 4, 10, 13},
        pin_names={
            1: "1Y", 2: "1A", 3: "1B",
            4: "2Y", 5: "2A", 6: "2B",
            7: "GND",
            8: "3A", 9: "3B", 10: "3Y",
            11: "4A", 12: "4B", 13: "4Y",
            14: "VCC",
        },
        eval_comb=_ev_74ls02,
        slots={"A": ((2, 3), (1,)), "B": ((5, 6), (4,)), "C": ((8, 9), (10,)), "D": ((11, 12), (13,))},
    ),
    "74LS04": _hex_inv("74LS04", "Basic Logic Gate (Hex NOT)"),
    "74LS14": _hex_inv("74LS14", "Basic Logic Gate (Hex Schmitt-Trigger NOT)"),
    "74LS08": _quad_2in("74LS08", "Basic Logic Gate (Quad 2-AND)", lambda a, b: a & b),
    "74LS32": _quad_2in("74LS32", "Basic Logic Gate (Quad 2-OR)", lambda a, b: a | b),
    "74LS86": _quad_2in("74LS86", "Basic Logic Gate (Quad 2-XOR)", lambda a, b: a ^ b),
    "74LS47": ICDef(
        part="74LS47",
        category="Decoder (BCD-to-7-Segment, Common Anode)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 3, 5, 6, 7},
        bidir={4},  # ~BI/~RBO: pull-up via 2.2k resistor to VCC
        outputs={9, 10, 11, 12, 13, 14, 15},
        pin_names={
            1: "B", 2: "C", 3: "~LT", 4: "~BI/~RBO", 5: "~RBI", 6: "D", 7: "A", 8: "GND",
            9: "Qe", 10: "Qd", 11: "Qc", 12: "Qb", 13: "Qa", 14: "Qg", 15: "Qf", 16: "VCC",
        },
        eval_comb=_ev_74ls47,
    ),
    "74LS74": ICDef(
        part="74LS74",
        category="Flip-Flop (Dual Positive-Edge D-FF)",
        package="DIP14",
        vcc=14,
        gnd=7,
        inputs={1, 2, 3, 4, 10, 11, 12, 13},
        outputs={5, 6, 8, 9},
        clock_pins={3, 11},
        sequential=True,
        pin_names={
            1: "~1CLR", 2: "1D", 3: "1CLK", 4: "~1PRE", 5: "1Q", 6: "~1Q", 7: "GND",
            8: "~2Q", 9: "2Q", 10: "~2PRE", 11: "2CLK", 12: "2D", 13: "~2CLR", 14: "VCC",
        },
        init_state=lambda: {"q1": 0, "q1n": 1, "q2": 0, "q2n": 1},
        eval_async=_ls74_async,
        eval_edge=_ls74_edge,
        read_seq=_ls74_read,
        slots={"A": ((1, 2, 3, 4), (5, 6)), "B": ((13, 12, 11, 10), (9, 8))},
    ),
    "74LS85": ICDef(
        part="74LS85",
        category="Comparator (4-Bit Magnitude)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 3, 4, 9, 10, 11, 12, 13, 14, 15},
        outputs={5, 6, 7},
        pin_names={
            1: "B3", 2: "I(A<B)", 3: "I(A=B)", 4: "I(A>B)", 5: "O(A>B)", 6: "O(A=B)", 7: "O(A<B)", 8: "GND",
            9: "B0", 10: "A0", 11: "B1", 12: "A1", 13: "A2", 14: "B2", 15: "A3", 16: "VCC",
        },
        eval_comb=_ev_74ls85,
    ),
    "74LS139": ICDef(
        part="74LS139",
        category="Decoder (Dual 2-to-4 Active-LOW)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 3, 13, 14, 15},
        outputs={4, 5, 6, 7, 9, 10, 11, 12},
        pin_names={
            1: "~1G", 2: "1A", 3: "1B", 4: "~1Y0", 5: "~1Y1", 6: "~1Y2", 7: "~1Y3", 8: "GND",
            9: "~2Y3", 10: "~2Y2", 11: "~2Y1", 12: "~2Y0", 13: "2B", 14: "2A", 15: "~2G", 16: "VCC",
        },
        eval_comb=_ev_74ls139,
    ),
    "74LS147": ICDef(
        part="74LS147",
        category="Encoder (10-to-4 Priority, Active-LOW)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 3, 4, 5, 10, 11, 12, 13},
        outputs={6, 7, 9, 14},
        nc={15},
        pin_names={
            1: "~IN4", 2: "~IN5", 3: "~IN6", 4: "~IN7", 5: "~IN8", 6: "~Q2", 7: "~Q1", 8: "GND",
            9: "~Q0", 10: "~IN9", 11: "~IN1", 12: "~IN2", 13: "~IN3", 14: "~Q3", 15: "NC", 16: "VCC",
        },
        eval_comb=_ev_74ls147,
    ),
    "74LS153": ICDef(
        part="74LS153",
        category="Multiplexer (Dual 4-to-1)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 3, 4, 5, 6, 10, 11, 12, 13, 14, 15},
        outputs={7, 9},
        pin_names={
            1: "~1G", 2: "B(MSB)", 3: "1C3", 4: "1C2", 5: "1C1", 6: "1C0", 7: "1Y", 8: "GND",
            9: "2Y", 10: "2C0", 11: "2C1", 12: "2C2", 13: "2C3", 14: "A(LSB)", 15: "~2G", 16: "VCC",
        },
        eval_comb=_ev_74ls153,
    ),
    "74LS157": ICDef(
        part="74LS157",
        category="Multiplexer (Quad 2-to-1)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 3, 5, 6, 10, 11, 13, 14, 15},
        outputs={4, 7, 9, 12},
        pin_names={
            1: "S", 2: "1A", 3: "1B", 4: "1Y", 5: "2A", 6: "2B", 7: "2Y", 8: "GND",
            9: "3Y", 10: "3B", 11: "3A", 12: "4Y", 13: "4B", 14: "4A", 15: "~G", 16: "VCC",
        },
        eval_comb=_ev_74ls157,
    ),
    "74LS173": ICDef(
        part="74LS173",
        category="Register (4-Bit D-Type w/ Sync Enable & Async CLR)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={1, 2, 7, 9, 10, 11, 12, 13, 14, 15},
        outputs={3, 4, 5, 6},
        clock_pins={7},
        sequential=True,
        pin_names={
            1: "~M", 2: "~N", 3: "1Q", 4: "2Q", 5: "3Q", 6: "4Q", 7: "CLK", 8: "GND",
            9: "~G1", 10: "~G2", 11: "4D", 12: "3D", 13: "2D", 14: "1D", 15: "CLR", 16: "VCC",
        },
        init_state=lambda: {"q1": 0, "q2": 0, "q3": 0, "q4": 0},
        eval_async=_ls173_async,
        eval_edge=_ls173_edge,
        read_seq=_ls173_read,
    ),
    "74LS283": ICDef(
        part="74LS283",
        category="Adder (4-Bit Binary Full Adder)",
        package="DIP16",
        vcc=16,
        gnd=8,
        inputs={2, 3, 5, 6, 7, 11, 12, 14, 15},
        outputs={1, 4, 9, 10, 13},
        pin_names={
            1: "S1", 2: "B1", 3: "A1", 4: "S0", 5: "A0", 6: "B0", 7: "C0", 8: "GND",
            9: "C4", 10: "S3", 11: "B3", 12: "A3", 13: "S2", 14: "A2", 15: "B2", 16: "VCC",
        },
        eval_comb=_ev_74ls283,
    ),
    "NE555": ICDef(
        part="NE555",
        category="Timer (Astable Clock Generator)",
        package="DIP8",
        vcc=8,
        gnd=1,
        inputs={2, 4, 5, 6, 7},
        outputs={3},
        pin_names={
            1: "GND", 2: "TRIG", 3: "OUT", 4: "RESET",
            5: "CTRL", 6: "THRES", 7: "DISCH", 8: "VCC",
        },
    ),
}

# Exact list of allowable IC types from Manual p. 15
ALLOWABLE_PARTS: Set[str] = set(IC_LIBRARY.keys())
