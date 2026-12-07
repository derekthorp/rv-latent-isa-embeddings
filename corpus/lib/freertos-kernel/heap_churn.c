/* Dynamic allocation churn under heap_4: tasks, queues, semaphores and raw blocks of pseudo-random sizes
 * are created and deleted in waves (the idle task frees deleted TCBs). At the end every object is gone
 * and xPortGetFreeHeapSize() must equal the baseline taken after the scheduler started, i.e. heap_4
 * coalesced everything back. */
#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include "semphr.h"
#include "rtos_glue.h"

#define WAVES       40
#define N_BLOCKS    24

static volatile uint32_t errors, childRuns;
static uint32_t rng = 12345u;
static uint32_t rnd( void ) { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; return rng; }

static void vChild( void * p )
{
    QueueHandle_t q = ( QueueHandle_t ) p;
    uint32_t v;
    if( xQueueReceive( q, &v, portMAX_DELAY ) == pdPASS ) childRuns += v;
    vTaskDelete( NULL );
}

static void vChurn( void * p )
{
    ( void ) p;
    vTaskDelay( 2 );                         /* let the idle task free anything pending */
    size_t base = xPortGetFreeHeapSize();
    HeapStats_t st0, st;
    vPortGetHeapStats( &st0 );
    uint32_t expectRuns = 0;
    for( uint32_t w = 0; w < WAVES; w++ )
    {
        void * blk[ N_BLOCKS ];
        for( int i = 0; i < N_BLOCKS; i++ )
        {
            size_t sz = 8 + rnd() % 300;
            blk[ i ] = pvPortMalloc( sz );
            if( !blk[ i ] ) { errors++; continue; }
            for( size_t k = 0; k < sz; k += 16 ) ( ( uint8_t * ) blk[ i ] )[ k ] = ( uint8_t ) k;
        }
        /* Free in a scrambled order to exercise coalescing on both sides. */
        for( int i = 0; i < N_BLOCKS; i += 2 ) vPortFree( blk[ i ] );
        QueueHandle_t q = xQueueCreate( 2 + w % 5, sizeof( uint32_t ) );
        SemaphoreHandle_t m = xSemaphoreCreateMutex();
        TaskHandle_t c[ 3 ];
        for( int i = 0; i < 3; i++ )
            if( xTaskCreate( vChild, "ch", configMINIMAL_STACK_SIZE / 2 + ( rnd() % 64 ), q, 3, &c[ i ] ) != pdPASS ) errors++;
        for( int i = N_BLOCKS - 1; i > 0; i -= 2 ) vPortFree( blk[ i ] );
        for( uint32_t i = 0; i < 3; i++ ) { uint32_t v = w + i; xQueueSend( q, &v, portMAX_DELAY ); expectRuns += v; }
        xSemaphoreTake( m, 0 );
        xSemaphoreGive( m );
        vTaskDelay( 1 );                     /* children finish, idle reclaims their stacks */
        vQueueDelete( q );
        vSemaphoreDelete( m );
    }
    vTaskDelay( 3 );
    size_t end = xPortGetFreeHeapSize();
    vPortGetHeapStats( &st );
    /* Same free bytes, same number of live allocations, and the free space is one block again. */
    if( end != base || childRuns != expectRuns ) errors++;
    if( st.xNumberOfSuccessfulAllocations - st.xNumberOfSuccessfulFrees !=
        st0.xNumberOfSuccessfulAllocations - st0.xNumberOfSuccessfulFrees ) errors++;
    if( st.xNumberOfSuccessfulAllocations - st0.xNumberOfSuccessfulAllocations < WAVES * ( N_BLOCKS + 8 ) ) errors++;
    if( st.xNumberOfFreeBlocks != st0.xNumberOfFreeBlocks ) errors++;
    if( errors )
    {
        htif_puts( "base=" ); htif_putu( base ); htif_puts( " end=" ); htif_putu( end );
        htif_puts( " runs=" ); htif_putu( childRuns ); htif_puts( "/" ); htif_putu( expectRuns );
        htif_puts( " errors=" ); htif_putu( errors ); htif_puts( "\n" );
    }
    finish( errors == 0, "heap_churn" );
}

int main( void )
{
    xTaskCreate( vChurn, "churn", configMINIMAL_STACK_SIZE * 2, NULL, 2, NULL );
    vTaskStartScheduler();
    return 2;
}
