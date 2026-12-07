/* Minimal picolibc "OS" layer for the RISC-V proxy kernel (pk).
 * pk services Linux-numbered syscalls via ecall: a7 = number, a0..a5 = args,
 * a0 = result (negative errno on failure). picolibc is configured with
 * posix-console, so stdin/stdout/stderr go through read()/write() below. */
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <unistd.h>

#define SYS_close        57
#define SYS_lseek        62
#define SYS_read         63
#define SYS_write        64
#define SYS_fstat        80
#define SYS_exit         93
#define SYS_gettimeofday 169
#define SYS_brk          214

static long pk_syscall(long n, long a0, long a1, long a2)
{
    register long r_a0 __asm__("a0") = a0;
    register long r_a1 __asm__("a1") = a1;
    register long r_a2 __asm__("a2") = a2;
    register long r_a7 __asm__("a7") = n;
    __asm__ volatile("ecall" : "+r"(r_a0) : "r"(r_a1), "r"(r_a2), "r"(r_a7) : "memory");
    return r_a0;
}

static long pk_ret(long r)
{
    if (r < 0 && r > -4096) {
        errno = (int)-r;
        return -1;
    }
    return r;
}

ssize_t write(int fd, const void *buf, size_t n) { return pk_ret(pk_syscall(SYS_write, fd, (long)buf, (long)n)); }
ssize_t read(int fd, void *buf, size_t n)        { return pk_ret(pk_syscall(SYS_read, fd, (long)buf, (long)n)); }
int close(int fd)                                { return (int)pk_ret(pk_syscall(SYS_close, fd, 0, 0)); }
off_t lseek(int fd, off_t off, int whence)       { return (off_t)pk_ret(pk_syscall(SYS_lseek, fd, (long)off, whence)); }
int isatty(int fd)                               { return fd >= 0 && fd <= 2; }

/* pk's struct stat layout is the riscv Linux kernel one, not picolibc's; only report a char device. */
int fstat(int fd, struct stat *st)
{
    if (fd < 0 || fd > 2) { errno = EBADF; return -1; }
    for (size_t i = 0; i < sizeof(*st); i++) ((char *)st)[i] = 0;
    st->st_mode = S_IFCHR;
    return 0;
}

int gettimeofday(struct timeval *restrict tv, void *restrict tz)
{
    (void)tz;
    long kt[2];                               /* kernel timeval: 32-bit tv_sec, tv_usec on rv32 pk */
    long r = pk_ret(pk_syscall(SYS_gettimeofday, (long)kt, 0, 0));
    if (r == 0 && tv) { tv->tv_sec = kt[0]; tv->tv_usec = kt[1]; }
    return (int)r;
}

void _exit(int status)
{
    pk_syscall(SYS_exit, status, 0, 0);
    for (;;)
        ;
}

/* Heap via brk; pk starts the break at the end of the loaded image. */
static uintptr_t cur_brk;

void *sbrk(ptrdiff_t incr)
{
    if (cur_brk == 0)
        cur_brk = (uintptr_t)pk_syscall(SYS_brk, 0, 0, 0);
    uintptr_t old = cur_brk, want = old + incr;
    if (incr != 0) {
        uintptr_t got = (uintptr_t)pk_syscall(SYS_brk, (long)want, 0, 0);
        if (got != want) {
            errno = ENOMEM;
            return (void *)-1;
        }
        cur_brk = got;
    }
    return (void *)old;
}

int getentropy(void *buf, size_t n)
{
    /* Deterministic: the corpus wants reproducible traces. */
    static uint32_t x = 0x2545F491u;
    for (size_t i = 0; i < n; i++) {
        x ^= x << 13; x ^= x >> 17; x ^= x << 5;
        ((unsigned char *)buf)[i] = (unsigned char)x;
    }
    return 0;
}
