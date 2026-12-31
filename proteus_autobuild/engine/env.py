"""Environment discovery for Proteus 8.x and Arduino CLI on Windows."""
from __future__ import annotations

import os
from pathlib import Path
try:
    import winreg
except ImportError:
    winreg = None

PACKAGE_ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = PACKAGE_ROOT / "templates"
BLANK_TEMPLATE = TEMPLATES_DIR / "blank_default.pdsprj"


def _read_registry_proteus_install() -> Path | None:
    if winreg is None:
        return None
    # Check Labcenter Electronics keys directly first (common across Proteus 8.6 - 8.17)
    labcenter_keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Labcenter Electronics\Proteus 8 Professional"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Labcenter Electronics\Proteus 8 Professional"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Labcenter Electronics\Proteus 8 Professional"),
    ]
    for hive, subkey in labcenter_keys:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                for val_name in ("InstallPath", "InstallLocation", "Path"):
                    try:
                        loc, _ = winreg.QueryValueEx(key, val_name)
                        p = Path(str(loc).strip())
                        if (p / "BIN" / "PDS.EXE").exists():
                            return p
                    except OSError:
                        continue
        except OSError:
            continue

    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name) as entry:
                            disp, _ = winreg.QueryValueEx(entry, "DisplayName")
                            if "proteus" in str(disp).lower():
                                loc, _ = winreg.QueryValueEx(entry, "InstallLocation")
                                p = Path(str(loc).strip())
                                if (p / "BIN" / "PDS.EXE").exists():
                                    return p
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _read_registry_data_dirs() -> list[Path]:
    if winreg is None:
        return []
    out: list[Path] = []
    labcenter_keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Labcenter Electronics\Proteus 8 Professional"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Labcenter Electronics\Proteus 8 Professional"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Labcenter Electronics\Proteus 8 Professional"),
    ]
    for hive, subkey in labcenter_keys:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                for val_name in ("LibraryDirectory", "DataDirectory"):
                    try:
                        loc, _ = winreg.QueryValueEx(key, val_name)
                        p = Path(str(loc).strip())
                        if val_name == "DataDirectory":
                            out.append(p / "LIBRARY")
                        else:
                            out.append(p)
                    except OSError:
                        continue
        except OSError:
            continue
    return out


def find_proteus_home() -> Path:
    candidates: list[Path] = []
    env_home = os.environ.get("PROTEUS_HOME", "").strip()
    if env_home:
        candidates.append(Path(env_home))

    reg_home = _read_registry_proteus_install()
    if reg_home is not None:
        candidates.append(reg_home)

    sys_drive = os.environ.get("SystemDrive", "C:") + os.sep
    candidates.extend([
        Path(os.environ.get("ProgramFiles(x86)", sys_drive + "Program Files (x86)"))
        / "Labcenter Electronics" / "Proteus 8 Professional",
        Path(os.environ.get("ProgramFiles", sys_drive + "Program Files"))
        / "Labcenter Electronics" / "Proteus 8 Professional",
        Path(r"C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional"),
        Path(r"C:\Program Files\Labcenter Electronics\Proteus 8 Professional"),
        Path(r"D:\Proteus 8 Professional"),
        Path(r"D:\SCC\Proteus 8.6 SP2 Professional\Proteus 8 Professional"),
    ])
    for cand in candidates:
        if (cand / "BIN" / "PDS.EXE").exists():
            return cand
    raise FileNotFoundError(
        "Proteus 8 installation not found. Set PROTEUS_HOME to the directory containing BIN\\PDS.EXE."
    )


def find_library_dirs(proteus_home: Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    env_lib = os.environ.get("PROTEUS_LIBRARY_DIR", "").strip()
    if env_lib:
        for part in env_lib.split(os.pathsep):
            if part.strip():
                candidates.append(Path(part.strip()))
    env_data = os.environ.get("PROTEUS_DATA", "").strip()
    if env_data:
        candidates.extend([Path(env_data) / "LIBRARY", Path(env_data)])

    home = proteus_home
    if home is None:
        try:
            home = find_proteus_home()
        except FileNotFoundError:
            home = None
    if home is not None:
        candidates.extend([
            home / "DATA" / "LIBRARY",
            home / "LIBRARY",
        ])

    candidates.extend(_read_registry_data_dirs())

    prog_data = os.environ.get("ProgramData", r"C:\ProgramData")
    candidates.extend([
        Path(prog_data) / "Labcenter Electronics" / "Proteus 8 Professional" / "LIBRARY",
        Path(prog_data) / "Labcenter Electronics" / "Proteus 8 Professional" / "DATA" / "LIBRARY",
        Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\LIBRARY"),
        Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\DATA\LIBRARY"),
    ])
    seen: set[Path] = set()
    out: list[Path] = []
    for d in candidates:
        if d.exists() and d.is_dir():
            r = d.resolve()
            if r not in seen:
                seen.add(r)
                out.append(d)
    return out


def find_models_dirs(proteus_home: Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    env_data = os.environ.get("PROTEUS_DATA", "").strip()
    if env_data:
        candidates.append(Path(env_data) / "MODELS")
    home = proteus_home
    if home is None:
        try:
            home = find_proteus_home()
        except FileNotFoundError:
            home = None
    if home is not None:
        candidates.extend([home / "MODELS", home / "DATA" / "MODELS"])
    prog_data = os.environ.get("ProgramData", r"C:\ProgramData")
    candidates.extend([
        Path(prog_data) / "Labcenter Electronics" / "Proteus 8 Professional" / "MODELS",
        Path(prog_data) / "Labcenter Electronics" / "Proteus 8 Professional" / "DATA" / "MODELS",
        Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\MODELS"),
        Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\DATA\MODELS"),
    ])
    seen: set[Path] = set()
    out: list[Path] = []
    for d in candidates:
        if d.exists() and d.is_dir():
            r = d.resolve()
            if r not in seen:
                seen.add(r)
                out.append(d)
    return out


def find_arduino_cli() -> tuple[Path | None, Path | None]:
    """Return (arduino_cli_exe, arduino_data_dir)."""
    cli_candidates = []
    if os.environ.get("ARDUINO_CLI"):
        cli_candidates.append(Path(os.environ["ARDUINO_CLI"]))
    cli_candidates.extend([
        Path(r"D:\SCC\Arduino\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"),
        Path(r"C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / r"Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe",
    ])
    cli_exe = next((p for p in cli_candidates if p.exists() and p.is_file()), None)
    if cli_exe is None:
        import shutil
        w = shutil.which("arduino-cli")
        if w:
            cli_exe = Path(w)

    data_candidates = []
    if os.environ.get("ARDUINO_DIRECTORIES_DATA"):
        data_candidates.append(Path(os.environ["ARDUINO_DIRECTORIES_DATA"]))
    data_candidates.extend([
        Path(r"D:\SCC\Arduino15"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Arduino15",
    ])
    data_dir = next(
        (d for d in data_candidates if d.exists() and (d / "packages").exists()),
        None,
    )
    return cli_exe, data_dir
