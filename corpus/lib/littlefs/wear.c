// Wear-leveling loop: rewrite a config-style file and a growing log hundreds of times with a
// small block_cycles so metadata pairs and data blocks relocate; static data must survive and
// erases must spread across the device.
#define BLOCK_CYCLES 4
#define BLOCK_COUNT 64
#include "harness.h"

#define ROUNDS 32

int main(void) {
    lfs_t lfs; lfs_file_t f;
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_mkdir(&lfs, "etc"), 0);
    CHECK_EQ(h_write_file(&lfs, "static.bin", 600, 4242, 128, 0), 0);
    for (int r = 0; r < ROUNDS; r++) {
        // whole-file rewrite (copy-on-write data blocks + metadata commit)
        CHECK_EQ(h_write_file(&lfs, "etc/config", 300 + (r % 7) * 20, r, 100, LFS_O_TRUNC), 0);
        // counter record updated in place
        uint32_t v = r;
        REQUIRE(lfs_file_open(&lfs, &f, "etc/counter", LFS_O_RDWR | LFS_O_CREAT), 0);
        if (r) { uint32_t old = 0; CHECK_EQ(lfs_file_read(&lfs, &f, &old, 4), 4); CHECK_EQ(old, r - 1); CHECK_EQ(lfs_file_rewind(&lfs, &f), 0); }
        CHECK_EQ(lfs_file_write(&lfs, &f, &v, 4), 4);
        CHECK_EQ(lfs_file_close(&lfs, &f), 0);
        if (r % 16 == 15) {
            CHECK_EQ(lfs_unmount(&lfs), 0);
            REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
            CHECK_EQ(h_verify_file(&lfs, "etc/config", 300 + (r % 7) * 20, r, 64), 0);
            CHECK_EQ(h_verify_file(&lfs, "static.bin", 600, 4242, 256), 0);
        }
    }
    CHECK_EQ(h_verify_file(&lfs, "static.bin", 600, 4242, 100), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    // Erase distribution: many distinct blocks used, and no single block takes most of the wear.
    uint32_t total = 0, maxe = 0, used = 0;
    for (int b = 0; b < BLOCK_COUNT; b++) { total += h_erases[b]; if (h_erases[b] > maxe) maxe = h_erases[b]; if (h_erases[b]) used++; }
    printf("erases total=%lu max=%lu blocks_used=%lu\n", (unsigned long)total, (unsigned long)maxe, (unsigned long)used);
    CHECK(used > BLOCK_COUNT / 2);
    CHECK(maxe * 8 < total);
    return h_done("wear");
}
