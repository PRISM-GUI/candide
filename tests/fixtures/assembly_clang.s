	.file	"shapes.cpp"
	.section	.rodata.cst16,"aM",@progbits,16
	.p2align	4, 0x0                          # -- Begin function _ZN6shapes3sumEii
.LCPI0_0:
	.long	0                               # 0x0
	.long	1                               # 0x1
	.long	2                               # 0x2
	.long	3                               # 0x3
.LCPI0_1:
	.long	4                               # 0x4
	.long	4                               # 0x4
	.long	4                               # 0x4
	.long	4                               # 0x4
.LCPI0_2:
	.long	8                               # 0x8
	.long	8                               # 0x8
	.long	8                               # 0x8
	.long	8                               # 0x8
	.text
	.globl	_ZN6shapes3sumEii
	.p2align	4
	.type	_ZN6shapes3sumEii,@function
_ZN6shapes3sumEii:                      # @_ZN6shapes3sumEii
.Lfunc_begin0:
	.file	0 "/tmp/asmtry/src/build" "../shapes.cpp" md5 0x1ff18b86a6b8cbbe4353efbe34c2068d
	.cfi_startproc
# %bb.0:
	.loc	0 10 23 prologue_end            # ../shapes.cpp:10:23
	testl	%esi, %esi
	.loc	0 10 5                          # ../shapes.cpp:10:5
	jle	.LBB0_1
# %bb.2:
	.loc	0 0 5 is_stmt 0                 # ../shapes.cpp:0:5
	xorl	%ecx, %ecx
	movl	$0, %eax
	.loc	0 10 5                          # ../shapes.cpp:10:5
	cmpl	$8, %esi
	jb	.LBB0_6
# %bb.3:
	.loc	0 0 5                           # ../shapes.cpp:0:5
	movl	%esi, %ecx
	andl	$2147483640, %ecx               # imm = 0x7FFFFFF8
	movd	%edi, %xmm0
	pshufd	$0, %xmm0, %xmm1                # xmm1 = xmm0[0,0,0,0]
	pxor	%xmm0, %xmm0
	movdqa	.LCPI0_0(%rip), %xmm2           # xmm2 = [0,1,2,3]
	movdqa	.LCPI0_1(%rip), %xmm3           # xmm3 = [4,4,4,4]
	pshufd	$245, %xmm1, %xmm4              # xmm4 = xmm1[1,1,3,3]
	movdqa	.LCPI0_2(%rip), %xmm5           # xmm5 = [8,8,8,8]
	movl	%ecx, %eax
	pxor	%xmm6, %xmm6
	.p2align	4
.LBB0_4:                                # =>This Inner Loop Header: Depth=1
	movdqa	%xmm2, %xmm7
	paddd	%xmm3, %xmm7
.Ltmp0:
	.loc	0 4 14 is_stmt 1                # ../shapes.cpp:4:14 @[ ../shapes.cpp:11:14 ]
	movdqa	%xmm2, %xmm8
	pmuludq	%xmm1, %xmm8
	pshufd	$232, %xmm8, %xmm8              # xmm8 = xmm8[0,2,2,3]
	pshufd	$245, %xmm2, %xmm9              # xmm9 = xmm2[1,1,3,3]
	pmuludq	%xmm4, %xmm9
	pshufd	$232, %xmm9, %xmm9              # xmm9 = xmm9[0,2,2,3]
	punpckldq	%xmm9, %xmm8            # xmm8 = xmm8[0],xmm9[0],xmm8[1],xmm9[1]
	movdqa	%xmm7, %xmm9
	pmuludq	%xmm1, %xmm9
	pshufd	$232, %xmm9, %xmm9              # xmm9 = xmm9[0,2,2,3]
	pshufd	$245, %xmm7, %xmm10             # xmm10 = xmm7[1,1,3,3]
	pmuludq	%xmm4, %xmm10
	pshufd	$232, %xmm10, %xmm10            # xmm10 = xmm10[0,2,2,3]
	punpckldq	%xmm10, %xmm9           # xmm9 = xmm9[0],xmm10[0],xmm9[1],xmm10[1]
.Ltmp1:
	.loc	0 11 25                         # ../shapes.cpp:11:25
	pxor	%xmm2, %xmm8
	.loc	0 11 11 is_stmt 0               # ../shapes.cpp:11:11
	paddd	%xmm8, %xmm6
	.loc	0 11 25                         # ../shapes.cpp:11:25
	pxor	%xmm7, %xmm9
	.loc	0 11 11                         # ../shapes.cpp:11:11
	paddd	%xmm9, %xmm0
	paddd	%xmm5, %xmm2
	.loc	0 10 5 is_stmt 1                # ../shapes.cpp:10:5
	addl	$-8, %eax
	jne	.LBB0_4
# %bb.5:
	.loc	0 10 5                          # ../shapes.cpp:10:5
	paddd	%xmm6, %xmm0
	pshufd	$238, %xmm0, %xmm1              # xmm1 = xmm0[2,3,2,3]
	paddd	%xmm0, %xmm1
	pshufd	$85, %xmm1, %xmm0               # xmm0 = xmm1[1,1,1,1]
	paddd	%xmm1, %xmm0
	movd	%xmm0, %eax
	cmpl	%ecx, %esi
	je	.LBB0_8
.LBB0_6:
	.loc	0 10 5                          # ../shapes.cpp:10:5
	movl	%ecx, %edx
	imull	%edi, %edx
	.loc	0 0 5 is_stmt 0                 # :0:5
.Ltmp2:
	.p2align	4
.LBB0_7:                                # =>This Inner Loop Header: Depth=1
	.loc	0 11 25 is_stmt 1               # ../shapes.cpp:11:25
	movl	%edx, %r8d
	xorl	%ecx, %r8d
	.loc	0 11 11 is_stmt 0               # ../shapes.cpp:11:11
	addl	%r8d, %eax
	.loc	0 10 28 is_stmt 1               # ../shapes.cpp:10:28
	incl	%ecx
	.loc	0 10 23                         # ../shapes.cpp:10:23
	addl	%edi, %edx
	cmpl	%ecx, %esi
	.loc	0 10 5                          # ../shapes.cpp:10:5
	jne	.LBB0_7
.LBB0_8:
	.loc	0 12 5                          # ../shapes.cpp:12:5
	retq
.LBB0_1:
	.loc	0 0 5 is_stmt 0                 # ../shapes.cpp:0:5
	xorl	%eax, %eax
	.loc	0 12 5 is_stmt 1                # ../shapes.cpp:12:5
	retq
.Ltmp3:
.Lfunc_end0:
	.size	_ZN6shapes3sumEii, .Lfunc_end0-_ZN6shapes3sumEii
	.cfi_endproc
                                        # -- End function
	.section	.text._Z7biggestIiET_S0_S0_,"axG",@progbits,_Z7biggestIiET_S0_S0_,comdat
	.weak	_Z7biggestIiET_S0_S0_           # -- Begin function _Z7biggestIiET_S0_S0_
	.p2align	4
	.type	_Z7biggestIiET_S0_S0_,@function
_Z7biggestIiET_S0_S0_:                  # @_Z7biggestIiET_S0_S0_
.Lfunc_begin1:
	.loc	0 17 0                          # ../shapes.cpp:17:0
	.cfi_startproc
# %bb.0:
	movl	%esi, %eax
.Ltmp4:
	.loc	0 18 12 prologue_end            # ../shapes.cpp:18:12
	cmpl	%esi, %edi
	cmovgl	%edi, %eax
	.loc	0 18 5                          # ../shapes.cpp:18:5
	retq
.Ltmp5:
.Lfunc_end1:
	.size	_Z7biggestIiET_S0_S0_, .Lfunc_end1-_Z7biggestIiET_S0_S0_
	.cfi_endproc
                                        # -- End function
	.section	.text._Z7biggestIlET_S0_S0_,"axG",@progbits,_Z7biggestIlET_S0_S0_,comdat
	.weak	_Z7biggestIlET_S0_S0_           # -- Begin function _Z7biggestIlET_S0_S0_
	.p2align	4
	.type	_Z7biggestIlET_S0_S0_,@function
_Z7biggestIlET_S0_S0_:                  # @_Z7biggestIlET_S0_S0_
.Lfunc_begin2:
	.loc	0 17 0                          # ../shapes.cpp:17:0
	.cfi_startproc
# %bb.0:
	movq	%rsi, %rax
.Ltmp6:
	.loc	0 18 12 prologue_end            # ../shapes.cpp:18:12
	cmpq	%rsi, %rdi
	cmovgq	%rdi, %rax
	.loc	0 18 5                          # ../shapes.cpp:18:5
	retq
.Ltmp7:
.Lfunc_end2:
	.size	_Z7biggestIlET_S0_S0_, .Lfunc_end2-_Z7biggestIlET_S0_S0_
	.cfi_endproc
                                        # -- End function
	.text
	.globl	_Z4picki                        # -- Begin function _Z4picki
	.p2align	4
	.type	_Z4picki,@function
_Z4picki:                               # @_Z4picki
.Lfunc_begin3:
	.loc	0 23 0                          # ../shapes.cpp:23:0
	.cfi_startproc
# %bb.0:
	xorl	%eax, %eax
.Ltmp8:
	.loc	0 24 5 prologue_end             # ../shapes.cpp:24:5
	cmpl	$4, %edi
	ja	.LBB3_2
# %bb.1:
	.loc	0 24 5                          # ../shapes.cpp:24:5
	movl	%edi, %eax
	movl	.Lswitch.table._Z4picki(,%rax,4), %eax
.LBB3_2:
	.loc	0 32 1                          # ../shapes.cpp:32:1
	retq
.Ltmp9:
.Lfunc_end3:
	.size	_Z4picki, .Lfunc_end3-_Z4picki
	.cfi_endproc
                                        # -- End function
	.type	.Lswitch.table._Z4picki,@object # @switch.table._Z4picki
	.section	.rodata,"a",@progbits
	.p2align	2, 0x0
.Lswitch.table._Z4picki:
	.long	21                              # 0x15
	.long	28                              # 0x1c
	.long	98                              # 0x62
	.long	5                               # 0x5
	.long	64                              # 0x40
	.size	.Lswitch.table._Z4picki, 20

