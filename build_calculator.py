"""One-command standalone builder for the 8-bit (2-digit BCD) Digital Calculator.

Run `python build_calculator.py` to generate all Proteus 8 (.pdsprj) projects
into proteus_autobuild/output/ with zero external dependencies.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        raise SystemExit(res.returncode)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build all Proteus 8 (.pdsprj) projects for the 8-bit BCD calculator."
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run sim/verify_all.py (ERC + 20,111 combinational + 18 sequential tests) before building.",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open PhaseA_Simulation.pdsprj in Proteus after building (Windows only).",
    )
    args = parser.parse_args()

    if args.verify:
        print("Running netlist ERC & logic verification...")
        _run([sys.executable, str(ROOT / "sim" / "verify_all.py")])

    autobuild = str(ROOT / "proteus_autobuild" / "build_proteus.py")
    phase_a_cmd = [sys.executable, autobuild, "--target", "phase_a_sim"]
    if args.open:
        phase_a_cmd.append("--open")
    _run(phase_a_cmd)
    _run([sys.executable, autobuild, "--target", "full_abc"])

    out_dir = ROOT / "proteus_autobuild" / "output"
    pdsprj_files = sorted(out_dir.glob("*.pdsprj"))
    print(f"\nDone! Generated {len(pdsprj_files)} Proteus project(s) in: {out_dir}")
    for p in pdsprj_files:
        print(f"  - {p.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
