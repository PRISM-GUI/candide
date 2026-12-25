	.file	"shapes.cpp"
	.text
.Ltext0:
	.file 0 "/tmp/asmtry/src/build" "../shapes.cpp"
	.p2align 4
	.globl	_ZN6shapes3sumEii
	.type	_ZN6shapes3sumEii, @function
_ZN6shapes3sumEii:
.LFB2:
	.file 1 "../shapes.cpp"
	.loc 1 8 23
	.cfi_startproc
	.loc 1 8 23
	movl	%edi, %r8d
	movl	%esi, %edi
.LBB19:
	.loc 1 10 23 discriminator 2
	testl	%esi, %esi
	jle	.L4
	xorl	%edx, %edx
	.loc 1 10 14
	xorl	%eax, %eax
.LBE19:
	.loc 1 9 9
	xorl	%ecx, %ecx
	.p2align 4
	.p2align 4
	.p2align 3
.L3:
.LBB20:
	.loc 1 11 25 discriminator 1
	movl	%edx, %esi
	.loc 1 10 23 discriminator 2
	addl	%r8d, %edx
	.loc 1 11 25 discriminator 1
	xorl	%eax, %esi
	.loc 1 10 5 discriminator 1
	addl	$1, %eax
	.loc 1 11 11 discriminator 1
	addl	%esi, %ecx
	.loc 1 10 23 discriminator 2
	cmpl	%eax, %edi
	jne	.L3
.LBE20:
	.loc 1 13 1
	movl	%ecx, %eax
	ret
	.p2align 4,,10
	.p2align 3
.L4:
	.loc 1 9 9
	xorl	%ecx, %ecx
	.loc 1 13 1
	movl	%ecx, %eax
	ret
	.cfi_endproc
.LFE2:
	.size	_ZN6shapes3sumEii, .-_ZN6shapes3sumEii
	.section	.text._Z7biggestIiET_S0_S0_,"axG",@progbits,_Z7biggestIiET_S0_S0_,comdat
	.p2align 4
	.weak	_Z7biggestIiET_S0_S0_
	.type	_Z7biggestIiET_S0_S0_, @function
_Z7biggestIiET_S0_S0_:
.LFB5:
	.loc 1 17 3
	.cfi_startproc
	.loc 1 18 18
	cmpl	%esi, %edi
	movl	%esi, %eax
	cmovge	%edi, %eax
	.loc 1 19 1
	ret
	.cfi_endproc
.LFE5:
	.size	_Z7biggestIiET_S0_S0_, .-_Z7biggestIiET_S0_S0_
	.section	.text._Z7biggestIlET_S0_S0_,"axG",@progbits,_Z7biggestIlET_S0_S0_,comdat
	.p2align 4
	.weak	_Z7biggestIlET_S0_S0_
	.type	_Z7biggestIlET_S0_S0_, @function
_Z7biggestIlET_S0_S0_:
.LFB6:
	.loc 1 17 3
	.cfi_startproc
	.loc 1 18 18
	cmpq	%rsi, %rdi
	movq	%rsi, %rax
	cmovge	%rdi, %rax
	.loc 1 19 1
	ret
	.cfi_endproc
.LFE6:
	.size	_Z7biggestIlET_S0_S0_, .-_Z7biggestIlET_S0_S0_
	.text
	.p2align 4
	.globl	_Z4picki
	.type	_Z4picki, @function
_Z4picki:
.LFB4:
	.loc 1 23 17
	.cfi_startproc
	.loc 1 24 5
	cmpl	$4, %edi
	ja	.L10
	movl	%edi, %edi
	jmp	*.L12(,%rdi,8)
	.section	.rodata
	.align 8
	.align 4
.L12:
	.quad	.L16
	.quad	.L15
	.quad	.L17
	.quad	.L13
	.quad	.L11
	.text
	.p2align 4,,10
	.p2align 3
.L17:
	movl	$98, %eax
	.loc 1 32 1
	ret
	.p2align 4,,10
	.p2align 3
.L13:
	.loc 1 28 27
	movl	$5, %eax
	.loc 1 28 32 discriminator 1
	ret
	.p2align 4,,10
	.p2align 3
.L11:
	.loc 1 29 28
	movl	$64, %eax
	ret
	.p2align 4,,10
	.p2align 3
.L16:
	.loc 1 25 31
	movl	$21, %eax
	ret
	.p2align 4,,10
	.p2align 3
.L15:
	.loc 1 26 25
	movl	$28, %eax
	.loc 1 26 32 discriminator 1
	ret
.L10:
	.loc 1 30 21
	xorl	%eax, %eax
	ret
	.cfi_endproc
.LFE4:
	.size	_Z4picki, .-_Z4picki
.Letext0:
	.file 2 "../shapes.hpp"
