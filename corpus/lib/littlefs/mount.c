// format, mount, unmount; error paths for unformatted and mismatched geometry; fs_stat fields.
#include "harness.h"

int main(void) {
    lfs_t lfs; struct lfs_fsinfo fi;
    h_init();
    // An all-zero device has no superblock.
    CHECK_EQ(lfs_mount(&lfs, &h_cfg), LFS_ERR_CORRUPT);
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    for (int cycle = 0; cycle < 6; cycle++) {
        REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
        CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
        CHECK_EQ(fi.disk_version, LFS_DISK_VERSION);
        CHECK_EQ(fi.block_size, BLOCK_SIZE);
        CHECK_EQ(fi.block_count, BLOCK_COUNT);
        CHECK_EQ(fi.name_max, LFS_NAME_MAX);
        CHECK_EQ(fi.file_max, LFS_FILE_MAX);
        CHECK_EQ(fi.attr_max, LFS_ATTR_MAX);
        // churn the root directory so the superblock pair gets compacted/expanded over time
        char name[16]; snprintf(name, sizeof name, "d%d", cycle);
        CHECK_EQ(lfs_mkdir(&lfs, name), 0);
        CHECK_EQ(lfs_mkdir(&lfs, name), LFS_ERR_EXIST);
        if (cycle % 3 == 0) CHECK_EQ(lfs_remove(&lfs, name), 0);
        CHECK_EQ(lfs_unmount(&lfs), 0);
    }
    // count what survived
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    lfs_dir_t dir; struct lfs_info info; int n = 0;
    REQUIRE(lfs_dir_open(&lfs, &dir, "/"), 0);
    while (lfs_dir_read(&lfs, &dir, &info) > 0) if (info.type == LFS_TYPE_DIR && info.name[0] == 'd') n++;
    CHECK_EQ(lfs_dir_close(&lfs, &dir), 0);
    CHECK_EQ(n, 6 - 2);
    CHECK_EQ(lfs_unmount(&lfs), 0);

    // A config with a different block size must not mount this image.
    struct lfs_config bad = h_cfg; bad.block_size = BLOCK_SIZE * 2; bad.block_count = BLOCK_COUNT / 2;
    bad.cache_size = CACHE_SIZE;
    CHECK(lfs_mount(&lfs, &bad) < 0);
    // A config claiming fewer blocks than the superblock records is rejected.
    struct lfs_config small = h_cfg; small.block_count = BLOCK_COUNT / 2;
    CHECK_EQ(lfs_mount(&lfs, &small), LFS_ERR_INVAL);
    // block_count = 0 means "read it from the superblock".
    struct lfs_config any = h_cfg; any.block_count = 0;
    CHECK_EQ(lfs_mount(&lfs, &any), 0);
    CHECK_EQ(lfs_fs_stat(&lfs, &fi), 0);
    CHECK_EQ(fi.block_count, BLOCK_COUNT);
    CHECK_EQ(lfs_unmount(&lfs), 0);

    // Reformat wipes everything.
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(lfs_stat(&lfs, "d1", &info), LFS_ERR_NOENT);
    CHECK_EQ(lfs_stat(&lfs, "/", &info), 0);
    CHECK_EQ(info.type, LFS_TYPE_DIR);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("mount");
}
