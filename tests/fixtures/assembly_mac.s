	.build_version macos, 13, 0
	.section	__TEXT,__literal16,16byte_literals
	.p2align	4, 0x0                          ; -- Begin function _ZN6shapes3sumEii
lCPI0_0:
	.long	0                               ; 0x0
	.long	1                               ; 0x1
	.long	2                               ; 0x2
	.long	3                               ; 0x3
	.section	__TEXT,__text,regular,pure_instructions
	.globl	__ZN6shapes3sumEii
	.p2align	2
__ZN6shapes3sumEii:                     ; @_ZN6shapes3sumEii
Lfunc_begin0:
	.cfi_startproc
; %bb.0:
	.file	1 "/tmp/asmtry/src/build" "../shapes.cpp"
	.loc	1 10 5 prologue_end             ; ../shapes.cpp:10:5
	cmp	w1, #1
	b.lt	LBB0_3
; %bb.1:
	cmp	w1, #4
	b.hs	LBB0_4
; %bb.2:
	.loc	1 0 5 is_stmt 0                 ; ../shapes.cpp:0:5
	mov	w9, #0                          ; =0x0
	mov	w8, #0                          ; =0x0
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	b	LBB0_13
LBB0_3:
	.loc	1 12 5 is_stmt 1                ; ../shapes.cpp:12:5
	mov	w0, #0                          ; =0x0
	ret
LBB0_4:
	.loc	1 0 5 is_stmt 0                 ; ../shapes.cpp:0:5
	adrp	x10, lCPI0_0@PAGE
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	cmp	w1, #16
	b.hs	LBB0_6
; %bb.5:
	.loc	1 0 5                           ; ../shapes.cpp:0:5
	mov	w9, #0                          ; =0x0
	mov	w8, #0                          ; =0x0
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	b	LBB0_10
LBB0_6:
	.loc	1 0 5                           ; ../shapes.cpp:0:5
	and	w11, w1, #0xc
	and	w9, w1, #0x7ffffff0
	fmov	s0, w0
	movi.2d	v1, #0000000000000000
	movi.4s	v2, #4
	ldr	q3, [x10, lCPI0_0@PAGEOFF]
	movi.4s	v4, #8
	movi.4s	v5, #12
	movi.4s	v6, #16
	and	w8, w1, #0x7ffffff0
	movi.2d	v7, #0000000000000000
	movi.2d	v16, #0000000000000000
	movi.2d	v17, #0000000000000000
LBB0_7:                                 ; =>This Inner Loop Header: Depth=1
	add.4s	v18, v3, v2
	add.4s	v19, v3, v4
	add.4s	v20, v3, v5
Ltmp0:
	.loc	1 4 14 is_stmt 1                ; ../shapes.cpp:4:14 @[ ../shapes.cpp:11:14 ]
	mul.4s	v21, v3, v0[0]
	mul.4s	v22, v18, v0[0]
	mul.4s	v23, v19, v0[0]
	mul.4s	v24, v20, v0[0]
Ltmp1:
	.loc	1 11 25                         ; ../shapes.cpp:11:25
	eor.16b	v21, v21, v3
	eor.16b	v18, v22, v18
	eor.16b	v19, v23, v19
	eor.16b	v20, v24, v20
	.loc	1 11 11 is_stmt 0               ; ../shapes.cpp:11:11
	add.4s	v1, v21, v1
	add.4s	v7, v18, v7
	add.4s	v16, v19, v16
	add.4s	v17, v20, v17
	add.4s	v3, v3, v6
	.loc	1 10 5 is_stmt 1                ; ../shapes.cpp:10:5
	subs	w8, w8, #16
	b.ne	LBB0_7
; %bb.8:
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	add.4s	v0, v7, v1
	add.4s	v0, v16, v0
	add.4s	v0, v17, v0
	addv.4s	s0, v0
	fmov	w8, s0
	cmp	w1, w9
	b.eq	LBB0_15
; %bb.9:
	.loc	1 0 5 is_stmt 0                 ; ../shapes.cpp:0:5
	cbz	w11, LBB0_13
LBB0_10:
	mov	x11, x9
	and	w9, w1, #0x7ffffffc
	movi.2d	v0, #0000000000000000
	mov.s	v0[0], w8
	fmov	s1, w0
	dup.4s	v2, w11
	ldr	q3, [x10, lCPI0_0@PAGEOFF]
	orr.16b	v2, v2, v3
	sub	w8, w11, w9
	movi.4s	v3, #4
LBB0_11:                                ; =>This Inner Loop Header: Depth=1
Ltmp2:
	.loc	1 4 14 is_stmt 1                ; ../shapes.cpp:4:14 @[ ../shapes.cpp:11:14 ]
	mul.4s	v4, v2, v1[0]
Ltmp3:
	.loc	1 11 25                         ; ../shapes.cpp:11:25
	eor.16b	v4, v4, v2
	.loc	1 11 11 is_stmt 0               ; ../shapes.cpp:11:11
	add.4s	v0, v4, v0
	add.4s	v2, v2, v3
	.loc	1 10 5 is_stmt 1                ; ../shapes.cpp:10:5
	adds	w8, w8, #4
	b.ne	LBB0_11
; %bb.12:
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	addv.4s	s0, v0
	fmov	w8, s0
	cmp	w1, w9
	b.eq	LBB0_15
LBB0_13:
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	mul	w10, w9, w0
LBB0_14:                                ; =>This Inner Loop Header: Depth=1
	.loc	1 11 25                         ; ../shapes.cpp:11:25
	eor	w11, w10, w9
	.loc	1 11 11 is_stmt 0               ; ../shapes.cpp:11:11
	add	w8, w11, w8
	.loc	1 10 28 is_stmt 1               ; ../shapes.cpp:10:28
	add	w9, w9, #1
	.loc	1 10 23                         ; ../shapes.cpp:10:23
	add	w10, w10, w0
	.loc	1 10 5                          ; ../shapes.cpp:10:5
	cmp	w1, w9
	b.ne	LBB0_14
LBB0_15:
	.loc	1 12 5                          ; ../shapes.cpp:12:5
	mov	x0, x8
	ret
Ltmp4:
Lfunc_end0:
	.cfi_endproc
                                        ; -- End function
	.globl	__Z7biggestIiET_S0_S0_          ; -- Begin function _Z7biggestIiET_S0_S0_
	.weak_definition	__Z7biggestIiET_S0_S0_
	.p2align	2
__Z7biggestIiET_S0_S0_:                 ; @_Z7biggestIiET_S0_S0_
Lfunc_begin1:
	.cfi_startproc
; %bb.0:
	.loc	1 18 12 prologue_end            ; ../shapes.cpp:18:12
	cmp	w0, w1
	csel	w0, w0, w1, gt
	.loc	1 18 5                          ; ../shapes.cpp:18:5
	ret
Ltmp5:
Lfunc_end1:
	.cfi_endproc
                                        ; -- End function
	.globl	__Z7biggestIlET_S0_S0_          ; -- Begin function _Z7biggestIlET_S0_S0_
	.weak_definition	__Z7biggestIlET_S0_S0_
	.p2align	2
__Z7biggestIlET_S0_S0_:                 ; @_Z7biggestIlET_S0_S0_
Lfunc_begin2:
	.cfi_startproc
; %bb.0:
	.loc	1 18 12 prologue_end            ; ../shapes.cpp:18:12
	cmp	x0, x1
	csel	x0, x0, x1, gt
	.loc	1 18 5                          ; ../shapes.cpp:18:5
	ret
Ltmp6:
Lfunc_end2:
	.cfi_endproc
                                        ; -- End function
	.globl	__Z4picki                       ; -- Begin function _Z4picki
	.p2align	2
__Z4picki:                              ; @_Z4picki
Lfunc_begin3:
	.cfi_startproc
; %bb.0:
	.loc	1 24 5 prologue_end             ; ../shapes.cpp:24:5
	cmp	w0, #4
	b.hi	LBB3_2
; %bb.1:
	.loc	1 24 5                          ; ../shapes.cpp:24:5
Lloh0:
	adrp	x8, l_switch.table._Z4picki@PAGE
Lloh1:
	add	x8, x8, l_switch.table._Z4picki@PAGEOFF
	ldr	w0, [x8, w0, uxtw #2]
	.loc	1 32 1                          ; ../shapes.cpp:32:1
	ret
LBB3_2:
	.loc	1 0 1 is_stmt 0                 ; ../shapes.cpp:0:1
	mov	w0, #0                          ; =0x0
	.loc	1 32 1 is_stmt 1                ; ../shapes.cpp:32:1
	ret
Ltmp7:
	.loh AdrpAdd	Lloh0, Lloh1
Lfunc_end3:
	.cfi_endproc
                                        ; -- End function
	.section	__TEXT,__const
	.p2align	2, 0x0                          ; @switch.table._Z4picki
l_switch.table._Z4picki:
	.long	21                              ; 0x15
	.long	28                              ; 0x1c
	.long	98                              ; 0x62
	.long	5                               ; 0x5
	.long	64                              ; 0x40

