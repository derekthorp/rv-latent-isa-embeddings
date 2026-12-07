/* crt0 for picolibc programs run under the RISC-V proxy kernel (pk).
 * pk enters _start in user mode with sp -> argc, argv[], NULL, envp[], NULL, auxv.
 * Sets gp, clears .bss, runs constructors, calls main(argc, argv), then exit(). */
	.section .text.init.enter, "ax"
	.globl	_start
	.type	_start, @function
_start:
	.option push
	.option norelax
	la	gp, __global_pointer$
	.option pop
	lw	s0, 0(sp)		/* argc */
	addi	s1, sp, 4		/* argv */
	andi	sp, sp, -16
	la	a0, __bss_start
	la	a2, _end
	sub	a2, a2, a0
	li	a1, 0
	call	memset
	call	__libc_init_array
	mv	a0, s0
	mv	a1, s1
	call	main
	call	exit
1:	j	1b
	.size	_start, . - _start
