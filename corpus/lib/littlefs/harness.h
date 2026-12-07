// Shared harness for the littlefs corpus programs: a RAM block device with a small
// geometry, erase/prog accounting, optional bad blocks and power-loss snapshots,
// a deterministic PRNG, and a CHECK macro. main() returns 0 only if every CHECK held.
#ifndef LFS_HARNESS_H
#define LFS_HARNESS_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lfs.h"
#include "bd/lfs_rambd.h"

#ifndef BLOCK_SIZE
#define BLOCK_SIZE 128
#endif
#ifndef BLOCK_COUNT
#define BLOCK_COUNT 256
#endif
#ifndef IO_SIZE
#define IO_SIZE 16
#endif
#ifndef CACHE_SIZE
#define CACHE_SIZE 64
#endif
#ifndef LOOKAHEAD_SIZE
#define LOOKAHEAD_SIZE 32
#endif
#ifndef BLOCK_CYCLES
#define BLOCK_CYCLES 100
#endif

static int h_failures;
#define CHECK(c) do { if (!(c)) { h_failures++; \
    printf("CHECK failed %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
#define CHECK_EQ(a, b) do { long _a = (long)(a), _b = (long)(b); if (_a != _b) { h_failures++; \
    printf("CHECK failed %s:%d: %s == %ld, expected %ld\n", __FILE__, __LINE__, #a, _a, _b); } } while (0)
// Fatal variant: stop immediately (later steps would only cascade).
#define REQUIRE(a, b) do { long _a = (long)(a), _b = (long)(b); if (_a != _b) { \
    printf("REQUIRE failed %s:%d: %s == %ld, expected %ld\n", __FILE__, __LINE__, #a, _a, _b); exit(1); } } while (0)

static uint32_t h_rng = 0x2545F491u;
static inline uint32_t h_rand(void) {  // xorshift32
    uint32_t x = h_rng; x ^= x << 13; x ^= x >> 17; x ^= x << 5; return h_rng = x;
}
static inline void h_fill(uint8_t *buf, lfs_size_t n, uint32_t seed) {
    uint32_t x = seed * 2654435761u + 1;
    for (lfs_size_t i = 0; i < n; i++) { x ^= x << 13; x ^= x >> 17; x ^= x << 5; buf[i] = (uint8_t)(x >> 7); }
}

static uint8_t h_disk[BLOCK_SIZE * BLOCK_COUNT];
static lfs_rambd_t h_rambd;
static const struct lfs_rambd_config h_bdcfg = {
    .read_size = IO_SIZE, .prog_size = IO_SIZE, .erase_size = BLOCK_SIZE,
    .erase_count = BLOCK_COUNT, .buffer = h_disk,
};

// Accounting and fault hooks.
static uint32_t h_erases[BLOCK_COUNT];
static uint32_t h_progs;
static uint8_t  h_bad[BLOCK_COUNT];        // 1 = prog/erase on this block reports LFS_ERR_CORRUPT
static uint32_t h_snap_at;                 // when h_progs reaches this, copy the disk to h_snap
static uint8_t *h_snap;

static int h_read(const struct lfs_config *c, lfs_block_t b, lfs_off_t off, void *buf, lfs_size_t n) {
    return lfs_rambd_read(c, b, off, buf, n);
}
static int h_prog(const struct lfs_config *c, lfs_block_t b, lfs_off_t off, const void *buf, lfs_size_t n) {
    if (h_bad[b]) return LFS_ERR_CORRUPT;
    h_progs++;
    if (h_snap && h_progs == h_snap_at) memcpy(h_snap, h_disk, sizeof h_disk);  // state just before this prog lands
    return lfs_rambd_prog(c, b, off, buf, n);
}
static int h_erase(const struct lfs_config *c, lfs_block_t b) {
    if (h_bad[b]) return LFS_ERR_CORRUPT;
    h_erases[b]++;
    return lfs_rambd_erase(c, b);
}
static int h_sync(const struct lfs_config *c) { return lfs_rambd_sync(c); }

static struct lfs_config h_cfg = {
    .context = &h_rambd,
    .read = h_read, .prog = h_prog, .erase = h_erase, .sync = h_sync,
    .read_size = IO_SIZE, .prog_size = IO_SIZE,
    .block_size = BLOCK_SIZE, .block_count = BLOCK_COUNT,
    .block_cycles = BLOCK_CYCLES, .cache_size = CACHE_SIZE, .lookahead_size = LOOKAHEAD_SIZE,
};

static void h_init(void) {
    REQUIRE(lfs_rambd_create(&h_cfg, &h_bdcfg), 0);
}

static int h_done(const char *name) {
    printf("%s: %s (%d failures, %lu progs)\n", name, h_failures ? "FAIL" : "PASS",
           h_failures, (unsigned long)h_progs);
    return h_failures ? 1 : 0;
}

// Write a whole file from a generated pattern in chunks of `chunk` bytes.
static int h_write_file(lfs_t *lfs, const char *path, lfs_size_t size, uint32_t seed, lfs_size_t chunk, int flags) {
    lfs_file_t f; static uint8_t buf[512]; int err;
    if (chunk > sizeof buf) chunk = sizeof buf;
    if ((err = lfs_file_open(lfs, &f, path, LFS_O_WRONLY | LFS_O_CREAT | flags)) < 0) return err;
    static uint8_t pat[4096];
    h_fill(pat, size < sizeof pat ? size : sizeof pat, seed);
    for (lfs_size_t off = 0; off < size; off += chunk) {
        lfs_size_t n = size - off < chunk ? size - off : chunk;
        for (lfs_size_t i = 0; i < n; i++) buf[i] = pat[(off + i) % sizeof pat];
        lfs_ssize_t w = lfs_file_write(lfs, &f, buf, n);
        if (w != (lfs_ssize_t)n) { lfs_file_close(lfs, &f); return w < 0 ? (int)w : -1; }
    }
    return lfs_file_close(lfs, &f);
}
// Read a file back and compare with the pattern; returns 0 on match.
static int h_verify_file(lfs_t *lfs, const char *path, lfs_size_t size, uint32_t seed, lfs_size_t chunk) {
    lfs_file_t f; static uint8_t buf[512]; static uint8_t pat[4096]; int err, bad = 0;
    if (chunk > sizeof buf) chunk = sizeof buf;
    if ((err = lfs_file_open(lfs, &f, path, LFS_O_RDONLY)) < 0) return err;
    if (lfs_file_size(lfs, &f) != (lfs_soff_t)size) bad = 1;
    h_fill(pat, size < sizeof pat ? size : sizeof pat, seed);
    for (lfs_size_t off = 0; off < size && !bad; off += chunk) {
        lfs_size_t n = size - off < chunk ? size - off : chunk;
        if (lfs_file_read(lfs, &f, buf, n) != (lfs_ssize_t)n) { bad = 1; break; }
        for (lfs_size_t i = 0; i < n; i++) if (buf[i] != pat[(off + i) % sizeof pat]) { bad = 1; break; }
    }
    if (!bad && lfs_file_read(lfs, &f, buf, 1) != 0) bad = 1;  // EOF
    err = lfs_file_close(lfs, &f);
    return bad ? -1 : err;
}
#endif
