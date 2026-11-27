# Flash log

One entry per flash. Rollback tool: `vendor/rollback/ROLLBACK_AULA_F108Pro_v1.13_official.exe`
(SHA-256 69d925913fc52746db7b8c89027aabebb431b595c8fe556d72386ee0b5ba2072, image f634586a...cee9, fw 1.13).

## #1 - unmodified Muji1412 patch (rollback test) - FLASHED OK, ROLLBACK OK (2026-11-27)

- Built 2026-11-27 with upstream `Muji1412/.../firmware/apply_patch.py` (commit 2cda0ca) from the user's 1.13 updater.
- Updater: `vendor/builds/AULA_F108Pro_Muji_CUSTOM.exe`, SHA-256 `527c4aeed77e5a771795647f265dab1e002e61779c644eaae509a090b6666802`
- Image: SHA-256 `91ebe7e0cbae124d15cdfe1ecc3b8931c1df4b2860c5399e0c102afc13b53567` (= upstream `patched_image_sha256`),
  4423 bytes changed, all at the hook sites (0x910-0x91F, 0x94C, 0x1A28, 0x2E84, 0x4BC0, 0x6600) and 0x1A600-0x1B79A; vectors and
  trailer `55 55 AA AA` unchanged; only RCDATA 4000 differs in the exe.
- Expected after flash: battery gradient above the arrow keys; knob after the home screen shows the SIDE LIGHT page.
- Then: roll back with the official 1.13 updater, confirm stock behaviour.
- Result: 2026-11-27 flashed by the user with the official updater UI, "works" (patch features visible). Rollback with the official 1.13 updater: works, keyboard back on stock.
  Conclusion: patched-updater flashing and stock rollback are proven on this unit. Direct RGB was not tested in this round.

## #2 - unmodified Muji1412 patch again (same image 91ebe7e0...) - FLASHED OK 2026-11-27, keyboard stays on it

Direct RGB over the cable (`tools/drgb_test.py`, hidapi, iface 3 / page 0xFF13), user watching:
- Test A `zones` 5 s and test B `rainbow` 10 s at 50 fps: colours and zones exactly as expected, stock lighting returns after release.
- SET_FEATURE of one 'RGBD' packet: median 0.22 ms, p99.9 0.41 ms, max 2.0 ms. **No stall > 20 ms in 16,300 frames** (~146,700 packets).
  (Stock live-frame path: ~5.5 ms waits per command and a 5 s hang every ~1,000-12,000 frames. Not yet enough frames to call the hang
  gone for good; a 30-60 min soak is the next measurement.)
- Back-to-back packets (no gap): ~0.06 % rejected at once with Windows error 0x1F (ERROR_GEN_FAILURE, i.e. the device STALLs the
  transfer, ~0.37 ms, no hang) - 41 of 64,800 in a 120 s soak at 60 fps. Probably the previous packet not yet consumed by the firmware.
- **With a 0.5 ms gap between packets: 0 errors** in 21,600 packets (also 0 with 1.0 ms). Frame cost then ~6.5 ms -> >100 fps possible.
  Recommendation for a host direct-RGB transport: 9 packets per frame, >= 0.5 ms between packets, resend the frame at least
  every ~1 s (the firmware falls back to stock lighting after ~1.3 s of silence), send the 0x80 release on exit.

## #3 - merged build (lighting + screen on 1.13) - FLASHED 2026-11-28, works (one upstream screen limitation)

- Built 2026-11-27 with `python -I firmware/build.py --stock <1.13 image> --variant merged` (ARM GNU 12.2.Rel1, SHA-256 of the toolchain
  zip verified against developer.arm.com). Same toolchain reproduces upstream Muji byte for byte (91ebe7e0..., and 818be430... with the
  pc-mac-toggle macros).
- Image `merged_41b1cc17.bin`: SHA-256 `41b1cc17f7e969075cca0dda0a9f2c5f27bb957a001f43020301d8d7e0397df8`, code 8323 bytes at
  0x1A600..0x1C683, 8280 bytes changed (all owned by a hook or the code blob; vectors + trailer unchanged).
- Updater: `vendor/builds/AULA_F108Pro_MERGED_41b1cc17.exe`, SHA-256 `626107206d81e697800ebe26d3884489c2e7a54f1be51ddbf99bae2764dc1e1e`
  (`tools/make_updater.py`, only RCDATA 4000 replaced, read back and verified).
- Emulator: `tests/test_screen_emu.py` 89/89 PASS (screen-only and merged), `tests/test_boot_emu.py` ALL PASS (boot + main loop + SysTick,
  stock commands identical through the real path 0x41A2, probe/fillrect through the real path, music overlay frames in the main loop,
  arrow-zone gradient, direct RGB reaches the LED planes, knob opens SIDE LIGHT page). Control: same boot test passes on pure Muji.
- Hardware check plan after flashing: (1) gradient above arrows + SIDE LIGHT page via knob (lighting), (2) `aula_screen.py probe` ->
  "patched firmware v5", (3) `aula_text.py` text takeover then `--release`, (4) music overlay demo on the clock page, (5) drgb zones.
- Result (2026-11-28, flashed by the user with the MERGED updater):
  (1) lighting OK: gradient above the arrows and the SIDE LIGHT page via the knob (user watched).
  (2) `aula_screen.py probe` -> "patched firmware v5".
  (3) `aula_text.py "MERGED 1.13"`: all 191 packets acked, no NACK; `--release` acked. Visually, on the clock page: the tops of the
      letters were cut, the "G" was cut horizontally and the seconds kept ticking over the text; after release the clock came back
      but pieces of the text stayed behind the background and some stock icons were broken until the user switched page and back.
      See "Upstream limitation: mode 1 on the clock page" below. (4) and (5) not run yet.

### Upstream limitation: mode 1 on the clock page (reproduced in the emulator)

`04 92 1` ("host owns the screen") only drops the 73 *blit* calls (background, GIF frames, icons). On the clock page the stock UI
renderer draws the date (y=7..24), the battery % (top right, via fillrect + chars) and the big `HH:MM:SS` (y=42..76) with the font
routine (opaque black cells), not with a blit, and the seconds are redrawn every second; so they paint over the host's picture.
`04 92 0` changes the mode only and triggers no redraw, so the host's pixels stay wherever the stock code does not repaint, until a
page change redraws everything. Our `screen.c` logic is identical to mantikafasi v5 (only addresses differ), so V1.08 behaves the
same. Emulator proof (scratch script, merged image): fill the screen green in mode 1, call the page redraw 0x100AE -> 21 TFT
windows from the char renderer (lr 0x12e1b) and fillrect (lr 0x7b41) land on the panel: exactly date, battery and clock digits;
after `04 92 0` there are 0 draw calls. Possible fix (our own change, needs a new build + flash): in mode 1 skip the seconds draw in
`sec_hook` and the stock renderer in `ui_hook` (or drop char draws), and call the page redraw on `04 92 0`. Untested on other pages:
on the GIF page every frame is a blit, so mode 1 should be clean there.

### Known upstream issue seen on hardware (2026-11-27, user): menu leftovers on fast knob turns

On the lighting menu pages (SIDE LIGHT / ARROWS), turning the knob fast leaves pieces of the previous screen: thin stripes, even
frozen clock digits on top of the menu (they do not tick, so they are stale pixels, not live drawing). The user rates it harmless.
Same picture in our emulator on pure Muji (stripes = pixels of the boot GIF the menu's clear did not cover), so it is upstream Muji
behaviour, not caused by the merge. Likely cause: Muji's `draw_all()` waits for the DMA blit and clears the screen once, but stock
UI events already queued (clock digits, icons, GIF frames) are still rendered by the stock renderer after the clear. Possible fix
later: drop/flush the stock UI queue on entering page 0x20, or redraw the menu once more after the queue drains. Low priority.
The cut letter "E" seen once in an emulator run is probably the same race (a stale draw over the title); not seen on hardware yet.

## #4 - merged build with the host page (fix for the mode 1 limitation above) - FLASHED 2026-11-28, all checks pass

- Change (ours, in `firmware/src/screen.c`; wire protocol unchanged): `04 92 1` now moves the UI to an own page 0x21 (like the
  lighting menu uses 0x20). On that page the stock renderer 0xF1A2 is not called and its queue (0x20000204, write/read at +2/+3) is
  emptied, so date / battery / clock digits can no longer paint over the host picture; blits stay dropped as before. The input queue
  (0x20000228) is ours there: a knob turn or press gives the screen back (so a crashed host app cannot leave the screen stuck).
  `04 92 0` (or the knob) returns through the stock page ring (GIF page + knob back -> clock page, clock page + knob forward -> GIF
  page; the same trick the lighting menu uses to leave its page), which repaints the whole page. If the firmware changes the page by
  itself while the host owns the screen (time sync, FN keys), host mode ends. From the lighting menu it returns to the clock page.
  Main loop wiring: 0x91C -> `input_hook` (screen) -> `ui_tick` (lighting menu) -> stock 0x10746; 0x920 -> `ui_hook` as before.
  State LAYOUT 5 -> 6 (4 new bytes). Probe still says v5; reply data[12] bit 0 = "host page" so hosts can tell the builds apart.
- Image `merged_e7682d55.bin`: SHA-256 `e7682d5529a3f8ce6225635d3fd69aaf4bde81003305ce9f0871b63697f2dba4`, code 8711 bytes at
  0x1A600..0x1C807. Updater `vendor/builds/AULA_F108Pro_MERGED_e7682d55.exe`, SHA-256
  `013208507b5f4aec72cc7133a342c0e7340f87dbfa555ab2c37db61e9d1cc20b`. Screen-only variant `screen_cb395ad3.bin` (cb395ad3...). Muji
  variant still reproduces upstream byte for byte (91ebe7e0...).
- Emulator: `tests/test_boot_emu.py` ALL PASS on merged and screen-only, incl. the new host-page checks: page 0x21 on `04 92 1`;
  after a queued stock page redraw the host picture is 100% intact; `04 92 0` and a knob turn return to the clock page, mode 0, page
  repainted with 0 host pixels left (host colour magenta; with green the overlay's own 0x07E0 progress bar was miscounted);
  page change by the firmware ends host mode; screen-only returns to the GIF page it came from; merged from the lighting menu returns
  to the clock page with the menu closed. Control: the same checks FAIL on the flashed build #3 (80% of the host picture left after a
  page redraw = the clock drawn over it, as seen on hardware). `tests/test_screen_emu.py` ALL PASS (87 checks) on both variants after
  updating its expectations (LAYOUT 6 magic; in mode 1 the stock renderer is now not called).
- Hardware check plan: (1) on the clock page `aula_text.py "MERGED 1.13"` -> clean full-screen text, no ticking seconds;
  (2) `--release` -> clock page fully repainted, no leftovers; (3) take over again, turn the knob -> clock page back;
  (4) take over from the GIF page, release -> GIF page back; (5) lighting quick check (gradient, SIDE LIGHT menu).
- Result (2026-11-28, flashed by the user; probe flags 0x1 = build #4; the user watched every labelled test):
  (1) clock page, text takeover: page 0x21 / mode 1, stays there (checked again after 12 s); no date, battery or ticking seconds.
      With upstream `aula_text.py` the tops of the letters were still cut and a dash + dot appeared at the very top: a HOST bug, see
      below. Re-sent with a strict sender (waits for data[3] = 1 on every packet): letters complete, no marks.
  (2) `04 92 0`: back to page 1, mode 0, clock page fully repainted, no leftovers.
  (3) takeover again, one knob click: clock page back (not the menu, not the GIF), page 1 / mode 0.
  (4) from the GIF page (0xC): takeover -> 0x21, `04 92 0` -> 0xC, GIF plays again.
  (5) lighting: arrow gradient, SIDE LIGHT menu (value changes apply), back to the clock: all OK.

### Host-side finding: never send the next feature report before the previous one is processed

The firmware handles a feature report in the main loop. The USB ISR stores every SET_REPORT into the same buffer (0x20001354), so a
packet sent while the main loop is still busy overwrites the previous one, and the reply status (1) is then written into byte 3 of
the NEW packet. Measured on hardware: a full-screen `04 90` clear takes 55..63 polls of 2 ms (110..130 ms); every other `04 91` row
packet is done by the first poll. Upstream `aula_text.py` (`aula_timesync.xfer`, non-strict) accepts the unprocessed echo as success
and keeps sending every ~4 ms, so the first ~25 packets after the clear (the top rows of the text) are lost, and one of them lands with
byte 3 (= y) overwritten by 1: that is the dash + dot at y=1. This explains the "cut tops" in the #3 test too (there the clock digits
cut the text in addition). Rule for any host: after each command poll GET_FEATURE until data[3] is 1
(ack) or 0xFF (nack), only then send the next one. Not a firmware bug; possible firmware hardening later (ack only after copying the
packet, or a busy flag), low priority.

### Observation: occasional 5 s SetFeature timeout (to investigate)

During the strict sends `HidD_SetFeature` twice failed with error 121 (semaphore timeout, ~5 s) in a row of ~350 packets (once at
packet 273 = a `04 91` row); a retry then succeeded and the keyboard state was fine. The strict sender issues the next SET_REPORT right
after the previous GET_FEATURE with no gap. Looks like the "rare 5-second hang" also seen with the stock live-lighting protocol (fixed there by a ~1 ms gap
after the "ready" reply), not specific to #4, but not proven: compare with a small gap (0.5..1 ms) and on stock/Muji before
concluding.

## #5 - merged build + screen fast path - FLASHED 2026-11-28, works

- Change (ours): 'S','C' feature reports are handled in the USB interrupt like 'RGBD' (entry 0x1A28 -> `srx_stub` -> `scr_rx`,
  everything else -> Muji's `rx_stub` -> stock). Drawn only on the host page (04 92 1); otherwise, or while the main loop draws
  (`mdraw`, set around 04 90 / 04 91) or a DMA blit is in flight, the packet is dropped and counted. Ops: 1 = up to 29 RGB565 pixels
  of a row; 2 = up to 424 pixels of a rectangle at 1 bit per pixel with fg/bg colours (text, icons). Counters: `04 98 2`. Probe
  flags 3 (bit1 = fast path). LAYOUT 7. Host tool: `tools/screen_fast.py` (strict command acks with a 1.5 ms gap, fast packets
  fire-and-forget with a 0.6 ms gap, then compares the firmware counters with what it sent).
- Image `merged_04826450.bin` (04826450a94f4aaf...), updater `vendor/builds/AULA_F108Pro_MERGED_04826450.exe`, SHA-256
  `845c616eb89bd05b38c76c0298b7dbc24c98ade68a1b5ea751171f23da4ac86d`. Screen-only `screen_657af541.bin`. Muji still identical.
- Emulator ALL PASS (merged + screen-only), new checks through the real interrupt entry: vendor packets still reach the stock
  code (r1 = 0x20000040, r2 = 1), 'SC' outside the host page dropped + counted, 29-px run and a 40x10 1-bit bitmap drawn pixel
  exact, 4 malformed kinds rejected + counted, DMA busy and mdraw -> dropped, RGBD through 0x1A28 still reaches the LEDs. Test
  harness: the LCD model now also sees direct SPI0_DR writes; lighting checks run on a fresh boot (long idle in the emulator lets
  stock code clear some LED planes, also on #4).
- Result (2026-11-28, flashed by the user, probe flags 3; user watched each labelled test):
  A. `screen_fast.py text "FAST 1.13"`: 16 fast packets in 0.02 s, firmware drawn 16 / dropped 0 / malformed 0; text complete,
     clock page back after release.
  B. `screen_fast.py bench --n 3`: 3 full-colour frames 240x135, 1215 packets each in 0.73 s (0.60 ms per packet = the host gap),
     USB errors 0, drawn 3645 / dropped 0 / malformed 0; no stripes, holes or shifts (each frame shifted 40 px on purpose). The user
     sees the frame paint top to bottom: 0.73 s per frame. Faster updates need fewer bytes (1-bit / palette ops, dirty rects).
  C. Takeover + one knob click: host page left after 2.1 s (= when the user turned it), page 1, mode 0. Then `drgb_test.py zones`
     5 s through the new chain 0x1A28 -> srx_stub -> rx_stub: 2250 packets, 0 errors, median 0.21 ms, max 0.4 ms (same as pure Muji).
     Zones as expected except the arrow zone showed RED for green: upstream Muji quirk, see below.

### Upstream Muji quirk: arrow-zone LEDs are G,R,B in direct RGB

The arrow zone LEDs (76, 77, 78, 79, 83) take the channels in G,R,B order: Muji's own zone renderer swaps them (`zput()` calls
`put(led, g, r, b)`), but the direct-RGB path (`rx_handler` -> `put()`) stores the packet's R,G,B as is. So a host must swap R and G for
those five LEDs (or the firmware could do it in rx_handler later). Not related to our changes (custom.c is upstream, unchanged); found
from the code after the user saw red instead of green, not re-tested on hardware.
- Extra check on #5 (2026-11-28): music overlay on the clock page (04 95/97 title of 50 chars, 04 94 keep-alive every second with
  the bar growing 0..240, then hide): 346 title frames in ~11 s (~30 fps), tps 1976, hidden cleanly; the user saw a smooth scroll,
  the growing bar, and an intact clock page after hiding. Also: the README build steps reproduce the flashed updater exactly
  (exe SHA-256 845c616e...).
