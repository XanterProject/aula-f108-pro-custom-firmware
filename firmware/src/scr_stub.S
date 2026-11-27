@ Screen fast path entry, USB interrupt (our code; same entry point and convention as the Fitertom/Muji1412 rx_stub).
@ Called by the BL at 0x1A28 instead of "ldr r1,=0x20000040; movs r2,#1" (stock: mark "feature report pending").
@ r4 = USB buffer 0x20001340 (feature report from +0x14). r0 and r3 are free here (rx_stub clobbers them too).
@   scr_rx() != 0: our packet, already handled -> skip the stock processing (continue at 0x19EA, like rx_stub)
@   otherwise: merged build -> rx_stub (direct RGB, then stock) with the original return address; screen-only -> stock.
.syntax unified
.thumb
.global srx_stub
.thumb_func
srx_stub:
    push {r4, r5, r6, r7, lr}
    mov  r0, r4
    bl   scr_rx
    cmp  r0, #0
    bne  1f
    pop  {r4, r5, r6, r7}
    pop  {r3}
#ifdef CHAIN_LIGHT
    mov  lr, r3                 @ rx_stub returns through lr: give it the stock return address
    ldr  r3, =rx_stub
    bx   r3                     @ rx_stub is a .thumb_func, so its address already has bit 0 set
#else
    ldr  r1, =0x20000040        @ the two replaced instructions, then back to the stock code
    movs r2, #1
    bx   r3
#endif
1:  pop  {r4, r5, r6, r7}
    pop  {r3}
    ldr  r3, =0x000019EB
    bx   r3
.ltorg
