// Rename files and directories within and across directories (moves), rename over existing
// files/empty dirs, error cases (NOENT, ISDIR, NOTDIR, NOTEMPTY), and remove; contents checked.
#include "harness.h"

int main(void) {
    lfs_t lfs; struct lfs_info info; char a[48], b[48];
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_mkdir(&lfs, "src"), 0);
    CHECK_EQ(lfs_mkdir(&lfs, "dst"), 0);
    CHECK_EQ(lfs_mkdir(&lfs, "dst/deep"), 0);
    for (int i = 0; i < 4; i++) {
        snprintf(a, sizeof a, "src/f%02d", i);
        CHECK_EQ(h_write_file(&lfs, a, 20 + i * 41, i, 64, 0), 0);
    }
    // rename in place, then move across directories, round-robin
    for (int round = 0; round < 3; round++) {
        for (int i = 0; i < 4; i++) {
            const char *from = (round % 3 == 0) ? "src" : (round % 3 == 1) ? "dst" : "dst/deep";
            const char *to   = (round % 3 == 0) ? "dst" : (round % 3 == 1) ? "dst/deep" : "src";
            snprintf(a, sizeof a, "%s/f%02d", from, i);
            snprintf(b, sizeof b, "%s/f%02d", to, i);
            CHECK_EQ(lfs_rename(&lfs, a, b), 0);
            CHECK_EQ(lfs_stat(&lfs, a, &info), LFS_ERR_NOENT);
        }
        CHECK_EQ(lfs_unmount(&lfs), 0);
        REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    }
    for (int i = 0; i < 4; i++) {   // 3 rounds = one full cycle: back in src
        snprintf(a, sizeof a, "src/f%02d", i);
        CHECK_EQ(h_verify_file(&lfs, a, 20 + i * 41, i, 50), 0);
    }
    // rename onto an existing file replaces it
    CHECK_EQ(lfs_rename(&lfs, "src/f00", "src/f01"), 0);
    CHECK_EQ(h_verify_file(&lfs, "src/f01", 20, 0, 50), 0);
    CHECK_EQ(lfs_stat(&lfs, "src/f00", &info), LFS_ERR_NOENT);
    // rename to itself is a no-op
    CHECK_EQ(lfs_rename(&lfs, "src/f02", "src/f02"), 0);
    CHECK_EQ(h_verify_file(&lfs, "src/f02", 20 + 2 * 41, 2, 50), 0);
    // error cases
    CHECK_EQ(lfs_rename(&lfs, "src/none", "src/x"), LFS_ERR_NOENT);
    CHECK_EQ(lfs_rename(&lfs, "src/f03", "dst"), LFS_ERR_ISDIR);
    CHECK_EQ(lfs_rename(&lfs, "dst", "src/f03"), LFS_ERR_NOTDIR);
    CHECK_EQ(lfs_rename(&lfs, "dst/deep", "src"), LFS_ERR_NOTEMPTY);
    CHECK_EQ(lfs_rename(&lfs, "src/f03", "nodir/f03"), LFS_ERR_NOENT);
    // move a whole directory tree
    CHECK_EQ(h_write_file(&lfs, "dst/deep/keep", 333, 77, 64, 0), 0);
    CHECK_EQ(lfs_rename(&lfs, "dst/deep", "src/moved"), 0);
    CHECK_EQ(h_verify_file(&lfs, "src/moved/keep", 333, 77, 64), 0);
    CHECK_EQ(lfs_stat(&lfs, "dst/deep", &info), LFS_ERR_NOENT);
    // rename a dir onto an empty dir
    CHECK_EQ(lfs_mkdir(&lfs, "empty"), 0);
    CHECK_EQ(lfs_rename(&lfs, "dst", "empty"), 0);
    CHECK_EQ(lfs_stat(&lfs, "empty", &info), 0);
    CHECK_EQ(info.type, LFS_TYPE_DIR);
    CHECK_EQ(lfs_stat(&lfs, "dst", &info), LFS_ERR_NOENT);
    // remove everything in src
    lfs_dir_t dir; int removed = 0;
    for (int i = 1; i < 4; i++) { snprintf(a, sizeof a, "src/f%02d", i); CHECK_EQ(lfs_remove(&lfs, a), 0); removed++; }
    CHECK_EQ(lfs_remove(&lfs, "src/f05"), LFS_ERR_NOENT);
    CHECK_EQ(lfs_remove(&lfs, "src"), LFS_ERR_NOTEMPTY);
    CHECK_EQ(lfs_remove(&lfs, "src/moved/keep"), 0);
    CHECK_EQ(lfs_remove(&lfs, "src/moved"), 0);
    CHECK_EQ(lfs_remove(&lfs, "src"), 0);
    CHECK_EQ(lfs_remove(&lfs, "empty"), 0);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    int n = 0;
    REQUIRE(lfs_dir_open(&lfs, &dir, "/"), 0);
    while (lfs_dir_read(&lfs, &dir, &info) > 0) n++;
    CHECK_EQ(lfs_dir_close(&lfs, &dir), 0);
    CHECK_EQ(n, 2);   // only . and ..
    CHECK_EQ(removed, 3);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("rename_remove");
}
