/* HTIF exit for Zephyr images run bare-metal on Spike (see CMakeLists.txt). Spike polls tohost
 * every few thousand instructions; parking in wfi meanwhile keeps that wait out of the commit log. */
#include <zephyr/kernel.h>
#include <zephyr/init.h>
#include <stdint.h>

volatile uint64_t tohost __attribute__((section(".data.tohost"), aligned(64), used));
volatile uint64_t fromhost __attribute__((section(".data.tohost"), aligned(64), used));

FUNC_NORETURN static void spike_exit(int code)
{
	(void)arch_irq_lock();
	tohost = ((uint64_t)(uint32_t)code << 1) | 1u;
	for (;;) {
		__asm__ volatile("wfi");
	}
}

/* With SPIKE_EXIT_MS the timer decides: main() may just spawn threads and return. */
#ifdef SPIKE_EXIT_MS
#define MAIN_DONE(rc) return (rc)
#else
#define MAIN_DONE(rc) spike_exit(rc)
#endif
#ifdef CONFIG_BOOTARGS
extern int __real_main(int argc, char **argv);
int __wrap_main(int argc, char **argv) { MAIN_DONE(__real_main(argc, argv)); }
#else
extern int __real_main(void);
int __wrap_main(void) { MAIN_DONE(__real_main()); }
#endif

#ifdef SPIKE_EXIT_MS
static void spike_timeout(struct k_timer *t) { ARG_UNUSED(t); spike_exit(0); }
static K_TIMER_DEFINE(spike_exit_timer, spike_timeout, NULL);
static int spike_exit_arm(void)
{
	k_timer_start(&spike_exit_timer, K_MSEC(SPIKE_EXIT_MS), K_NO_WAIT);
	return 0;
}
SYS_INIT(spike_exit_arm, APPLICATION, 99);
#endif
