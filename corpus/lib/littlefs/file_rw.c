// Write files of many sizes (inline, single block, CTZ skip-list) with several chunk sizes and
// read them back byte-exact; O_TRUNC overwrite, O_EXCL and missing-file error paths.
#include "harness.h"

static const lfs_size_t sizes[] = {0, 1, 33, 129, 700};
static const lfs_size_t chunks[] = {1, 24, 128};

int main(void) {
    lfs_t lfs; lfs_file_t f; struct lfs_info info; char name[24];
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    int k = 0;
    for (unsigned c = 0; c < sizeof chunks / sizeof *chunks; c++) {
        for (unsigned s = 0; s < sizeof sizes / sizeof *sizes; s++, k++) {
            lfs_size_t size = sizes[s], wch = chunks[c], rch = chunks[(c + s) % 3];
            if (wch == 1 && size > 33) continue;   // keep the byte-at-a-time case short
            snprintf(name, sizeof name, "f%u_%lu", c, (unsigned long)size);
            CHECK_EQ(h_write_file(&lfs, name, size, k, wch, LFS_O_EXCL), 0);
            CHECK_EQ(h_verify_file(&lfs, name, size, k, rch), 0);
            CHECK_EQ(lfs_stat(&lfs, name, &info), 0);
            CHECK_EQ(info.size, size);
            CHECK_EQ(info.type, LFS_TYPE_REG);
            // exclusive create of an existing file fails
            CHECK_EQ(lfs_file_open(&lfs, &f, name, LFS_O_WRONLY | LFS_O_CREAT | LFS_O_EXCL), LFS_ERR_EXIST);
            // overwrite with a different size via O_TRUNC
            lfs_size_t size2 = (size * 3) / 5 + 9;
            CHECK_EQ(h_write_file(&lfs, name, size2, k + 1000, rch, LFS_O_TRUNC), 0);
            CHECK_EQ(h_verify_file(&lfs, name, size2, k + 1000, wch), 0);
            if (size >= 1000) CHECK_EQ(lfs_remove(&lfs, name), 0);  // make room
        }
    }
    CHECK_EQ(lfs_file_open(&lfs, &f, "missing", LFS_O_RDONLY), LFS_ERR_NOENT);
    CHECK_EQ(lfs_file_open(&lfs, &f, "nodir/x", LFS_O_WRONLY | LFS_O_CREAT), LFS_ERR_NOENT);
    CHECK_EQ(lfs_mkdir(&lfs, "adir"), 0);
    CHECK_EQ(lfs_file_open(&lfs, &f, "adir", LFS_O_RDONLY), LFS_ERR_ISDIR);
    CHECK_EQ(lfs_unmount(&lfs), 0);

    // everything small is still there after a remount
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    k = 0;
    for (unsigned c = 0; c < sizeof chunks / sizeof *chunks; c++)
        for (unsigned s = 0; s < sizeof sizes / sizeof *sizes; s++, k++) {
            lfs_size_t size = sizes[s];
            if ((chunks[c] == 1 && size > 33) || size >= 1000) continue;
            snprintf(name, sizeof name, "f%u_%lu", c, (unsigned long)size);
            CHECK_EQ(h_verify_file(&lfs, name, (size * 3) / 5 + 9, k + 1000, 32), 0);
        }
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("file_rw");
}
