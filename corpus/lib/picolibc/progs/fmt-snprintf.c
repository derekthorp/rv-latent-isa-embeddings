/* snprintf/sscanf format coverage against expected strings. main() returns 0 only if all match. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>

static int fails;
#define CHECK(expect, ...) do { char b_[128]; snprintf(b_, sizeof b_, __VA_ARGS__); \
    if (strcmp(b_, expect)) { printf("FAIL %s:%d got \"%s\" want \"%s\"\n", __FILE__, __LINE__, b_, expect); fails++; } } while (0)

int main(void)
{
    CHECK("42", "%d", 42);
    CHECK("-2147483648", "%d", INT_MIN);
    CHECK("4294967295", "%u", UINT_MAX);
    CHECK("  -17|-17  |-0017", "%5d|%-5d|%05d", -17, -17, -17);
    CHECK("+5  5", "%+d % d", 5, 5);
    CHECK("0x1f 0X1F 037 1f", "%#x %#X %#o %x", 31, 31, 31, 31);
    CHECK("00000000deadbeef", "%016" PRIx32, (uint32_t)0xdeadbeefu);
    CHECK("-9223372036854775808", "%lld", LLONG_MIN);
    CHECK("18446744073709551615", "%llu", ULLONG_MAX);
    CHECK("123456789abcdef0", "%llx", 0x123456789abcdef0ULL);
    CHECK("abc|  abc|abc  |ab", "%s|%5s|%-5s|%.2s", "abc", "abc", "abc", "abc");
    CHECK("x%y", "%c%%%c", 'x', 'y');
    CHECK("3.141593", "%f", 3.14159265358979);
    CHECK("3.14", "%.2f", 3.14159265358979);
    CHECK("  3.1", "%5.1f", 3.14159265358979);
    CHECK("1.000000e+10", "%e", 1e10);
    CHECK("1.5E-07", "%.1E", 1.5e-7);
    CHECK("0.0001 1e-05 123457 1.23457e+06", "%g %g %g %g", 1e-4, 1e-5, 123456.7, 1234567.0);
    CHECK("inf -inf nan", "%f %f %f", INFINITY, -INFINITY, NAN);
    CHECK("0x1p+0", "%a", 1.0);
    CHECK("-0.000000", "%f", -0.0);
    CHECK("1e+300", "%g", 1e300);
    CHECK("2.2250738585072014e-308", "%.17g", 2.2250738585072014e-308);
    CHECK("0.1", "%.1f", 0.05000000000000001);
    CHECK("[    hi]", "[%*s]", 6, "hi");
    CHECK("[hi    ]", "[%-*s]", 6, "hi");
    CHECK("1.23", "%.*f", 2, 1.2345);
    CHECK("7fffffff", "%" PRIx32, (uint32_t)INT32_MAX);
    CHECK("-1 255 65535", "%hhd %hhu %hu", (signed char)-1, (unsigned char)255, (unsigned short)65535);

    /* truncation return value */
    char small[4];
    int n = snprintf(small, sizeof small, "%s", "hello");
    if (n != 5 || strcmp(small, "hel")) { printf("FAIL truncation n=%d\n", n); fails++; }

    /* sscanf round trips */
    int a; unsigned b; double d; char w[16]; long long ll;
    if (sscanf("  -123 0x7f 2.5e3 word 9007199254740993", "%d %x %lf %15s %lld", &a, &b, &d, w, &ll) != 5 ||
        a != -123 || b != 0x7f || d != 2500.0 || strcmp(w, "word") || ll != 9007199254740993LL) {
        printf("FAIL sscanf\n"); fails++;
    }
    /* integer round trip over a range */
    for (long i = -100000; i <= 100000; i += 997) {
        char buf[32]; long back;
        snprintf(buf, sizeof buf, "%ld", i);
        if (sscanf(buf, "%ld", &back) != 1 || back != i) { printf("FAIL rt %ld\n", i); fails++; break; }
    }
    /* double round trip with %.17g */
    double x = 1.0;
    for (int i = 0; i < 200; i++) {
        char buf[40]; double back;
        x = x * 1.37 + 0.001;
        snprintf(buf, sizeof buf, "%.17g", x);
        if (sscanf(buf, "%lf", &back) != 1 || back != x) { printf("FAIL drt %s\n", buf); fails++; break; }
    }
    printf("fmt-snprintf: %d failures\n", fails);
    return fails != 0;
}
