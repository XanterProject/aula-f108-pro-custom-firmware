# Porting the screen patch (mantikafasi, V1.08) to firmware 1.13

The V1.08 image ("AULA F108PRO Reset" package) is not available from AULA any more, so the port was done from
mantikafasi's documented addresses (docs/firmware-notes.md, patch.c, test_emu.py) by finding the same code in 1.13.
All addresses are flash offsets of the 1.13 image (`f634586a...cee9`). Tool: `python tools/fwdis.py IMAGE dis|callers|lit|func`.

| Item | V1.08 | 1.13 | Evidence in 1.13 |
|---|---|---|---|
| TFT data byte / command | 0x7800 / 0x7808 | same | function starts (`push`), 59 callers of 0x7800 from TFT init 0x789A and window 0x7A92, GPIO3 0x4004A000 DC pin |
| TFT window + RAMWR | 0x7A92 | same | reads panel offset 0x20000222, called from fillrect, blit and all draw-char variants |
| fillrect | 0x7B20 | same | calls 0x7A92 then 0x7800 in a loop |
| blit NOR->TFT | 0x7B82 | same | reads blit-idle flag 0x200002AC; 73 BL call sites (72 in V1.08) |
| panel offset | 0x20000222 | same | rotation 0x7822 stores the x/y offsets there |
| command dispatcher | 0x3FC0 | **0x3FC8** | switch on r0 (`cmp r0,#0x23/#0x15/#0x12/#5/#0x10/#0x11...`); single caller `bl 0x3FC8` at **0x41D2** in 0x41A2 |
| dispatcher caller | 0x419A | 0x41A2 | reads USB struct 0x20001340: b0 at +0x14, b1 at +0x15, u16 from +0x1C/+0x1D; writes status 1 / 0xFF to +0x17 (= data[3]) |
| feature report b0 (PKT) | 0x20001350 | **0x20001354** | = 0x20001340 + 0x14 (also what Fitertom's `rx_handler(base)` uses) |
| draw char / string / number | 0x12928 / 0x12A5A / 0x12A9E | **0x12DD4 / 0x12F06 / 0x12F4A** | same relative layout (+0x132, +0x176); char routine switches on sizes 12/16/18/20/24/32 |
| fonts 12 / 16 px | 0x154C3 / 0x15937 | **0x1599F / 0x15E13** | literals of the size 12 / 16 cases in 0x12DD4 (+0x4DC, as all fonts) |
| clock seconds digits call | 0xF84E | **0xF8D0** | `movs r0,#0xA5; movs r1,#0x2D` (x=165, y=45), value = time byte [+6], 2 digits, size 32, then `bl 0x12F4A` |
| UI event renderer | 0xF156 | **0xF1A2** | page != 0xD, blit idle, ring buffer 0x200020C5 with 100 entries (V1.08: 0x200020BF), switch via 0x1453A |
| its main-loop call | 0x826 | **0x920** | main loop 0x8FA..0x93A: `bl 0x468`, ..., `bl 0xDDC2/0xEA9C/0x6882` (Fitertom 0x910), `bl 0x10746` (Fitertom 0x91C), **`bl 0xF1A2`** |
| SysTick work | 0x93C | same | SysTick vector 15 = 0x8CC1, `bl 0x93C` at 0x8CCE; 0x93C contains Fitertom's 0x94C hook |
| full page redraw | 0xFFD8 | **0x100AE** | resets UI queue indices (0x20000204 +2/+3), posts events 0..0xB via 0x10096 (377 callers) |
| UI page byte | 0x2000022D | **0x2000022E** | compared with 0xD / 1 in the renderer and the clock code; Fitertom's `UI_B(6)` |
| blit idle flag | 0x200002A4 | **0x200002AC** | read by 0x7B82 and the renderer |
| patch state / tick counter | 0x20002E00 / 0x20002EE0 | same | Keil `__user_initial_stackheap` at 0x14224: heap 0x200027E8..0x200029E8, stack 0x200029E8..0x20002DE8; nothing is linked above 0x20002DE8 (RAM ends 0x20003000), same situation as in V1.08 (stack top 0x20002D00) |

## Merge layout (firmware/build.py)

- One code blob at 0x1A600 (stock rodata ends at 0x1A408; mantikafasi's 0x1A000 would overwrite stock data in 1.13).
  Link order: custom.c, stub.S (lighting), screen.c, then fn_macros.c (optional). Free flash up to the 0x3FFFC trailer.
- Hooks, all checked against the expected stock bytes before writing, and the patcher refuses any byte written twice:
  - lighting: 0x6600 (jump), 0x094C, 0x0910..0x091B, 0x091C, 0x2E84, 0x4BC0, 0x1A28, [0x333A]
  - screen: 73 x blit BL, 0x41D2, 0xF8D0, 0x0920, 0x8CCE
- RAM: lighting 0x200001F8..0x20000203, screen 0x20002E00..0x20002EE3. No overlap.
- Two tick counters stay separate (lighting: u16 at 0x200001F8 from 0x94C inside the SysTick work; screen: u32 at 0x20002EE0 from
  the caller at 0x8CCE). They run in the same interrupt, which is harmless.
- Screen overlay/takeover only acts on UI page 1; the lighting menu uses page 0x20 and draws with fillrect/draw-char, not blit.
