#!/usr/bin/env python3
"""Launch wrapper and hang-diagnostics monitor for Need for Speed (2015) on Armada OS.

Intended to be placed in Steam Launch Options for AppID 1262540 right after
armada-game-launch, for example:

    /usr/libexec/armada/armada-game-launch ~/.local/bin/nfs2015-armada-launch %command%

It applies a selectable compatibility test profile (stored in
~/.config/nfs2015-armada-fix/profile or overridden by NFS2015_PROFILE) and
captures lightweight process, thread, wchan, and Proton logs into
~/.cache/nfs2015-armada-fix/runs/<timestamp>/ so hangs after the Origin/EA login
screen can be diagnosed accurately.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
from typing import Any


APP_ID = "1262540"
CONFIG_DIR = pathlib.Path.home() / ".config" / "nfs2015-armada-fix"
CACHE_DIR = pathlib.Path.home() / ".cache" / "nfs2015-armada-fix"
RUNS_DIR = CACHE_DIR / "runs"

# Profiles to test systematically on Armada OS.
# Each profile specifies:
#   - description: human-readable purpose
#   - fex_config: keys merged into FEX_APP_CONFIG JSON (stored under ~/.cache so pressure-vessel sees it)
#   - env: environment variables exported before exec'ing the game
PROFILES: dict[str, dict[str, Any]] = {
    "play": {
        "description": "Clean gameplay mode: disables ir50_32.dll and turns off Proton/Wine debug logging for full performance.",
        "fex_config": {},
        "env": {
            "WINEDLLOVERRIDES": "ir50_32=d",
            "WINEDEBUG": "-all",
        },
    },
    "baseline-diag": {
        "description": "No compatibility overrides; captures Proton + Wine + process/hang diagnostics.",
        "fex_config": {},
        "env": {
            "PROTON_LOG": "1",
            "WINEDEBUG": "+seh,+unwind,+process,+loaddll",
        },
    },
    "ea-cpuid-fix": {
        "description": "Forces consistent non-AVX CPUID between 64-bit EA App and 32-bit ActivationUI.exe + hides hypervisor bit.",
        "fex_config": {
            "HideHypervisorBit": "1",
        },
        "env": {
            "PROTON_LOG": "1",
            "WINEDEBUG": "+seh,+unwind,+process,+loaddll",
            "FEX_HOSTFEATURES": "disableavx",
            "FEX_HIDEHYPERVISORBIT": "1",
        },
    },
    "denuvo-smc-full": {
        "description": "Switches FEX SMC checks from mtrack page-fault traps to full hash checks, hides hypervisor bit, fixes L1 cache growth, disables esync.",
        "fex_config": {
            "SMCChecks": "full",
            "HideHypervisorBit": "1",
            "TSOEnabled": "1",
            "HalfBarrierTSOEnabled": "1",
            "VectorTSOEnabled": "0",
            "MemcpySetTSOEnabled": "0",
            "Multiblock": "1",
            "DynamicL1Cache": "0",
            "ProfileStats": "0",
        },
        "env": {
            "PROTON_LOG": "1",
            "WINEDEBUG": "+seh,+unwind,+process",
            "FEX_SMCCHECKS": "full",
            "FEX_HIDEHYPERVISORBIT": "1",
            "FEX_TSOENABLED": "1",
            "FEX_HALFBARRIERTSOENABLED": "1",
            "FEX_VECTORTSOENABLED": "0",
            "FEX_MEMCPYSETTSOENABLED": "0",
            "FEX_MULTIBLOCK": "1",
            "FEX_DYNAMICL1CACHE": "0",
            "FEX_PROFILESTATS": "0",
            "PROTON_NO_ESYNC": "1",
        },
    },
    "denuvo-safe": {
        "description": "Maximum compatibility mode: full SMC checks, disableavx, no multiblock, full x87 precision, TSO on, sync primitives disabled.",
        "fex_config": {
            "SMCChecks": "full",
            "HideHypervisorBit": "1",
            "TSOEnabled": "1",
            "HalfBarrierTSOEnabled": "1",
            "VectorTSOEnabled": "1",
            "MemcpySetTSOEnabled": "1",
            "Multiblock": "0",
            "X87ReducedPrecision": "0",
            "DynamicL1Cache": "0",
            "ProfileStats": "0",
        },
        "env": {
            "PROTON_LOG": "1",
            "WINEDEBUG": "+seh,+unwind,+process",
            "FEX_SMCCHECKS": "full",
            "FEX_HIDEHYPERVISORBIT": "1",
            "FEX_HOSTFEATURES": "disableavx",
            "FEX_TSOENABLED": "1",
            "FEX_HALFBARRIERTSOENABLED": "1",
            "FEX_VECTORTSOENABLED": "1",
            "FEX_MEMCPYSETTSOENABLED": "1",
            "FEX_MULTIBLOCK": "0",
            "FEX_X87REDUCEDPRECISION": "0",
            "FEX_DYNAMICL1CACHE": "0",
            "FEX_PROFILESTATS": "0",
            "PROTON_NO_ESYNC": "1",
            "PROTON_NO_FSYNC": "1",
            "PROTON_NO_NTSYNC": "1",
        },
    },
    "ea-fast-boot": {
        "description": "Low-overhead run (WINEDEBUG=-all) with full SMC checks + disableavx to test if logging overhead caused the hang.",
        "fex_config": {
            "SMCChecks": "full",
            "HideHypervisorBit": "1",
            "TSOEnabled": "1",
            "HalfBarrierTSOEnabled": "1",
            "VectorTSOEnabled": "0",
            "MemcpySetTSOEnabled": "0",
            "Multiblock": "1",
            "DynamicL1Cache": "0",
            "ProfileStats": "0",
        },
        "env": {
            "PROTON_LOG": "1",
            "WINEDEBUG": "-all",
            "FEX_SMCCHECKS": "full",
            "FEX_HIDEHYPERVISORBIT": "1",
            "FEX_HOSTFEATURES": "disableavx",
            "FEX_TSOENABLED": "1",
            "FEX_HALFBARRIERTSOENABLED": "1",
            "FEX_VECTORTSOENABLED": "0",
            "FEX_MEMCPYSETTSOENABLED": "0",
            "FEX_MULTIBLOCK": "1",
            "FEX_DYNAMICL1CACHE": "0",
            "FEX_PROFILESTATS": "0",
            "PROTON_NO_ESYNC": "1",
        },
    },
    "dbrv-diag": {
        "description": "Fast FEX (Multiblock=1) + focused Wine trace (+seh,+process,+thread) to capture exact /dbrv= relaunch cause.",
        "fex_config": {
            "TSOEnabled": "1",
            "HalfBarrierTSOEnabled": "1",
            "VectorTSOEnabled": "0",
            "MemcpySetTSOEnabled": "0",
            "Multiblock": "1",
            "X87ReducedPrecision": "1",
        },
        "env": {
            "PROTON_LOG": "1",
            "WINEDEBUG": "+seh,+process,+thread",
            "FEX_TSOENABLED": "1",
            "FEX_HALFBARRIERTSOENABLED": "1",
            "FEX_VECTORTSOENABLED": "0",
            "FEX_MEMCPYSETTSOENABLED": "0",
            "FEX_MULTIBLOCK": "1",
            "FEX_X87REDUCEDPRECISION": "1",
        },
    },
}

WATCH_PROC_RE = re.compile(
    r"(?:^|[/\\\s\"'])(nfs16(?:\.exe)?|needforspeed|activationui(?:\.exe)?|eadesktop(?:\.exe)?|"
    r"eabackgroundservice(?:\.exe)?|ealauncher(?:\.exe)?|ealocalhostsvc(?:\.exe)?|link2ea(?:\.exe)?|"
    r"origin(?:thinsetup|clientservice)?(?:\.exe)?|igoproxy(?:64)?(?:\.exe)?|"
    r"wine(?:64)?(?:-preloader)?|wineserver|proton|fex(?:interpreter|loader)?)(?:$|[/\\\s\"':.])",
    re.IGNORECASE,
)


def select_profile() -> str:
    env_profile = os.environ.get("NFS2015_PROFILE", "").strip()
    if env_profile in PROFILES:
        return env_profile
    profile_file = CONFIG_DIR / "profile"
    if profile_file.is_file():
        saved = profile_file.read_text(encoding="utf-8", errors="ignore").strip()
        if saved in PROFILES:
            return saved
    return "baseline-diag"


def merge_fex_app_config(
    existing_path: str | None,
    overrides: dict[str, str],
    run_dir: pathlib.Path,
) -> tuple[str | None, dict[str, Any]]:
    """Merge overrides into Armada's FEX_APP_CONFIG JSON, writing under ~/.cache."""
    merged: dict[str, Any] = {"Config": {}}
    if existing_path and os.path.isfile(existing_path):
        try:
            with open(existing_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                merged = loaded
                if not isinstance(merged.get("Config"), dict):
                    merged["Config"] = {}
        except Exception as exc:
            merged["_load_error"] = str(exc)

    if overrides:
        merged["Config"].update(overrides)
        out_path = run_dir / "fex-app-config.json"
        out_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
        return str(out_path), merged

    return existing_path, merged


def read_proc_snapshot() -> list[dict[str, Any]]:
    """Inspect matching Wine/EA/NFS processes and their threads from /proc."""
    rows: list[dict[str, Any]] = []
    self_pid = str(os.getpid())
    proc_root = pathlib.Path("/proc")
    for entry in proc_root.iterdir():
        if not entry.name.isdigit() or entry.name == self_pid:
            continue
        pid = entry.name
        try:
            raw_cmd = (entry / "cmdline").read_bytes()
            cmdline = raw_cmd.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue

        haystack = f"{comm} {cmdline}"
        if not WATCH_PROC_RE.search(haystack):
            continue

        # Redact potential email addresses or tokens in command line arguments
        safe_cmd = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<EMAIL>", cmdline)
        safe_cmd = re.sub(r"(token|auth|ticket|password|passwd|secret)=[^ \t&]+", r"\1=<REDACTED>", safe_cmd, flags=re.IGNORECASE)

        status_info: dict[str, str] = {}
        try:
            for line in (entry / "status").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith(("State:", "Threads:", "VmRSS:", "VmSize:", "PPid:")):
                    k, _, v = line.partition(":")
                    status_info[k.strip()] = v.strip()
        except OSError:
            pass

        # Collect per-thread state, wchan, and CPU ticks (utime+stime)
        threads: list[dict[str, Any]] = []
        task_dir = entry / "task"
        try:
            for tentry in task_dir.iterdir():
                if not tentry.name.isdigit():
                    continue
                tid = tentry.name
                try:
                    tcomm = (tentry / "comm").read_text(encoding="utf-8", errors="replace").strip()
                    twchan = (tentry / "wchan").read_text(encoding="utf-8", errors="replace").strip()
                    tstat = (tentry / "stat").read_text(encoding="utf-8", errors="replace")
                    rparen = tstat.rfind(")")
                    fields = tstat[rparen + 2 :].split() if rparen != -1 else []
                    tstate = fields[0] if len(fields) > 0 else "?"
                    utime = int(fields[11]) if len(fields) > 11 else 0
                    stime = int(fields[12]) if len(fields) > 12 else 0
                    threads.append(
                        {
                            "tid": tid,
                            "comm": tcomm,
                            "state": tstate,
                            "wchan": twchan,
                            "cpu_ticks": utime + stime,
                        }
                    )
                except OSError:
                    continue
        except OSError:
            pass

        # Keep top 12 threads by CPU ticks so snapshots stay compact yet diagnostic
        threads.sort(key=lambda t: t["cpu_ticks"], reverse=True)
        rows.append(
            {
                "pid": int(pid),
                "comm": comm,
                "cmdline": safe_cmd[:400],
                "status": status_info,
                "thread_count": len(threads),
                "top_threads": threads[:12],
            }
        )
    rows.sort(key=lambda r: r["pid"])
    return rows


DBRV_RE = re.compile(r"/dbrv=(\d+)", re.IGNORECASE)


def terminate_nfs_loop(processes: list[dict[str, Any]], guard_file: pathlib.Path, dbrv_val: int, max_dbrv: int) -> None:
    """Stop NFS16.exe / ActivationUI.exe when /dbrv= exceeds max_dbrv to protect EA's 24h activation quota."""
    targets = [
        p for p in processes
        if any(tok in (p.get("comm", "") + " " + p.get("cmdline", "")).lower() for tok in ("nfs16", "activationui"))
    ]
    pids = [p["pid"] for p in targets]
    msg = (
        f"DBRV loop guard triggered at {datetime.datetime.now(datetime.timezone.utc).isoformat()}: "
        f"saw /dbrv={dbrv_val} (> NFS2015_MAX_DBRV={max_dbrv}). "
        f"Stopping PIDs {pids} to prevent EA EC:10502 activation burnout.\n"
    )
    try:
        guard_file.write_text(msg, encoding="utf-8")
    except OSError:
        pass
    print(f"[nfs2015-armada-launch] {msg}", file=sys.stderr, flush=True)

    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    time.sleep(1.5)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def monitor_loop(
    stop_event: threading.Event,
    out_path: pathlib.Path,
    guard_state: dict[str, Any],
    max_dbrv: int = 1,
    interval: float = 3.0,
    max_samples: int = 150,
) -> None:
    """Periodically record process and thread states while the game runs, and enforce /dbrv= guard."""
    samples = 0
    guard_file = out_path.parent / "dbrv-guard.txt"
    with out_path.open("a", encoding="utf-8") as fh:
        while not stop_event.is_set() and samples < max_samples:
            procs = read_proc_snapshot()
            snapshot = {
                "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "sample": samples,
                "processes": procs,
            }
            fh.write(json.dumps(snapshot) + "\n")
            fh.flush()
            samples += 1

            if max_dbrv > 0 and not guard_state.get("triggered"):
                for p in procs:
                    hay = p.get("cmdline", "")
                    if "nfs16" in hay.lower() or "activationui" in hay.lower():
                        m = DBRV_RE.search(hay)
                        if m and int(m.group(1)) > max_dbrv:
                            dbrv_val = int(m.group(1))
                            guard_state["triggered"] = True
                            guard_state["dbrv"] = dbrv_val
                            terminate_nfs_loop(procs, guard_file, dbrv_val, max_dbrv)
                            break

            stop_event.wait(interval)


def sanitized_env_summary(env: dict[str, str]) -> dict[str, str]:
    keep_prefixes = (
        "PROTON_",
        "WINE",
        "FEX_",
        "DXVK_",
        "VKD3D_",
        "MESA_",
        "TU_",
        "VK_",
        "STEAM_COMPAT_",
        "SteamAppId",
        "SteamGameId",
        "NFS2015_",
        "ARMADA_",
    )
    out: dict[str, str] = {}
    for k, v in sorted(env.items()):
        if k.startswith(keep_prefixes):
            out[k] = v
    return out


def main() -> int:
    if len(sys.argv) < 2:
        print(
            "Usage: nfs2015-armada-launch <command> [args...]\n"
            "Set Steam Launch Options for Need for Speed (2015) to:\n"
            "  /usr/libexec/armada/armada-game-launch ~/.local/bin/nfs2015-armada-launch %command%",
            file=sys.stderr,
        )
        return 2

    cmd = sys.argv[1:]
    profile_name = select_profile()
    profile = PROFILES[profile_name]

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / f"{ts}-{profile_name}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # Update 'latest' symlink for easy log collection
    latest_link = RUNS_DIR / "latest"
    try:
        if latest_link.is_symlink() or latest_link.exists():
            latest_link.unlink()
        latest_link.symlink_to(run_dir.name)
    except OSError:
        pass

    env = os.environ.copy()
    orig_fex_config = env.get("FEX_APP_CONFIG")
    new_fex_config, merged_fex = merge_fex_app_config(
        orig_fex_config, profile.get("fex_config", {}), run_dir
    )
    if new_fex_config:
        env["FEX_APP_CONFIG"] = new_fex_config

    for k, v in profile.get("env", {}).items():
        env[k] = v

    # Direct Proton log right into the run directory so it's easy to find & compare per run
    env["PROTON_LOG_DIR"] = str(run_dir)
    env["PROTON_LOG"] = "1"

    try:
        max_dbrv = int(env.get("NFS2015_MAX_DBRV", "1"))
    except ValueError:
        max_dbrv = 1

    meta = {
        "timestamp_utc": ts,
        "profile": profile_name,
        "profile_description": profile["description"],
        "max_dbrv_guard": max_dbrv,
        "command": cmd,
        "orig_fex_app_config": orig_fex_config,
        "effective_fex_app_config": new_fex_config,
        "merged_fex_config": merged_fex,
        "env": sanitized_env_summary(env),
    }
    (run_dir / "run-meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    guard_state: dict[str, Any] = {"triggered": False, "dbrv": None}
    stop_event = threading.Event()
    monitor_thread = threading.Thread(
        target=monitor_loop,
        args=(stop_event, run_dir / "proc-samples.jsonl", guard_state, max_dbrv),
        daemon=True,
    )
    monitor_thread.start()

    child: subprocess.Popen[bytes] | None = None

    def forward_signal(signum: int, _frame: Any) -> None:
        if child and child.poll() is None:
            try:
                child.send_signal(signum)
            except OSError:
                pass

    signal.signal(signal.SIGTERM, forward_signal)
    signal.signal(signal.SIGINT, forward_signal)

    start_time = time.monotonic()
    rc = 1
    try:
        child = subprocess.Popen(cmd, env=env)
        rc = child.wait()
    finally:
        stop_event.set()
        monitor_thread.join(timeout=2.0)
        elapsed = round(time.monotonic() - start_time, 2)
        result = {
            "exit_code": rc,
            "elapsed_seconds": elapsed,
            "dbrv_guard_triggered": guard_state["triggered"],
            "dbrv_guard_seen": guard_state["dbrv"],
            "finished_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        try:
            (run_dir / "run-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass

    return rc


if __name__ == "__main__":
    sys.exit(main())
