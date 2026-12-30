# Need for Speed (2015) — Armada OS Fix

One-command fix that makes **Need for Speed (2015)** (`NFS16.exe`, Steam AppID `1262540` and EA App standalone) boot and run smoothly on **Armada OS** (ARM64 handhelds such as Retroid Pocket 6 / Snapdragon Adreno).

Verified working on Armada OS (`aarch64`, Turnip Adreno 740, Mesa 26.3.1).

---

## Quick Install (1 Command)

Switch to **Desktop Mode** on your handheld (or connect over **SSH**), open **Konsole**, and run:

```bash
curl -fsSL https://raw.githubusercontent.com/mickenkng/nfs2015_armadaos_fix/main/install.sh | bash
```

Then in **Steam** (Gaming Mode or Desktop Mode):
1. **Restart Steam** so it detects the new compatibility tool.
2. Open **Need for Speed** (or your standalone **EA App** shortcut) → **Properties** → **Compatibility**.
3. Check **Force the use of a specific Steam Play compatibility tool** and select **Armada Proton NFS2015**.
4. Make sure **Launch Options** are clean (just `/usr/libexec/armada/armada-game-launch %command%` or blank — no debug wrapper needed for normal play).
5. Launch the game!

> **Note:** This installs **Armada Proton NFS2015** side-by-side in `~/.local/share/Steam/compatibilitytools.d/armada-proton-nfs2015/`. It never modifies Armada OS system files or overwrites official Armada Proton.

---

## What This Fix Solves

Need for Speed (2015) failed to boot after the EA/Origin login screen on ARM64 Linux due to two distinct bugs, both now fixed inside **Armada Proton NFS2015**:

1. **Denuvo `/dbrv=1..5` infinite relaunch loop (ARM64EC cross-thread debug registers)**
   - Denuvo's watcher thread arms hardware breakpoint register `Dr0`/`Dr7` on `NFS16.exe`'s main thread via cross-thread `NtSetContextThread` and expects `EXCEPTION_SINGLE_STEP`. Stock Wine + FEXCore ARM64EC only supported debug registers on the current thread (`self`), causing `NFS16.exe` to fail its check and loop `/dbrv=1` → `/dbrv=5` (and burning EA's 24-hour activation limit `EC:10502`).
   - Fixed by [`patches/FEX/0027-ARM64EC-Support-cross-thread-debug-register-callbacks.patch`](patches/FEX/0027-ARM64EC-Support-cross-thread-debug-register-callbacks.patch), [`patches/wine/0030-ntdll-Support-cross-thread-ARM64EC-debug-registers.patch`](patches/wine/0030-ntdll-Support-cross-thread-ARM64EC-debug-registers.patch), and [`patches/wine/0031-ntdll-Bounds-check-RtlIsEcCode-bitmap-lookup.patch`](patches/wine/0031-ntdll-Bounds-check-RtlIsEcCode-bitmap-lookup.patch).

2. **Startup crash in `dxdiagn.dll` → `ir50_32.dll` → `winedmo.dll`**
   - Right after initializing DXVK, `NFS16.exe` probes installed codecs via `dxdiagn.dll`. Wine's legacy Intel Indeo 5 codec (`ir50_32.dll`) aborted trying to delay-load `winedmo.dll!winedmo_create_video_decoder`.
   - Fixed automatically via built-in Armada Proton game fixes (`patches/game-fixes/nfs2015-disable-ir50-32.json` and `patches/game-fixes/ea-desktop-disable-ir50-32.json`), which set `WINEDLLOVERRIDES="ir50_32=d"` for both Steam AppID `1262540` and standalone EA App / `NFS16.exe`.

---

## Protecting Your EA Login & Avoiding `EC:10502`

EA enforces a strict 24-hour activation limit (`EC:10502`) if you repeatedly re-activate across Proton/CPUID changes.

Right after signing in to EA Desktop once (with **Keep me signed in** checked), back up your legitimate `.dlf` license and EA session:

```bash
~/nfs2015_armadaos_fix/nfs2015-armada.sh backup-ea
```

If you ever reset or change your prefix, restore it without re-entering credentials or burning an activation slot:

```bash
~/nfs2015_armadaos_fix/nfs2015-armada.sh restore-ea
```

---

## Performance Tips

- **Disable EA In-Game Overlay**: In EA App Settings → Application, turn off **In-Game Overlay** (or run `~/nfs2015_armadaos_fix/nfs2015-armada.sh fix-prefix` for the Steam prefix) to avoid extra stutter and controller hooks.
- **Turn off debug logging**: Make sure you are **not** running with `PROTON_LOG=1` or `WINEDEBUG=...` during normal gameplay.
- **Initial shader stutter**: Driving into new areas of Ventura Bay compiles Vulkan pipelines on the fly the first time; once cached by DXVK/Turnip, revisited areas run much smoother.

---

## Updating, Troubleshooting & Uninstall

Run the interactive menu anytime:

```bash
~/nfs2015_armadaos_fix/nfs2015-armada.sh
```

Or run subcommands directly:
- **Update custom Proton**: `./nfs2015-armada.sh install-custom-proton`
- **Check environment**: `./nfs2015-armada.sh doctor`
- **Repair Steam EA prefix** (fixes empty `EA Desktop?` folder & disables `IGO64`/`IGO32`): `./nfs2015-armada.sh fix-prefix` (undo with `--restore`)
- **Collect redacted diagnostic logs** (if troubleshooting an issue): `./nfs2015-armada.sh collect-logs`
- **Uninstall**: switch the game back to official **Armada Proton** in Steam Properties and remove `~/.local/share/Steam/compatibilitytools.d/armada-proton-nfs2015` and `~/nfs2015_armadaos_fix`.
