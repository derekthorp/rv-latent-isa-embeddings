/* Direct-to-task notifications: a client/server round trip using notify-value-with-overwrite and
 * ulTaskNotifyTake as a binary semaphore, a counting-semaphore style burst (notify-give N times, take
 * them one at a time), bit-setting into index 1 with xTaskNotifyWaitIndexed, and gives on index 1
 * from a software timer callback. */
#include "FreeRTOS.h"
#include "task.h"
#include "timers.h"
#include "rtos_glue.h"

#define ROUNDS  700
#define BURST   40

static TaskHandle_t hServer, hClient, hBits;
static volatile uint32_t errors, timerGives, bitsSeen;

static void vServer( void * p )
{
    ( void ) p;
    for( ;; )
    {
        uint32_t v;
        xTaskNotifyWait( 0, 0xFFFFFFFFu, &v, portMAX_DELAY );
        /* Reply with a function of the request; client checks it. */
        xTaskNotify( hClient, v * 2654435761u + 1u, eSetValueWithOverwrite );
    }
}

static void vBits( void * p )
{
    ( void ) p;
    uint32_t acc = 0;
    while( acc != 0xFFu )
    {
        uint32_t v;
        if( xTaskNotifyWaitIndexed( 1, 0, 0xFFFFFFFFu, &v, pdMS_TO_TICKS( 100 ) ) != pdPASS ) { errors++; break; }
        acc |= v;
    }
    bitsSeen = acc;
    vTaskSuspend( NULL );
}

static void vTimerCb( TimerHandle_t t )
{
    ( void ) t;
    timerGives++;
    xTaskNotifyGiveIndexed( hClient, 1 );
}

static void vClient( void * p )
{
    ( void ) p;
    for( uint32_t i = 0; i < ROUNDS; i++ )
    {
        uint32_t reply;
        xTaskNotify( hServer, i, eSetValueWithoutOverwrite );
        if( xTaskNotifyWait( 0, 0xFFFFFFFFu, &reply, pdMS_TO_TICKS( 100 ) ) != pdPASS ) { errors++; continue; }
        if( reply != i * 2654435761u + 1u ) errors++;
        if( ( i & 7 ) == 0 ) xTaskNotifyIndexed( hBits, 1, 1u << ( ( i >> 3 ) & 7 ), eSetBits );
    }

    /* Counting semaphore emulation: give BURST times, then the count must be BURST. */
    for( uint32_t i = 0; i < BURST; i++ ) xTaskNotifyGive( xTaskGetCurrentTaskHandle() );
    if( ulTaskNotifyTake( pdFALSE, 0 ) != BURST ) errors++;
    for( uint32_t i = 1; i < BURST; i++ ) if( ulTaskNotifyTake( pdFALSE, 0 ) != BURST - i ) errors++;
    if( ulTaskNotifyTake( pdTRUE, 0 ) != 0 ) errors++;

    /* Gives arriving from the timer daemon on index 1. */
    TimerHandle_t t = xTimerCreate( "n", 1, pdTRUE, NULL, vTimerCb );
    xTimerStart( t, 0 );
    uint32_t got = 0;
    while( got < 20 ) got += ulTaskNotifyTakeIndexed( 1, pdTRUE, portMAX_DELAY );
    xTimerStop( t, portMAX_DELAY );
    vTaskDelay( 2 );
    if( got < 20 || got > timerGives ) errors++;

    while( bitsSeen == 0 && errors == 0 ) vTaskDelay( 1 );
    if( bitsSeen != 0xFFu ) errors++;
    if( errors ) { htif_puts( "errors=" ); htif_putu( errors ); htif_puts( "\n" ); }
    finish( errors == 0, "task_notify" );
}

int main( void )
{
    xTaskCreate( vServer, "srv", configMINIMAL_STACK_SIZE, NULL, 3, &hServer );
    xTaskCreate( vBits, "bits", configMINIMAL_STACK_SIZE, NULL, 1, &hBits );
    xTaskCreate( vClient, "cli", configMINIMAL_STACK_SIZE, NULL, 2, &hClient );
    vTaskStartScheduler();
    return 2;
}
