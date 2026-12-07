/* libm double and float functions against known constants (relative error bounds).
 * main() returns 0 only if every result is within tolerance. */
#include <stdio.h>
#include <math.h>
#include <float.h>

static int fails;
static void chk(const char *what, double got, double want, double tol)
{
    double err = want == 0 ? fabs(got) : fabs((got - want) / want);
    if (!(err <= tol)) { printf("FAIL %s got %.17g want %.17g\n", what, got, want); fails++; }
}
#define D(expr, want) chk(#expr, (expr), (want), 4 * DBL_EPSILON)
#define F(expr, want) chk(#expr, (double)(expr), (want), 4 * FLT_EPSILON)

int main(void)
{
    volatile double one = 1.0, two = 2.0, half = 0.5, ten = 10.0;
    volatile float onef = 1.0f, twof = 2.0f, halff = 0.5f;
    D(exp(one), 2.718281828459045);
    D(log(ten), 2.302585092994046);
    D(log2(ten), 3.321928094887362);
    D(log10(two), 0.3010299956639812);
    D(sqrt(two), 1.4142135623730951);
    D(cbrt(ten), 2.154434690031884);
    D(sin(one), 0.8414709848078965);
    D(cos(one), 0.5403023058681398);
    D(tan(half), 0.5463024898437905);
    D(atan(one) * 4, 3.141592653589793);
    D(asin(half), 0.5235987755982989);
    D(acos(half), 1.0471975511965979);
    D(atan2(one, -one), 2.356194490192345);
    D(sinh(one), 1.1752011936438014);
    D(cosh(one), 1.5430806348152437);
    D(tanh(half), 0.46211715726000974);
    D(pow(two, 0.5), 1.4142135623730951);
    D(pow(ten, -3.0), 0.001);
    D(hypot(3.0 * one, 4.0 * one), 5.0);
    D(expm1(1e-10 * one), 1.00000000005e-10);
    D(log1p(1e-10 * one), 9.9999999995e-11);
    D(erf(half), 0.5204998778130465);
    D(tgamma(5.5 * one), 52.34277778455352);
    D(lgamma(ten), 12.801827480081469);
    D(fmod(10.5 * one, 3.0), 1.5);
    D(remainder(10.5 * one, 3.0), -1.5);
    D(ldexp(0.75 * one, 10), 768.0);
    D(floor(-2.5 * one), -3.0);
    D(ceil(-2.5 * one), -2.0);
    D(round(2.5 * one), 3.0);
    D(trunc(-2.7 * one), -2.0);
    D(nextafter(one, two) - 1.0, DBL_EPSILON);
    F(expf(onef), 2.7182817f);
    F(logf(twof), 0.6931472f);
    F(sinf(onef), 0.84147096f);
    F(cosf(onef), 0.5403023f);
    F(sqrtf(twof), 1.4142135f);
    F(powf(twof, halff), 1.4142135f);
    F(atan2f(onef, twof), 0.4636476f);
    /* range reduction on large arguments */
    D(sin(1e6 * one), -0.34999350217129294);
    D(cos(1e22 * one), 0.5232147853951389);
    /* sweep: sin^2 + cos^2 == 1, exp(log(x)) == x */
    for (int i = 1; i < 60; i++) {
        double x = i * 0.4731 * one;
        double s = sin(x), c = cos(x);
        chk("sin2+cos2", s * s + c * c, 1.0, 8 * DBL_EPSILON);
        chk("exp(log)", exp(log(x)), x, 8 * DBL_EPSILON);
    }
    /* special values */
    if (!isnan(sqrt(-one)) || !isinf(log(0.0 * one)) || signbit(log(0.0 * one)) == 0 || !isinf(exp(1000 * one))) {
        printf("FAIL special values\n"); fails++;
    }
    int e; double m = frexp(48.0 * one, &e);
    if (m != 0.75 || e != 6) { printf("FAIL frexp\n"); fails++; }
    printf("libm-consts: %d failures\n", fails);
    return fails != 0;
}
