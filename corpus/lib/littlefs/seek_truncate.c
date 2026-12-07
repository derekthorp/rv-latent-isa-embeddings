// Random-access file I/O against a RAM shadow copy: append, seek (SET/CUR/END), overwrite in
// the middle, write past EOF (zero fill), truncate down and up, tell/size, read-modify-write.
#include "harness.h"

#define MAXF 2500
static uint8_t shadow[MAXF], buf[600];
static lfs_size_t shadow_len;

static int compare(lfs_t *lfs, lfs_file_t *f) {
    if (lfs_file_size(lfs, f) != (lfs_soff_t)shadow_len) return -1;
    if (lfs_file_rewind(lfs, f)) return -2;
    for (lfs_size_t off = 0; off < shadow_len; ) {
        lfs_size_t n = shadow_len - off; if (n > 257) n = 257;
        if (lfs_file_read(lfs, f, buf, n) != (lfs_ssize_t)n) return -3;
        if (memcmp(buf, shadow + off, n)) return -4;
        off += n;
    }
    return 0;
}

int main(void) {
    lfs_t lfs; lfs_file_t f;
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    // 1) appends of growing records via O_APPEND, reopening each time
    for (int i = 0; i < 15; i++) {
        lfs_size_t n = 1 + (i * 13) % 90;
        h_fill(buf, n, i);
        REQUIRE(lfs_file_open(&lfs, &f, "log", LFS_O_WRONLY | LFS_O_CREAT | LFS_O_APPEND), 0);
        CHECK_EQ(lfs_file_write(&lfs, &f, buf, n), n);
        CHECK_EQ(lfs_file_close(&lfs, &f), 0);
        memcpy(shadow + shadow_len, buf, n); shadow_len += n;
    }
    REQUIRE(lfs_file_open(&lfs, &f, "log", LFS_O_RDWR), 0);
    CHECK_EQ(compare(&lfs, &f), 0);
    // 2) random operations
    h_rng = 12345;
    for (int op = 0; op < 100; op++) {
        uint32_t r = h_rand();
        switch (r % 6) {
        case 0: case 1: {   // overwrite or extend at a random offset
            lfs_size_t off = h_rand() % (shadow_len + 64), n = 1 + h_rand() % 200;
            if (off + n > MAXF) break;
            h_fill(buf, n, r);
            CHECK_EQ(lfs_file_seek(&lfs, &f, off, LFS_SEEK_SET), off);
            CHECK_EQ(lfs_file_write(&lfs, &f, buf, n), n);
            if (off > shadow_len) memset(shadow + shadow_len, 0, off - shadow_len);  // hole reads as zero
            memcpy(shadow + off, buf, n);
            if (off + n > shadow_len) shadow_len = off + n;
            CHECK_EQ(lfs_file_tell(&lfs, &f), off + n);
            break; }
        case 2: {           // relative seek then read
            if (!shadow_len) break;
            lfs_size_t off = h_rand() % shadow_len;
            CHECK_EQ(lfs_file_seek(&lfs, &f, off, LFS_SEEK_SET), off);
            lfs_soff_t d = (lfs_soff_t)(h_rand() % 64) - 32;
            if ((lfs_soff_t)off + d < 0) d = -(lfs_soff_t)off;
            CHECK_EQ(lfs_file_seek(&lfs, &f, d, LFS_SEEK_CUR), off + d);
            lfs_size_t n = 1 + h_rand() % 100, pos = off + d;
            lfs_size_t avail = pos < shadow_len ? shadow_len - pos : 0, want = n < avail ? n : avail;
            CHECK_EQ(lfs_file_read(&lfs, &f, buf, n), want);
            CHECK(memcmp(buf, shadow + pos, want) == 0);
            break; }
        case 3: {           // seek from end and append
            lfs_size_t n = 1 + h_rand() % 50;
            if (shadow_len + n > MAXF) break;
            CHECK_EQ(lfs_file_seek(&lfs, &f, 0, LFS_SEEK_END), shadow_len);
            h_fill(buf, n, r);
            CHECK_EQ(lfs_file_write(&lfs, &f, buf, n), n);
            memcpy(shadow + shadow_len, buf, n); shadow_len += n;
            break; }
        case 4: {           // truncate down or up
            lfs_size_t to = h_rand() % (shadow_len + 300);
            if (to > MAXF) to = MAXF;
            CHECK_EQ(lfs_file_truncate(&lfs, &f, to), 0);
            if (to > shadow_len) memset(shadow + shadow_len, 0, to - shadow_len);
            shadow_len = to;
            CHECK_EQ(lfs_file_size(&lfs, &f), shadow_len);
            break; }
        case 5:             // sync, sometimes close/reopen, and full compare
            if (h_rand() & 1) { CHECK_EQ(lfs_file_sync(&lfs, &f), 0); }
            else { CHECK_EQ(lfs_file_close(&lfs, &f), 0); REQUIRE(lfs_file_open(&lfs, &f, "log", LFS_O_RDWR), 0); }
            if (op % 4 == 0) CHECK_EQ(compare(&lfs, &f), 0);
            break;
        }
    }
    CHECK_EQ(compare(&lfs, &f), 0);
    // seeking before the start is an error
    CHECK_EQ(lfs_file_seek(&lfs, &f, -1, LFS_SEEK_SET), LFS_ERR_INVAL);
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    REQUIRE(lfs_file_open(&lfs, &f, "log", LFS_O_RDONLY), 0);
    CHECK_EQ(compare(&lfs, &f), 0);
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    // O_TRUNC to empty
    REQUIRE(lfs_file_open(&lfs, &f, "log", LFS_O_WRONLY | LFS_O_TRUNC), 0);
    CHECK_EQ(lfs_file_size(&lfs, &f), 0);
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("seek_truncate");
}
