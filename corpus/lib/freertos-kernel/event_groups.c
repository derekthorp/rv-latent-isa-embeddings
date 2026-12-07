/* Event groups: N worker tasks rendezvous with xEventGroupSync each round (a barrier), a coordinator
 * waits for all-bits and any-bits conditions with and without clear-on-exit, and bits are also set
 * from the timer daemon via xEventGroupSetBitsFromISR's deferred path (xTimerPendFunctionCall). */
#include "FreeRTOS.h"
#include "task.h"
#include "event_groups.h"
#include "timers.h"
#include "rtos_glue.h"

#define N_WORKERS  4
#define ROUNDS     120
#define ALL_SYNC   ( ( 1u << N_WORKERS ) - 1u )
#define BIT_DONE   ( 1u << 8 )
#define BIT_TICK   ( 1u << 9 )
#define BIT_GO     ( 1u << 10 )

static EventGroupHandle_t hSync, hCtl;
static volatile uint32_t errors, roundCount[ N_WORKERS ];
static volatile uint32_t phase;

static void vWorker( void * p )
{
    uint32_t id = ( uint32_t ) p;
    for( uint32_t r = 0; r < ROUNDS; r++ )
    {
        /* Each round: wait for GO (not cleared), do work, then barrier. */
        xEventGroupWaitBits( hCtl, BIT_GO, pdFALSE, pdTRUE, portMAX_DELAY );
        roundCount[ id ]++;
        if( ( r + id ) % 5 == 0 ) taskYIELD();
        EventBits_t b = xEventGroupSync( hSync, 1u << id, ALL_SYNC, pdMS_TO_TICKS( 500 ) );
        if( ( b & ALL_SYNC ) != ALL_SYNC ) errors++;
        /* After the barrier every worker must have finished round r. */
        for( uint32_t k = 0; k < N_WORKERS; k++ ) if( roundCount[ k ] < r + 1 ) errors++;
    }
    xEventGroupSetBits( hCtl, 1u << id );
    vTaskDelete( NULL );
}

static void vPendSet( void * p1, uint32_t bits )
{
    ( void ) p1;
    xEventGroupSetBits( hCtl, ( EventBits_t ) bits );
}

static void vTickTimer( TimerHandle_t t )
{
    ( void ) t;
    xTimerPendFunctionCall( vPendSet, NULL, BIT_TICK, 0 );
}

static void vCoord( void * p )
{
    ( void ) p;
    TimerHandle_t t = xTimerCreate( "tk", 2, pdTRUE, NULL, vTickTimer );
    xTimerStart( t, 0 );
    xEventGroupSetBits( hCtl, BIT_GO );

    /* Wait for any-of the tick bit several times (cleared on exit each time). */
    for( int i = 0; i < 10; i++ )
    {
        EventBits_t b = xEventGroupWaitBits( hCtl, BIT_TICK, pdTRUE, pdFALSE, pdMS_TO_TICKS( 100 ) );
        if( !( b & BIT_TICK ) ) errors++;
    }
    xTimerStop( t, portMAX_DELAY );

    /* All workers report done (all-of, cleared on exit). */
    EventBits_t b = xEventGroupWaitBits( hCtl, ALL_SYNC, pdTRUE, pdTRUE, pdMS_TO_TICKS( 5000 ) );
    if( ( b & ALL_SYNC ) != ALL_SYNC ) errors++;
    if( xEventGroupGetBits( hCtl ) & ALL_SYNC ) errors++;
    xEventGroupClearBits( hCtl, BIT_GO | BIT_TICK );
    if( xEventGroupGetBits( hCtl ) != 0 ) errors++;
    for( uint32_t k = 0; k < N_WORKERS; k++ ) if( roundCount[ k ] != ROUNDS ) errors++;
    if( errors ) { htif_puts( "errors=" ); htif_putu( errors ); htif_puts( "\n" ); }
    finish( errors == 0, "event_groups" );
}

int main( void )
{
    hSync = xEventGroupCreate();
    hCtl = xEventGroupCreate();
    configASSERT( hSync && hCtl );
    for( uint32_t i = 0; i < N_WORKERS; i++ )
        xTaskCreate( vWorker, "wk", configMINIMAL_STACK_SIZE, ( void * ) i, 1 + ( i % 3 ), NULL );
    xTaskCreate( vCoord, "co", configMINIMAL_STACK_SIZE, NULL, 4, NULL );
    vTaskStartScheduler();
    return 2;
}
