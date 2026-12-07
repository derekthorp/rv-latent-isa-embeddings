/* Two tasks bounce a sequence number through a pair of queues N times; a third queue carries
 * variable-sized records from a producer to a lower-priority consumer that checks ordering. */
#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include "rtos_glue.h"

#define N_PING   800
#define N_REC    600

typedef struct { uint32_t seq; uint16_t len; uint8_t data[10]; } rec_t;

static QueueHandle_t qPing, qPong, qRec;
static volatile uint32_t pingErrors, recErrors, recCount, pongDone;

static void vPing( void * p )
{
    ( void ) p;
    for( uint32_t i = 0; i < N_PING; i++ )
    {
        uint32_t v = i * 3u + 1u, r;
        xQueueSend( qPing, &v, portMAX_DELAY );
        if( xQueueReceive( qPong, &r, portMAX_DELAY ) != pdPASS || r != v * 2u ) pingErrors++;
    }
    pongDone = 1;
    vTaskDelete( NULL );
}

static void vPong( void * p )
{
    ( void ) p;
    for( ;; )
    {
        uint32_t v;
        xQueueReceive( qPing, &v, portMAX_DELAY );
        v *= 2u;
        xQueueSend( qPong, &v, portMAX_DELAY );
    }
}

static void vProducer( void * p )
{
    ( void ) p;
    for( uint32_t i = 0; i < N_REC; i++ )
    {
        rec_t r;
        r.seq = i;
        r.len = ( uint16_t ) ( i % 10 + 1 );
        for( int k = 0; k < 10; k++ ) r.data[ k ] = ( uint8_t ) ( i + k * 7 );
        if( ( i & 15 ) == 0 ) xQueueSendToBack( qRec, &r, portMAX_DELAY );
        else xQueueSend( qRec, &r, portMAX_DELAY );
        if( ( i % 97 ) == 0 ) vTaskDelay( 1 );
    }
    vTaskDelete( NULL );
}

static void vConsumer( void * p )
{
    ( void ) p;
    uint32_t sum = 0;
    for( uint32_t n = 0; n < N_REC; n++ )
    {
        rec_t r;
        if( xQueueReceive( qRec, &r, pdMS_TO_TICKS( 500 ) ) != pdPASS ) { recErrors++; break; }
        if( r.len != r.seq % 10 + 1 ) recErrors++;
        for( int k = 0; k < 10; k++ ) if( r.data[ k ] != ( uint8_t ) ( r.seq + k * 7 ) ) recErrors++;
        sum += r.seq;
        recCount++;
    }
    while( !pongDone ) vTaskDelay( 1 );
    if( sum != ( uint32_t ) N_REC * ( N_REC - 1 ) / 2 ) recErrors++;
    if( uxQueueMessagesWaiting( qRec ) != 0 ) recErrors++;
    finish( pingErrors == 0 && recErrors == 0 && recCount == N_REC, "queue_pingpong" );
}

int main( void )
{
    qPing = xQueueCreate( 1, sizeof( uint32_t ) );
    qPong = xQueueCreate( 1, sizeof( uint32_t ) );
    qRec = xQueueCreate( 8, sizeof( rec_t ) );
    configASSERT( qPing && qPong && qRec );
    xTaskCreate( vPing, "ping", configMINIMAL_STACK_SIZE, NULL, 2, NULL );
    xTaskCreate( vPong, "pong", configMINIMAL_STACK_SIZE, NULL, 2, NULL );
    xTaskCreate( vProducer, "prod", configMINIMAL_STACK_SIZE, NULL, 3, NULL );
    xTaskCreate( vConsumer, "cons", configMINIMAL_STACK_SIZE, NULL, 1, NULL );
    vTaskStartScheduler();
    return 2;
}
