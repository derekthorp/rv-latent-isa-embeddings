// On-disk version handling (built with LFS_MULTIVERSION): format and use a v2.0 image (no FCRCs),
// mount it with a v2.1 driver, upgrade the superblock via lfs_fs_mkconsistent, and check that a
// v2.0-only driver then refuses the newer image.
#include "harness.h"

int main(void) {
    lfs_t lfs; struct lfs_fsinfo fi; char name[24];
    h_init();
    struct lfs_config v20 = h_cfg; v20.disk_version = 0x00020000;
    REQUIRE(lfs_format(&lfs, &v20), 0);
    REQUIRE(lfs_mount(&lfs, &v20), 0);
    CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
    CHECK_EQ(fi.disk_version, 0x00020000);
    CHECK_EQ(lfs_mkdir(&lfs, "old"), 0);
    for (int i = 0; i < 5; i++) {
        snprintf(name, sizeof name, "old/f%d", i);
        CHECK_EQ(h_write_file(&lfs, name, 30 + i * 70, i, 48, 0), 0);
    }
    // append rounds produce many commits to the same metadata pair (v2.0 commit format)
    for (int r = 0; r < 10; r++) {
        snprintf(name, sizeof name, "old/f%d", r % 5);
        CHECK_EQ(lfs_setattr(&lfs, name, 'r', &r, sizeof r), 0);
    }
    CHECK_EQ(lfs_unmount(&lfs), 0);

    // a current driver mounts the old image; it still reports 2.0 until something writes the superblock
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
    CHECK_EQ(fi.disk_version, 0x00020000);
    for (int i = 0; i < 5; i++) {
        snprintf(name, sizeof name, "old/f%d", i);
        CHECK_EQ(h_verify_file(&lfs, name, 30 + i * 70, i, 48), 0);
    }
    CHECK_EQ(lfs_fs_mkconsistent(&lfs), 0);
    CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
    CHECK_EQ(fi.disk_version, LFS_DISK_VERSION);
    CHECK_EQ(lfs_mkdir(&lfs, "new"), 0);
    for (int i = 0; i < 5; i++) {
        snprintf(name, sizeof name, "new/g%d", i);
        CHECK_EQ(h_write_file(&lfs, name, 500 - i * 40, 100 + i, 64, 0), 0);
    }
    CHECK_EQ(lfs_unmount(&lfs), 0);

    // the upgraded image is persistent and refuses an older driver
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
    CHECK_EQ(fi.disk_version, LFS_DISK_VERSION);
    for (int i = 0; i < 5; i++) {
        int r = 5 + i, got = -1;   // last setattr round per file
        snprintf(name, sizeof name, "old/f%d", i);
        CHECK_EQ(lfs_getattr(&lfs, name, 'r', &got, sizeof got), sizeof got);
        CHECK_EQ(got, r);
        snprintf(name, sizeof name, "new/g%d", i);
        CHECK_EQ(h_verify_file(&lfs, name, 500 - i * 40, 100 + i, 64), 0);
    }
    CHECK_EQ(lfs_unmount(&lfs), 0);
    CHECK_EQ(lfs_mount(&lfs, &v20), LFS_ERR_INVAL);
    return h_done("multiversion");
}
