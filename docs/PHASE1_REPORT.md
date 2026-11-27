# Phase 1-2 report: inventory and safety (2026-11-27)

Project: merged custom firmware for the AULA F108Pro (lighting patch by Fitertom/Muji1412 + screen patch by mantikafasi).
Future GitHub repo: `XanterProject/aula-f108-pro-custom-firmware` (not created yet). Folder: `V:\MyProject\AULA-F108Pro-Firmware`.
No flashing was done. No vendor binary is (or will be) committed: `vendor/` and `upstream/` are git-ignored.

## 1. Upstream sources (cloned into `upstream/`, read, nothing executed)

| Repo | Commit | Date | Base image |
|---|---|---|---|
| Fitertom/aula-f108-pro-custom-firmware | d50d25d | 2026-10-06 | `f634586a...cee9` |
| Muji1412/aula-f108-pro-custom-firmware | 2cda0ca | 2026-10-17 | same; differs from Fitertom only by FN macros (`fn_macros.c`, `fn_macros_cfg.py`, hook 0x333A, docs 09) |
| mantikafasi/aula-f108-pro-patched-firmware | 9ec3d42 | 2026-11-15 | prefix `986b96a324aa05bd` ("AULA F108PRO Reset", HFD80CP100 V1.08, 2025-05-10) |

Read fully: both patchers/builders (`apply_patch.py`, `build_firmware.py`, `stub.S`, `link.ld`, mantikafasi `build_all.py`,
`build.py`, `build_patch.py`, `toolchain.py`, `fwlib.py`, `make_flasher.py`, `make_kit.py`, `make_config_patch.py`) and the docs.
They only read local files and write new files; no network access, no flashing. Toolchains differ: GNU arm-none-eabi 12.2
(Fitertom) vs clang/lld (mantikafasi). Emulator tests need `unicorn` (not installed yet; phase 3).

Fitertom issue #1 (2026-11-11): "Current official updater no longer contains the patched build". The only copy offered there is a
Google Drive link from a third party; we did not touch it.

## 2. Vendor files supplied by the user (`vendor/`)

| File | SHA-256 | What it is |
|---|---|---|
| `F108PRO firmware.exe` (downloaded 2026-10-11) | `69d925913fc52746db7b8c89027aabebb431b595c8fe556d72386ee0b5ba2072` | Sonix ISP updater 2.1.2.11, resource "Build time 2026/05/16 17:37". **Identical to Fitertom's `stock_exe_sha256`.** |
| -> RCDATA 4000 (256 KB) | `f634586ac9a5be839905272e636c1303927d5ecb4a524ff9dc4d04bc5bcacee9` | **= Fitertom/Muji base image.** USB descriptor inside: 0C45:800A, **bcdDevice 0x0113** |
| -> RCDATA 4011 (zip) | - | updater UI skin + `SN32F290.hex` (a different, unrelated firmware: SP 0x20002B18, reset 0x7EE5; template leftover, not flashed by this updater) + `UISettings.ini` (bootloader IDs 0C45:7140/7141) |
| `AULA F108Pro Driver.exe` | `6d13048c7d5bdaeb32b505be7d77235313ce43be2dcd907a12425be217eeb9af` | Inno Setup installer of the vendor app 1.0.0.2. No firmware inside. |

Missing: the "AULA F108PRO Reset" package (mantikafasi's base) and the updater that AULA offers TODAY (per issue #1 it changed
after October). The vendor app's firmware version string was not given yet.

## 3. Which version is what

- **Keyboard now: v1.13** (bcdDevice 0x0113) - and the user's updater carries a 1.13 image. So the keyboard almost certainly runs
  exactly the Fitertom/Muji base. The lighting patch therefore needs **no porting** for this keyboard.
- **mantikafasi base: V1.08 (2025-05-10)**, i.e. older than what the keyboard runs.
- **"Current official" on the AULA site:** unknown, possibly newer than 1.13 (issue #1). Needs the file from the user.

### How far 1.13 is from V1.08 (from mantikafasi's documented addresses; we do not have the V1.08 image yet)

| Item | V1.08 (mantikafasi) | 1.13 (user) |
|---|---|---|
| code+rodata end | 0x19F2C | 0x1A408 (+1244 B) |
| initial SP | 0x20002D00 | 0x20002DE8 |
| TFT cmd/data/window/fillrect/blit 0x7800..0x7B82, SysTick work 0x93C, its call at 0x8CCE | - | **same addresses** |
| `bl blit` call sites | 72 | 73 (one more) |
| command dispatcher `0x3FC0`, its call at 0x41CA | present | moved (no BL to 0x3FC0) |
| UI renderer 0xF156 / call at 0x826, seconds digits call 0xF84E, draw-char 0x12928 | present | moved (draw-char is 0x12DD4 per Fitertom, +0x4AC) |
| UI page byte | 0x2000022D | 0x2000022E (Fitertom's `UI_B(6)`) |
| DMA/blit idle flag | 0x200002A4 | 0x200002AC |
| USB packet buffer | 0x20001350 | 0x20001340 (Fitertom `rx_stub` r4) |

Conclusion: same code base, low half mostly identical, upper half shifted by a few hundred bytes, RAM variables shifted by 1-8
bytes. A precise diff (`tools/fwimage.py compare`) needs the V1.08 image from the Reset package.

`tools/hookcheck.py` on the 1.13 image: all 10 Fitertom/Muji expectations hold; 6 of 7 mantikafasi expectations fail (as expected:
their build refuses this image).

## 4. Merge conflicts found

1. **Code area.** mantikafasi links at 0x1A000, which in 1.13 is still stock rodata (ends 0x1A408), and overlaps Muji's 0x1A600+.
   Merged build: one linker script, one blob at 0x1A600 (or 0x1A800) - free space up to 0x3FFFC is ~151 KB, plenty.
2. **Trailer** `55 55 AA AA` at 0x3FFFC must stay untouched (assert in the build).
3. **RAM.** Fitertom state 0x200001F8..0x20000203 (verified unused in 1.13 by its author). mantikafasi state 0x20002E00..0x20002EE3 was
   above the V1.08 stack top (0x20002D00); in 1.13 SP starts at 0x20002DE8 and RAM ends at 0x20003000, so 0x20002DE8..0x20003000 must
   be checked for other users before reusing it (open item).
4. **Timers.** Fitertom hooks 0x94C (1 kHz counter), mantikafasi hooks the SysTick work call at 0x8CCE (tick counter). Different
   sites, compatible; merge into one shared tick counter.
5. **Screen.** mantikafasi re-routes all blit calls (host takeover drops firmware blits) and draws overlays on page 1; Fitertom adds
   menu pages SIDE LIGHT / ARROWS (page 0x20) drawn with fillrect/draw-char. Rule needed: takeover/overlay only on page 1 (as now),
   Fitertom pages unaffected; check Fitertom pages do not use blit for anything the takeover would drop.
6. **USB.** Fitertom intercepts in the USB ISR (0x1A28, `'RGBD'` packets only); mantikafasi hooks the main-loop dispatcher (`04 90..99`).
   Different paths and different ids: no conflict, but the merged `rx_stub` must pass `04 9x` through untouched.
7. **Main loop.** Fitertom replaces 0x910..0x91B (render) and 0x91C (UI tick); mantikafasi replaces 0x826 (UI renderer, which moved in
   1.13). Need to locate the 1.13 equivalent and make sure the two UI hooks do not double-render.
8. **Toolchain/tests.** Two compilers and two unicorn harnesses tied to different base images. Pick one (GNU arm-none-eabi, like Fitertom)
   and port mantikafasi's `test_emu.py` checks to the 1.13 image.
9. **OpenRGB** part of Fitertom is GPL-2.0+: keep it in its own folder with its license, rest MIT.

## 5. 5-second hang (stretch goal) - first relevant facts

The direct-RGB path is handled inside the USB SET handler at 0x1A28 (before the main loop), while the stock live-frame path (`04 20`)
goes through the main-loop dispatcher. That matches the hypothesis that the hang is in the hand-off between the USB handler and the
main loop. Disassembly of 0x19EA..0x1B20 and the dispatcher in 1.13 is the place to look (phase 3+).

## 6. Rollback

See [ROLLBACK.md](ROLLBACK.md). Short: the user's own `F108PRO firmware.exe` is a 1.13 updater = current keyboard firmware, kept as a
read-only copy in `vendor/rollback/` (keep a 2nd copy off this PC). Bootloader IDs 0C45:7140/7141 are known from the updater's
settings. Settings (Fn layer, lighting) are wiped by any flash: record them before the first flash.

## 7. Estimate

| Step | Effort (sessions) | Notes |
|---|---|---|
| A. Port screen patch V1.08 -> 1.13 | 1-2 | ~10 functions, ~5 RAM vars, 77 call sites, fonts; signature matching is easy because the code base is the same. Much easier with the V1.08 image (Reset package) for a byte-level diff. |
| B. Merge both on 1.13, one toolchain, one emulator suite | 1-2 | conflicts above; FN macros optional build flag |
| C. Hardware tests by the user | 1 flash per build | lighting-only build first (= upstream Muji, zero risk of porting errors), then merged build |
| D. Port to a newer official firmware (only if AULA now ships > 1.13) | +2-3 | both patches need full re-location; worth it only if the new version fixes something we care about |
| E. Publish (README EN/RU, credits, patcher taking the user's own exe) | 1 | |

## 8. Decisions needed from the user

1. Target version: stay on **1.13** (what the keyboard runs, what Fitertom/Muji target) or chase whatever AULA ships today?
   Recommendation: 1.13 now; check the current AULA updater only to know whether it is newer.
2. Get the "AULA F108PRO Reset" package (for mantikafasi's V1.08 image: precise diff, emulator parity) and the current updater
   from the official AULA download page (aulastar.com -> Downloads -> their Google Drive links). Put them into `vendor/`.
3. Tell the firmware version string shown in the vendor app.
4. First hardware step: optionally flash the unmodified Muji build (built from source by us, hash-identical to upstream) to confirm
   rollback works on this unit before any merged build.

## 9. User decisions (2026-11-27)

- Target: **firmware 1.13** (what the keyboard runs). The current AULA updater is fetched only to learn whether it is newer.
- First hardware step: **unmodified Muji build** (built from source here, hash-checked against upstream `patched_image_sha256`),
  flashed by the user, then rolled back with the official 1.13 updater to prove rollback on this unit. Only after that: the
  ported screen patch and the merged build, one build per flash, emulator first.
- The "AULA F108PRO Reset" package is not on the AULA download page (user, 2026-11-27). We do without the V1.08 image: the 1.13
  updater is both the rollback tool and the carrier for patched images (same Sonix ISP tool, image in RCDATA 4000, the way Fitertom
  does it). The screen patch is ported by signatures from mantikafasi's documented addresses, `patch.c` and `test_emu.py`.

## 10. Phase 3-4 status (2026-11-27, same day)

Screen patch ported to 1.13 (docs/PORT_1.13.md) and merged with the lighting patch (firmware/build.py). All emulator tests pass;
merged updater ready for the first hardware test (docs/FLASH_LOG.md #3).
