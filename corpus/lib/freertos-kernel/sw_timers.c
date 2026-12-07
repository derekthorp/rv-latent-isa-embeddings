/* Software timers: several auto-reload timers with different periods, one-shot timers re-armed from
 * their own callbacks, period changes, reset (watchdog-style) and pended function calls, all driven
 * through the timer service task. After RUN_TICKS ticks the callback counts must match the periods. */
#include "FreeRTOS.h"
#include "task.h"
#include "timers.h"
#include "rtos_glue.h"

#define RUN_TICKS   200
#define N_AUTO      4

static TimerHandle_t hAuto[ N_AUTO ], hOneShot, hWatchdog, hChange;
static volatile uint32_t autoCount[ N_AUTO ], oneShotCount, watchdogFired, changeCount, pendCount;
static volatile TickType_t lastOneShot;
static volatile uint32_t errors;
static const TickType_t periods[ N_AUTO ] = { 3, 5, 7, 11 };

static void vAutoCb( TimerHandle_t t )
{
    uint32_t id = ( uint32_t ) pvTimerGetTimerID( t );
    autoCount[ id ]++;
}

static void vPended( void * p1, uint32_t p2 )
{
    if( ( uint32_t ) p1 != 0xC0FFEEu ) errors++;
    pendCount += p2;
}

static void vOneShotCb( TimerHandle_t t )
{
    TickType_t now = xTaskGetTickCount();
    if( oneShotCount && now - lastOneShot != xTimerGetPeriod( t ) ) errors++;
    lastOneShot = now;
    oneShotCount++;
    xTimerStart( t, 0 );                 /* re-arm from the daemon task */
    xTimerPendFunctionCall( vPended, ( void * ) 0xC0FFEEu, 2, 0 );
}

static void vWatchdogCb( TimerHandle_t t )
{
    ( void ) t;
    watchdogFired++;
}

static void vChangeCb( TimerHandle_t t )
{
    changeCount++;
    if( changeCount == 5 ) xTimerChangePeriod( t, 2, 0 );
}

static void vKicker( void * p )
{
    ( void ) p;
    /* Keep resetting a 10-tick watchdog for 100 ticks, then let it fire once. */
    for( int i = 0; i < 25; i++ )
    {
        vTaskDelay( 4 );
        xTimerReset( hWatchdog, portMAX_DELAY );
    }
    vTaskDelete( NULL );
}

static void vCheck( void * p )
{
    ( void ) p;
    TickType_t start = xTaskGetTickCount();
    for( int i = 0; i < N_AUTO; i++ ) xTimerStart( hAuto[ i ], 0 );
    xTimerStart( hOneShot, 0 );
    xTimerStart( hWatchdog, 0 );
    xTimerStart( hChange, 0 );
    vTaskDelayUntil( &start, RUN_TICKS );
    for( int i = 0; i < N_AUTO; i++ ) xTimerStop( hAuto[ i ], portMAX_DELAY );
    xTimerStop( hOneShot, portMAX_DELAY );
    xTimerStop( hChange, portMAX_DELAY );
    vTaskDelay( 2 );                     /* let the daemon drain its command queue */

    int ok = errors == 0;
    for( int i = 0; i < N_AUTO; i++ )
    {
        uint32_t expect = RUN_TICKS / periods[ i ];
        if( autoCount[ i ] + 1 < expect || autoCount[ i ] > expect ) ok = 0;
        if( xTimerIsTimerActive( hAuto[ i ] ) ) ok = 0;
    }
    if( oneShotCount < RUN_TICKS / 9 - 1 || oneShotCount > RUN_TICKS / 9 ) ok = 0;
    if( pendCount != 2 * oneShotCount ) ok = 0;
    if( watchdogFired != 1 ) ok = 0;
    /* 4 firings at period 6 (24 ticks), then period 2 for the rest. */
    if( changeCount < 4 + ( RUN_TICKS - 30 ) / 2 - 2 || changeCount > 4 + ( RUN_TICKS - 24 ) / 2 + 1 ) ok = 0;
    if( !ok )
    {
        for( int i = 0; i < N_AUTO; i++ ) { htif_putu( autoCount[ i ] ); htif_puts( " " ); }
        htif_puts( "one=" ); htif_putu( oneShotCount ); htif_puts( " pend=" ); htif_putu( pendCount );
        htif_puts( " wd=" ); htif_putu( watchdogFired ); htif_puts( " chg=" ); htif_putu( changeCount );
        htif_puts( " err=" ); htif_putu( errors ); htif_puts( "\n" );
    }
    finish( ok, "sw_timers" );
}

int main( void )
{
    for( int i = 0; i < N_AUTO; i++ )
        hAuto[ i ] = xTimerCreate( "auto", periods[ i ], pdTRUE, ( void * ) i, vAutoCb );
    hOneShot = xTimerCreate( "one", 9, pdFALSE, NULL, vOneShotCb );
    hWatchdog = xTimerCreate( "wd", 10, pdFALSE, NULL, vWatchdogCb );
    hChange = xTimerCreate( "chg", 6, pdTRUE, NULL, vChangeCb );
    configASSERT( hOneShot && hWatchdog && hChange );
    xTaskCreate( vKicker, "kick", configMINIMAL_STACK_SIZE, NULL, 2, NULL );
    xTaskCreate( vCheck, "check", configMINIMAL_STACK_SIZE, NULL, 3, NULL );
    vTaskStartScheduler();
    return 2;
}
