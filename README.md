# aula-f108-pro-custom-firmware

[Русская версия](README.ru.md)

One community firmware patch for the **AULA F108 Pro** keyboard (wired USB `0C45:800A`, Sonix SN32F290) on the official
firmware **1.13**. It merges two upstream projects and adds a little of our own:

- **Lighting + direct RGB** by [Fitertom](https://github.com/Fitertom/aula-f108-pro-custom-firmware) and
  [Muji1412](https://github.com/Muji1412/aula-f108-pro-custom-firmware): battery gradient above the arrow keys, a SIDE LIGHT /
  ARROWS menu on the screen (knob), per-LED direct RGB from the PC (`RGBD` packets, wired and 2.4G), optional FN macros.
- **Screen control** by [mantikafasi](https://github.com/mantikafasi/aula-f108-pro-patched-firmware) (written for V1.08,
  ported here to 1.13): draw rectangles and pixels from the PC, take over the screen, a music overlay with a smooth scrolling
  title and progress bar on the clock page, usage rings, internal flash read for config backup.
- **Ours**: a dedicated *host page* (the PC owns the whole screen, nothing of the stock UI paints over it; the knob or a command
  gives it back with a full repaint), and a *fast path* that draws screen packets straight from the USB interrupt
  (a full-colour 240x135 frame in 0.73 s, text in a few hundredths of a second).

At runtime everything stays in RAM and on the screen: no command of the patch writes flash.

**This repository contains no AULA / Sonix code or firmware.** You build the flasher from your own copy of the official
updater; the build refuses any image other than the exact official 1.13 one.

> Flashing custom firmware is at your own risk. Read [docs/ROLLBACK.md](docs/ROLLBACK.md) first. The official updater restores the
> stock firmware (tested on our unit, see below).

## Status

Tested on one keyboard (wired), 2026-11-28. Each item was watched on the real device; details and numbers in
[docs/FLASH_LOG.md](docs/FLASH_LOG.md).

| Feature | Hardware result |
|---|---|
| Patched flasher, rollback with the official updater | works |
| Battery gradient, SIDE LIGHT / ARROWS menu | works |
| Direct RGB (`RGBD`) | 0.21 ms per packet, 0 errors in 2250 packets |
| Screen probe, fill, pixels, host page, knob / release | works, full repaint, no leftovers |
| Fast path | 3645 packets, 0 dropped; 0.73 s per full-colour frame |
| Music overlay (clock page) | ~30 fps scroll, clean hide |
| 2.4G / Bluetooth paths, FN macros, usage rings | not tested on hardware (rings: emulator only) |

Known upstream quirks: fast knob turns in the lighting menu can leave pieces of the previous screen until the next redraw
(harmless); arrow-zone LEDs are G,R,B in direct RGB (see below).

## Build the flasher

Requirements: Windows, Python 3 (`pip install pefile hidapi pillow`; tests also need `unicorn capstone`),
[ARM GNU Toolchain 12.2.Rel1](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads) (`arm-none-eabi`), either on `PATH`,
in `ARM_GNU_BIN`, or unpacked into `./toolchain/`. Use exactly 12.2.Rel1: with it the lighting-only variant is byte-identical to
upstream Muji1412.

1. Get the official AULA F108 Pro firmware updater 1.13 (`F108PRO firmware.exe`, SHA-256
   `69d925913fc52746db7b8c89027aabebb431b595c8fe556d72386ee0b5ba2072`) and keep an untouched copy for rollback.
2. Extract its firmware image (RCDATA 4000, SHA-256 `f634586a...cee9`):
   ```
   python tools/fwimage.py extract "F108PRO firmware.exe" stock_1.13.bin
   ```
3. Build the image (`merged` = both patches; `muji` and `screen` build either alone):
   ```
   python firmware/build.py --stock stock_1.13.bin --variant merged --out merged.bin
   ```
4. Put it into a copy of the official updater (the original file is not changed; the result is read back and verified):
   ```
   python tools/make_updater.py "F108PRO firmware.exe" merged.bin AULA_F108Pro_MERGED.exe
   ```
5. Flash: close the AULA driver app (`DeviceDriver.exe`) and anything else using the keyboard, cable only, run
   `AULA_F108Pro_MERGED.exe`, press Start, do not touch the keyboard until it reports success.

Rollback: run the untouched official updater the same way. Flashing resets the keyboard's stored settings.

## Talking to the patched keyboard

All packets are 64-byte HID feature reports (report id 0) on interface 3, usage page `0xFF13`.

**Command packets** (`04 xx ...`, handled by the firmware's main loop): send one, then poll GET_FEATURE until `data[3]` is
`01` (ack) or `FF` (nack), wait >= 1 ms, only then send the next. A packet sent earlier overwrites the previous one, and a SET sent
microseconds after the "ready" reply can hang the transfer for 5 s. A full-screen fill takes ~120 ms.

| Command | Meaning |
|---|---|
| `04 90 x0 y0 x1 y1 cH cL` | fill rectangle (inclusive, RGB565) |
| `04 91 x y n p0H p0L ...` | `n <= 28` pixels along row `y` |
| `04 92 mode clip` | `0` stock; `1` host page (PC owns the screen; knob turn/press gives it back); `2` GIF frames clipped to `clip` rows |
| `04 93` | probe: `data[8..11]` = `P A T 05`, `data[12]` = feature bits (1 host page, 2 fast path) |
| `04 94 show ttl px speed` | music overlay on the clock page: show/hide, seconds to live without refresh, bar 0..240, scroll px/s |
| `04 95 off n chars...` / `04 97 len` | write / commit the overlay title (<= 95 ASCII chars; longer than 29 scrolls) |
| `04 96 a2 a1 a0` | read 56 bytes of internal flash (config backup) |
| `04 98 part` | diagnostics: 0 overlay state, 1 frame counters, 2 fast-path counters (drawn, dropped, malformed) |
| `04 99 show ttl p5 pw s5[4] sw[4]` | usage rings instead of the left status icons on the clock page |

**Fast packets** (drawn in the USB interrupt, only on the host page, no reply): send with >= 0.5 ms between packets and check
`04 98 2` afterwards.

| Packet | Meaning |
|---|---|
| `'S' 'C' 01 x y n p0H p0L ...` | `n <= 29` RGB565 pixels along row `y` |
| `'S' 'C' 02 x y w h fgH fgL bgH bgL bits...` | `w*h <= 424` pixels, 1 bit each (1 = fg), row-major, bit 0 first |

**Direct RGB**: `'R' 'G' 'B' 'D' first count flags 00 R G B ...` (`count <= 18`, LEDs 0..146, `flags` 0x80 = back to stock
lighting; stock lighting also returns after ~1.3 s without packets). The five arrow-zone LEDs (76, 77, 78, 79, 83) take G,R,B:
swap R and G for them.

Reference host tools: [tools/screen_fast.py](tools/screen_fast.py) (text, images, benchmark), [tools/drgb_test.py](tools/drgb_test.py)
(direct RGB). mantikafasi's `host/` scripts (music overlay, time sync, usage rings) work with this firmware too; for bulk drawing
prefer the fast path, `aula_text.py` sends faster than the firmware answers and loses packets.

## Tests

The whole firmware runs in a Unicorn emulator (model of the SN32F290 and the ST7789 screen by Muji1412):
```
python tests/test_boot_emu.py stock_1.13.bin merged.bin firmware/_build/patch.syms.json
python tests/test_screen_emu.py stock_1.13.bin merged.bin firmware/_build/patch.syms.json
```
They boot the image, run the main loop with SysTick, send packets through the real USB paths and check screen pixels and LED
planes, with the stock image as a control.

## Repository layout

- `firmware/` build script, linker script, sources (`custom.c`, `stub.S`, `fn_macros*` from Fitertom/Muji1412; `screen.c`,
  `ring_table.h`, `gen_ring.py` from mantikafasi, ported; `fw113.h`, `scr_stub.S` ours), `macros/` examples.
- `tools/` image extract/compare, disassembly helpers, updater writer, host tools.
- `tests/` emulator tests. `docs/` port notes for 1.13, rollback, flash log, phase 1 report.

## Credits and license

MIT, see [LICENSE](LICENSE). Lighting patch and emulator model © Fitertom and contributors, including Muji1412; screen patch ©
mantikafasi and contributors; both MIT. Port to 1.13, merge, host page and fast path: XanterProject. Thanks to all three upstream
projects: this work exists because they reverse-engineered the keyboard first.
