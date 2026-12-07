/* MiBench port: minimal <netinet/in.h> for newlib (patricia uses struct in_addr and htonl only).
   Target is little-endian RV32. */
#ifndef MIBENCH_NETINET_IN_H
#define MIBENCH_NETINET_IN_H
#include <stdint.h>
struct in_addr { uint32_t s_addr; };
#define htonl(x) __builtin_bswap32((uint32_t)(x))
#define ntohl(x) __builtin_bswap32((uint32_t)(x))
#define htons(x) __builtin_bswap16((uint16_t)(x))
#define ntohs(x) __builtin_bswap16((uint16_t)(x))
#endif
