/* Shared hooks for every program: failures exit through HTIF with a distinct code. */
#include "FreeRTOS.h"
#include "task.h"
#include "htif.h"

void vAssertCalled( const char * file, int line )
{
    htif_puts( "ASSERT " ); htif_puts( file ); htif_puts( ":" ); htif_putu( ( unsigned long ) line ); htif_puts( "\n" );
    htif_exit( 3 );
}

void vApplicationMallocFailedHook( void )
{
    htif_puts( "malloc failed\n" );
    htif_exit( 4 );
}

void vApplicationStackOverflowHook( TaskHandle_t xTask, char * pcTaskName )
{
    ( void ) xTask;
    htif_puts( "stack overflow in " ); htif_puts( pcTaskName ); htif_puts( "\n" );
    htif_exit( 5 );
}

/* Sleep until the next interrupt instead of spinning, as an embedded idle loop would. */
void vApplicationIdleHook( void )
{
    __asm__ volatile ( "wfi" );
}

/* Overrides the port's weak spin-forever handlers so a bad trap ends the run instead of hanging it. */
void freertos_risc_v_application_exception_handler( void )
{
    uint32_t cause, epc;
    __asm__ volatile ( "csrr %0, mcause" : "=r"( cause ) );
    __asm__ volatile ( "csrr %0, mepc" : "=r"( epc ) );
    htif_puts( "exception mcause=" ); htif_putu( cause ); htif_puts( " mepc=" ); htif_putu( epc ); htif_puts( "\n" );
    htif_exit( 6 );
}

void freertos_risc_v_application_interrupt_handler( void )
{
    uint32_t cause;
    __asm__ volatile ( "csrr %0, mcause" : "=r"( cause ) );
    htif_puts( "unexpected interrupt mcause=" ); htif_putu( cause ); htif_puts( "\n" );
    htif_exit( 7 );
}

/* Called by a program's checker task: prints the verdict and ends the simulation. */
void finish( int ok, const char * name )
{
    htif_puts( name ); htif_puts( ok ? ": PASS\n" : ": FAIL\n" );
    htif_exit( ok ? 0 : 1 );
}
