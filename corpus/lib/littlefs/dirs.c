// Many small files in nested directories; recursive traversal counting entries and bytes,
// dir_seek/tell/rewind, lfs_fs_traverse block accounting, and recursive teardown.
#include "harness.h"

#define D1 2
#define D2 2
#define NF 3

static int walk(lfs_t *lfs, const char *path, int *files, int *dirs, long *bytes) {
    lfs_dir_t dir; struct lfs_info info; char sub[LFS_NAME_MAX + 1];
    int err = lfs_dir_open(lfs, &dir, path);
    if (err) return err;
    int seen_dot = 0, n;
    while ((n = lfs_dir_read(lfs, &dir, &info)) > 0) {
        if (strcmp(info.name, ".") == 0 || strcmp(info.name, "..") == 0) { seen_dot++; continue; }
        if (info.type == LFS_TYPE_DIR) {
            (*dirs)++;
            snprintf(sub, sizeof sub, "%s/%s", strcmp(path, "/") ? path : "", info.name);
            if ((err = walk(lfs, sub, files, dirs, bytes))) { lfs_dir_close(lfs, &dir); return err; }
        } else {
            (*files)++; *bytes += info.size;
        }
    }
    if (seen_dot != 2) return -100;
    return lfs_dir_close(lfs, &dir);
}

static int count_cb(void *p, lfs_block_t b) { (void)b; (*(int *)p)++; return 0; }

int main(void) {
    lfs_t lfs; char path[64]; struct lfs_info info;
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    long expect_bytes = 0; int expect_files = 0;
    for (int a = 0; a < D1; a++) {
        snprintf(path, sizeof path, "dir%d", a);
        CHECK_EQ(lfs_mkdir(&lfs, path), 0);
        for (int b = 0; b < D2; b++) {
            snprintf(path, sizeof path, "dir%d/sub%d", a, b);
            CHECK_EQ(lfs_mkdir(&lfs, path), 0);
            for (int c = 0; c < NF; c++) {
                lfs_size_t sz = 3 + (a * 37 + b * 11 + c * 5) % 60;
                snprintf(path, sizeof path, "dir%d/sub%d/file%d.txt", a, b, c);
                CHECK_EQ(h_write_file(&lfs, path, sz, a * 100 + b * 10 + c, 16, 0), 0);
                expect_bytes += sz; expect_files++;
            }
        }
        snprintf(path, sizeof path, "dir%d/top.bin", a);
        CHECK_EQ(h_write_file(&lfs, path, 200 + a * 50, a, 64, 0), 0);
        expect_bytes += 200 + a * 50; expect_files++;
    }
    CHECK_EQ(lfs_mkdir(&lfs, "dir0/sub0"), LFS_ERR_EXIST);
    CHECK_EQ(lfs_mkdir(&lfs, "nope/sub"), LFS_ERR_NOENT);
    CHECK_EQ(lfs_unmount(&lfs), 0);

    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    int files = 0, dirs = 0; long bytes = 0;
    CHECK_EQ(walk(&lfs, "/", &files, &dirs, &bytes), 0);
    CHECK_EQ(files, expect_files);
    CHECK_EQ(dirs, D1 + D1 * D2);
    CHECK_EQ(bytes, expect_bytes);
    // verify every small file
    for (int a = 0; a < D1; a++) for (int b = 0; b < D2; b++) for (int c = 0; c < NF; c++) {
        lfs_size_t sz = 3 + (a * 37 + b * 11 + c * 5) % 60;
        snprintf(path, sizeof path, "/dir%d//sub%d/./file%d.txt", a, b, c);  // path normalisation
        CHECK_EQ(h_verify_file(&lfs, path, sz, a * 100 + b * 10 + c, 8), 0);
    }
    // dir seek/tell: remember position of 3rd entry, read on, come back
    lfs_dir_t dir; char first[LFS_NAME_MAX + 1], again[LFS_NAME_MAX + 1];
    CHECK_EQ(lfs_dir_open(&lfs, &dir, "dir1/sub0"), 0);
    for (int i = 0; i < 3; i++) CHECK_EQ(lfs_dir_read(&lfs, &dir, &info), 1);
    lfs_soff_t pos = lfs_dir_tell(&lfs, &dir);
    CHECK(pos >= 0);
    CHECK_EQ(lfs_dir_read(&lfs, &dir, &info), 1); strcpy(first, info.name);
    while (lfs_dir_read(&lfs, &dir, &info) > 0) {}
    CHECK_EQ(lfs_dir_seek(&lfs, &dir, pos), 0);
    CHECK_EQ(lfs_dir_read(&lfs, &dir, &info), 1); strcpy(again, info.name);
    CHECK(strcmp(first, again) == 0);
    CHECK_EQ(lfs_dir_rewind(&lfs, &dir), 0);
    CHECK_EQ(lfs_dir_read(&lfs, &dir, &info), 1);
    CHECK(strcmp(info.name, ".") == 0);
    CHECK_EQ(lfs_dir_close(&lfs, &dir), 0);
    // fs_traverse visits every in-use block; lfs_fs_size agrees
    int blocks = 0;
    CHECK_EQ(lfs_fs_traverse(&lfs, count_cb, &blocks), 0);
    lfs_ssize_t used = lfs_fs_size(&lfs);
    CHECK(used > 0 && used <= blocks);
    // non-empty directory cannot be removed
    CHECK_EQ(lfs_remove(&lfs, "dir1"), LFS_ERR_NOTEMPTY);
    // tear down dir1 bottom-up
    for (int b = 0; b < D2; b++) {
        for (int c = 0; c < NF; c++) { snprintf(path, sizeof path, "dir1/sub%d/file%d.txt", b, c); CHECK_EQ(lfs_remove(&lfs, path), 0); }
        snprintf(path, sizeof path, "dir1/sub%d", b); CHECK_EQ(lfs_remove(&lfs, path), 0);
    }
    CHECK_EQ(lfs_remove(&lfs, "dir1/top.bin"), 0);
    CHECK_EQ(lfs_remove(&lfs, "dir1"), 0);
    CHECK_EQ(lfs_stat(&lfs, "dir1", &info), LFS_ERR_NOENT);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    files = dirs = 0; bytes = 0;
    CHECK_EQ(walk(&lfs, "/", &files, &dirs, &bytes), 0);
    CHECK_EQ(files, expect_files - D2 * NF - 1);
    CHECK_EQ(dirs, (D1 - 1) * (1 + D2));
    CHECK(lfs_fs_size(&lfs) < used);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("dirs");
}
