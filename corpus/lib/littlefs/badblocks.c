// Bad-block handling: prog/erase on marked blocks report LFS_ERR_CORRUPT, forcing littlefs to
// relocate data and metadata; more blocks go bad between rounds and everything must verify.
#include "harness.h"

#define NFILES 4

int main(void) {
    lfs_t lfs; char name[24];
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_mkdir(&lfs, "data"), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    int nbad = 0;
    for (int round = 0; round < 3; round++) {
        // wear out another slice of the device (never the superblock pair 0/1)
        for (int b = 2 + round; b < BLOCK_COUNT; b += 7) if (!h_bad[b]) { h_bad[b] = 1; nbad++; }
        REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
        for (int i = 0; i < NFILES; i++) {
            snprintf(name, sizeof name, "data/r%d_%d", round, i);
            CHECK_EQ(h_write_file(&lfs, name, 60 + i * 90, round * 16 + i, 64, 0), 0);
        }
        // rewrite one earlier file per round so old data on now-bad blocks gets relocated
        if (round) {
            snprintf(name, sizeof name, "data/r%d_%d", round - 1, 0);
            CHECK_EQ(h_write_file(&lfs, name, 777, 5000 + round, 100, LFS_O_TRUNC), 0);
        }
        CHECK_EQ(lfs_unmount(&lfs), 0);
        REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
        for (int r = round >= 2 ? round - 2 : 0; r <= round; r++)
            for (int i = 0; i < NFILES; i++) {
                snprintf(name, sizeof name, "data/r%d_%d", r, i);
                if (i == 0 && r < round) CHECK_EQ(h_verify_file(&lfs, name, 777, 5000 + r + 1, 64), 0);
                else CHECK_EQ(h_verify_file(&lfs, name, 60 + i * 90, r * 16 + i, 64), 0);
            }
        // free the oldest round to keep the device from filling up
        if (round >= 2) for (int i = 0; i < NFILES; i++) {
            snprintf(name, sizeof name, "data/r%d_%d", round - 2, i);
            CHECK_EQ(lfs_remove(&lfs, name), 0);
        }
        CHECK_EQ(lfs_unmount(&lfs), 0);
    }

    printf("bad blocks: %d of %d\n", nbad, BLOCK_COUNT);
    CHECK(nbad > BLOCK_COUNT / 4);
    return h_done("badblocks");
}
