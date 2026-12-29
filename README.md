# Need for Speed (2015) — Armada OS Fix & Diagnostics

Helper toolkit to diagnose, test quick fixes, and build an easy-to-install fix for **Need for Speed (2015)** (Steam AppID `1262540`) on **Armada OS** (ARM64 handhelds).

See [PLAN.md](PLAN.md) for the full 4-phase roadmap (from zero-compile quick fixes & hang diagnostics up to custom ARM64 Proton/FEXCore builds if required).

---

## Quick Start on Armada OS

Switch to **Desktop Mode** on your handheld (or connect over **SSH**) and open **Konsole**, then run:

```bash
curl -fsSL https://raw.githubusercontent.com/mickenkng/nfs2015_armadaos_fix/main/install.sh | bash
```

Or clone manually:

```bash
git clone https://github.com/mickenkng/nfs2015_armadaos_fix.git ~/nfs2015_armadaos_fix
cd ~/nfs2015_armadaos_fix
./nfs2015-armada.sh
```

Running `./nfs2015-armada.sh` with no arguments opens an interactive menu.

---

## Step-by-Step Guide

### 1. Install the Patched Armada Proton NFS2015 Build
This repo builds a custom side-by-side compatibility tool (**Armada Proton NFS2015**) on top of official Armada Proton via GitHub Actions ARM64, adding:
- **Cross-thread ARM64EC x64 debug registers** (`patches/FEX/0027` + `patches/wine/0030`) so EA/Denuvo's watcher thread can arm and query `Dr0–Dr7` on `NFS16.exe`'s main thread instead of looping `/dbrv=1..5`.
- **`RtlIsEcCode` bitmap bounds check** (`patches/wine/0031`) to prevent Denuvo exception-unwinder crashes.

Install it into Steam in one command (does not overwrite official Armada Proton):

```bash
./nfs2015-armada.sh install-custom-proton
```

Then restart Steam (or return to Gaming Mode) -> **Need for Speed** -> **Properties** -> **Compatibility** -> check **Force the use of a specific Steam Play compatibility tool** -> select **Armada Proton NFS2015**.

### 2. Repair the EA Desktop Prefix
Fixes the known empty `EA Desktop?` stub folder and disables EA's `IGO64.dll` / `IGO32.dll` overlay (fully reversible with `--restore`):

```bash
./nfs2015-armada.sh fix-prefix
```

### 3. Install the Launch Wrapper & Hang Monitor
```bash
./nfs2015-armada.sh install-wrapper
```

Copy the Steam Launch Options line it prints into **Need for Speed** -> **Properties** -> **General** -> **Launch Options**:

```text
/usr/libexec/armada/armada-game-launch ~/.local/bin/nfs2015-armada-launch %command%
```

*(Keep `/usr/libexec/armada/armada-game-launch` first so Armada Control's GPU/power/Turnip settings continue working.)*

### 4. Test Profiles in Order
Switch profiles anytime without touching Steam Launch Options:

```bash
./nfs2015-armada.sh set-profile <profile>
```

Recommended order to test:

| Profile | What it tests |
|---|---|
| `baseline-diag` | Pure **Armada Proton** + full diagnostics (test this first after switching from CachyOS Proton!) |
| `ea-cpuid-fix` | Adds `FEX_HOSTFEATURES=disableavx` + hides hypervisor bit (fixes 32-bit `ActivationUI.exe` vs 64-bit EA App CPUID mismatch) |
| `denuvo-smc-full` | Switches FEX SMC checks from `mtrack` page faults to `full` + hides hypervisor bit + `PROTON_NO_ESYNC=1` |
| `ea-fast-boot` | Same as `denuvo-smc-full` + `disableavx`, with `WINEDEBUG=-all` so debug logging cannot stall a cold Denuvo boot (wait up to 3–5 minutes on first run!) |
| `denuvo-safe` | Maximum compatibility fallback (disables multiblock, x87 reduced precision, esync/fsync/ntsync) |

> **Tip on EA rate limits (`EC:10502`)**:
> - Right after signing in to EA Desktop once (with **Keep me signed in** checked), run `./nfs2015-armada.sh backup-ea` to back up your `.dlf` license and EA Desktop login session. Restore them anytime without re-typing credentials or burning an activation slot via `./nfs2015-armada.sh restore-ea`.
> - The launch wrapper includes an automatic **`/dbrv=` loop guard** (`NFS2015_MAX_DBRV=1` by default): if `NFS16.exe` ever reaches `/dbrv=2`, it stops `NFS16.exe` / `ActivationUI.exe` automatically so a relaunch loop cannot burn 5 EA activations in one launch. Set `NFS2015_MAX_DBRV=0` in launch options if you ever want to disable it.

### 5. Collect Logs if It Still Hangs
If it still stays on a black screen / spinning loader after Origin/EA login, let it sit for **~90 seconds** (so the hang monitor captures CPU spin vs deadlock wait channels), close the game, and run:

```bash
./nfs2015-armada.sh collect-logs
```

This prints a **Triage Summary** right in your terminal and creates a redacted archive at `~/nfs2015-armada-diag-<timestamp>.tar.gz` (emails and auth tokens are automatically stripped). Share the summary (or bundle) so we can pinpoint the exact bug and build targeted FEX/Wine patches in Phase 3.

---

## Undo / Cleanup
- Restore EA prefix changes: `./nfs2015-armada.sh fix-prefix --restore`
- List / restore EA login & `.dlf` backups: `./nfs2015-armada.sh restore-ea --list` / `./nfs2015-armada.sh restore-ea`
- Remove wrapper: remove `~/.local/bin/nfs2015-armada-launch` from Steam Launch Options (back to `/usr/libexec/armada/armada-game-launch %command%`).
