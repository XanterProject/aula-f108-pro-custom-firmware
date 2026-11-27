# aula-f108-pro-custom-firmware (work in progress)

Merged community firmware patch for the AULA F108Pro (USB 0C45:800A, Sonix SN32F290): the lighting / direct-RGB patch by
[Fitertom](https://github.com/Fitertom/aula-f108-pro-custom-firmware) and [Muji1412](https://github.com/Muji1412/aula-f108-pro-custom-firmware)
plus the screen patch by [mantikafasi](https://github.com/mantikafasi/aula-f108-pro-patched-firmware), on firmware 1.13.

Status: phase 1-2 (inventory, rollback plan). Nothing to flash yet. See `docs/PHASE1_REPORT.md` and `docs/ROLLBACK.md`.

No vendor binaries are in this repository; the patcher will take your own copy of the official updater.
License: MIT for our code (to be added); the OpenRGB controller derived from Fitertom's work stays GPL-2.0+.

Layout: `tools/` our scripts (`fwimage.py` extract/hash/compare images, `hookcheck.py` check upstream hook sites on an image),
`docs/`, `vendor/` (git-ignored: your vendor files), `upstream/` (git-ignored: clones of the three upstream repos).
