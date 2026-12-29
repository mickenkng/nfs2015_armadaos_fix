# Roadmap: Making Need for Speed (2015) Playable on Armada OS (ARM64)

## Goal
Boot and run the Steam version of **Need for Speed (2015)** (AppID `1262540`, `NFS16.exe`) cleanly on **Armada OS** ARM64 handhelds, packaged as an **easy-to-install** fix that survives Armada OS OTA updates.

---

## Known Technical Failure Layers on ARM64 Proton + FEX

Need for Speed (2015) has two separate layers where ARM64 translation can hang after the Origin / EA login screen:

1. **EA App / Origin Online Activation (`Core\ActivationUI.exe`)**
   - **Proton ARM64EC patches**: Generic CachyOS Proton / GE-Proton builds lack several Armada-specific ARM64EC patches (EA hybrid module export redirect `wine/0025`, x64 debug registers `wine/0028` + `FEX/0017-0022`, RWX syscall write notifications `wine/0007-0009` + `FEX/0011`, and Denuvo inline syscall `rsp` handling `wine/0026`).
   - **32-bit vs 64-bit CPUID mismatch**: On ARM64EC/WoW64 FEX builds where 64-bit processes see AVX and 32-bit processes do not, `ActivationUI.exe` can reject the `.dlf` license fetched by 64-bit EA Desktop (`FEX_HOSTFEATURES=disableavx` workaround).
   - **EA Desktop prefix stub & overlay**: Steam's EA installer can leave a broken `EA Desktop?` stub directory or hang in `IGO64.dll` / `IGO32.dll`.

2. **2015-Era Denuvo Anti-Tamper in `NFS16.exe`**
   - **SMC / `VirtualProtect` thrashing**: 2015-era Denuvo re-protects and modifies its own code pages at high frequency. Under FEX's default `SMCChecks=mtrack`, every write triggers page-fault traps + JIT invalidation lock contention; switching to `SMCChecks=full` or patching FEX's SMC invalidation path may be required.
   - **Inline SMC & write-trap visibility**:
     - `FEX-Emu/FEX#2841` — inline self-modifying code inside a single basic block.
     - `FEX-Emu/FEX#6023` — `mtrack` write-protection (`PAGE_EXECUTE_READ`) exposed through `NtQueryVirtualMemory`.
   - **Wine ARM64EC exception unwinding**: Unbounded `RtlIsEcCode` lookups or stack/register mismatches when unwinding through Denuvo frames.

---

## Phased Execution Plan

### Phase 1 — Diagnostics & Zero-Compile Quick Fixes *(Current)*
- Ship `nfs2015-armada.sh` + `scripts/nfs2015_diag.py` + `scripts/nfs2015-armada-launch.py`.
- Install latest official **Armada Proton** (`armada-os/armada-proton`) into `~/.local/share/Steam/compatibilitytools.d/`.
- Repair known EA Desktop prefix issues (`EA Desktop?` stub + `IGO` overlay disable, fully reversible).
- Test curated FEX/Proton profiles (`baseline-diag`, `ea-cpuid-fix`, `denuvo-smc-full`, `denuvo-safe`, `ea-fast-boot`) while sampling live processes, thread CPU ticks, kernel `wchan` states, and `PROTON_LOG=1`.

### Phase 2 — Root-Cause Triage from Handheld Logs
- Analyze the captured `TRIAGE-SUMMARY.txt` + `proc-samples.jsonl` + `steam-1262540.log`:
  - **Did `NFS16.exe` spawn?** If not, isolate EA Desktop / `ActivationUI.exe`.
  - **High CPU spin in `NFS16.exe`?** Confirms Denuvo SMC / `mprotect` / JIT lock storm -> target FEXCore SMC patches.
  - **Sleeping on `futex` / exception loop?** Confirms Wine ARM64EC deadlock or unwinder crash -> target Wine `ntdll` patches.

### Phase 3 — Custom Patched FEXCore / Armada Proton *(If Phase 2 confirms a runtime bug)*
- Build on top of `armada-os/armada`'s `packages/armada-proton` recipe using Valve's `steamrt4/sdk/arm64-llvm` SDK in a **GitHub Actions `ubuntu-24.04-arm`** workflow.
- Apply only the exact FEXCore / Wine patches proven by Phase 2 logs (e.g., per-block SMC validation/batching, `NtQueryVirtualMemory` trap masking, inline SMC handling, or `RtlIsEcCode` bounds check).
- Publish compiled tarballs as GitHub Releases with SHA-256 checksums.

### Phase 4 — One-Click Easy Installer (and Optional Upstream PR)
- Update `install.sh` / `nfs2015-armada.sh` so any Armada OS user runs one command to install the custom Steam Compatibility Tool into `~/.local/share/Steam/compatibilitytools.d/`, apply the exact per-game config, and launch NFS 2015 from Gaming Mode.
- Optionally contribute the verified patches and `game-fixes/fixes/nfs-2015.json` upstream to `armada-os/armada`.
