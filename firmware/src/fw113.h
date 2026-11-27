/* Stock addresses of the AULA F108Pro firmware 1.13 (bcdDevice 0x0113), image SHA-256 f634586a...cee9
 * (RCDATA 4000 of the official updater, the base of the Fitertom/Muji1412 lighting patch).
 *
 * The screen patch by mantikafasi was written for HFD80CP100 V1.08; the right column is where each item moved in 1.13.
 * Found by disassembly (tools/fwdis.py), see docs/PORT_1.13.md for the evidence of every line.
 *
 *  item                         V1.08      1.13
 *  TFT data byte                0x7800     0x7800
 *  TFT window + RAMWR           0x7a92     0x7a92
 *  fillrect                     0x7b20     0x7b20
 *  blit flash->TFT              0x7b82     0x7b82   (73 call sites in 1.13, 72 in V1.08)
 *  command dispatcher           0x3fc0     0x3fc8   (single call: 0x41ca -> 0x41d2)
 *  draw number                  0x12a9e    0x12f4a  (clock seconds call: 0xf84e -> 0xf8d0)
 *  UI event renderer            0xf156     0xf1a2   (main loop call: 0x826 -> 0x920)
 *  SysTick work                 0x93c      0x93c    (call at 0x8cce in both)
 *  full page redraw             0xffd8     0x100ae
 *  12 px font                   0x154c3    0x1599f
 *  16 px font                   0x15937    0x15e13
 *  UI page byte                 0x2000022d 0x2000022e
 *  blit idle flag               0x200002a4 0x200002ac
 *  feature report b0            0x20001350 0x20001354 (USB struct 0x20001340 + 0x14; reply status at +0x17)
 *  panel offset x/y             0x20000222 0x20000222
 */
#ifndef FW113_H
#define FW113_H

#define FW113_TFT_DATA     0x7800
#define FW113_TFT_WIN      0x7a92
#define FW113_FILLRECT     0x7b20
#define FW113_BLIT         0x7b82
#define FW113_DISPATCH     0x3fc8
#define FW113_DRAW_NUM     0x12f4a
#define FW113_UI_RENDER    0xf1a2
#define FW113_SYSTICK_WORK 0x093c
#define FW113_REDRAW       0x100ae
#define FW113_FONT12       0x1599f
#define FW113_FONT16       0x15e13

#define FW113_PAGE         0x2000022e
#define FW113_BLIT_IDLE    0x200002ac
#define FW113_PKT          0x20001354

/* Added for the host page (not in V1.08 patch.c; 1.13 only, same values the Fitertom/Muji1412 menu code uses):
 * input queue  (knob 8/9, press 0xC): idx write 0x2000022a, read 0x2000022b, 50 bytes at 0x20002129, consumed by 0x10746
 *              (main loop call at 0x91c; returns at once when the queue is empty), posted by 0x10716(ev)
 * render queue (what the renderer 0xf1a2 draws): idx write 0x20000206, read 0x20000207, 100 bytes at 0x200020c5,
 *              posted by 0x10096(ev) from ~377 places; 0xf1a2 takes one entry per call
 * page select  0x20000230 (the menu code writes it together with the page byte) */
#define FW113_UI_INPUT     0x10746
#define FW113_UI_POST      0x10716
#define FW113_UIQ_WR       0x2000022a
#define FW113_UIQ_RD       0x2000022b
#define FW113_UIQ_BUF      0x20002129
#define FW113_UIQ_N        50
#define FW113_RQ_WR        0x20000206
#define FW113_RQ_RD        0x20000207
#define FW113_PAGE_SEL     0x20000230

#endif
