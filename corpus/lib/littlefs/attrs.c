// Custom attributes: setattr/getattr/removeattr on files, dirs and root; truncated reads,
// NOATTR, NOSPC for oversized attrs, and lfs_file_opencfg with attrs committed on sync/close.
// 128-byte blocks cannot hold this many attributes in one metadata pair, so use 512.
#define BLOCK_SIZE 512
#define BLOCK_COUNT 64
#include "harness.h"

int main(void) {
    lfs_t lfs; lfs_file_t f; uint8_t buf[64], want[64];
    h_init();
    REQUIRE(lfs_format(&lfs, &h_cfg), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    CHECK_EQ(h_write_file(&lfs, "hello", 77, 5, 32, 0), 0);
    CHECK_EQ(lfs_mkdir(&lfs, "dir"), 0);
    // several attribute types per object
    for (int t = 0; t < 5; t++) {
        h_fill(want, 4 + t * 5, t);
        CHECK_EQ(lfs_setattr(&lfs, "hello", 'A' + t, want, 4 + t * 5), 0);
        CHECK_EQ(lfs_setattr(&lfs, "dir", 'a' + t, want, 4 + t), 0);
        CHECK_EQ(lfs_setattr(&lfs, "/", 0x80 + t, want, 2 + t), 0);
    }
    CHECK_EQ(lfs_unmount(&lfs), 0);
    REQUIRE(lfs_mount(&lfs, &h_cfg), 0);
    for (int t = 0; t < 5; t++) {
        h_fill(want, 4 + t * 5, t);
        CHECK_EQ(lfs_getattr(&lfs, "hello", 'A' + t, buf, sizeof buf), 4 + t * 5);
        CHECK(memcmp(buf, want, 4 + t * 5) == 0);
        CHECK_EQ(lfs_getattr(&lfs, "dir", 'a' + t, buf, sizeof buf), 4 + t);
        CHECK(memcmp(buf, want, 4 + t) == 0);
        CHECK_EQ(lfs_getattr(&lfs, "/", 0x80 + t, buf, sizeof buf), 2 + t);
        CHECK(memcmp(buf, want, 2 + t) == 0);
    }
    // short buffer: returns full size, copies only what fits
    memset(buf, 0xee, sizeof buf);
    CHECK_EQ(lfs_getattr(&lfs, "hello", 'A' + 4, buf, 3), 24);
    CHECK_EQ(buf[3], 0xee);
    // update, remove, missing
    CHECK_EQ(lfs_setattr(&lfs, "hello", 'A', "xyz", 3), 0);
    CHECK_EQ(lfs_getattr(&lfs, "hello", 'A', buf, sizeof buf), 3);
    CHECK(memcmp(buf, "xyz", 3) == 0);
    CHECK_EQ(lfs_removeattr(&lfs, "hello", 'B'), 0);
    CHECK_EQ(lfs_getattr(&lfs, "hello", 'B', buf, sizeof buf), LFS_ERR_NOATTR);
    CHECK_EQ(lfs_getattr(&lfs, "hello", 'z', buf, sizeof buf), LFS_ERR_NOATTR);
    CHECK_EQ(lfs_getattr(&lfs, "nofile", 'A', buf, sizeof buf), LFS_ERR_NOENT);
    CHECK_EQ(lfs_setattr(&lfs, "nofile", 'A', buf, 1), LFS_ERR_NOENT);
    // zero-length attribute exists and reads as 0 bytes
    CHECK_EQ(lfs_setattr(&lfs, "dir", 'Z', buf, 0), 0);
    CHECK_EQ(lfs_getattr(&lfs, "dir", 'Z', buf, sizeof buf), 0);
    // file contents untouched by attribute traffic
    CHECK_EQ(h_verify_file(&lfs, "hello", 77, 5, 32), 0);

    // opencfg: attributes bound to an open file, written at sync/close, read at open
    struct { uint32_t version; uint8_t tag[12]; } meta = {7, "metadata-1"}, back;
    struct lfs_attr attrs[] = {{'v', &meta, sizeof meta}};
    struct lfs_file_config fcfg = {.attrs = attrs, .attr_count = 1};
    REQUIRE(lfs_file_opencfg(&lfs, &f, "cfgfile", LFS_O_WRONLY | LFS_O_CREAT, &fcfg), 0);
    CHECK_EQ(lfs_file_write(&lfs, &f, "payload", 7), 7);
    meta.version = 8;                                   // value at close time is what lands
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    CHECK_EQ(lfs_getattr(&lfs, "cfgfile", 'v', &back, sizeof back), sizeof back);
    CHECK_EQ(back.version, 8);
    CHECK(strcmp((char *)back.tag, "metadata-1") == 0);
    memset(&meta, 0, sizeof meta);
    REQUIRE(lfs_file_opencfg(&lfs, &f, "cfgfile", LFS_O_RDONLY, &fcfg), 0);
    CHECK_EQ(meta.version, 8);                          // loaded on open
    CHECK_EQ(lfs_file_close(&lfs, &f), 0);
    // attribute larger than attr_max is rejected
    static uint8_t big[LFS_ATTR_MAX + 1];
    CHECK_EQ(lfs_setattr(&lfs, "hello", 'q', big, LFS_ATTR_MAX + 1), LFS_ERR_NOSPC);
    // attributes follow a renamed file and vanish with a removed one
    CHECK_EQ(lfs_rename(&lfs, "hello", "renamed"), 0);
    CHECK_EQ(lfs_getattr(&lfs, "renamed", 'A', buf, sizeof buf), 3);
    CHECK_EQ(lfs_remove(&lfs, "renamed"), 0);
    CHECK_EQ(h_write_file(&lfs, "renamed", 10, 1, 10, 0), 0);
    CHECK_EQ(lfs_getattr(&lfs, "renamed", 'A', buf, sizeof buf), LFS_ERR_NOATTR);
    CHECK_EQ(lfs_unmount(&lfs), 0);
    return h_done("attrs");
}
