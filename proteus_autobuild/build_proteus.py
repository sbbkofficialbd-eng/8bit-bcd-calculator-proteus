#!/usr/bin/env python3
"""Zero-dependency Proteus 8 Professional (.pdsprj) Auto-Builder
for IUT EEE 4308: 8-bit (2-digit BCD) Digital Calculator.

Reads the verified 94-IC DIP pin-level netlist from design_data.json,
resolves authentic Labcenter device symbols & VSM models directly from the
local Windows Proteus 8 .LIB libraries, maps every physical DIP pin to its
exact Proteus pin slot (supporting both single-element and multi-element TTL
packages such as U2:A..F), lays out non-overlapping zones with clean named
net terminals, resizes the schematic border automatically, and outputs
Proteus 8.6-8.17 compatible .pdsprj projects in seconds.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
import html
import json
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
from typing import Any
import zipfile

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import env  # noqa: E402
import fix86  # noqa: E402
import lib_index  # noqa: E402
import preview  # noqa: E402
from proteus_lib import cdb, devices, dsn, pdsprj, schematic as sch  # noqa: E402

GRID = dsn.GRID

# Authentic Proteus 8.x component label styles (identical to builder.py)
STYLE_ID = bytes.fromhex(
    "48d00500c0190300000000000120ff0144656661756c7420466f6e7400434f4d504f4e454e542049440000000000"
)
STYLE_VAL = bytes.fromhex(
    "30e00300c0190300000000000120ff0144656661756c7420466f6e7400434f4d504f4e454e542056414c55450000000000"
)
STYLE_SUB = bytes.fromhex(
    "30e00300c0190300000000000020ff0044656661756c7420466f6e7400535542434b54204e414d450000000000"
)
STYLE_PRP = bytes.fromhex(
    "30e00300c0190300000000000120ff0144656661756c7420466f6e740050524f504552544945530000000000"
)

_ROTATIONS = {0: 0, 90: 900, 180: 1800, 270: 2700}
_MIRRORS = {"none": 0, "": 0, "x": 1, "y": 2, "xy": 3}

# Exact verified fallback DIP-pin -> Element-A symbol pin number maps
# (matches sim/ic_models.py strictly; used only if a .LIB omits *PINOUT).
_FALLBACK_ELEMENT_MAPS: dict[str, dict[str, dict[int, int]]] = {
    "74LS04": {
        "A": {1: 1, 2: 2}, "B": {3: 1, 4: 2}, "C": {5: 1, 6: 2},
        "D": {9: 1, 8: 2}, "E": {11: 1, 10: 2}, "F": {13: 1, 12: 2},
    },
    "74LS14": {
        "A": {1: 1, 2: 2}, "B": {3: 1, 4: 2}, "C": {5: 1, 6: 2},
        "D": {9: 1, 8: 2}, "E": {11: 1, 10: 2}, "F": {13: 1, 12: 2},
    },
    "74LS00": {
        "A": {1: 1, 2: 2, 3: 3}, "B": {4: 1, 5: 2, 6: 3},
        "C": {9: 1, 10: 2, 8: 3}, "D": {12: 1, 13: 2, 11: 3},
    },
    "74LS08": {
        "A": {1: 1, 2: 2, 3: 3}, "B": {4: 1, 5: 2, 6: 3},
        "C": {9: 1, 10: 2, 8: 3}, "D": {12: 1, 13: 2, 11: 3},
    },
    "74LS32": {
        "A": {1: 1, 2: 2, 3: 3}, "B": {4: 1, 5: 2, 6: 3},
        "C": {9: 1, 10: 2, 8: 3}, "D": {12: 1, 13: 2, 11: 3},
    },
    "74LS86": {
        "A": {1: 1, 2: 2, 3: 3}, "B": {4: 1, 5: 2, 6: 3},
        "C": {9: 1, 10: 2, 8: 3}, "D": {12: 1, 13: 2, 11: 3},
    },
    "74LS02": {
        "A": {2: 2, 3: 3, 1: 1}, "B": {5: 2, 6: 3, 4: 1},
        "C": {8: 2, 9: 3, 10: 1}, "D": {11: 2, 12: 3, 13: 1},
    },
    "74LS74": {
        "A": {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6},
        "B": {13: 1, 12: 2, 11: 3, 10: 4, 9: 5, 8: 6},
    },
    "74LS139": {
        "A": {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7},
        "B": {15: 1, 14: 2, 13: 3, 12: 4, 11: 5, 10: 6, 9: 7},
    },
    "74LS153": {
        "A": {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 14: 14},
        "B": {15: 1, 2: 2, 13: 3, 12: 4, 11: 5, 10: 6, 9: 7, 14: 14},
    },
}

# Keypad buttons (15 keys: digits 0-9, +, -, x, =, CLR)
KEYPAD_SPECS: list[tuple[str, str, str]] = [
    ("7", "K7_N", "7"), ("8", "K8_N", "8"), ("9", "K9_N", "9"), ("MUL", "K_MUL_N", "x"),
    ("4", "K4_N", "4"), ("5", "K5_N", "5"), ("6", "K6_N", "6"), ("SUB", "K_SUB_N", "-"),
    ("1", "K1_N", "1"), ("2", "K2_N", "2"), ("3", "K3_N", "3"), ("ADD", "K_ADD_N", "+"),
    ("CLR", "K_CLR_N", "CLR"), ("0", "K0_N", "0"), ("EQ", "K_EQ_N", "="),
]

# Phase C + Clock LED definitions: (ref, color, net, label_value)
LED_SPECS: list[tuple[str, str, str, str]] = [
    ("D_CLK", "YELLOW", "CLK_LED_N", "CLK"),
    ("D_N", "RED", "LED_N_N", "N"),
    ("D_STA", "GREEN", "LED_STA_N", "ST_A"),
    ("D_STB", "YELLOW", "LED_STB_N", "ST_B"),
    ("D_STC", "BLUE", "LED_STC_N", "ST_C"),
    ("D_ADD", "GREEN", "LED_OP_ADD_N", "ADD"),
    ("D_SUB", "YELLOW", "LED_OP_SUB_N", "SUB"),
    ("D_MUL", "BLUE", "LED_OP_MUL_N", "MUL"),
]

# Sheet titles / descriptions
SHEET_NAMES = {
    1: "Sheet 1 - Keypad, Encoder & Display",
    2: "Sheet 2 - BCD Adder / Subtractor",
    3: "Sheet 3 - Multiplier, Bin->BCD & MUX",
    4: "Sheet 4 - Phase B Clock, FSM & Regs",
    5: "Sheet 5 - Phase C Negative Flag & LEDs",
}

SEG_LETTERS = ("A", "B", "C", "D", "E", "F", "G")

# Known passive/RC nets in design_data.json that attach to discrete parts
PASSIVE_RC_NETS = {"CLK_TIMING", "CLK_DISCH", "CLK_CTRL"}


@dataclass
class ResolvedDevice:
    key: str
    entry: lib_index.LibEntry
    blob: bytes
    meta: dict[str, Any]
    vis_pins: list[dict[str, Any]]
    # Integer slot -> {slot, name, number, out, rel_grid, hidden, bus}
    pin_by_slot: dict[int, dict[str, Any]]


@dataclass
class PlacedPart:
    ref: str
    dev_key: str
    value: str
    zone: str
    subblock: str
    slot_nets: dict[int, str]
    slot_roles: dict[int, str]
    rotation: int = 0
    mirror: str = "none"
    properties: dict[str, str] | None = None
    # Computed during layout:
    x_grid: int = 0
    y_grid: int = 0
    width_grid: int = 0
    height_grid: int = 0
    origin_off_x: int = 0
    origin_off_y: int = 0


# ---------------------------------------------------------------------------
# Binary ROOT.DSN helpers
# ---------------------------------------------------------------------------

def _parse_embedded_block2(raw: bytes, sig: int) -> tuple[int, int, list[tuple[str, bytes]]]:
    b1_start = raw.index(b"\xfe\xff") + 2
    cur = b1_start
    while cur < sig and raw[cur] != 0:
        n = raw[cur]
        _, sz = struct.unpack_from("<II", raw, cur + 1 + n)
        cur += 1 + n + 4 + sz
    if raw[cur : cur + 3] != b"\x00\xfe\xff":
        raise dsn.DsnError("Unexpected embedded library separator before device block.")
    b2_start = cur + 3
    cur = b2_start
    records: list[tuple[str, bytes]] = []
    while cur < sig and raw[cur] != 0:
        rec_start = cur
        n = raw[cur]
        nm = raw[cur + 1 : cur + 1 + n].decode("latin-1")
        _, sz = struct.unpack_from("<II", raw, cur + 1 + n)
        cur += 1 + n + 4 + sz
        records.append((nm, raw[rec_start:cur]))
    return b2_start, cur, records


def resize_dsn_sheet(raw: bytes, width_grid: int, height_grid: int) -> bytes:
    """Resize ROOT.DSN sheet dimensions in-place (same byte length, zero offset shifts)."""
    sheet = dsn.parse(raw)
    old_w, old_h = sheet.size()
    new_w = int(width_grid) * GRID
    new_h = int(height_grid) * GRID
    buf = bytearray(raw)

    # 1. Global sheet size header entries at 0x188 and 0x190 (verified on blank_default.pdsprj)
    for off in (0x188, 0x190):
        gw, gh = struct.unpack_from("<ii", buf, off)
        if (gw, gh) == (old_w, old_h):
            struct.pack_into("<ii", buf, off, new_w, new_h)
        else:
            raise dsn.DsnError(
                f"Unexpected global sheet size at {off:#x}: {(gw, gh)} != {(old_w, old_h)}"
            )

    # 2. Every sheet listed in the sheet directory (CCT000, __DEFAULT__, etc.)
    dir_off = struct.unpack_from("<I", buf, sheet.circuit - 4)[0]
    r = dsn.Reader(bytes(buf), dir_off)
    count = r.u16()
    for _ in range(count):
        r.u32()
        r.read(r.u8())
        r.u16()
        sh_off = r.u32()
        sz_off = sh_off + len(dsn.SIGNATURE) + 7
        sw, sh = struct.unpack_from("<ii", buf, sz_off)
        if (sw, sh) != (old_w, old_h):
            raise dsn.DsnError(
                f"Unexpected sheet size at {sz_off:#x}: {(sw, sh)} != {(old_w, old_h)}"
            )
        struct.pack_into("<ii", buf, sz_off, new_w, new_h)

    out = bytes(buf)
    re_sheet = dsn.parse(out)
    if re_sheet.size() != (new_w, new_h):
        raise dsn.DsnError(f"Sheet resize verification failed: got {re_sheet.size()}")
    return out


def embed_devices_bulk(raw: bytes, entries: list[tuple[str, int, bytes]]) -> bytes:
    """Embed many .LIB device blobs into ROOT.DSN Block 2 in a single pass."""
    sheet = dsn.parse(raw)
    sig = sheet.circuit
    b2_start, b2_end, records = _parse_embedded_block2(raw, sig)
    existing = {nm.upper() for nm, _ in records}

    added = 0
    for dev_name, timestamp, blob in entries:
        if dev_name.upper() in existing:
            continue
        new_rec = dsn._pstr(dev_name) + struct.pack("<I", timestamp) + blob
        records.append((dev_name, new_rec))
        existing.add(dev_name.upper())
        added += 1

    if not added:
        return raw

    sys_recs = sorted([r for r in records if r[0].startswith("$")], key=lambda x: x[0])
    usr_recs = sorted([r for r in records if not r[0].startswith("$")], key=lambda x: x[0])
    new_b2 = b"".join(rec for _, rec in sys_recs + usr_recs)
    delta = len(new_b2) - (b2_end - b2_start)

    updated = bytearray(raw[:b2_start] + new_b2 + raw[b2_end:])
    dir_ptr_at = sig - 4 + delta
    dir_off = struct.unpack_from("<I", updated, dir_ptr_at)[0]
    struct.pack_into("<I", updated, dir_ptr_at, dir_off + delta)

    r = dsn.Reader(bytes(updated), dir_off + delta)
    count = r.u16()
    for _ in range(count):
        r.u32()
        r.read(r.u8())
        r.u16()
        at = r.offset
        old_sh = r.u32()
        struct.pack_into("<I", updated, at, old_sh + delta)

    out = bytes(updated)
    dsn.parse(out)
    return out


# ---------------------------------------------------------------------------
# Device resolution & exact slot-based pin mapping
# ---------------------------------------------------------------------------

def _pick_lib_entry(
    idx: lib_index.LibraryIndex,
    candidates: list[str],
    preferred_libs: tuple[str, ...] = (),
) -> lib_index.LibEntry | None:
    idx.ensure_loaded()
    pref_rank = {lb.upper(): i for i, lb in enumerate(preferred_libs)}
    for name in candidates:
        key = name.upper()
        # Check exact library matches dict
        matches = list(idx._entries.get(key, []))
        if not matches and key in lib_index.DEVICE_ALIASES:
            matches = list(idx._entries.get(lib_index.DEVICE_ALIASES[key].upper(), []))
        if not matches:
            continue
        def _sort_key(e: lib_index.LibEntry) -> tuple[int, int, int, str]:
            lu = e.library.upper()
            is_bad = 1 if ("IEEE" in lu or "IPC7351" in lu) else 0
            pr = pref_rank.get(lu, 99)
            return (is_bad, pr, e.priority, lu)
        matches.sort(key=_sort_key)
        return matches[0]
    return None


class DeviceCache:
    def __init__(self, idx: lib_index.LibraryIndex):
        self.idx = idx
        self.by_key: dict[str, ResolvedDevice] = {}
        self.warnings: list[str] = []

    def resolve(
        self,
        key: str,
        candidates: list[str],
        preferred_libs: tuple[str, ...] = (),
        required: bool = True,
    ) -> ResolvedDevice | None:
        if key in self.by_key:
            return self.by_key[key]
        entry = _pick_lib_entry(self.idx, candidates, preferred_libs)
        if entry is None:
            if required:
                raise RuntimeError(
                    f"Could not find device for '{key}' (tried {candidates}) in Proteus libraries: "
                    f"{[str(d) for d in self.idx.lib_dirs]}"
                )
            return None
        blob = self.idx.read_blob(entry)
        meta = self.idx.parse_metadata(entry, blob)
        if not meta["pins"]:
            raise RuntimeError(
                f"Failed to parse pin table for '{entry.name}' from {entry.library}. "
                f"Check that it uses standard Proteus $PIN* glyphs."
            )
        unknown_glyphs = sorted({
            p["name"] for p in meta["pins"]
            if not p["hidden"] and not p.get("bus")
        } & set())  # already validated by parse_metadata
        del unknown_glyphs
        vis_pins = [p for p in meta["pins"] if not p["hidden"]]
        pin_by_slot = {p["slot"]: p for p in meta["pins"]}
        res = ResolvedDevice(
            key=key, entry=entry, blob=blob, meta=meta,
            vis_pins=vis_pins, pin_by_slot=pin_by_slot,
        )
        self.by_key[key] = res
        return res

    def resolve_ic(self, part: str) -> ResolvedDevice:
        if part == "NE555":
            return self.resolve("NE555", ["NE555", "555", "LM555"], ("ANALOG.LIB", "MISC.LIB", "ACTIVE.LIB"))
        return self.resolve(part, [part], ("TTL.LIB", "DSIMMDLS.LIB"))

    def resolve_common(self) -> dict[str, ResolvedDevice]:
        out: dict[str, ResolvedDevice] = {}
        out["RES"] = self.resolve("RES", ["RES", "RESISTOR"], ("DEVICE.LIB",))
        out["CAP"] = self.resolve("CAP", ["CAP", "CAP-ELEC"], ("DEVICE.LIB",))
        out["BUTTON"] = self.resolve("BUTTON", ["BUTTON", "SW-SPST-MOM"], ("ACTIVE.LIB", "SWITCHES.LIB"))
        out["7SEG_CA"] = self.resolve(
            "7SEG_CA",
            ["7SEG-COM-ANODE", "7SEG-COM-AN-GRN", "7SEG-COM-AN-RED", "7SEG-COM-AN-BLUE"],
            ("DISPLAY.LIB", "OPTO.LIB", "ACTIVE.LIB"),
        )
        out["LOGICSTATE"] = self.resolve("LOGICSTATE", ["LOGICSTATE", "LOGICTOGGLE"], ("ACTIVE.LIB",))
        out["LOGICPROBE"] = self.resolve("LOGICPROBE", ["LOGICPROBE (BIG)", "LOGICPROBE"], ("ACTIVE.LIB",))
        out["LED_RED"] = self.resolve("LED_RED", ["LED-RED", "LED"], ("ACTIVE.LIB", "OPTO.LIB", "DEVICE.LIB"))
        out["LED_GREEN"] = self.resolve("LED_GREEN", ["LED-GREEN", "LED-RED", "LED"], ("ACTIVE.LIB", "OPTO.LIB", "DEVICE.LIB"))
        out["LED_YELLOW"] = self.resolve("LED_YELLOW", ["LED-YELLOW", "LED-RED", "LED"], ("ACTIVE.LIB", "OPTO.LIB", "DEVICE.LIB"))
        out["LED_BLUE"] = self.resolve("LED_BLUE", ["LED-BLUE", "LED-RED", "LED"], ("ACTIVE.LIB", "OPTO.LIB", "DEVICE.LIB"))
        return out

    def resolve_connector(self, pin_count: int) -> tuple[ResolvedDevice | None, int]:
        """Try to find CONN-SIL<N> (or TBLOCK/HEADER equivalent). Returns (dev, pins_per_conn)."""
        cands = [
            f"CONN-SIL{pin_count}",
            f"TBLOCK-I{pin_count}",
            f"HEADER {pin_count}",
            f"CONN-H{pin_count}",
        ]
        d = self.resolve(f"CONN_{pin_count}", cands, ("CONNECTORS.LIB", "DEVICE.LIB"), required=False)
        if d is not None:
            return d, pin_count
        return None, 0


def _norm_sym(name: str) -> str:
    return name.replace("$", "").replace("~", "").replace("/", "").strip().upper()


def _select_pinout_lines(meta: dict[str, Any]) -> list[str] | None:
    pinouts: dict[str, list[str]] = meta.get("pinouts", {})
    if not pinouts:
        return None
    pkg = (meta.get("package") or "").strip().upper()
    if pkg and pkg in pinouts:
        return pinouts[pkg]
    for k in sorted(pinouts):
        if "DIL" in k or "DIP" in k:
            return pinouts[k]
    return pinouts[sorted(pinouts)[0]]


def _parse_pinout_section(lines: list[str]) -> tuple[int, dict[str, list[str]], set[str]]:
    """Return (elements_count, {sym_pin_name: [dip_pin_str, ...]}, common_names)."""
    elements = 1
    pin_map: dict[str, list[str]] = {}
    common: set[str] = set()
    for raw_line in lines:
        line = raw_line.strip()
        m_el = re.fullmatch(r"\{ELEMENTS\s*=\s*(\d+)\}", line, re.I)
        if m_el:
            elements = int(m_el.group(1))
            continue
        m_com = re.fullmatch(r"\{COMMON\s*=\s*([^{}]+)\}", line, re.I)
        if m_com:
            common = {t.strip() for t in m_com.group(1).split(",") if t.strip()}
            continue
        m_pin = re.fullmatch(r'\{PIN\s+(?:"([^"]+)"|([^=\s{}]+))\s*=\s*([^}]+)\}', line, re.I)
        if m_pin:
            sym_name = (m_pin.group(1) or m_pin.group(2)).strip()
            rhs = m_pin.group(3).strip()
            vals = [v.strip() for v in rhs.split(",") if v.strip()]
            pin_map[sym_name] = vals
    return elements, pin_map, common


def _match_vis_pin_slot(vis_pins: list[dict[str, Any]], sym_key: str) -> int | None:
    """Find the visible slot matching a *PINOUT sym_key (by exact name, normalized name, or number)."""
    for p in vis_pins:
        if p["name"].casefold() == sym_key.casefold():
            return p["slot"]
    want_n = _norm_sym(sym_key)
    hits = [p["slot"] for p in vis_pins if _norm_sym(p["name"]) == want_n]
    if len(hits) == 1:
        return hits[0]
    hits = [p["slot"] for p in vis_pins if p["number"].strip().casefold() == sym_key.casefold()]
    if len(hits) == 1:
        return hits[0]
    return None


def _build_ic_element_maps(
    part: str,
    dev: ResolvedDevice,
    ic_spec: dict[str, Any],
) -> tuple[bool, list[tuple[str, dict[int, int]]]]:
    """Return (is_multi_element, [(elem_suffix, {dip_pin_int: slot}), ...]).

    Guarantees that every non-power, non-NC pin in ic_spec maps strictly by
    physical DIP pin number to an exact visible Proteus pin slot integer.
    """
    vis = dev.vis_pins
    hidden_dip_pins = {
        int(p["number"]) for p in dev.meta["pins"]
        if p["hidden"] and p["number"].isdigit()
    }
    pinout_lines = _select_pinout_lines(dev.meta)
    elements = 1
    pinout_map: dict[str, list[str]] = {}
    common_names: set[str] = set()
    if pinout_lines:
        elements, pinout_map, common_names = _parse_pinout_section(pinout_lines)

    # Also detect if fallback says multi-element and symbol has far fewer visible pins than IC
    non_pwr_pins = {
        int(k) for k, v in ic_spec["pins"].items()
        if v["role"] != "PWR"
    }
    if elements == 1 and part in _FALLBACK_ELEMENT_MAPS and len(vis) <= len(non_pwr_pins) // 2 + 1:
        elements = len(_FALLBACK_ELEMENT_MAPS[part])

    if elements <= 1:
        dip_to_slot: dict[int, int] = {}
        # 1. Strict physical pin number from symbol table first (immune to 74LS147 name traps!)
        for p in vis:
            num = p["number"].strip()
            if num.isdigit():
                dip_to_slot[int(num)] = p["slot"]
        # 2. Fill any blank symbol pin numbers from *PINOUT
        for sym_key, vals in pinout_map.items():
            if len(vals) == 1 and vals[0].isdigit():
                dip_num = int(vals[0])
                if dip_num in dip_to_slot or dip_num in hidden_dip_pins:
                    continue
                slot = _match_vis_pin_slot(vis, sym_key)
                if slot is not None and slot not in dip_to_slot.values():
                    dip_to_slot[dip_num] = slot
        # Validate every non-hidden, non-NC pin in ic_spec resolves cleanly
        missing = []
        for pin_str, pinfo in sorted(ic_spec["pins"].items(), key=lambda kv: int(kv[0])):
            pnum = int(pin_str)
            if pinfo["net"] == "NC":
                continue
            if pinfo["role"] == "PWR" and pnum not in dip_to_slot:
                continue  # hidden VCC/GND on 74LS part
            if pnum not in dip_to_slot:
                missing.append(f"{pnum}({pinfo['name']})")
        if missing:
            raise RuntimeError(
                f"Single-element IC {ic_spec['ref']} ({part} from {dev.entry.library}) "
                f"could not map DIP pins {missing}. Symbol visible pins: "
                f"{[(p['slot'], p['name'], p['number']) for p in vis]}"
            )
        return False, [("", dip_to_slot)]

    # Multi-element IC (e.g., 74LS04/14 x6, 74LS00/02/08/32/86 x4, 74LS74/139/153 x2)
    elem_maps: list[dict[int, int]] = [{} for _ in range(elements)]
    used_pinout = False
    if pinout_map:
        for sym_key, vals in pinout_map.items():
            slot = _match_vis_pin_slot(vis, sym_key)
            if slot is None:
                continue
            if len(vals) == elements:
                for i, v in enumerate(vals):
                    if v.isdigit():
                        elem_maps[i][int(v)] = slot
                        used_pinout = True
            elif len(vals) == 1 and vals[0].isdigit():
                # Common pin shared across all elements (e.g., 74LS153 select pins A=14, B=2)
                dip_num = int(vals[0])
                if dip_num in hidden_dip_pins and sym_key.upper() in ("VCC", "GND", "VDD", "VSS"):
                    continue
                if sym_key in common_names or len(common_names) > 0 or dip_num in non_pwr_pins:
                    for i in range(elements):
                        elem_maps[i][dip_num] = slot
                        used_pinout = True

    # Verify pinout covered all non-NC, non-PWR pins; otherwise apply verified fallback table
    covered = set()
    for m in elem_maps:
        covered.update(m.keys())
    needed_non_pwr = {
        int(k) for k, v in ic_spec["pins"].items()
        if v["role"] != "PWR" and v["net"] != "NC"
    }
    if not used_pinout or not (needed_non_pwr <= covered):
        fb = _FALLBACK_ELEMENT_MAPS.get(part)
        if fb is None:
            raise RuntimeError(
                f"Multi-element IC {ic_spec['ref']} ({part} from {dev.entry.library}) "
                f"has incomplete *PINOUT ({sorted(needed_non_pwr - covered)} missing) and no fallback."
            )
        elem_names = sorted(fb.keys())
        elem_maps = []
        # Map Element-A symbol pin numbers -> exact slots
        sym_num_to_slot = {int(p["number"]): p["slot"] for p in vis if p["number"].strip().isdigit()}
        left_slots = [p["slot"] for p in sorted(vis, key=lambda q: (-q["rel_grid"][1], q["rel_grid"][0])) if p["out"][0] < 0]
        right_slots = [p["slot"] for p in sorted(vis, key=lambda q: (-q["rel_grid"][1], q["rel_grid"][0])) if p["out"][0] > 0]
        for ename in elem_names:
            emap: dict[int, int] = {}
            ea_def = fb[ename]
            if set(ea_def.values()) <= set(sym_num_to_slot.keys()):
                for dip_pin, ea_pin in ea_def.items():
                    emap[dip_pin] = sym_num_to_slot[ea_pin]
            elif part in ("74LS04", "74LS14") and len(left_slots) == 1 and len(right_slots) == 1:
                # 1-in left, 1-out right
                dip_in, dip_out = sorted(ea_def.items(), key=lambda kv: kv[1])[0][0], sorted(ea_def.items(), key=lambda kv: kv[1])[1][0]
                emap[dip_in] = left_slots[0]
                emap[dip_out] = right_slots[0]
            elif part in ("74LS00", "74LS08", "74LS32", "74LS86") and len(left_slots) == 2 and len(right_slots) == 1:
                ordered = [d for d, _ in sorted(ea_def.items(), key=lambda kv: kv[1])]
                emap[ordered[0]] = left_slots[0]
                emap[ordered[1]] = left_slots[1]
                emap[ordered[2]] = right_slots[0]
            elif part == "74LS02" and len(left_slots) == 2 and len(right_slots) == 1:
                # 74LS02: ea_pin 2,3 = inputs, 1 = output
                in_dips = [d for d, ep in sorted(ea_def.items(), key=lambda kv: kv[1]) if ep in (2, 3)]
                out_dips = [d for d, ep in ea_def.items() if ep == 1]
                emap[in_dips[0]] = left_slots[0]
                emap[in_dips[1]] = left_slots[1]
                emap[out_dips[0]] = right_slots[0]
            else:
                raise RuntimeError(
                    f"Fallback mapping failed for multi-element {part} ({dev.entry.library}). "
                    f"Visible pins: {[(p['slot'], p['name'], p['number'], p['out']) for p in vis]}"
                )
            elem_maps.append(emap)

        # Re-check coverage
        covered = set()
        for m in elem_maps:
            covered.update(m.keys())
        if not (needed_non_pwr <= covered):
            raise RuntimeError(
                f"Multi-element IC {ic_spec['ref']} ({part}) missing DIP pins {sorted(needed_non_pwr - covered)}"
            )

    out_elems = [(chr(ord("A") + i), m) for i, m in enumerate(elem_maps)]
    return True, out_elems


def _map_two_pin_slots(dev: ResolvedDevice) -> tuple[int, int]:
    if len(dev.vis_pins) < 2:
        raise RuntimeError(f"Expected >=2 visible pins on {dev.entry.name}, got {len(dev.vis_pins)}")
    # Sort left-to-right, then top-to-bottom for clean deterministic ordering
    ordered = sorted(dev.vis_pins, key=lambda p: (p["rel_grid"][0], -p["rel_grid"][1]))
    return ordered[0]["slot"], ordered[1]["slot"]


def _map_led_slots(dev: ResolvedDevice) -> tuple[int, int]:
    """Return (anode_slot, cathode_slot)."""
    vis = dev.vis_pins
    if len(vis) < 2:
        raise RuntimeError(f"Expected 2 visible pins on LED {dev.entry.name}")
    anode = next((p["slot"] for p in vis if p["name"].upper() in ("A", "ANODE", "1", "+")), None)
    cath = next((p["slot"] for p in vis if p["name"].upper() in ("K", "C", "CATHODE", "2", "-")), None)
    if anode is not None and cath is not None and anode != cath:
        return anode, cath
    # Fallback: left/top = anode, right/bottom = cathode
    ordered = sorted(vis, key=lambda p: (p["rel_grid"][0], -p["rel_grid"][1]))
    return ordered[0]["slot"], ordered[1]["slot"]


def _map_7seg_slots(dev: ResolvedDevice) -> tuple[int, dict[str, int]]:
    """Return (common_anode_slot, {'A': slot, ..., 'G': slot})."""
    vis = dev.vis_pins
    if len(vis) < 8:
        raise RuntimeError(
            f"Expected 8 visible pins on 7-seg {dev.entry.name}, got {len(vis)}: "
            f"{[(p['name'], p['number']) for p in vis]}"
        )
    # 1. Identify Common Anode pin
    com_slot = None
    for p in vis:
        nm = p["name"].upper()
        if any(tok in nm for tok in ("COM", "CA", "ANODE", "VCC", "COMMON")):
            com_slot = p["slot"]
            break
    if com_slot is None:
        # Check unique vertical pin (up or down)
        vert = [p for p in vis if p["out"][1] != 0 and p["out"][0] == 0]
        if len(vert) == 1:
            com_slot = vert[0]["slot"]
    if com_slot is None:
        # Last pin if 8 pins and others look like A..G
        rem = [p for p in vis if p["name"].upper().strip("~") not in SEG_LETTERS]
        if len(rem) == 1:
            com_slot = rem[0]["slot"]
    if com_slot is None:
        # Fallback: bottom/rightmost pin
        com_slot = sorted(vis, key=lambda p: (p["rel_grid"][1], -p["rel_grid"][0]))[0]["slot"]

    seg_pins = [p for p in vis if p["slot"] != com_slot]
    seg_map: dict[str, int] = {}
    for letter in SEG_LETTERS:
        hits = [
            p["slot"] for p in seg_pins
            if p["name"].upper().strip("~$") in (letter, f"Q{letter}", f"SEG{letter}", f"S{letter}")
        ]
        if len(hits) == 1:
            seg_map[letter] = hits[0]
    if len(seg_map) != 7:
        # Sort remaining 7 pins top-to-bottom (-y) as A..G (skipping DP if 9-pin display)
        seg_sorted = sorted(seg_pins, key=lambda p: (-p["rel_grid"][1], p["rel_grid"][0]))
        if len(seg_sorted) > 7:
            seg_sorted = [p for p in seg_sorted if "DP" not in p["name"].upper()][:7]
        seg_map = {SEG_LETTERS[i]: seg_sorted[i]["slot"] for i in range(7)}
    return com_slot, seg_map


def _map_connector_slots(dev: ResolvedDevice, expected_pins: int) -> dict[int, int]:
    """Return {1-based header pin number: slot}."""
    vis = dev.vis_pins
    out: dict[int, int] = {}
    for i in range(1, expected_pins + 1):
        hits = [p["slot"] for p in vis if p["number"].strip() == str(i) or p["name"].strip() == str(i)]
        if len(hits) == 1:
            out[i] = hits[0]
    if len(out) != expected_pins:
        ordered = sorted(vis, key=lambda p: (-p["rel_grid"][1], p["rel_grid"][0]))
        out = {i + 1: ordered[i]["slot"] for i in range(min(expected_pins, len(ordered)))}
    return out


# ---------------------------------------------------------------------------
# Logical part builders per build profile
# ---------------------------------------------------------------------------

def _add_ic_parts(
    parts: list[PlacedPart],
    design: dict[str, Any],
    cache: DeviceCache,
    phases: set[str] | None = None,
    sheets: set[int] | None = None,
    net_alias: dict[str, str] | None = None,
    zone_fn=None,
) -> list[dict[str, Any]]:
    included: list[dict[str, Any]] = []
    for ic in design["ics"]:
        if phases is not None and ic["phase"] not in phases:
            continue
        if sheets is not None and ic["sheet"] not in sheets:
            continue
        included.append(ic)
        dev = cache.resolve_ic(ic["part"])
        is_multi, elem_maps = _build_ic_element_maps(ic["part"], dev, ic)
        zone = zone_fn(ic) if zone_fn else f"S{ic['sheet']}"
        for suffix, dip_to_slot in elem_maps:
            ref = f"{ic['ref']}:{suffix}" if is_multi else ic["ref"]
            slot_nets: dict[int, str] = {}
            slot_roles: dict[int, str] = {}
            for dip_pin, slot in dip_to_slot.items():
                pinfo = ic["pins"].get(str(dip_pin))
                if not pinfo:
                    continue
                net = pinfo["net"]
                if not net or net == "NC":
                    continue
                if net_alias and net in net_alias:
                    net = net_alias[net]
                slot_nets[slot] = net
                slot_roles[slot] = pinfo["role"]
            val = ic["part"]
            parts.append(PlacedPart(
                ref=ref,
                dev_key=dev.key,
                value=val,
                zone=zone,
                subblock=ic["block"],
                slot_nets=slot_nets,
                slot_roles=slot_roles,
            ))
    return included


def _add_keypad_and_displays(
    parts: list[PlacedPart],
    common: dict[str, ResolvedDevice],
    zone_keypad: str = "UI_KEYS",
    zone_disp: str = "UI_DISP",
    pcb_mode: bool = False,
    cache: DeviceCache | None = None,
) -> None:
    btn_dev = common["BUTTON"]
    res_dev = common["RES"]
    seg_dev = common["7SEG_CA"]
    b0, b1 = _map_two_pin_slots(btn_dev)
    r0, r1 = _map_two_pin_slots(res_dev)
    com_slot, seg_slots = _map_7seg_slots(seg_dev)

    # In PCB mode, replace non-packaged simulation BUTTON / 7SEG-COM-ANODE with
    # real footprinted SIL pin headers (CONN-SIL2 / CONN-SIL8) for external panel wiring.
    sw_dev = btn_dev
    sw0, sw1 = b0, b1
    disp_dev = seg_dev
    disp_com, disp_segs = com_slot, seg_slots
    if pcb_mode:
        if cache is None:
            raise ValueError("cache is required when pcb_mode=True")
        c2, _ = cache.resolve_connector(2)
        c8, _ = cache.resolve_connector(8)
        if c2 is None or c8 is None:
            raise RuntimeError("Missing CONN-SIL2 or CONN-SIL8 in installed Proteus libraries")
        sw_dev = c2
        cm2 = _map_connector_slots(c2, 2)
        sw0, sw1 = cm2[1], cm2[2]
        disp_dev = c8
        cm8 = _map_connector_slots(c8, 8)
        disp_segs = {SEG_LETTERS[i]: cm8[i + 1] for i in range(7)}
        disp_com = cm8[8]

    # 16 pushbuttons (GND -- SW -- K*_N -- 10k -- VCC)
    for key_id, net, label in KEYPAD_SPECS:
        parts.append(PlacedPart(
            ref=f"SW_{key_id}", dev_key=sw_dev.key, value=label,
            zone=zone_keypad, subblock="Keypad Buttons",
            slot_nets={sw0: "GND", sw1: net}, slot_roles={sw0: "PWR", sw1: "OUT"},
        ))
        parts.append(PlacedPart(
            ref=f"R_PU_{key_id}", dev_key=res_dev.key, value="10k",
            zone=zone_keypad, subblock="Keypad Pull-ups",
            slot_nets={r0: net, r1: "VCC"}, slot_roles={r0: "PASSIVE", r1: "PWR"},
        ))

    # 2x 2.2k pull-ups on 74LS47 ~BI/~RBO (manual requires pull-up, never direct VCC!)
    for suffix, net in (("L", "BI_RBO_L"), ("H", "BI_RBO_H")):
        parts.append(PlacedPart(
            ref=f"R_BI_{suffix}", dev_key=res_dev.key, value="2.2k",
            zone=zone_disp, subblock="74LS47 BI/RBO Pull-ups",
            slot_nets={r0: net, r1: "VCC"}, slot_roles={r0: "PASSIVE", r1: "PWR"},
        ))

    # 2x 7SEG-COM-ANODE (DS1=Tens, DS2=Units) + 14x 330 ohm segment resistors
    for ds_ref, ds_val, seg_prefix, int_prefix in (
        ("DS1", "TENS", "SEG_H_", "DS1_"),
        ("DS2", "UNITS", "SEG_L_", "DS2_"),
    ):
        d_nets = {disp_com: "VCC"}
        d_roles = {disp_com: "PWR"}
        for letter in SEG_LETTERS:
            d_nets[disp_segs[letter]] = f"{int_prefix}{letter}"
            d_roles[disp_segs[letter]] = "IN"
            r_prefix = "R_SH_" if ds_ref == "DS1" else "R_SL_"
            parts.append(PlacedPart(
                ref=f"{r_prefix}{letter}", dev_key=res_dev.key, value="330",
                zone=zone_disp, subblock=f"{ds_ref} Segment Resistors",
                slot_nets={r0: f"{seg_prefix}{letter}", r1: f"{int_prefix}{letter}"},
                slot_roles={r0: "PASSIVE", r1: "PASSIVE"},
            ))
        parts.append(PlacedPart(
            ref=ds_ref, dev_key=disp_dev.key, value=ds_val,
            zone=zone_disp, subblock="7-Segment Displays",
            slot_nets=d_nets, slot_roles=d_roles,
        ))


def _add_logicstate(
    parts: list[PlacedPart],
    common: dict[str, ResolvedDevice],
    ref: str,
    net: str,
    zone: str,
    subblock: str = "LogicState Inputs",
    value: str = "",
) -> None:
    dev = common["LOGICSTATE"]
    slot = dev.vis_pins[0]["slot"]
    parts.append(PlacedPart(
        ref=ref, dev_key=dev.key, value=value or net,
        zone=zone, subblock=subblock,
        slot_nets={slot: net}, slot_roles={slot: "OUT"},
    ))


def _add_logicprobe(
    parts: list[PlacedPart],
    common: dict[str, ResolvedDevice],
    ref: str,
    net: str,
    zone: str,
    subblock: str = "LogicProbe Outputs",
    value: str = "",
) -> None:
    dev = common["LOGICPROBE"]
    slot = dev.vis_pins[0]["slot"]
    parts.append(PlacedPart(
        ref=ref, dev_key=dev.key, value=value or net,
        zone=zone, subblock=subblock,
        slot_nets={slot: net}, slot_roles={slot: "IN"},
    ))


def _add_555_rc_and_leds(
    parts: list[PlacedPart],
    common: dict[str, ResolvedDevice],
    zone_clk: str = "CLK_RC",
    zone_led: str = "UI_LEDS",
    include_rc: bool = True,
    pcb_mode: bool = False,
    cache: DeviceCache | None = None,
) -> None:
    res_dev = common["RES"]
    cap_dev = common["CAP"]
    r0, r1 = _map_two_pin_slots(res_dev)
    c0, c1 = _map_two_pin_slots(cap_dev)

    c2_dev = None
    c2_slots = None
    if pcb_mode:
        if cache is None:
            raise ValueError("cache is required when pcb_mode=True")
        c2_dev, _ = cache.resolve_connector(2)
        if c2_dev is None:
            raise RuntimeError("Missing CONN-SIL2 in installed Proteus libraries")
        cm2 = _map_connector_slots(c2_dev, 2)
        c2_slots = (cm2[1], cm2[2])

    # NE555 astable RC network (~1.5 Hz comfortable interactive simulation clock)
    if include_rc:
        parts.append(PlacedPart(
            ref="R_555_1", dev_key=res_dev.key, value="1k",
            zone=zone_clk, subblock="NE555 RC Timing",
            slot_nets={r0: "VCC", r1: "CLK_DISCH"}, slot_roles={r0: "PWR", r1: "PASSIVE"},
        ))
        parts.append(PlacedPart(
            ref="R_555_2", dev_key=res_dev.key, value="47k",
            zone=zone_clk, subblock="NE555 RC Timing",
            slot_nets={r0: "CLK_DISCH", r1: "CLK_TIMING"}, slot_roles={r0: "PASSIVE", r1: "PASSIVE"},
        ))
        parts.append(PlacedPart(
            ref="C_555_T", dev_key=cap_dev.key, value="10uF",
            zone=zone_clk, subblock="NE555 RC Timing",
            slot_nets={c0: "CLK_TIMING", c1: "GND"}, slot_roles={c0: "PASSIVE", c1: "PWR"},
        ))
        parts.append(PlacedPart(
            ref="C_555_C", dev_key=cap_dev.key, value="10nF",
            zone=zone_clk, subblock="NE555 RC Timing",
            slot_nets={c0: "CLK_CTRL", c1: "GND"}, slot_roles={c0: "PASSIVE", c1: "PWR"},
        ))

    # 14 active-LOW common-anode LEDs + 330 ohm series resistors
    for led_ref, color, net, label in LED_SPECS:
        int_net = f"AN_{led_ref}"
        parts.append(PlacedPart(
            ref=f"R_{led_ref}", dev_key=res_dev.key, value="330",
            zone=zone_led, subblock="LED Resistors",
            slot_nets={r0: "VCC", r1: int_net}, slot_roles={r0: "PWR", r1: "PASSIVE"},
        ))
        if pcb_mode and c2_dev is not None and c2_slots is not None:
            a_slot, k_slot = c2_slots
            parts.append(PlacedPart(
                ref=led_ref, dev_key=c2_dev.key, value=label,
                zone=zone_led, subblock="Status & Op LEDs (2-pin Headers)",
                slot_nets={a_slot: int_net, k_slot: net}, slot_roles={a_slot: "IN", k_slot: "IN"},
            ))
        else:
            led_dev = common[f"LED_{color}"]
            a_slot, k_slot = _map_led_slots(led_dev)
            parts.append(PlacedPart(
                ref=led_ref, dev_key=led_dev.key, value=label,
                zone=zone_led, subblock="Status & Op LEDs",
                slot_nets={a_slot: int_net, k_slot: net}, slot_roles={a_slot: "IN", k_slot: "IN"},
            ))


def _add_decoupling_caps(
    parts: list[PlacedPart],
    common: dict[str, ResolvedDevice],
    count: int,
    zone: str = "DECOUPLING",
) -> None:
    cap_dev = common["CAP"]
    c0, c1 = _map_two_pin_slots(cap_dev)
    for i in range(1, count + 1):
        parts.append(PlacedPart(
            ref=f"C{i}", dev_key=cap_dev.key, value="100n",
            zone=zone, subblock="IC Decoupling Caps (1 per IC)",
            slot_nets={c0: "VCC", c1: "GND"}, slot_roles={c0: "PWR", c1: "PWR"},
        ))


def _add_pcb_headers(
    parts: list[PlacedPart],
    design: dict[str, Any],
    cache: DeviceCache,
    header_refs: list[str],
    zone: str = "HEADERS",
) -> None:
    by_ref = {h["ref"]: h for h in design["headers"]}
    for href in header_refs:
        h = by_ref[href]
        pins_list = h["pins"]
        n = len(pins_list)
        dev, chunk = cache.resolve_connector(n)
        if dev is not None:
            cmap = _map_connector_slots(dev, n)
            s_nets = {cmap[p["pin"]]: p["net"] for p in pins_list if p["net"] and p["net"] != "NC"}
            s_roles = {cmap[p["pin"]]: "PASSIVE" for p in pins_list if p["net"] and p["net"] != "NC"}
            parts.append(PlacedPart(
                ref=href, dev_key=dev.key, value=href,
                zone=zone, subblock="Inter-Board Headers",
                slot_nets=s_nets, slot_roles=s_roles,
            ))
        else:
            # Cleanly split larger header into smaller available CONN-SIL chunks via exact-sum search
            avail_sizes = [
                cand_n for cand_n in (12, 10, 8, 6, 5, 4, 3, 2, 1)
                if cand_n < n and cache.resolve_connector(cand_n)[0] is not None
            ]

            def _find_split(target: int) -> list[int] | None:
                memo: dict[int, list[int] | None] = {0: []}
                def _dfs(rem: int) -> list[int] | None:
                    if rem in memo:
                        return memo[rem]
                    best: list[int] | None = None
                    for sz in avail_sizes:
                        if sz <= rem:
                            sub = _dfs(rem - sz)
                            if sub is not None:
                                cand = [sz] + sub
                                if best is None or len(cand) < len(best):
                                    best = cand
                    memo[rem] = best
                    return best
                return _dfs(target)

            chunks = _find_split(n)
            if not chunks:
                raise RuntimeError(
                    f"Could not find CONN-SIL/TBLOCK/HEADER combination for {href} ({n} pins); "
                    f"available sizes < {n}: {avail_sizes}"
                )
            pos = 0
            for ci, csize in enumerate(chunks, 1):
                cdev, _ = cache.resolve_connector(csize)
                assert cdev is not None
                cmap = _map_connector_slots(cdev, csize)
                slice_pins = pins_list[pos : pos + csize]
                pos += csize
                s_nets = {cmap[i + 1]: p["net"] for i, p in enumerate(slice_pins) if p["net"] and p["net"] != "NC"}
                s_roles = {cmap[i + 1]: "PASSIVE" for i, p in enumerate(slice_pins) if p["net"] and p["net"] != "NC"}
                sub_ref = f"{href}_{ci}" if len(chunks) > 1 else href
                parts.append(PlacedPart(
                    ref=sub_ref, dev_key=cdev.key, value=sub_ref,
                    zone=zone, subblock="Inter-Board Headers",
                    slot_nets=s_nets, slot_roles=s_roles,
                ))


# ---------------------------------------------------------------------------
# Pre-placement net fanout audit
# ---------------------------------------------------------------------------

def _audit_and_prune_single_use_nets(parts: list[PlacedPart], strict_inputs: bool = True) -> list[str]:
    """Ensure zero single-use terminal names and zero floating inputs.

    Output / bidirectional pins whose net has fanout == 1 (e.g. spare gate
    outputs, A_EQ_B, DIV_D0_0..3) are safely left unconnected.
    Single-pin input nets raise RuntimeError if strict_inputs is True.
    """
    counts: Counter[str] = Counter()
    for p in parts:
        for net in p.slot_nets.values():
            if net and net not in ("VCC", "GND", "NC"):
                counts[net] += 1

    single_inputs: list[str] = []
    pruned_outputs: list[str] = []
    for p in parts:
        to_drop = []
        for slot, net in p.slot_nets.items():
            if not net or net in ("VCC", "GND", "NC"):
                continue
            if counts[net] == 1:
                role = p.slot_roles.get(slot, "IN")
                if role in ("OUT", "BIDIR"):
                    to_drop.append(slot)
                    pruned_outputs.append(f"{p.ref}.slot{slot}:{net}")
                elif role == "IN":
                    single_inputs.append(f"{p.ref}.slot{slot}:{net}")
                else:
                    single_inputs.append(f"{p.ref}.slot{slot}:{net}({role})")
        for slot in to_drop:
            del p.slot_nets[slot]

    if single_inputs and strict_inputs:
        raise RuntimeError(
            "Found undriven / single-use input net(s) (would leave floating pins): "
            + ", ".join(single_inputs[:25])
            + (f" ... (+{len(single_inputs) - 25} more)" if len(single_inputs) > 25 else "")
        )
    return pruned_outputs


# ---------------------------------------------------------------------------
# Exact bounding-box zone packer & in-memory DSN assembler
# ---------------------------------------------------------------------------

def _compute_part_cell(p: PlacedPart, dev: ResolvedDevice) -> tuple[int, int, int, int]:
    """Return (cell_w, cell_h, origin_off_x, origin_off_y) in integer grid units.

    (origin_off_x, origin_off_y) is added to cell's (left, bottom) to get origin.
    """
    vis = dev.vis_pins
    xs = [q["rel_grid"][0] for q in vis]
    ys = [q["rel_grid"][1] for q in vis]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    conn_pins = [dev.pin_by_slot[s] for s in p.slot_nets if s in dev.pin_by_slot]
    has_left = any(q["out"][0] < 0 for q in conn_pins)
    has_right = any(q["out"][0] > 0 for q in conn_pins)
    has_up = any(q["out"][1] > 0 for q in conn_pins)
    has_down = any(q["out"][1] < 0 for q in conn_pins)

    pad_l = 12 if has_left else 4
    pad_r = 12 if has_right else 4
    pad_t = 9 if has_up else 5
    pad_b = 9 if has_down else 5

    # Keep modest cell size for tiny parts (resistors/caps/logicstate) with short net names
    max_name_len = max((len(n) for n in p.slot_nets.values() if n not in ("VCC", "GND")), default=0)
    extra_lr = max(0, min(6, (max_name_len - 8) // 2))
    if has_left:
        pad_l += extra_lr
    if has_right:
        pad_r += extra_lr

    # Tighter horizontal clearance for 2-pin passives/buttons/probes
    if len(vis) <= 2 and dev.key in ("RES", "CAP", "BUTTON", "LOGICSTATE", "LOGICPROBE",
                                    "LED_RED", "LED_GREEN", "LED_YELLOW", "LED_BLUE"):
        pad_l = 10 if has_left else 3
        pad_r = 10 if has_right else 3
        pad_t = 6 if has_up else 3
        pad_b = 6 if has_down else 3

    cell_w = int(round((max_x - min_x) + pad_l + pad_r))
    cell_h = int(round((max_y - min_y) + pad_t + pad_b))
    # Ensure cell_w and cell_h are integers >= 10, 6
    cell_w = max(cell_w, 12)
    cell_h = max(cell_h, 8)
    off_x = int(round(pad_l - min_x))
    off_y = int(round(pad_b - min_y))
    return cell_w, cell_h, off_x, off_y


def _layout_zone_grid(
    zone_parts: list[PlacedPart],
    cache: DeviceCache,
    max_zone_width: int = 160,
    gap_x: int = 3,
    gap_y: int = 3,
) -> tuple[int, int]:
    """Place parts inside a zone (local coords, origin top-left at (0,0), y downward then flipped)."""
    # Group by subblock preserving insertion order
    order: list[str] = []
    groups: dict[str, list[PlacedPart]] = {}
    for p in zone_parts:
        dev = cache.by_key[p.dev_key]
        cw, ch, ox, oy = _compute_part_cell(p, dev)
        p.width_grid, p.height_grid = cw, ch
        p.origin_off_x, p.origin_off_y = ox, oy
        if p.subblock not in groups:
            order.append(p.subblock)
            groups[p.subblock] = []
        groups[p.subblock].append(p)

    # Pack row by row inside zone
    cur_y = 0
    zone_w = 0
    for sb in order:
        row_x = 0
        row_h = 0
        for p in groups[sb]:
            if row_x > 0 and row_x + p.width_grid > max_zone_width:
                cur_y += row_h + gap_y
                row_x = 0
                row_h = 0
            p.x_grid = row_x
            p.y_grid = cur_y  # top edge (will convert to Proteus +y up later)
            row_x += p.width_grid + gap_x
            row_h = max(row_h, p.height_grid)
            zone_w = max(zone_w, row_x - gap_x)
        cur_y += row_h + gap_y + 2
    zone_h = max(cur_y - gap_y, 0)
    return zone_w, zone_h


def _arrange_zones(
    parts: list[PlacedPart],
    cache: DeviceCache,
    zone_rows: list[list[str]],
    zone_max_widths: dict[str, int] | None = None,
    zone_gap_x: int = 12,
    zone_gap_y: int = 12,
) -> tuple[int, int]:
    """Arrange named zones in structured rows and center the whole layout around (0, 0)."""
    by_zone: dict[str, list[PlacedPart]] = {}
    for p in parts:
        by_zone.setdefault(p.zone, []).append(p)

    # Append any zone not explicitly listed in zone_rows
    listed = {z for row in zone_rows for z in row}
    extras = [z for z in by_zone if z not in listed]
    rows = [list(r) for r in zone_rows]
    if extras:
        rows.append(extras)

    row_info: list[tuple[int, int, list[tuple[str, int, int]]]] = []
    total_w = 0
    total_h = 0
    for row in rows:
        rw = 0
        rh = 0
        items: list[tuple[str, int, int]] = []
        for z in row:
            zparts = by_zone.get(z, [])
            if not zparts:
                continue
            mw = (zone_max_widths or {}).get(z, 150)
            zw, zh = _layout_zone_grid(zparts, cache, max_zone_width=mw)
            items.append((z, zw, zh))
            rw += zw + zone_gap_x
            rh = max(rh, zh)
        if not items:
            continue
        rw -= zone_gap_x
        row_info.append((rw, rh, items))
        total_w = max(total_w, rw)
        total_h += rh + zone_gap_y
    if row_info:
        total_h -= zone_gap_y

    # Shift everything to Proteus coords (center at 0,0, +y upward)
    top_y = total_h // 2
    cur_top = top_y
    for rw, rh, items in row_info:
        cur_left = -total_w // 2
        for z, zw, zh in items:
            for p in by_zone[z]:
                cell_left = cur_left + p.x_grid
                cell_top = cur_top - p.y_grid
                cell_bottom = cell_top - p.height_grid
                p.x_grid = cell_left + p.origin_off_x
                p.y_grid = cell_bottom + p.origin_off_y
            cur_left += zw + zone_gap_x
        cur_top -= rh + zone_gap_y

    # Make sheet size comfortable & even
    sheet_w = max(120, total_w + 30)
    sheet_h = max(90, total_h + 30)
    if sheet_w % 2:
        sheet_w += 1
    if sheet_h % 2:
        sheet_h += 1
    return sheet_w, sheet_h


def _make_component_obj(
    ident: int,
    p: PlacedPart,
    dev: ResolvedDevice,
) -> dict[str, Any]:
    origin = [p.x_grid * GRID, p.y_grid * GRID]
    tf = struct.pack("<hH", _ROTATIONS[p.rotation], _MIRRORS[p.mirror])
    meta = dev.meta
    props_text = meta["props_text"]
    if p.properties:
        for k, v in p.properties.items():
            ks, vs = str(k).strip(), str(v)
            pat = re.compile(r"\{" + re.escape(ks) + r"=[^}]*\}")
            entry = f"{{{ks}={vs}}}"
            if pat.search(props_text):
                props_text = pat.sub(lambda m: entry, props_text, count=1)
            else:
                props_text = props_text.rstrip("\n") + ("\n" if props_text.strip() else "") + entry + "\n"
    props_bytes = props_text.encode("latin-1")
    kind = 8 if meta["is_active"] else 0
    pin_hdr = bytes.fromhex("000000000000000000")

    # Compute neat label positions clear of visible pins
    vis = dev.vis_pins
    xs = [origin[0] + round(q["rel_grid"][0] * GRID) for q in vis]
    ys = [origin[1] + round(q["rel_grid"][1] * GRID) for q in vis]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    h_off = GRID * 15 // 100
    lx = min_x + GRID
    lbl_ref = {"text": p.ref, "xy": [lx, max_y + GRID + h_off], "transform": bytes(6), "style": STYLE_ID}
    lbl_val = {"text": p.value, "xy": [lx, min_y - GRID - h_off], "transform": bytes.fromhex("000002000000"), "style": STYLE_VAL}
    lbl_sub = {"text": dev.entry.name, "xy": [lx, min_y - 2 * GRID - h_off], "transform": bytes.fromhex("000002000000"), "style": STYLE_SUB}
    lbl_prp = {"text": "", "xy": [lx, min_y - 2 * GRID - h_off], "transform": bytes.fromhex("000000000400"), "style": STYLE_PRP}

    return {
        "type": "component",
        "start": None,
        "kind": kind,
        "labels": [lbl_ref, lbl_val, lbl_sub, lbl_prp],
        "props_n": len(props_bytes),
        "props": props_bytes,
        "props_inline": False,
        "device": dev.entry.name,
        "origin": origin,
        "transform": tf,
        "identity": ident,
        "pin_header": pin_hdr,
        "pointers": [0] * meta["pin_count"],
    }


def _make_terminal_and_wire(
    key: int,
    pin_xy: list[int],
    pin_out: tuple[int, int],
    net: str,
    distance_grid: int = 2,
) -> tuple[dict[str, Any], dict[str, Any]]:
    nu = net.upper()
    if nu == "GND":
        kind = "$TERGROUND"
        facing = None
        text = ""
    elif nu in ("VCC", "POWER", "VDD"):
        kind = "$TERPOWER"
        facing = None
        text = ""
    else:
        kind = "$TERDEFAULT"
        facing = {(-1, 0): "left", (1, 0): "right", (0, 1): "up", (0, -1): "down"}[pin_out]
        text = net

    transform_hex, conn, label_off, label_tf_hex = sch._TERMINALS[(kind, facing)]
    t_xy = [
        pin_xy[0] + distance_grid * GRID * pin_out[0],
        pin_xy[1] + distance_grid * GRID * pin_out[1],
    ]
    t_origin = [t_xy[0] - conn[0], t_xy[1] - conn[1]]
    label_xy = [t_origin[0] + label_off[0], t_origin[1] + label_off[1]]
    label = {
        "text": text,
        "xy": label_xy,
        "transform": bytes.fromhex(label_tf_hex),
        "style": sch._TERMINAL_LABEL_STYLE,
    }
    term = {
        "type": "terminal",
        "origin": t_origin,
        "transform": bytes.fromhex(transform_hex),
        "device": kind,
        "attributes": bytes.fromhex(sch._ATTRIBUTES[kind]),
        "label": label,
        "pointers": [key],
    }
    # Component always precedes terminal in sheet.objects -> pin_xy is points[0]
    wire = {
        "type": "wire",
        "start": key,
        "flags": 0,
        "style": sch._WIRE_STYLE[0],
        "labels": [],
        "points": [pin_xy, t_xy],
    }
    return term, wire


def _assemble_pdsprj(
    dest: Path,
    parts: list[PlacedPart],
    cache: DeviceCache,
    zone_rows: list[list[str]],
    zone_max_widths: dict[str, int] | None = None,
    strict: bool = True,
    title: str = "EEE 4308 8-bit Calculator",
) -> dict[str, Any]:
    # 1. Check duplicate refs
    refs = [p.ref.upper() for p in parts]
    dups = [r for r, c in Counter(refs).items() if c > 1]
    if dups:
        raise RuntimeError(f"Duplicate component references in build: {dups}")

    # 2. Prune single-use outputs, reject floating inputs
    pruned_outputs = _audit_and_prune_single_use_nets(parts, strict_inputs=True)

    # 3. Layout zones & compute required sheet size
    sheet_w, sheet_h = _arrange_zones(parts, cache, zone_rows, zone_max_widths=zone_max_widths)

    # 4. Copy blank template & prepare ROOT.DSN in memory
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="proteus-auto-", dir=dest.parent) as td:
        tmp_path = Path(td) / dest.name
        shutil.copyfile(env.BLANK_TEMPLATE, tmp_path)
        files = pdsprj.entries(tmp_path)
        raw_dsn = files["ROOT.DSN"]

        # Resize sheet frame to fit all zones with generous margin
        raw_dsn = resize_dsn_sheet(raw_dsn, sheet_w, sheet_h)

        # Bulk-embed all unique devices used by this schematic
        used_keys = sorted({p.dev_key for p in parts})
        embed_list = [
            (cache.by_key[k].entry.name, cache.by_key[k].entry.timestamp, cache.by_key[k].blob)
            for k in used_keys
        ]
        raw_dsn = embed_devices_bulk(raw_dsn, embed_list)

        # Parse clean sheet and populate all components, wires, and terminals in memory
        sheet = dsn.parse(raw_dsn)
        next_key = 0x7F000000
        ident = 1
        terminal_count = 0
        for p in parts:
            dev = cache.by_key[p.dev_key]
            comp = _make_component_obj(ident, p, dev)
            ident += 1
            sheet.objects.append(comp)
            for slot, net in sorted(p.slot_nets.items()):
                pinfo = dev.pin_by_slot[slot]
                if pinfo["hidden"]:
                    continue
                pin_xy = [
                    comp["origin"][0] + round(pinfo["rel_grid"][0] * GRID),
                    comp["origin"][1] + round(pinfo["rel_grid"][1] * GRID),
                ]
                pin_out = (int(pinfo["out"][0]), int(pinfo["out"][1]))
                key = next_key
                next_key += 1
                dist = 2
                term, wire = _make_terminal_and_wire(key, pin_xy, pin_out, net, distance_grid=dist)
                comp["pointers"][slot] = key
                sheet.objects.append(term)
                sheet.objects.append(wire)
                terminal_count += 1

        sheet.reschedule()
        out_dsn = sheet.build()
        dsn.parse(out_dsn)

        # Set power rails VCC=5V, GND=0V & reset ROOT.CDB to EMPTY_CDB (auto-rebuilt by Proteus)
        rails_payload = (
            "{*RAILS}\n{VCC=5,POWER}\n{GND=0,POWER}\n{*BINDINGS}\n"
        ).encode("ascii")
        proj_xml = files.get("PROJECT.XML", b"").decode("utf-8", "replace")
        if "PROJECT" in proj_xml and "TITLE=" not in proj_xml:
            proj_xml = proj_xml.replace(
                "<PROJECT>", f'<PROJECT TITLE="{html.escape(title, quote=True)}">', 1
            )

        files["ROOT.DSN"] = out_dsn
        files["ROOT.CDB"] = cdb.EMPTY_CDB
        files["SCRIPTS/PWRRAILS.DAT"] = rails_payload
        if proj_xml:
            files["PROJECT.XML"] = proj_xml.encode("utf-8")
        pdsprj.write(tmp_path, files)

        # Proteus 8.6-8.17 normalization + verification + optional .MDF extraction
        fix_info = fix86.fix_pdsprj(tmp_path)
        ver_info = fix86.verify_pdsprj(tmp_path, strict=strict)
        extra_models = fix86.extract_models(tmp_path, dest.parent)
        for mod_name, data in extra_models.items():
            target_mod = dest.parent / mod_name
            if not target_mod.exists():
                target_mod.write_bytes(data)

        shutil.move(str(tmp_path), str(dest))

    return {
        "project": str(dest),
        "sheet_grid": [sheet_w, sheet_h],
        "components": len(parts),
        "terminals": terminal_count,
        "unique_devices": len(used_keys),
        "pruned_unused_outputs": len(pruned_outputs),
        "fix86": fix_info,
        "verify": {
            "ok": ver_info["ok"],
            "wires": ver_info["wires"],
            "parts": ver_info["parts"],
            "single_use_names": len(ver_info["checks"].get("single_use_names", [])),
            "outside_sheet_border": len(ver_info["checks"].get("outside_sheet_border", [])),
            "pin_table_unreadable": len(ver_info["checks"].get("pin_table_unreadable", [])),
        },
    }


# ---------------------------------------------------------------------------
# Profile builders
# ---------------------------------------------------------------------------

def build_phase_a_sim(design: dict[str, Any], cache: DeviceCache, out_dir: Path, strict: bool = True) -> dict[str, Any]:
    common = cache.resolve_common()
    parts: list[PlacedPart] = []

    # Loopback C0..C7 -> R0..R7 so Phase A 7-seg displays show live calculation output when ST1,ST0 = 11 (Result C)!
    alias = {f"C{i}": f"R{i}" for i in range(8)}
    _add_ic_parts(
        parts, design, cache,
        phases={"A"},
        net_alias=alias,
        zone_fn=lambda ic: f"SH{ic['sheet']}",
    )
    _add_keypad_and_displays(parts, common, zone_keypad="UI_KEYS", zone_disp="UI_DISP")

    # 20 LOGICSTATE switches: A7..A0, B7..B0, OP1..OP0, ST1..ST0
    for i in range(7, -1, -1):
        _add_logicstate(parts, common, f"LS_A{i}", f"A{i}", "TB_IN", "Operand A (A7..A0)", f"A{i}")
    for i in range(7, -1, -1):
        _add_logicstate(parts, common, f"LS_B{i}", f"B{i}", "TB_IN", "Operand B (B7..B0)", f"B{i}")
    for net in ("OP1", "OP0", "ST1", "ST0"):
        _add_logicstate(parts, common, f"LS_{net}", net, "TB_IN", "Op & State Select", net)

    # LOGICPROBE outputs: R7..R0, C_ADD_TENS, A_LT_B, BCD3..0, K0_N, K_ADD_N..K_CLR_N
    for i in range(7, -1, -1):
        _add_logicprobe(parts, common, f"LP_R{i}", f"R{i}", "TB_OUT", "Result Bus (R7..R0)", f"R{i}")
    _add_logicprobe(parts, common, "LP_CARRY", "C_ADD_TENS", "TB_OUT", "Raw Flags", "CARRY")
    _add_logicprobe(parts, common, "LP_ALTB", "A_LT_B", "TB_OUT", "Raw Flags", "A<B")
    for i in range(3, -1, -1):
        _add_logicprobe(parts, common, f"LP_BCD{i}", f"BCD{i}", "TB_OUT", "Encoder BCD Out", f"BCD{i}")
    for key_ref, net, lbl in (
        ("LP_K0N", "K0_N", "K0_N"), ("LP_ADDN", "K_ADD_N", "ADD_N"),
        ("LP_SUBN", "K_SUB_N", "SUB_N"), ("LP_MULN", "K_MUL_N", "MUL_N"),
        ("LP_EQN", "K_EQ_N", "EQ_N"), ("LP_CLRN", "K_CLR_N", "CLR_N"),
    ):
        _add_logicprobe(parts, common, key_ref, net, "TB_OUT", "Control Key Outputs", lbl)

    zone_rows = [
        ["UI_DISP", "TB_IN", "TB_OUT"],
        ["SH1", "UI_KEYS"],
        ["SH2", "SH3"],
    ]
    zone_widths = {
        "TB_IN": 115, "UI_DISP": 120, "TB_OUT": 115,
        "UI_KEYS": 165, "SH1": 155, "SH2": 180, "SH3": 190,
    }
    return _assemble_pdsprj(
        out_dir / "PhaseA_Simulation.pdsprj",
        parts, cache, zone_rows, zone_max_widths=zone_widths, strict=strict,
        title="8-Bit BCD Calculator - Phase A Simulation",
    )


def build_phase_a_keypad_sim(design: dict[str, Any], cache: DeviceCache, out_dir: Path, strict: bool = True) -> dict[str, Any]:
    """Copy of Phase A Simulation with ZERO DIP switches: uses the decimal keypad -> 74LS147 encoder
    + minimal Phase B input sequencer/registers + digital 5Hz clock so you type decimal
    step-by-step and watch BCD encoding & 7-seg decoding live."""
    common = cache.resolve_common()
    parts: list[PlacedPart] = []

    _add_ic_parts(
        parts, design, cache,
        phases={"A", "B"},
        net_alias=None,
        zone_fn=lambda ic: f"SH{ic['sheet']}",
    )
    # Drop analog NE555 to avoid PROSPICE Gmin convergence failure with digital 74LS ICs
    ne555_refs = {ic["ref"] for ic in design["ics"] if ic["part"] == "NE555"}
    parts[:] = [q for q in parts if q.ref not in ne555_refs]

    _add_keypad_and_displays(parts, common, zone_keypad="UI_KEYS", zone_disp="UI_DISP")

    # Digital sim clock (5 Hz -> snappy response, 0 SPICE convergence issues; 2-FF edge detector prevents double-entry)
    clk_dev = cache.resolve("CLOCK", ["CLOCK"], ("ACTIVE.LIB",))
    clk_slot = clk_dev.vis_pins[0]["slot"]
    parts.append(PlacedPart(
        ref="CK1", dev_key=clk_dev.key, value="5Hz", zone="TB_CLK", subblock="Digital Sim Clock (5Hz)",
        slot_nets={clk_slot: "CLK"}, slot_roles={clk_slot: "OUT"},
        properties={"CLOCK": "5Hz"},
    ))

    # Yellow clock indicator LED on CLK_LED_N (keeps U61:A pin 2 connected)
    res_dev = common["RES"]
    r0, r1 = _map_two_pin_slots(res_dev)
    led_dev = common["LED_YELLOW"]
    a_slot, k_slot = _map_led_slots(led_dev)
    parts.append(PlacedPart(
        ref="R_D_CLK", dev_key=res_dev.key, value="330",
        zone="TB_CLK", subblock="Clock LED",
        slot_nets={r0: "VCC", r1: "AN_D_CLK"}, slot_roles={r0: "PWR", r1: "PASSIVE"},
    ))
    parts.append(PlacedPart(
        ref="D_CLK", dev_key=led_dev.key, value="CLK",
        zone="TB_CLK", subblock="Clock LED",
        slot_nets={a_slot: "AN_D_CLK", k_slot: "CLK_LED_N"}, slot_roles={a_slot: "IN", k_slot: "IN"},
    ))

    # Live Encoder, State, Opcode, Carry/A<B, and Result Bus probes right next to the 7-seg display
    for i in range(3, -1, -1):
        _add_logicprobe(parts, common, f"LP_BCD{i}", f"BCD{i}", "TB_OUT", "Encoder BCD Out (74LS147)", f"BCD{i}")
    for ref, net in (("LP_ST1", "ST1"), ("LP_ST0", "ST0"), ("LP_OP1", "OP1"), ("LP_OP0", "OP0")):
        _add_logicprobe(parts, common, ref, net, "TB_OUT", "FSM State & Opcode", net)
    _add_logicprobe(parts, common, "LP_CARRY", "C_ADD_TENS", "TB_OUT", "Raw Flags", "CARRY")
    _add_logicprobe(parts, common, "LP_ALTB", "A_LT_B", "TB_OUT", "Raw Flags", "A<B")
    for i in range(7, -1, -1):
        _add_logicprobe(parts, common, f"LP_R{i}", f"R{i}", "TB_OUT", "Live ALU Result (R7..R0)", f"R{i}")
    _add_logicprobe(parts, common, "LP_CLK", "CLK", "TB_CLK", "Clock Probe", "CLK")

    zone_rows = [
        ["UI_DISP", "UI_KEYS", "TB_CLK", "TB_OUT"],
        ["SH1", "SH2"],
        ["SH3", "SH4"],
    ]
    zone_widths = {
        "UI_KEYS": 112, "UI_DISP": 115, "TB_OUT": 165, "TB_CLK": 65,
        "SH1": 240, "SH2": 265, "SH3": 270,
        "SH4": 265,
    }
    return _assemble_pdsprj(
        out_dir / "PhaseA_Simulation_Keypad_Copy.pdsprj",
        parts, cache, zone_rows, zone_max_widths=zone_widths, strict=strict,
        title="8-Bit BCD Calculator - Phase A Keypad Sequencer",
    )


def build_phase_a_pcb(design: dict[str, Any], cache: DeviceCache, out_dir: Path, strict: bool = True) -> dict[str, Any]:
    common = cache.resolve_common()
    parts: list[PlacedPart] = []

    included_ics = _add_ic_parts(
        parts, design, cache,
        phases={"A"},
        net_alias=None,  # Keep C0..C7 distinct from R0..R7 for real Phase B interface!
        zone_fn=lambda ic: f"SH{ic['sheet']}",
    )
    _add_keypad_and_displays(
        parts, common, zone_keypad="UI_KEYS", zone_disp="UI_DISP",
        pcb_mode=True, cache=cache,
    )
    _add_decoupling_caps(parts, common, len(included_ics), zone="DECOUPLING")
    _add_pcb_headers(
        parts, design, cache,
        ["J_A2B_CTRL", "J_OP_A", "J_OP_B", "J_REG_C", "J_CTRL_IN", "J_RES_OUT"],
        zone="HEADERS",
    )

    zone_rows = [
        ["UI_DISP", "UI_KEYS", "HEADERS"],
        ["SH1", "SH2"],
        ["SH3", "DECOUPLING"],
    ]
    zone_widths = {
        "UI_KEYS": 165, "UI_DISP": 120, "HEADERS": 120,
        "SH1": 145, "SH2": 175, "SH3": 190, "DECOUPLING": 280,
    }
    return _assemble_pdsprj(
        out_dir / "PhaseA_PCB_Ready.pdsprj",
        parts, cache, zone_rows, zone_max_widths=zone_widths, strict=strict,
        title="8-Bit BCD Calculator - Phase A PCB-Ready",
    )


def build_full_abc(design: dict[str, Any], cache: DeviceCache, out_dir: Path, strict: bool = True, use_555: bool = False) -> dict[str, Any]:
    common = cache.resolve_common()
    parts: list[PlacedPart] = []

    _add_ic_parts(
        parts, design, cache,
        phases={"A", "B", "C"},
        net_alias=None,
        zone_fn=lambda ic: f"SH{ic['sheet']}",
    )
    _add_keypad_and_displays(parts, common, zone_keypad="UI_KEYS", zone_disp="UI_DISP")
    if use_555:
        _add_555_rc_and_leds(parts, common, zone_clk="CLK_RC", zone_led="UI_LEDS")
    else:
        # Use digital CLOCK primitive (ACTIVE.LIB) at 2 Hz on CLK net to avoid SPICE Gmin convergence issues
        ne555_refs = {ic["ref"] for ic in design["ics"] if ic["part"] == "NE555"}
        parts[:] = [q for q in parts if q.ref not in ne555_refs]
        _add_555_rc_and_leds(parts, common, zone_clk="CLK_RC", zone_led="UI_LEDS", include_rc=False)
        clk_dev = cache.resolve("CLOCK", ["CLOCK"], ("ACTIVE.LIB",))
        clk_slot = clk_dev.vis_pins[0]["slot"]
        parts.append(PlacedPart(
            ref="CK1", dev_key=clk_dev.key, value="2Hz", zone="CLK_RC", subblock="Digital Sim Clock",
            slot_nets={clk_slot: "CLK"}, slot_roles={clk_slot: "OUT"},
            properties={"CLOCK": "2Hz"},
        ))

    # Live Encoder BCD Out (74LS147 + 74LS04) & diagnostic probes on key status buses (does not disturb any signal)
    for i in range(3, -1, -1):
        _add_logicprobe(parts, common, f"LP_BCD{i}", f"BCD{i}", "TB_MON", "Encoder BCD Out (74LS147)", f"BCD{i}")
    for ref, net in (("LP_CLK", "CLK"), ("LP_ST1", "ST1"), ("LP_ST0", "ST0"), ("LP_OP1", "OP1"), ("LP_OP0", "OP0")):
        _add_logicprobe(parts, common, ref, net, "TB_MON", "Diagnostic Probes", net)

    # Keep sheet compact (< 650x650 grid) so Proteus 8 Overview box and UI controls
    # stay well inside the ±32767 th viewport/overview coordinate range.
    zone_rows = [
        ["UI_DISP", "UI_KEYS", "UI_LEDS", "CLK_RC", "TB_MON"],
        ["SH1", "SH2", "SH3"],
        ["SH4", "SH5"],
    ]
    zone_widths = {
        "UI_KEYS": 112, "UI_DISP": 115, "UI_LEDS": 155,
        "TB_MON": 95, "CLK_RC": 50,
        "SH1": 240, "SH2": 265, "SH3": 270,
        "SH4": 265, "SH5": 275,
    }
    return _assemble_pdsprj(
        out_dir / "Full_Calculator_ABC_Simulation.pdsprj",
        parts, cache, zone_rows, zone_max_widths=zone_widths, strict=strict,
        title="8-Bit BCD Calculator - Full System Simulation (Phase A+B+C)",
    )


def build_full_abc_pcb(design: dict[str, Any], cache: DeviceCache, out_dir: Path, strict: bool = True) -> dict[str, Any]:
    common = cache.resolve_common()
    parts: list[PlacedPart] = []

    included_ics = _add_ic_parts(
        parts, design, cache,
        phases={"A", "B", "C"},
        net_alias=None,
        zone_fn=lambda ic: f"SH{ic['sheet']}",
    )
    _add_keypad_and_displays(
        parts, common, zone_keypad="UI_KEYS", zone_disp="UI_DISP",
        pcb_mode=True, cache=cache,
    )
    _add_555_rc_and_leds(
        parts, common, zone_clk="CLK_RC", zone_led="UI_LEDS",
        include_rc=True, pcb_mode=True, cache=cache,
    )
    _add_decoupling_caps(parts, common, len(included_ics), zone="DECOUPLING")

    c2_dev, _ = cache.resolve_connector(2)
    if c2_dev is None:
        raise RuntimeError("Missing CONN-SIL2 in installed Proteus libraries")
    cm2 = _map_connector_slots(c2_dev, 2)
    parts.append(PlacedPart(
        ref="J_PWR", dev_key=c2_dev.key, value="+5V/GND",
        zone="CLK_RC", subblock="Power Header (+5V/GND)",
        slot_nets={cm2[1]: "VCC", cm2[2]: "GND"},
        slot_roles={cm2[1]: "PWR", cm2[2]: "PWR"},
    ))

    zone_rows = [
        ["UI_DISP", "UI_KEYS", "UI_LEDS", "CLK_RC"],
        ["SH1", "SH2", "SH3"],
        ["SH4", "SH5"],
        ["DECOUPLING"],
    ]
    zone_widths = {
        "UI_KEYS": 165, "UI_DISP": 120, "UI_LEDS": 160, "CLK_RC": 80,
        "SH1": 240, "SH2": 265, "SH3": 270,
        "SH4": 265, "SH5": 275,
        "DECOUPLING": 380,
    }
    return _assemble_pdsprj(
        out_dir / "Full_Calculator_ABC_PCB_Ready.pdsprj",
        parts, cache, zone_rows, zone_max_widths=zone_widths, strict=strict,
        title="8-Bit BCD Calculator - Full System PCB-Ready (Phase A+B+C)",
    )


def build_sheet_testbenches(design: dict[str, Any], cache: DeviceCache, out_dir: Path, strict: bool = True) -> list[dict[str, Any]]:
    common = cache.resolve_common()
    results = []
    sheet_files = {
        1: "Sheet1_Keypad_Display.pdsprj",
        2: "Sheet2_BCD_AdderSub.pdsprj",
        3: "Sheet3_Mul_Bin2BCD.pdsprj",
    }
    for sh_num in (1, 2, 3):
        parts: list[PlacedPart] = []
        sh1_alias = None
        if sh_num == 1:
            # Pure Phase A Decimal-Keypad -> 74LS147 Encoder -> 74LS47 -> 7-Seg Display demo (ZERO DIP switches!)
            sh1_alias = {
                "A0": "BCD0", "A1": "BCD1", "A2": "BCD2", "A3": "BCD3",
                "A4": "GND", "A5": "GND", "A6": "GND", "A7": "GND",
                "B0": "GND", "B1": "GND", "B2": "GND", "B3": "GND",
                "B4": "GND", "B5": "GND", "B6": "GND", "B7": "GND",
                "C0": "GND", "C1": "GND", "C2": "GND", "C3": "GND",
                "C4": "GND", "C5": "GND", "C6": "GND", "C7": "GND",
                "ST0": "GND", "ST1": "GND",
                "DD_OR54": "GND", "BIN6": "GND",
            }
        included = _add_ic_parts(
            parts, design, cache,
            phases={"A"}, sheets={sh_num},
            net_alias=sh1_alias,
            zone_fn=lambda ic: f"SH{ic['sheet']}",
        )
        if sh_num == 1:
            _add_keypad_and_displays(parts, common, zone_keypad="UI_KEYS", zone_disp="UI_DISP")

        # Determine boundary inputs/outputs on this standalone sheet
        net_roles: dict[str, set[str]] = {}
        for p in parts:
            for s, net in p.slot_nets.items():
                if net in ("VCC", "GND", "NC"):
                    continue
                net_roles.setdefault(net, set()).add(p.slot_roles.get(s, "IN"))

        # Add LOGICSTATE to every net that has IN pins and NO OUT/PASSIVE driver on this sheet
        in_nets = sorted(
            n for n, roles in net_roles.items()
            if "IN" in roles and "OUT" not in roles and "PASSIVE" not in roles
        )
        # Special case: Sheet 1 button nets (K*_N) are driven by SW_* PASSIVE/OUT, already counted as OUT
        for n in in_nets:
            _add_logicstate(parts, common, f"LS_{n}", n, "TB_IN", "Sheet Inputs", n)

        # Add LOGICPROBE to every net driven on this sheet that has NO internal IN consumer (sheet outputs),
        # except intentionally unused internal outputs (A_EQ_B, A_GT_B, DIV_D0_*, DIV_R4_3, DIV_R5_3).
        ignore_unused = {"A_EQ_B", "A_GT_B", "C_ADD_TENS"}
        # Also detect nets that leave this sheet to other sheets in design_data.json
        sh_refs = {ic["ref"] for ic in included}
        out_nets = set()
        for n, pin_list in design["net_to_pins"].items():
            if n in ("VCC", "GND", "NC") or n in ignore_unused:
                continue
            has_here_out = any(q["ref"] in sh_refs and q["role"] == "OUT" for q in pin_list)
            has_elsewhere_in = any(q["ref"] not in sh_refs and q["role"] == "IN" for q in pin_list)
            if has_here_out and has_elsewhere_in:
                out_nets.add(n)
        if sh_num == 1:
            # Include live encoder BCD outputs & keypad control lines leaving Sheet 1 to Phase B
            out_nets.update(["BCD0", "BCD1", "BCD2", "BCD3", "K0_N", "K_ADD_N", "K_SUB_N", "K_MUL_N", "K_EQ_N", "K_CLR_N"])
        for n in sorted(out_nets):
            _add_logicprobe(parts, common, f"LP_{n}", n, "TB_OUT", "Sheet Outputs", n)

        if sh_num == 1:
            zrows = [["UI_DISP", "UI_KEYS", "TB_OUT"], ["SH1"]]
            zw = {"UI_KEYS": 112, "UI_DISP": 120, "TB_OUT": 110, "SH1": 220}
        else:
            zrows = [["TB_IN", "TB_OUT"], [f"SH{sh_num}"]]
            zw = {"TB_IN": 120, "TB_OUT": 120, f"SH{sh_num}": 185}
        results.append(_assemble_pdsprj(
            out_dir / sheet_files[sh_num],
            parts, cache, zrows, zone_max_widths=zw, strict=strict,
            title=f"{SHEET_NAMES[sh_num]} Testbench",
        ))
    return results


# ---------------------------------------------------------------------------
# Diagnostics & CLI
# ---------------------------------------------------------------------------

def inspect_libs(cache: DeviceCache, design: dict[str, Any]) -> int:
    print(f"Proteus library dirs: {[str(d) for d in cache.idx.lib_dirs]}")
    stats = cache.idx.stats()
    print(f"Indexed {stats['device_libraries']} .LIB files, {stats['unique_devices']} unique devices.")
    all_parts = sorted({ic["part"] for ic in design["ics"]})
    print("\n--- Allowable ICs ---")
    missing = 0
    for part in all_parts:
        try:
            dev = cache.resolve_ic(part)
            sample_ic = next(ic for ic in design["ics"] if ic["part"] == part)
            is_multi, elems = _build_ic_element_maps(part, dev, sample_ic)
            mode = f"multi-element ({len(elems)} units)" if is_multi else "single-element"
            print(f"  [OK] {part:8s} -> {dev.entry.name:12s} ({dev.entry.library})  [{mode}, pkg={dev.meta.get('package') or '?'}]")
        except Exception as exc:
            missing += 1
            print(f"  [FAIL] {part:8s} -> {exc}")
    print("\n--- Common Parts ---")
    try:
        common = cache.resolve_common()
        for k, dev in sorted(common.items()):
            print(f"  [OK] {k:12s} -> {dev.entry.name:18s} ({dev.entry.library})")
    except Exception as exc:
        missing += 1
        print(f"  [FAIL] common -> {exc}")
    for n in (6, 10, 12, 20):
        dev, _ = cache.resolve_connector(n)
        if dev:
            print(f"  [OK] CONN_{n:<7d} -> {dev.entry.name:18s} ({dev.entry.library})")
        else:
            print(f"  [INFO] CONN_{n:<5d} -> not found (will split into smaller CONN-SIL parts if needed)")
    return 1 if missing else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Auto-generate Proteus 8 Professional .pdsprj projects from verified design_data.json"
    )
    parser.add_argument(
        "--target",
        choices=("all", "phase_a_sim", "phase_a_keypad", "phase_a_pcb", "full_abc", "full_abc_pcb", "sheets"),
        default="all",
        help="Which project(s) to generate (default: all main projects)",
    )
    parser.add_argument(
        "--design",
        type=Path,
        default=SCRIPT_DIR / "design_data.json",
        help="Path to design_data.json",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=SCRIPT_DIR / "output",
        help="Output folder for generated .pdsprj files",
    )
    parser.add_argument(
        "--lib-dir",
        type=Path,
        action="append",
        default=None,
        help="Override Proteus .LIB directory (can be repeated; useful for testing)",
    )
    parser.add_argument("--no-strict", action="store_true", help="Disable strict verify_pdsprj checks")
    parser.add_argument("--preview", action="store_true", help="Also render PNG previews (requires Pillow)")
    parser.add_argument("--open", action="store_true", help="Open PhaseA_Simulation.pdsprj in Proteus after build")
    parser.add_argument("--inspect-libs", action="store_true", help="Check installed Proteus libraries and exit")
    args = parser.parse_args(argv)

    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.lib_dir:
        idx = lib_index.LibraryIndex([d.resolve() for d in args.lib_dir])
    else:
        idx = lib_index.LibraryIndex()
    if not idx.lib_dirs:
        print(
            "ERROR: No Proteus .LIB library directories found.\n"
            "Set PROTEUS_HOME (e.g. C:\\Program Files (x86)\\Labcenter Electronics\\Proteus 8 Professional)\n"
            "or PROTEUS_LIBRARY_DIR (folder containing TTL.LIB / DEVICE.LIB), or pass --lib-dir.",
            file=sys.stderr,
        )
        return 1

    cache = DeviceCache(idx)
    if args.inspect_libs:
        return inspect_libs(cache, design)

    strict = not args.no_strict
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    built: list[dict[str, Any]] = []

    print(f"Using Proteus libraries: {[str(d) for d in idx.lib_dirs]}")
    if args.target in ("all", "phase_a_sim"):
        print("Building PhaseA_Simulation.pdsprj ...")
        built.append(build_phase_a_sim(design, cache, out_dir, strict=strict))
    if args.target in ("all", "phase_a_keypad"):
        print("Building PhaseA_Simulation_Keypad_Copy.pdsprj ...")
        built.append(build_phase_a_keypad_sim(design, cache, out_dir, strict=strict))
    if args.target in ("all", "phase_a_pcb"):
        print("Building PhaseA_PCB_Ready.pdsprj ...")
        built.append(build_phase_a_pcb(design, cache, out_dir, strict=strict))
    if args.target in ("all", "full_abc"):
        print("Building Full_Calculator_ABC_Simulation.pdsprj ...")
        built.append(build_full_abc(design, cache, out_dir, strict=strict))
    if args.target in ("all", "full_abc_pcb"):
        print("Building Full_Calculator_ABC_PCB_Ready.pdsprj ...")
        built.append(build_full_abc_pcb(design, cache, out_dir, strict=strict))
    if args.target == "sheets":
        print("Building standalone Sheet 1..4 testbenches ...")
        built.extend(build_sheet_testbenches(design, cache, out_dir, strict=strict))

    print("\n=== BUILD SUMMARY ===")
    for item in built:
        v = item["verify"]
        print(
            f"  [OK] {Path(item['project']).name}: "
            f"{item['components']} parts, {item['terminals']} terminals, "
            f"{v['wires']} wires, sheet {item['sheet_grid'][0]}x{item['sheet_grid'][1]} grid, "
            f"single_use={v['single_use_names']}, outside={v['outside_sheet_border']}, "
            f"unreadable={v['pin_table_unreadable']}"
        )
        if args.preview:
            try:
                pinfo = preview.render_preview(item["project"], scale=8)
                print(f"       preview -> {pinfo['preview_path']} ({pinfo['width_px']}x{pinfo['height_px']} px)")
            except Exception as exc:
                print(f"       preview skipped: {exc}")

    if args.open and built:
        target_open = next(
            (Path(b["project"]) for b in built if Path(b["project"]).name == "PhaseA_Simulation.pdsprj"),
            Path(built[0]["project"]),
        )
        import os
        if hasattr(os, "startfile"):
            print(f"\nOpening {target_open} in Proteus ...")
            os.startfile(str(target_open))
        else:
            print(f"\n(Auto-open is Windows-only; open {target_open} in Proteus 8 Pro.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


