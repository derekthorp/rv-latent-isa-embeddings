// Remount persistence: many mount/write/unmount sessions, each verifying all earlier sessions'
// files after remount; unsynced writes are lost but synced ones survive a "crash" (no unmount).
#include "harness.h"

#define SESSIONS 8
static uint8_t image[BLOCK_SIZE * BLOCK_COUNT];

int main(void) {
    lfs_t lfs; lfs_file_t f; char name[32]; struct lfs_info info;
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    for (int s = 0; s < SESSIONS; s++) {
        REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
        for (int p = 0; p < s; p++) {        // everything from earlier sessions still there
            snprintf(name, sizeof name, "s%02d", p);
            lfs_size_t sz = 50 + (p * 97) % 700;
            if (p % 4 == 3) sz = 0;          // removed later, see below
            if (sz) CHECK_EQ(h_verify_file(&lfs, name, sz, p, 96), 0);
            else    CHECK_EQ(lfs_stat(&lfs, name, &info), LFS_ERR_NOENT);
        }
        snprintf(name, sizeof name, "s%02d", s);
        CHECK_EQ(h_write_file(&lfs, name, 50 + (s * 97) % 700, s, 80, 0), 0);
        if (s % 4 == 3) CHECK_EQ(lfs_remove(&lfs, name), 0);
        CHECK_EQ(lfs_unmount(&lfs), 0);
    }
    // Crash test: synced data survives, data written after the last sync does not.
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    static uint8_t a[400], b[400];
    h_fill(a, 400, 1); h_fill(b, 400, 2);
    REQUIRE(lfs_file_open(&lfs, &f, "journal", LFS_O_WRONLY | LFS_O_CREAT), 0);
    CHECK_EQ(lfs_file_write(&lfs, &f, a, 400), 400);
    CHECK_EQ(lfs_file_sync(&lfs, &f), 0);
    CHECK_EQ(lfs_file_write(&lfs, &f, b, 400), 400);   // never synced
    memcpy(image, h_disk, sizeof image);                // power cut here
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);                // clean shutdown: 800 bytes
    CHECK_EQ(lfs_stat(&lfs, "journal", &info), 0);
    CHECK_EQ(info.size, 800);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    memcpy(h_disk, image, sizeof image);                // reboot from the crashed image
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_stat(&lfs, "journal", &info), 0);
    CHECK_EQ(info.size, 400);
    REQUIRE(lfs_file_open(&lfs, &f, "journal", LFS_O_RDONLY), 0);
    static uint8_t got[400];
    CHECK_EQ(lfs_file_read(&lfs, &f, got, 400), 400);
    CHECK(memcmp(got, a, 400) == 0);
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    CHECK_EQ(lfs_fs_mkconsistent(&lfs), 0);
    for (int p = 0; p < SESSIONS; p++) if (p % 4 != 3) {
        snprintf(name, sizeof name, "s%02d", p);
        CHECK_EQ(h_verify_file(&lfs, name, 50 + (p * 97) % 700, p, 128), 0);
    }
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("persist");
}
