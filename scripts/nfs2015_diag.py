#!/usr/bin/env python3
"""Diagnostic, quick-fix, and log-collection toolkit for Need for Speed (2015) on Armada OS."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from typing import Any


APP_ID = "1262540"
ARMADA_PROTON_API = "https://api.github.com/repos/armada-os/armada-proton/releases/latest"
CUSTOM_PROTON_API = "https://api.github.com/repos/mickenkng/nfs2015_armadaos_fix/releases/latest"
CONFIG_DIR = pathlib.Path.home() / ".config" / "nfs2015-armada-fix"
CACHE_DIR = pathlib.Path.home() / ".cache" / "nfs2015-armada-fix"
EA_BACKUP_DIR = pathlib.Path.home() / ".local" / "share" / "nfs2015-armada-fix" / "ea-backups"
RUNS_DIR = CACHE_DIR / "runs"
WRAPPER_DST = pathlib.Path.home() / ".local" / "bin" / "nfs2015-armada-launch"
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
WRAPPER_SRC = SCRIPT_DIR / "nfs2015-armada-launch.py"
BACKUP_SUFFIX = ".bak-nfs2015fix"

EA_STATE_REL_PATHS = (
    "drive_c/ProgramData/Electronic Arts/EA Services/License",
    "drive_c/users/steamuser/AppData/Local/Electronic Arts/EA Desktop",
    "drive_c/ProgramData/EA Desktop",
)

PROFILES_INFO = {
    "play": "Clean gameplay mode: disables ir50_32.dll and turns off Proton/Wine debug logging.",
    "baseline-diag": "No overrides; captures Proton/Wine logs + live thread/hang snapshots.",
    "ea-cpuid-fix": "Fixes 32-bit ActivationUI vs 64-bit EA App AVX CPUID mismatch (FEX_HOSTFEATURES=disableavx).",
    "denuvo-smc-full": "Switches FEX SMC checks from mtrack page-faults to full checks + hides hypervisor bit + no esync.",
    "denuvo-safe": "Maximum compatibility (full SMC, disableavx, no multiblock, full x87, TSO on, sync off).",
    "ea-fast-boot": "Same as denuvo-smc-full + disableavx, with WINEDEBUG=-all so logging cannot slow cold boot.",
    "dbrv-diag": "Fast FEX (Multiblock=1) + focused Wine trace (+seh,+process,+thread) to capture exact /dbrv= relaunch cause.",
}


def find_steam_roots() -> list[pathlib.Path]:
    candidates = [
        pathlib.Path.home() / ".local" / "share" / "Steam",
        pathlib.Path.home() / ".steam" / "steam",
        pathlib.Path.home() / ".steam" / "root",
        pathlib.Path("/var/home/armada/.local/share/Steam"),
    ]
    seen: set[pathlib.Path] = set()
    roots: list[pathlib.Path] = []
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            roots.append(resolved)
    return roots


def find_steam_libraries(steam_roots: list[pathlib.Path]) -> list[pathlib.Path]:
    libs: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()

    def add_lib(path: pathlib.Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            libs.append(resolved)

    path_re = re.compile(r'"path"\s+"([^"]+)"')
    for root in steam_roots:
        add_lib(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            text = vdf.read_text(encoding="utf-8", errors="ignore")
            for match in path_re.finditer(text):
                raw_path = match.group(1).replace("\\\\", "/")
                add_lib(pathlib.Path(raw_path))
    return libs


def locate_nfs2015(libs: list[pathlib.Path]) -> dict[str, pathlib.Path | None]:
    game_dir: pathlib.Path | None = None
    compat_dir: pathlib.Path | None = None
    manifest: pathlib.Path | None = None

    for lib in libs:
        steamapps = lib / "steamapps"
        acf = steamapps / f"appmanifest_{APP_ID}.acf"
        if acf.is_file():
            manifest = acf
            text = acf.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'"installdir"\s+"([^"]+)"', text)
            if m:
                cand = steamapps / "common" / m.group(1)
                if cand.is_dir():
                    game_dir = cand
        if game_dir is None:
            for guess in ("Need for Speed", "Need For Speed", "Need for Speed 2015"):
                cand = steamapps / "common" / guess
                if (cand / "NFS16.exe").is_file():
                    game_dir = cand
                    break
        cand_compat = steamapps / "compatdata" / APP_ID
        if cand_compat.is_dir():
            compat_dir = cand_compat

    return {
        "manifest": manifest,
        "game_dir": game_dir,
        "compat_dir": compat_dir,
    }


def list_compat_tools(steam_roots: list[pathlib.Path], libs: list[pathlib.Path]) -> list[dict[str, str]]:
    tools: list[dict[str, str]] = []
    search_dirs: list[pathlib.Path] = [pathlib.Path("/usr/share/steam/compatibilitytools.d")]
    for root in steam_roots:
        search_dirs.append(root / "compatibilitytools.d")
    for lib in libs:
        search_dirs.append(lib / "steamapps" / "common")

    seen: set[pathlib.Path] = set()
    for base in search_dirs:
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if not entry.is_dir():
                continue
            try:
                resolved = entry.resolve()
            except OSError:
                continue
            if resolved in seen:
                continue
            if not ((entry / "proton").is_file() or (entry / "compatibilitytool.vdf").is_file()):
                continue
            seen.add(resolved)
            version_file = entry / "version"
            version = (
                version_file.read_text(encoding="utf-8", errors="ignore").strip()
                if version_file.is_file()
                else "unknown"
            )
            has_arm64ec_fex = (entry / "files" / "lib" / "wine" / "aarch64-windows" / "libarm64ecfex.dll").is_file()
            tools.append(
                {
                    "name": entry.name,
                    "path": str(entry),
                    "version": version,
                    "arm64ec_fex": "yes" if has_arm64ec_fex else "no",
                }
            )
    return tools


def inspect_ea_prefix(compat_dir: pathlib.Path | None) -> dict[str, Any]:
    info: dict[str, Any] = {
        "prefix_exists": False,
        "ea_desktop_root": None,
        "entries": [],
        "has_broken_stub": False,
        "versioned_dir": None,
        "igo_dlls": [],
        "license_files": [],
    }
    if not compat_dir:
        return info
    pfx = compat_dir / "pfx"
    if not pfx.is_dir():
        return info
    info["prefix_exists"] = True

    ea_root = pfx / "drive_c" / "Program Files" / "Electronic Arts" / "EA Desktop"
    if ea_root.is_dir():
        info["ea_desktop_root"] = str(ea_root)
        entries = []
        versioned_dirs = []
        for child in sorted(ea_root.iterdir()):
            kind = "symlink" if child.is_symlink() else ("dir" if child.is_dir() else "file")
            target = f" -> {os.readlink(child)}" if child.is_symlink() else ""
            entries.append(f"{child.name} ({kind}{target})")
            if child.name == "EA Desktop?":
                info["has_broken_stub"] = True
            if child.is_dir() and re.match(r"^\d+(\.\d+)+$", child.name):
                if (child / "EA Desktop").is_dir():
                    versioned_dirs.append(child.name)
        info["entries"] = entries
        if versioned_dirs:
            info["versioned_dir"] = sorted(versioned_dirs)[-1]

        # Check if inner "EA Desktop" exists and has EADesktop.exe
        inner_ea = ea_root / "EA Desktop"
        if not inner_ea.exists() and info["versioned_dir"]:
            info["has_broken_stub"] = True
        elif inner_ea.is_dir() and not (inner_ea / "EADesktop.exe").is_file() and info["versioned_dir"]:
            info["has_broken_stub"] = True

        # Find IGO64 / IGO32 overlay DLLs
        for dll in sorted(ea_root.rglob("IGO*.dll*")):
            info["igo_dlls"].append(str(dll.relative_to(ea_root)))

    lic_dir = pfx / "drive_c" / "ProgramData" / "Electronic Arts" / "EA Services" / "License"
    if lic_dir.is_dir():
        for f in sorted(lic_dir.iterdir()):
            if f.is_file():
                st = f.stat()
                mtime = datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc).isoformat()
                info["license_files"].append({"name": f.name, "size": st.st_size, "mtime_utc": mtime})

    return info


def get_system_info() -> dict[str, Any]:
    os_release: dict[str, str] = {}
    os_rel_path = pathlib.Path("/etc/os-release")
    if os_rel_path.is_file():
        for line in os_rel_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                os_release[k.strip()] = v.strip().strip('"')

    dt_model = "unknown"
    model_path = pathlib.Path("/proc/device-tree/model")
    if model_path.is_file():
        dt_model = model_path.read_bytes().replace(b"\x00", b"").decode("utf-8", errors="replace").strip()

    armada_launcher = pathlib.Path("/usr/libexec/armada/armada-game-launch").is_file()
    return {
        "os_pretty_name": os_release.get("PRETTY_NAME", "unknown"),
        "os_version_id": os_release.get("VERSION_ID", "unknown"),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "device_model": dt_model,
        "armada_game_launch_present": armada_launcher,
    }


def build_doctor_report() -> tuple[str, dict[str, Any]]:
    sysinfo = get_system_info()
    steam_roots = find_steam_roots()
    libs = find_steam_libraries(steam_roots)
    nfs = locate_nfs2015(libs)
    tools = list_compat_tools(steam_roots, libs)
    ea_info = inspect_ea_prefix(nfs["compat_dir"])

    active_profile = "baseline-diag"
    profile_file = CONFIG_DIR / "profile"
    if profile_file.is_file():
        active_profile = profile_file.read_text(encoding="utf-8", errors="ignore").strip() or active_profile

    has_armada_proton = any("armada" in t["name"].lower() or "armada" in t["version"].lower() for t in tools)

    lines: list[str] = []
    lines.append("=== NFS 2015 Armada OS Doctor ===")
    lines.append(f"OS:           {sysinfo['os_pretty_name']} (VERSION_ID={sysinfo['os_version_id']})")
    lines.append(f"Kernel/Arch:  {sysinfo['kernel']} ({sysinfo['arch']})")
    lines.append(f"Device:       {sysinfo['device_model']}")
    lines.append(f"Armada hook:  {'found' if sysinfo['armada_game_launch_present'] else 'NOT found (/usr/libexec/armada/armada-game-launch)'}")
    lines.append("")
    lines.append("--- Steam & NFS 2015 (AppID 1262540) ---")
    lines.append(f"Steam roots:  {', '.join(str(p) for p in steam_roots) or 'none found'}")
    lines.append(f"Libraries:    {', '.join(str(p) for p in libs) or 'none found'}")
    lines.append(f"Game folder:  {nfs['game_dir'] or 'NOT FOUND'}")
    if nfs["game_dir"]:
        lines.append(f"  NFS16.exe:          {'OK' if (nfs['game_dir'] / 'NFS16.exe').is_file() else 'MISSING'}")
        lines.append(f"  Core/ActivationUI:  {'OK' if (nfs['game_dir'] / 'Core' / 'ActivationUI.exe').is_file() else 'MISSING'}")
    lines.append(f"Compatdata:   {nfs['compat_dir'] or 'NOT FOUND (launch game once first)'}")
    lines.append("")
    lines.append("--- Installed Proton / Compatibility Tools ---")
    if tools:
        for t in tools:
            lines.append(f"  - {t['name']}  [version: {t['version']}, arm64ec-fex: {t['arm64ec_fex']}]")
    else:
        lines.append("  (none detected)")
    lines.append("")
    lines.append("--- EA Desktop / Origin Prefix Health ---")
    if not ea_info["prefix_exists"]:
        lines.append("  Prefix not created yet.")
    else:
        lines.append(f"  EA Desktop dir: {ea_info['ea_desktop_root'] or 'not installed in prefix yet'}")
        if ea_info["entries"]:
            lines.append(f"  Entries:        {', '.join(ea_info['entries'])}")
        lines.append(f"  Broken stub?:   {'YES — run fix-prefix!' if ea_info['has_broken_stub'] else 'no'}")
        lines.append(f"  IGO overlay:    {', '.join(ea_info['igo_dlls']) or 'none found'}")
        lines.append(f"  .dlf licenses:  {len(ea_info['license_files'])} file(s)")
        for lf in ea_info["license_files"]:
            lines.append(f"    * {lf['name']} ({lf['size']} bytes, {lf['mtime_utc']})")
    lines.append("")
    lines.append("--- Wrapper & Active Profile ---")
    lines.append(f"  Wrapper installed: {'YES (' + str(WRAPPER_DST) + ')' if WRAPPER_DST.is_file() else 'no (run install-wrapper)'}")
    lines.append(f"  Active profile:    {active_profile}")
    lines.append("")
    lines.append("--- Recommended Next Steps ---")
    step_num = 1
    if not has_armada_proton:
        lines.append(
            f"  {step_num}. Install latest official Armada Proton (includes 26 FEX + 29 Wine ARM64EC patches\n"
            f"     for EA overlays, x64 debug registers, and Denuvo inline syscalls):\n"
            f"       ./nfs2015-armada.sh install-armada-proton"
        )
        step_num += 1
    if ea_info["has_broken_stub"] or any(d.endswith(".dll") for d in ea_info["igo_dlls"]):
        lines.append(
            f"  {step_num}. Fix EA Desktop prefix stub and disable EA IGO overlay DLLs:\n"
            f"       ./nfs2015-armada.sh fix-prefix"
        )
        step_num += 1
    if not WRAPPER_DST.is_file():
        lines.append(
            f"  {step_num}. Install the launch wrapper & set Steam Launch Options:\n"
            f"       ./nfs2015-armada.sh install-wrapper"
        )
        step_num += 1
    lines.append(
        f"  {step_num}. Launch NFS 2015 in Steam, wait ~90s if it hangs after Origin/EA login, close it,\n"
        f"     then run:  ./nfs2015-armada.sh collect-logs"
    )

    payload = {
        "system": sysinfo,
        "steam_roots": [str(p) for p in steam_roots],
        "libraries": [str(p) for p in libs],
        "nfs2015": {k: (str(v) if v else None) for k, v in nfs.items()},
        "compat_tools": tools,
        "ea_prefix": ea_info,
        "wrapper_installed": WRAPPER_DST.is_file(),
        "active_profile": active_profile,
    }
    return "\n".join(lines) + "\n", payload


def cmd_doctor(_args: argparse.Namespace) -> int:
    text, _ = build_doctor_report()
    print(text, end="")
    return 0


def _install_proton_release(
    api_url: str,
    fallback_tar_url: str,
    fallback_sha_url: str | None,
    display_label: str,
    default_dir_prefix: str,
    dry_run: bool,
) -> int:
    steam_roots = find_steam_roots()
    if not steam_roots:
        print("ERROR: Could not find Steam installation (~/.local/share/Steam).", file=sys.stderr)
        return 1
    compat_tools_dir = steam_roots[0] / "compatibilitytools.d"
    compat_tools_dir.mkdir(parents=True, exist_ok=True)

    print(f"Fetching latest {display_label} release metadata from {api_url} ...")
    tag = "latest"
    name = f"{display_label} (latest)"
    tar_url = fallback_tar_url
    sha_url: str | None = fallback_sha_url

    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": "nfs2015-armadaos-fix/1.0", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            release = json.loads(resp.read().decode("utf-8"))
        tag = release.get("tag_name", tag)
        name = release.get("name", tag)
        api_tar = None
        api_sha = None
        for a in release.get("assets", []):
            aname = a.get("name", "")
            if aname.endswith(".tar.gz"):
                api_tar = a.get("browser_download_url")
            elif aname.endswith(".sha256"):
                api_sha = a.get("browser_download_url")
        if api_tar:
            tar_url = api_tar
            sha_url = api_sha
    except Exception as exc:
        print(f"Note: GitHub API unavailable ({exc}); falling back to direct latest release URL.")

    print(f"Using release: {name} ({tag})")
    if dry_run:
        print(f"[dry-run] Would download {tar_url} into {compat_tools_dir}")
        return 0

    with tempfile.TemporaryDirectory(prefix="armada-proton-") as tmp:
        tmp_path = pathlib.Path(tmp)
        tar_path = tmp_path / "proton.tar.gz"
        print(f"Downloading {tar_url} ...")
        urllib.request.urlretrieve(tar_url, tar_path)

        if sha_url:
            sha_path = tmp_path / "proton.tar.gz.sha256"
            print("Verifying SHA-256 checksum ...")
            urllib.request.urlretrieve(sha_url, sha_path)
            expected = sha_path.read_text(encoding="utf-8").strip().split()[0].lower()
            digest = hashlib.sha256()
            with tar_path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
            actual = digest.hexdigest().lower()
            if actual != expected:
                print(f"ERROR: Checksum mismatch! expected={expected} actual={actual}", file=sys.stderr)
                return 1
            print(f"Checksum OK ({actual[:16]}...)")

        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()
        print("Extracting archive ...")
        with tarfile.open(tar_path, "r:gz") as tf:
            for member in tf.getmembers():
                member_path = pathlib.Path(member.name)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise ValueError(f"Unsafe tar member path: {member.name}")
            tf.extractall(extract_dir)

        top_entries = [p for p in extract_dir.iterdir() if p.is_dir()]
        if len(top_entries) == 1 and (top_entries[0] / "proton").is_file():
            src_tool = top_entries[0]
            dst_name = src_tool.name
        elif (extract_dir / "proton").is_file():
            src_tool = extract_dir
            dst_name = f"{default_dir_prefix}-{tag}"
        else:
            print("ERROR: Unexpected archive layout — could not locate 'proton' script.", file=sys.stderr)
            return 1

        dst_tool = compat_tools_dir / dst_name
        if dst_tool.exists():
            backup = compat_tools_dir / f"{dst_name}.old"
            if backup.exists():
                shutil.rmtree(backup)
            dst_tool.rename(backup)
            try:
                shutil.move(str(src_tool), str(dst_tool))
            except Exception:
                backup.rename(dst_tool)
                raise
            shutil.rmtree(backup, ignore_errors=True)
        else:
            shutil.move(str(src_tool), str(dst_tool))

    print("")
    print(f"Installed {display_label} ({tag}) to: {dst_tool}")
    print("Next steps:")
    print("  1. Restart Steam (or switch back to Gaming Mode).")
    print("  2. Open Need for Speed (2015) -> Properties -> Compatibility.")
    print(f"  3. Check 'Force the use of a specific Steam Play compatibility tool' and pick {display_label}.")
    return 0


def cmd_install_armada_proton(args: argparse.Namespace) -> int:
    return _install_proton_release(
        api_url=ARMADA_PROTON_API,
        fallback_tar_url="https://github.com/armada-os/armada-proton/releases/latest/download/armada-proton.tar.gz",
        fallback_sha_url="https://github.com/armada-os/armada-proton/releases/latest/download/armada-proton.tar.gz.sha256",
        display_label="Armada Proton",
        default_dir_prefix="Armada-Proton",
        dry_run=args.dry_run,
    )


def cmd_install_custom_proton(args: argparse.Namespace) -> int:
    return _install_proton_release(
        api_url=CUSTOM_PROTON_API,
        fallback_tar_url="https://github.com/mickenkng/nfs2015_armadaos_fix/releases/latest/download/armada-proton-nfs2015.tar.gz",
        fallback_sha_url="https://github.com/mickenkng/nfs2015_armadaos_fix/releases/latest/download/armada-proton-nfs2015.tar.gz.sha256",
        display_label="Armada Proton NFS2015",
        default_dir_prefix="armada-proton-nfs2015",
        dry_run=args.dry_run,
    )


def cmd_fix_prefix(args: argparse.Namespace) -> int:
    steam_roots = find_steam_roots()
    libs = find_steam_libraries(steam_roots)
    nfs = locate_nfs2015(libs)
    compat_dir = nfs["compat_dir"]
    if not compat_dir or not (compat_dir / "pfx").is_dir():
        print(
            "ERROR: Could not find NFS 2015 compatdata prefix (compatdata/1262540/pfx).\n"
            "Launch Need for Speed (2015) once in Steam first so the prefix is created.",
            file=sys.stderr,
        )
        return 1

    ea_root = compat_dir / "pfx" / "drive_c" / "Program Files" / "Electronic Arts" / "EA Desktop"
    if not ea_root.is_dir():
        print(f"EA Desktop directory not found at {ea_root} — nothing to patch yet.")
        return 0

    if args.restore:
        restored = 0
        # Remove our symlink if we created one pointing to a versioned dir
        inner_ea = ea_root / "EA Desktop"
        if inner_ea.is_symlink():
            inner_ea.unlink()
            print(f"Removed symlink: {inner_ea}")
            restored += 1
        for bak in sorted(ea_root.rglob(f"*{BACKUP_SUFFIX}")):
            orig = bak.with_name(bak.name[: -len(BACKUP_SUFFIX)])
            if not orig.exists():
                bak.rename(orig)
                print(f"Restored: {orig.relative_to(ea_root)}")
                restored += 1
        print(f"Restore complete ({restored} item(s) restored).")
        return 0

    changes = 0
    # 1. Fix EA Desktop? broken stub -> symlink to versioned <ver>/EA Desktop
    versioned_dirs = sorted(
        p.name for p in ea_root.iterdir()
        if p.is_dir() and re.match(r"^\d+(\.\d+)+$", p.name) and (p / "EA Desktop").is_dir()
    )
    stub = ea_root / "EA Desktop?"
    if stub.exists():
        bak = ea_root / f"EA Desktop?{BACKUP_SUFFIX}"
        if not bak.exists():
            stub.rename(bak)
            print(f"Moved broken stub 'EA Desktop?' -> '{bak.name}'")
            changes += 1

    inner_ea = ea_root / "EA Desktop"
    if versioned_dirs:
        latest_ver = versioned_dirs[-1]
        target_rel = pathlib.Path(latest_ver) / "EA Desktop"
        needs_link = (
            not inner_ea.exists()
            or (inner_ea.is_dir() and not inner_ea.is_symlink() and not (inner_ea / "EADesktop.exe").is_file())
        )
        if needs_link:
            if inner_ea.exists() and not inner_ea.is_symlink():
                bak = ea_root / f"EA Desktop{BACKUP_SUFFIX}"
                if not bak.exists():
                    inner_ea.rename(bak)
                    print(f"Backed up empty 'EA Desktop' dir -> '{bak.name}'")
            if not inner_ea.exists():
                inner_ea.symlink_to(target_rel)
                print(f"Created symlink: EA Desktop -> {target_rel}")
                changes += 1

    # 2. Disable IGO64.dll / IGO32.dll (EA in-game overlay known to hang on ARM64EC/Proton)
    if not args.keep_overlay:
        for dll_name in ("IGO64.dll", "IGO32.dll"):
            for dll in sorted(ea_root.rglob(dll_name)):
                if dll.is_symlink():
                    continue
                bak = dll.with_name(dll.name + BACKUP_SUFFIX)
                if not bak.exists():
                    dll.rename(bak)
                    print(f"Disabled EA overlay DLL: {dll.relative_to(ea_root)} -> {bak.name}")
                    changes += 1

    if changes == 0:
        print("EA Desktop prefix already looks clean — no changes needed.")
    else:
        print(f"Applied {changes} prefix fix(es). Run './nfs2015-armada.sh fix-prefix --restore' anytime to undo.")
    return 0


def cmd_install_wrapper(args: argparse.Namespace) -> int:
    if not WRAPPER_SRC.is_file():
        print(f"ERROR: Missing wrapper source at {WRAPPER_SRC}", file=sys.stderr)
        return 1
    WRAPPER_DST.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(WRAPPER_SRC, WRAPPER_DST)
    mode = WRAPPER_DST.stat().st_mode
    WRAPPER_DST.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    profile = args.profile or "baseline-diag"
    if profile not in PROFILES_INFO:
        print(f"ERROR: Unknown profile '{profile}'. Valid: {', '.join(PROFILES_INFO)}", file=sys.stderr)
        return 1
    (CONFIG_DIR / "profile").write_text(profile + "\n", encoding="utf-8")

    armada_hook = "/usr/libexec/armada/armada-game-launch"
    if pathlib.Path(armada_hook).is_file():
        launch_opts = f"{armada_hook} {WRAPPER_DST} %command%"
    else:
        launch_opts = f"{WRAPPER_DST} %command%"

    print(f"Installed launch wrapper to: {WRAPPER_DST}")
    print(f"Active test profile set to:  {profile}")
    print("")
    print("Set this in Steam -> Need for Speed (2015) -> Properties -> Launch Options:")
    print(f"  {launch_opts}")
    print("")
    print("You can switch profiles anytime without editing Steam Launch Options:")
    print("  ./nfs2015-armada.sh set-profile <profile-name>")
    return 0


def cmd_set_profile(args: argparse.Namespace) -> int:
    if args.profile is None:
        current = "baseline-diag"
        pf = CONFIG_DIR / "profile"
        if pf.is_file():
            current = pf.read_text(encoding="utf-8", errors="ignore").strip() or current
        print(f"Current profile: {current}\n")
        print("Available profiles:")
        for name, desc in PROFILES_INFO.items():
            mark = "*" if name == current else " "
            print(f"  {mark} {name:<18} {desc}")
        return 0

    if args.profile not in PROFILES_INFO:
        print(f"ERROR: Unknown profile '{args.profile}'. Valid: {', '.join(PROFILES_INFO)}", file=sys.stderr)
        return 1
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (CONFIG_DIR / "profile").write_text(args.profile + "\n", encoding="utf-8")
    print(f"Active profile updated to: {args.profile}")
    print(f"  -> {PROFILES_INFO[args.profile]}")
    return 0


def redact_text(text: str) -> str:
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<EMAIL>", text)
    text = re.sub(
        r"((?:access_token|refresh_token|auth_token|id_token|ticket|password|passwd|secret|cookie|authorization)\s*[:=]\s*)([^\s\"'&,;]+)",
        r"\1<REDACTED>",
        text,
        flags=re.IGNORECASE,
    )
    return text


def analyze_run(run_dir: pathlib.Path) -> str:
    lines: list[str] = []
    lines.append(f"=== Run Triage: {run_dir.name} ===")

    meta_file = run_dir / "run-meta.json"
    if meta_file.is_file():
        meta = json.loads(meta_file.read_text(encoding="utf-8", errors="ignore"))
        lines.append(f"Profile:    {meta.get('profile')} — {meta.get('profile_description')}")
        lines.append(f"FEX config: {json.dumps(meta.get('merged_fex_config', {}).get('Config', {}))}")

    res_file = run_dir / "run-result.json"
    if res_file.is_file():
        res = json.loads(res_file.read_text(encoding="utf-8", errors="ignore"))
        lines.append(f"Result:     exit_code={res.get('exit_code')} elapsed={res.get('elapsed_seconds')}s")

    # Summarize processes observed across samples
    samples_file = run_dir / "proc-samples.jsonl"
    if samples_file.is_file():
        seen_procs: dict[str, dict[str, Any]] = {}
        sample_count = 0
        for raw_line in samples_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not raw_line.strip():
                continue
            try:
                snap = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            sample_count += 1
            for proc in snap.get("processes", []):
                key = f"{proc.get('comm')} (pid {proc.get('pid')})"
                top = proc.get("top_threads", [])
                max_ticks = top[0]["cpu_ticks"] if top else 0
                top_wchan = top[0]["wchan"] if top else "?"
                top_state = top[0]["state"] if top else "?"
                rec = seen_procs.get(key)
                if rec is None:
                    seen_procs[key] = {
                        "first_ticks": max_ticks,
                        "last_ticks": max_ticks,
                        "samples": 1,
                        "threads": proc.get("thread_count", 0),
                        "last_wchan": top_wchan,
                        "last_state": top_state,
                        "rss": proc.get("status", {}).get("VmRSS", "?"),
                        "cmdline": proc.get("cmdline", "")[:140],
                    }
                else:
                    rec["last_ticks"] = max_ticks
                    rec["samples"] += 1
                    rec["threads"] = max(rec["threads"], proc.get("thread_count", 0))
                    rec["last_wchan"] = top_wchan
                    rec["last_state"] = top_state
                    rec["rss"] = proc.get("status", {}).get("VmRSS", rec["rss"])

        lines.append(f"Process samples captured: {sample_count}")
        nfs_seen = False
        act_seen = False
        for key, rec in seen_procs.items():
            delta_ticks = rec["last_ticks"] - rec["first_ticks"]
            if "nfs16" in key.lower() or "nfs16" in rec["cmdline"].lower():
                nfs_seen = True
            if "activationui" in key.lower() or "activationui" in rec["cmdline"].lower():
                act_seen = True
            lines.append(
                f"  - {key}: seen {rec['samples']}x, threads={rec['threads']}, rss={rec['rss']}, "
                f"top_thread_delta_ticks={delta_ticks}, last=({rec['last_state']}/{rec['last_wchan']})"
            )
            if rec["cmdline"]:
                lines.append(f"      cmd: {rec['cmdline']}")

        lines.append("")
        lines.append("Quick Diagnosis Hints:")
        if not nfs_seen:
            if act_seen:
                lines.append("  -> NFS16.exe NEVER spawned, while ActivationUI.exe ran: likely Origin/EA activation (OOA) failure.")
                lines.append("     Try profile 'ea-cpuid-fix' (FEX_HOSTFEATURES=disableavx) + 'fix-prefix'.")
            else:
                lines.append("  -> NFS16.exe NEVER spawned: hang/failure is inside EA Desktop / Link2EA before game launch.")
                lines.append("     Try 'install-armada-proton' + 'fix-prefix', then re-test.")
        else:
            lines.append("  -> NFS16.exe DID spawn!")
            for key, rec in seen_procs.items():
                if "nfs16" in key.lower() or "nfs16" in rec["cmdline"].lower():
                    delta = rec["last_ticks"] - rec["first_ticks"]
                    if delta > 200:
                        lines.append(
                            f"     High CPU spin detected in {key} (delta_ticks={delta}, state={rec['last_state']}/{rec['last_wchan']}).\n"
                            "     Strongly points to 2015-era Denuvo SMC/mprotect thrashing or JIT spin loop!\n"
                            "     Try profile 'denuvo-smc-full' and 'ea-fast-boot', and share this diagnostic bundle."
                        )
                    else:
                        lines.append(
                            f"     Low CPU / waiting state in {key} (delta_ticks={delta}, state={rec['last_state']}/{rec['last_wchan']}).\n"
                            "     Points to deadlock, Wine ARM64EC exception hang, or waiting on EA IPC / GPU."
                        )

    # Extract key signatures from Proton log if present
    proton_logs = sorted(run_dir.glob("steam-*.log"))
    if proton_logs:
        plog = proton_logs[0]
        lines.append("")
        lines.append(f"Proton log: {plog.name} ({plog.stat().st_size} bytes)")
        sig_re = re.compile(
            r"(unhandled exception|page fault|illegal instruction|access violation|rtliseccode|0x885000|0xc00000|"
            r"activationui|nfs16\.exe|eadesktop|dxvk|vulkan|fex|game fix|err:ntdll|err:seh|err:module|stack overflow|assert)",
            re.IGNORECASE,
        )
        matches: list[str] = []
        with plog.open("r", encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, 1):
                if sig_re.search(line):
                    matches.append(f"L{lineno}: {redact_text(line.rstrip())[:200]}")
                    if len(matches) >= 60:
                        break
        if matches:
            lines.append("Key log signatures (first 60 matches):")
            lines.extend(f"  {m}" for m in matches)
        else:
            lines.append("  (No common error signatures matched; check full log in bundle.)")

    return "\n".join(lines) + "\n"


def copy_bounded_redacted(src: pathlib.Path, dst: pathlib.Path, head_lines: int = 2000, tail_lines: int = 4000) -> None:
    """Copy a potentially huge Proton log while keeping head+tail and redacting secrets."""
    with src.open("r", encoding="utf-8", errors="replace") as fh:
        all_lines = fh.readlines()
    total = len(all_lines)
    if total <= head_lines + tail_lines:
        selected = all_lines
    else:
        omitted = total - head_lines - tail_lines
        selected = (
            all_lines[:head_lines]
            + [f"\n... [{omitted} middle lines omitted to keep bundle compact] ...\n\n"]
            + all_lines[-tail_lines:]
        )
    dst.write_text("".join(redact_text(line) for line in selected), encoding="utf-8")


def extract_nfs_events(src: pathlib.Path, dst: pathlib.Path, max_lines: int = 15000) -> int:
    """Extract all NFS16/ActivationUI, process, debug-register, and SEH events across the entire log."""
    noise_re = re.compile(
        r"(GetEnvironmentVariableW|ExpandEnvironmentStringsW|RtlGetExtendedContextLength2|"
        r"netprofm:list_manager_GetConnectivity|register_module_exception_directory|"
        r"trace:loaddll:build_module|NtQueryInformationProcess \(0xffffffffffffffff,0x00000003,|"
        r"EXCEPTION_WINE_NAME_THREAD)"
    )
    # Global events kept even for non-NFS16 TIDs (strictly excludes noisy RtlUnwindEx from EADesktop)
    global_event_re = re.compile(
        r"(NFS16|dbrv|ActivationUI|NtCreateUserProcess|CreateProcessInternalW|NtTerminateProcess|"
        r"SetEnvironmentVariable|set DR |get DR |SINGLE_STEP|cross-process ARM64EC debug|"
        r"80000004|debug_buffer|RtlIsEcCode|err:seh|err:ntdll|Game fix)",
        re.IGNORECASE,
    )
    tid_spawn_re = re.compile(r"NtCreateUserProcess.*(?:NFS16|ActivationUI).*?\btid\s+([0-9a-f]{4})\b", re.IGNORECASE)
    tid_load_re = re.compile(r"^([0-9a-f]{4}):trace:loaddll:build_module Loaded.*(?:NFS16|ActivationUI)", re.IGNORECASE)
    line_tid_re = re.compile(r"^([0-9a-f]{4}):")

    nfs_tids: set[str] = set()
    with src.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = tid_spawn_re.search(line)
            if m:
                nfs_tids.add(m.group(1).lower())
            m2 = tid_load_re.match(line)
            if m2:
                nfs_tids.add(m2.group(1).lower())

    out_lines: list[str] = [
        f"# Filtered NFS16/ActivationUI & DR/process timeline extracted from {src.name}\n",
        f"# Discovered NFS16/ActivationUI main TIDs: {', '.join(sorted(nfs_tids)) or '(none)'}\n\n",
    ]
    kept = 0
    with src.open("r", encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            if noise_re.search(line):
                continue
            tm = line_tid_re.match(line)
            tid_match = bool(tm and tm.group(1).lower() in nfs_tids)
            if tid_match or global_event_re.search(line):
                out_lines.append(f"L{lineno}: {redact_text(line)}")
                kept += 1
                if kept >= max_lines:
                    out_lines.append(f"\n# [Truncated after {max_lines} matched lines]\n")
                    break

    dst.write_text("".join(out_lines), encoding="utf-8")
    return kept


def cmd_collect_logs(args: argparse.Namespace) -> int:
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_archive = pathlib.Path(args.output) if args.output else (pathlib.Path.home() / f"nfs2015-armada-diag-{ts}.tar.gz")

    doctor_txt, doctor_json = build_doctor_report()

    run_dirs: list[pathlib.Path] = []
    if RUNS_DIR.is_dir():
        all_runs = sorted(
            [p for p in RUNS_DIR.iterdir() if p.is_dir() and not p.is_symlink()],
            key=lambda p: p.name,
        )
        if args.all:
            run_dirs = all_runs[-5:]
        elif all_runs:
            run_dirs = [all_runs[-1]]

    with tempfile.TemporaryDirectory(prefix="nfs2015-diag-bundle-") as tmp:
        stage = pathlib.Path(tmp) / f"nfs2015-armada-diag-{ts}"
        stage.mkdir(parents=True)

        (stage / "doctor-report.txt").write_text(redact_text(doctor_txt), encoding="utf-8")
        (stage / "doctor-report.json").write_text(
            redact_text(json.dumps(doctor_json, indent=2) + "\n"), encoding="utf-8"
        )

        triage_blocks: list[str] = []
        for rdir in run_dirs:
            dst_run = stage / "runs" / rdir.name
            dst_run.mkdir(parents=True)
            triage = analyze_run(rdir)
            triage_blocks.append(triage)
            (dst_run / "triage-summary.txt").write_text(redact_text(triage), encoding="utf-8")
            for fname in ("run-meta.json", "run-result.json", "fex-app-config.json", "proc-samples.jsonl", "dbrv-guard.txt"):
                src_f = rdir / fname
                if src_f.is_file():
                    (dst_run / fname).write_text(
                        redact_text(src_f.read_text(encoding="utf-8", errors="replace")),
                        encoding="utf-8",
                    )
            for plog in sorted(rdir.glob("steam-*.log")):
                copy_bounded_redacted(plog, dst_run / plog.name)
                extract_nfs_events(plog, dst_run / "nfs16-events.log")

        # Also pick up default ~/steam-1262540.log if present
        home_log = pathlib.Path.home() / f"steam-{APP_ID}.log"
        if home_log.is_file():
            copy_bounded_redacted(home_log, stage / f"home-steam-{APP_ID}.log")
            extract_nfs_events(home_log, stage / "home-nfs16-events.log")

        if triage_blocks:
            full_triage = "\n".join(triage_blocks)
            (stage / "TRIAGE-SUMMARY.txt").write_text(redact_text(full_triage), encoding="utf-8")
            print(full_triage, end="")
        else:
            print("No wrapped game runs found yet in ~/.cache/nfs2015-armada-fix/runs/.")
            print("Still bundled your system/prefix doctor report.")

        with tarfile.open(out_archive, "w:gz") as tf:
            tf.add(stage, arcname=stage.name)

    print("")
    print(f"Diagnostic bundle written to: {out_archive}")
    print("Emails and auth tokens were automatically redacted.")
    print("Share TRIAGE-SUMMARY.txt (or the .tar.gz bundle) so we can pinpoint the exact root cause!")
    return 0


def find_running_ea_processes() -> list[tuple[int, str]]:
    running: list[tuple[int, str]] = []
    proc_root = pathlib.Path("/proc")
    if not proc_root.is_dir():
        return running
    skip_pids = {str(os.getpid()), str(os.getppid())}
    target_exes = ("eadesktop.exe", "eabackgroundservice.exe", "nfs16.exe", "activationui.exe")
    target_comms = ("eadesktop.exe", "eabackgroundser", "nfs16.exe", "activationui.ex")
    for entry in proc_root.iterdir():
        if not entry.name.isdigit() or entry.name in skip_pids:
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip().lower()
            raw_args = (entry / "cmdline").read_bytes().split(b"\x00")
            args = [a.decode("utf-8", errors="replace") for a in raw_args if a]
        except OSError:
            continue
        if not args:
            continue
        matched = comm in target_comms
        if not matched:
            for tok in args[:3]:
                base = tok.replace("\\", "/").rsplit("/", 1)[-1].lower()
                if base in target_exes:
                    matched = True
                    break
        if matched:
            running.append((int(entry.name), " ".join(args)[:120]))
    return running


def cmd_backup_ea(args: argparse.Namespace) -> int:
    steam_roots = find_steam_roots()
    libs = find_steam_libraries(steam_roots)
    nfs = locate_nfs2015(libs)
    compat_dir = nfs["compat_dir"]
    if not compat_dir or not (compat_dir / "pfx").is_dir():
        print("ERROR: Could not find NFS 2015 prefix (compatdata/1262540/pfx).", file=sys.stderr)
        return 1
    pfx = compat_dir / "pfx"

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", args.name.strip()) if args.name else ts
    snap_dir = EA_BACKUP_DIR / label
    if snap_dir.exists():
        snap_dir = EA_BACKUP_DIR / f"{label}-{ts}"
    snap_dir.mkdir(parents=True, exist_ok=True)

    saved: list[str] = []
    dlf_files: list[str] = []
    for rel in EA_STATE_REL_PATHS:
        src = pfx / rel
        if not src.exists():
            print(f"  [skip] Not present yet: {rel}")
            continue
        dst = snap_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst, symlinks=True, ignore_dangling_symlinks=True)
        saved.append(rel)
        if rel.endswith("License"):
            dlf_files = sorted(p.name for p in dst.glob("*.dlf"))
        print(f"  [saved] {rel}")

    if not saved:
        shutil.rmtree(snap_dir, ignore_errors=True)
        print("ERROR: No EA license or session directories found in the prefix yet.", file=sys.stderr)
        return 1

    manifest = {
        "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "prefix": str(pfx),
        "saved_paths": saved,
        "dlf_files": dlf_files,
    }
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    latest = EA_BACKUP_DIR / "latest"
    try:
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        latest.symlink_to(snap_dir.name)
    except OSError:
        pass

    print("")
    print(f"EA license & session backup saved to: {snap_dir}")
    print(f"  .dlf licenses captured: {', '.join(dlf_files) or '(none)'}")
    print("Restore anytime with:  ./nfs2015-armada.sh restore-ea")
    return 0


def cmd_restore_ea(args: argparse.Namespace) -> int:
    if args.list:
        if not EA_BACKUP_DIR.is_dir():
            print("No EA backups found yet. Run './nfs2015-armada.sh backup-ea' after a clean login.")
            return 0
        snaps = sorted(p for p in EA_BACKUP_DIR.iterdir() if p.is_dir() and not p.is_symlink())
        if not snaps:
            print("No EA backups found yet.")
            return 0
        latest_target = os.readlink(EA_BACKUP_DIR / "latest") if (EA_BACKUP_DIR / "latest").is_symlink() else None
        print(f"Saved EA backups in {EA_BACKUP_DIR}:")
        for s in snaps:
            mark = "*" if s.name == latest_target else " "
            dlf_info = ""
            mf = s / "manifest.json"
            if mf.is_file():
                try:
                    m = json.loads(mf.read_text(encoding="utf-8"))
                    dlfs = m.get("dlf_files", [])
                    dlf_info = f" (dlf: {', '.join(dlfs) or 'none'})"
                except Exception:
                    pass
            print(f"  {mark} {s.name}{dlf_info}")
        return 0

    if not args.force:
        running = find_running_ea_processes()
        if running:
            print("ERROR: Close EA Desktop / Need for Speed before restoring EA session state:", file=sys.stderr)
            for pid, cmd in running:
                print(f"  pid {pid}: {cmd}", file=sys.stderr)
            print("Re-run with --force to override.", file=sys.stderr)
            return 1

    steam_roots = find_steam_roots()
    libs = find_steam_libraries(steam_roots)
    nfs = locate_nfs2015(libs)
    compat_dir = nfs["compat_dir"]
    if not compat_dir or not (compat_dir / "pfx").is_dir():
        print("ERROR: Could not find NFS 2015 prefix (compatdata/1262540/pfx).", file=sys.stderr)
        return 1
    pfx = compat_dir / "pfx"

    if args.source:
        cand = pathlib.Path(args.source)
        snap_dir = cand if cand.is_dir() else (EA_BACKUP_DIR / args.source)
    else:
        snap_dir = EA_BACKUP_DIR / "latest"

    if not snap_dir.exists():
        print(f"ERROR: Backup not found: {snap_dir}", file=sys.stderr)
        print("Run './nfs2015-armada.sh restore-ea --list' to see available backups.", file=sys.stderr)
        return 1
    snap_dir = snap_dir.resolve()

    restored = 0
    for rel in EA_STATE_REL_PATHS:
        src = snap_dir / rel
        if not src.is_dir():
            continue
        dst = pfx / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst, symlinks=True, ignore_dangling_symlinks=True)
        print(f"  [restored] {rel}")
        restored += 1

    if restored == 0:
        print(f"ERROR: Backup directory {snap_dir} contained no recognized EA state folders.", file=sys.stderr)
        return 1

    print("")
    print(f"Restored {restored} EA state folder(s) from: {snap_dir.name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nfs2015-armada.sh",
        description="Diagnostic & quick-fix helper for Need for Speed (2015) on Armada OS.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Inspect Armada OS, Proton versions, NFS 2015 files, and EA prefix health.")

    p_cp = sub.add_parser(
        "install-custom-proton",
        help="Download and install patched Armada Proton NFS2015 (cross-thread DR + RtlIsEcCode fixes) for Steam.",
    )
    p_cp.add_argument("--dry-run", action="store_true", help="Check latest release URL without downloading.")

    p_ap = sub.add_parser("install-armada-proton", help="Download and install latest official Armada Proton for Steam.")
    p_ap.add_argument("--dry-run", action="store_true", help="Check latest release URL without downloading.")

    p_fp = sub.add_parser("fix-prefix", help="Fix broken EA Desktop stub folder and disable EA IGO overlay DLLs.")
    p_fp.add_argument("--restore", action="store_true", help="Undo all prefix fixes.")
    p_fp.add_argument("--keep-overlay", action="store_true", help="Do not rename IGO64.dll / IGO32.dll.")

    p_be = sub.add_parser("backup-ea", help="Back up EA Desktop login session and .dlf activation license.")
    p_be.add_argument("--name", help="Optional backup label (defaults to UTC timestamp).")

    p_re = sub.add_parser("restore-ea", help="Restore saved EA Desktop login session and .dlf license.")
    p_re.add_argument("--from", dest="source", help="Backup name or path to restore (defaults to latest).")
    p_re.add_argument("--list", action="store_true", help="List saved EA backups.")
    p_re.add_argument("--force", action="store_true", help="Restore even if EA/NFS processes are running.")

    p_iw = sub.add_parser("install-wrapper", help="Install the Steam launch wrapper & hang monitor.")
    p_iw.add_argument("--profile", choices=list(PROFILES_INFO), default="baseline-diag", help="Initial test profile.")

    p_sp = sub.add_parser("set-profile", help="List or switch active compatibility test profile.")
    p_sp.add_argument("profile", nargs="?", choices=list(PROFILES_INFO), help="Profile name to activate.")

    p_cl = sub.add_parser("collect-logs", help="Analyze the latest run and package a redacted diagnostic bundle.")
    p_cl.add_argument("--all", action="store_true", help="Include up to the 5 most recent runs.")
    p_cl.add_argument("-o", "--output", help="Custom output .tar.gz path.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "doctor": cmd_doctor,
        "install-custom-proton": cmd_install_custom_proton,
        "install-armada-proton": cmd_install_armada_proton,
        "fix-prefix": cmd_fix_prefix,
        "backup-ea": cmd_backup_ea,
        "restore-ea": cmd_restore_ea,
        "install-wrapper": cmd_install_wrapper,
        "set-profile": cmd_set_profile,
        "collect-logs": cmd_collect_logs,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
