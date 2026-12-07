// Power-loss atomicity: an update (rewrite a file, rename another, create a dir) is cut off
// after every possible number of block-device progs; each cut image must mount and show either
// the old or the new state of every object, never a mix or a corrupt file.
#define BLOCK_COUNT 32
#include "harness.h"

static uint8_t snap[BLOCK_SIZE * BLOCK_COUNT];

static void setup(lfs_t *lfs) {
    REQUIRE(lfs_format(lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(lfs, &h_cfg), 0);
    REQUIRE(h_write_file(lfs, "a", 150, 1, 64, 0), 0);
    REQUIRE(h_write_file(lfs, "b", 90, 2, 64, 0), 0);
}
static void update(lfs_t *lfs) {
    REQUIRE(h_write_file(lfs, "a", 100, 11, 100, LFS_O_TRUNC), 0);
    REQUIRE(lfs_rename(lfs, "b", "b2"), 0);
    REQUIRE(lfs_mkdir(lfs, "newdir"), 0);
}

int main(void) {
    lfs_t lfs; struct lfs_info info;
    h_init();
    h_snap = snap;
    int trials = 0, saw_old = 0, saw_new = 0;
    for (uint32_t cut = 1; ; cut++) {
        setup(&lfs);
        h_snap_at = h_progs + cut;
        uint32_t before = h_progs;
        update(&lfs);
        REQUIRE(lfs_unmount(&lfs), 0);
        uint32_t used = h_progs - before;
        h_snap_at = 0;
        if (cut > used) break;               // every cut point covered
        trials++;
        memcpy(h_disk, snap, sizeof snap);   // "reboot" from the image at the cut
        REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
        int a_old = h_verify_file(&lfs, "a", 150, 1, 64) == 0;
        int a_new = h_verify_file(&lfs, "a", 100, 11, 64) == 0;
        CHECK(a_old ^ a_new);
        saw_old += a_old; saw_new += a_new;
        int b_old = lfs_stat(&lfs, "b", &info) == 0, b_new = lfs_stat(&lfs, "b2", &info) == 0;
        CHECK(b_old ^ b_new);
        CHECK_EQ(h_verify_file(&lfs, b_old ? "b" : "b2", 90, 2, 64), 0);
        int d_there = lfs_stat(&lfs, "newdir", &info) == 0;
        if (d_there) CHECK_EQ(info.type, LFS_TYPE_DIR);
        // the filesystem can be repaired and stays writable after the cut
        CHECK_EQ(lfs_fs_mkconsistent(&lfs), 0);
        CHECK_EQ(lfs_mkdir(&lfs, d_there ? "after" : "newdir"), 0);
        CHECK_EQ(lfs_unmount(&lfs), 0);
    }
    printf("cut points=%d old=%d new=%d\n", trials, saw_old, saw_new);
    CHECK(trials >= 5);
    CHECK(saw_old > 0 && saw_new > 0);
    return h_done("powerloss");
}
