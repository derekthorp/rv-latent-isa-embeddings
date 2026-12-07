// Space accounting: lfs_fs_size / lfs_fs_stat as files are added, filling the device until
// LFS_ERR_NOSPC, lfs_fs_gc, freeing and reusing space, and lfs_fs_grow on a smaller format.
#define BLOCK_COUNT 96
#include "harness.h"

int main(void) {
    lfs_t lfs; lfs_file_t f; char name[24]; static uint8_t chunk[64];
    h_init();
    // Format only half the device, then grow it.
    struct lfs_config half = h_cfg; half.block_count = BLOCK_COUNT / 2;
    REQUIRE(lfs_format(&lfs, &half), 0);
    REQUIRE(lfs_mount(&lfs, &half), 0);
    lfs_ssize_t base = lfs_fs_size(&lfs);
    CHECK(base >= 2 && base <= 4);                      // superblock pair (+root)
    lfs_ssize_t prev = base;
    for (int i = 0; i < 6; i++) {
        snprintf(name, sizeof name, "f%d", i);
        CHECK_EQ(h_write_file(&lfs, name, 300, i, 64, 0), 0);
        lfs_ssize_t now = lfs_fs_size(&lfs);
        CHECK(now > prev);                              // 300 B > one 128 B block, always grows
        prev = now;
    }
    CHECK_EQ(lfs_unmount(&lfs), 0);
    // grow to the full device; the superblock must record the new count
    REQUIRE(lfs_mount(&lfs, &half), 0);
    CHECK_EQ(lfs_fs_grow(&lfs, BLOCK_COUNT), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    struct lfs_fsinfo fi;
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
    CHECK_EQ(fi.block_count, BLOCK_COUNT);
    CHECK_EQ(lfs_fs_size(&lfs), prev);
    for (int i = 0; i < 6; i++) { snprintf(name, sizeof name, "f%d", i); CHECK_EQ(h_verify_file(&lfs, name, 300, i, 64), 0); }

    // Fill the device with one big file (synced every 1 KiB) until NOSPC.
    REQUIRE(lfs_file_open(&lfs, &f, "big", LFS_O_WRONLY | LFS_O_CREAT), 0);
    h_fill(chunk, sizeof chunk, 99);
    lfs_ssize_t res; long written = 0, synced = 0;
    while ((res = lfs_file_write(&lfs, &f, chunk, sizeof chunk)) == sizeof chunk) {
        written += res;
        if (written % 1024 == 0) { if (lfs_file_sync(&lfs, &f)) break; synced = written; }
    }
    CHECK_EQ(res, LFS_ERR_NOSPC);
    CHECK_EQ(lfs_fs_gc(&lfs), 0);
    lfs_file_close(&lfs, &f);                           // may report NOSPC flushing the tail
    // squeeze in small files until they no longer fit either
    int extra = 0, err;
    for (;;) {
        snprintf(name, sizeof name, "x%d", extra);
        if ((err = h_write_file(&lfs, name, 200, extra, 64, 0)) != 0) break;
        extra++;
    }
    CHECK_EQ(err, LFS_ERR_NOSPC);
    lfs_ssize_t full = lfs_fs_size(&lfs);
    printf("filled: %ld bytes synced in big, %d extra files, fs_size=%ld/%d blocks\n",
           synced, extra, (long)full, BLOCK_COUNT);
    CHECK(full > BLOCK_COUNT * 3 / 4 && full <= BLOCK_COUNT);
    CHECK(synced > (BLOCK_COUNT / 3) * BLOCK_SIZE);
    // free the small files, space comes back
    for (int i = 0; i < 6; i++) { snprintf(name, sizeof name, "f%d", i); CHECK_EQ(lfs_remove(&lfs, name), 0); }
    for (int i = 0; i < extra; i++) { snprintf(name, sizeof name, "x%d", i); CHECK_EQ(lfs_remove(&lfs, name), 0); }
    snprintf(name, sizeof name, "x%d", extra); lfs_remove(&lfs, name);   // the one that failed, if created
    CHECK(lfs_fs_size(&lfs) < full);
    CHECK_EQ(lfs_mkdir(&lfs, "nospace"), 0);
    CHECK_EQ(h_write_file(&lfs, "nospace/again", 600, 7, 64, 0), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(h_verify_file(&lfs, "nospace/again", 600, 7, 64), 0);
    struct lfs_info info;
    CHECK_EQ(lfs_stat(&lfs, "big", &info), 0);
    CHECK(info.size >= (lfs_size_t)synced && info.size <= (lfs_size_t)written);
    CHECK_EQ(lfs_remove(&lfs, "big"), 0);
    CHECK_EQ(lfs_remove(&lfs, "nospace/again"), 0);
    CHECK_EQ(lfs_remove(&lfs, "nospace"), 0);
    CHECK(lfs_fs_size(&lfs) <= base + 2);
    CHECK_EQ(lfs_fs_gc(&lfs), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("fs_size");
}
