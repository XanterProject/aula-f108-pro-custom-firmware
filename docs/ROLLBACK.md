# Rollback and recovery plan (read before EVERY flash)

Status: written 2026-11-27 before the first flash; since then the rollback was proven on hardware (FLASH_LOG #1) and builds #2-#5 were flashed with this plan.

## What the keyboard runs now

- USB 0C45:800A, bcdDevice **0x0113**.
- The official updater the user downloaded on 2026-10-11 (`F108PRO firmware.exe`, SHA-256 `69d92591...2072`, updater
  resource "Build time 2026/05/16 17:37") carries an image (RCDATA 4000, SHA-256 `f634586a...cee9`) whose USB device
  descriptor says bcdDevice 0x0113 (descriptor at image offset 0x1460C, second copy at 0x8F84). So this exe is, with high
  probability, exactly the firmware on the keyboard today. (It cannot be proven from the PC side: stock firmware has no
  flash-read command.)
- This is also the base image of the Fitertom/Muji1412 lighting patch.

## Layer 1: normal rollback (the main plan)

1. Keep `vendor/rollback/ROLLBACK_AULA_F108Pro_v1.13_official.exe` (read-only copy, same SHA-256 as above) and a second
   copy OUTSIDE this PC (cloud / USB stick). Check the hash before use:
   `Get-FileHash .\ROLLBACK_AULA_F108Pro_v1.13_official.exe` -> `69D925913FC52746DB7B8C89027AABEBB431B595C8FE556D72386EE0B5BA2072`.
2. Close DeviceDriver.exe (`Stop-Process -Name DeviceDriver -Force`) and anything else using the keyboard.
3. Cable only (the updater does not work over 2.4G/BT), no hub, laptop on charger.
4. Run the rollback exe, press Start once, do not touch keyboard/cable until "Update successfully".
5. Re-apply settings (see "Settings" below).

The patches never touch the vector table, the bootloader, the updater protocol or the image trailer, so the stock
updater keeps working on a patched keyboard (both upstream projects report rollback this way).

## Layer 2: the application image does not start

- The updater is the Sonix ISP tool. Its embedded settings (`UISettings.ini` inside resource 4011) list the bootloader
  identity **0C45:7140 / 0C45:7141, chip SN32F290**, `CheckBootLoaderID=1`, `DeviceChangeCheck=1`. So if the keyboard
  enumerates as 0C45:7140/7141 (bootloader) instead of 0C45:800A, the same official updater should still be able to flash it.
  Check in Device Manager -> Details -> Hardware Ids.
- The image ends with the marker `55 55 AA AA` at 0x3FFFC (likely an "image valid" flag for the bootloader). Our builds must
  keep the last 4 bytes unchanged, and the build script will assert that.
- HardFault in this firmware triggers a system reset (mantikafasi notes), so a crashing patch looks like a reboot loop. If
  the keyboard keeps reconnecting: unplug, then run the rollback exe and press Start while it is plugged in; the updater
  sends the device into the bootloader itself.
- How to force the bootloader by hand (key held while plugging in, or a BOOT pin) is NOT known for this board. Do not
  guess; if ever needed, research it first (open item).

## Layer 3: worst case

The Sonix SN32F2xx boot ROM is separate from the application flash, and both upstream authors flash only application
space, so a hard brick is unlikely, but nobody has tested a failed flash. Physical recovery (SWD on the SN32F290) would need
opening the case; not planned.

## Settings: what a flash wipes

- Flashing erases the config pages 0x9000, 0x9400, 0x9800, 0x9C00, 0xAC00 (and 0x8000 area per mantikafasi's tool): Fn-layer,
  key remaps, stored lighting mode, macros. Before the first flash: screenshot / note every setting in the vendor app, and
  export the vendor profile if the app offers it. After a flash: reconnect the vendor app and re-apply.
- GIFs/clock/background live in the external NOR flash and survived flashing for both upstream authors.
- Once a patched build includes mantikafasi's `04 96` flash read, we can dump the config pages and bake them into later builds.

## Rules (both projects + ours)

- One build per flash. Every build: emulator tests green, SHA-256 of image and updater written down, user flashes by hand.
- Never send bootloader command 0x1F or vendor "mode blocks" from our tools.
- Never flash on low battery or over a hub; never unplug during "Start update...".
- Keep a log per flash in `docs/FLASH_LOG.md`: date, build hash, result, what was tested, rollback needed yes/no.
