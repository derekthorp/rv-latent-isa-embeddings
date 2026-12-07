#ifndef HTIF_H
#define HTIF_H
#include <stddef.h>
void htif_exit(int code) __attribute__((noreturn));
void htif_write(const char *buf, size_t len);
void htif_puts(const char *s);
void htif_putu(unsigned long v);
#endif
