/* Stream buffer and message buffer: a producer pushes a byte stream in irregular chunk sizes through a
 * small stream buffer with a trigger level; the consumer reassembles it and checks a running checksum.
 * Separately, variable-length messages pass through a message buffer and must arrive whole and in order. */
#include "FreeRTOS.h"
#include "task.h"
#include "stream_buffer.h"
#include "message_buffer.h"
#include "rtos_glue.h"

#define STREAM_BYTES  8000
#define N_MSGS        500

static StreamBufferHandle_t hStream;
static MessageBufferHandle_t hMsg;
static volatile uint32_t errors, streamDone, msgDone;

static uint8_t gen( uint32_t i ) { return ( uint8_t ) ( ( i * 167u ) ^ ( i >> 5 ) ); }

/* Adler-32 style running checksum over the reassembled stream. */
static uint32_t sum_update( uint32_t s, const uint8_t * p, size_t n )
{
    uint32_t a = s & 0xFFFFu, b = s >> 16;
    while( n-- ) { a = ( a + *p++ ) % 65521u; b = ( b + a ) % 65521u; }
    return ( b << 16 ) | a;
}

static volatile uint32_t txSum = 1;

static void vStreamTx( void * p )
{
    ( void ) p;
    uint8_t chunk[ 37 ];
    uint32_t i = 0, n = 1;
    while( i < STREAM_BYTES )
    {
        n = ( n * 13u + 5u ) % 37u + 1u;
        if( n > STREAM_BYTES - i ) n = STREAM_BYTES - i;
        for( uint32_t k = 0; k < n; k++ ) chunk[ k ] = gen( i + k );
        txSum = sum_update( txSum, chunk, n );
        size_t sent = 0;
        while( sent < n ) sent += xStreamBufferSend( hStream, chunk + sent, n - sent, portMAX_DELAY );
        i += n;
    }
    vTaskDelete( NULL );
}

static void vStreamRx( void * p )
{
    ( void ) p;
    uint8_t buf[ 24 ];
    uint32_t i = 0, sum = 1;
    while( i < STREAM_BYTES )
    {
        size_t got = xStreamBufferReceive( hStream, buf, sizeof( buf ), pdMS_TO_TICKS( 200 ) );
        if( got == 0 ) { errors++; break; }
        for( size_t k = 0; k < got; k++ ) if( buf[ k ] != gen( i + k ) ) errors++;
        sum = sum_update( sum, buf, got );
        i += got;
    }
    if( sum != txSum || !xStreamBufferIsEmpty( hStream ) ) errors++;
    streamDone = 1;
    vTaskDelete( NULL );
}

static void vMsgTx( void * p )
{
    ( void ) p;
    uint8_t m[ 48 ];
    for( uint32_t i = 0; i < N_MSGS; i++ )
    {
        size_t len = 4 + ( i * 7u ) % 44u;
        m[ 0 ] = ( uint8_t ) i; m[ 1 ] = ( uint8_t ) ( i >> 8 );
        for( size_t k = 2; k < len; k++ ) m[ k ] = ( uint8_t ) ( i + k );
        if( xMessageBufferSend( hMsg, m, len, portMAX_DELAY ) != len ) errors++;
    }
    vTaskDelete( NULL );
}

static void vMsgRx( void * p )
{
    ( void ) p;
    uint8_t m[ 48 ];
    for( uint32_t i = 0; i < N_MSGS; i++ )
    {
        size_t len = xMessageBufferReceive( hMsg, m, sizeof( m ), pdMS_TO_TICKS( 200 ) );
        if( len != 4 + ( i * 7u ) % 44u ) { errors++; break; }
        if( ( uint32_t ) ( m[ 0 ] | ( m[ 1 ] << 8 ) ) != i ) errors++;
        for( size_t k = 2; k < len; k++ ) if( m[ k ] != ( uint8_t ) ( i + k ) ) errors++;
    }
    msgDone = 1;
    vTaskDelete( NULL );
}

static void vCheck( void * p )
{
    ( void ) p;
    while( !( streamDone && msgDone ) ) vTaskDelay( 1 );
    if( errors ) { htif_puts( "errors=" ); htif_putu( errors ); htif_puts( "\n" ); }
    finish( errors == 0 && xMessageBufferIsEmpty( hMsg ), "stream_msgbuf" );
}

int main( void )
{
    hStream = xStreamBufferCreate( 64, 8 );
    hMsg = xMessageBufferCreate( 128 );
    configASSERT( hStream && hMsg );
    xTaskCreate( vStreamTx, "stx", configMINIMAL_STACK_SIZE, NULL, 2, NULL );
    xTaskCreate( vStreamRx, "srx", configMINIMAL_STACK_SIZE, NULL, 3, NULL );
    xTaskCreate( vMsgTx, "mtx", configMINIMAL_STACK_SIZE, NULL, 3, NULL );
    xTaskCreate( vMsgRx, "mrx", configMINIMAL_STACK_SIZE, NULL, 2, NULL );
    xTaskCreate( vCheck, "chk", configMINIMAL_STACK_SIZE, NULL, 1, NULL );
    vTaskStartScheduler();
    return 2;
}
