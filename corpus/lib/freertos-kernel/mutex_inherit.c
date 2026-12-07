/* Mutex priority inheritance plus counting-semaphore and recursive-mutex contention.
 * Phase 1 (inheritance, repeated ROUNDS times): Low takes the mutex; High blocks on it; Low must then
 * run at High's priority (checked with uxTaskPriorityGet) and drop back after giving it, while Med,
 * which would otherwise starve Low, never runs during the inheritance window.
 * Phase 2: four workers share a counter guarded by a recursive mutex and a 2-slot counting semaphore,
 * checking that no more than two are ever inside the semaphore region. */
#include "FreeRTOS.h"
#include "task.h"
#include "semphr.h"
#include "rtos_glue.h"

#define ROUNDS    60
#define WORKERS   4
#define W_ITERS   150

static SemaphoreHandle_t xMutex, xRec, xCount, xDone;
static TaskHandle_t hLow, hMed, hHigh;
static volatile uint32_t errors, medRanDuringWindow, inWindow, medRuns;
static volatile uint32_t shared, inside, maxInside;

static void vHigh( void * p )
{
    ( void ) p;
    for( uint32_t r = 0; r < ROUNDS; r++ )
    {
        ulTaskNotifyTake( pdTRUE, portMAX_DELAY );      /* Low holds the mutex now */
        if( xSemaphoreTake( xMutex, pdMS_TO_TICKS( 50 ) ) != pdPASS ) { errors++; continue; }
        if( uxTaskPriorityGet( hLow ) != 1 ) errors++;  /* disinheritance already happened */
        xSemaphoreGive( xMutex );
    }
    xSemaphoreGive( xDone );
    vTaskSuspend( NULL );
}

static void vMed( void * p )
{
    ( void ) p;
    for( ;; )
    {
        if( inWindow ) medRanDuringWindow++;
        medRuns++;
        vTaskDelay( 1 );
    }
}

static void vLow( void * p )
{
    ( void ) p;
    for( uint32_t r = 0; r < ROUNDS; r++ )
    {
        xSemaphoreTake( xMutex, portMAX_DELAY );
        inWindow = 1;
        xTaskNotifyGive( hHigh );                       /* High runs, blocks on the mutex */
        if( uxTaskPriorityGet( NULL ) != 4 ) errors++;  /* inherited High's priority */
        if( xSemaphoreGetMutexHolder( xMutex ) != hLow ) errors++;
        for( volatile int spin = 0; spin < 2000; spin++ ) { }  /* cross a tick boundary or two */
        inWindow = 0;
        xSemaphoreGive( xMutex );                       /* High preempts here */
        if( uxTaskPriorityGet( NULL ) != 1 ) errors++;
        vTaskDelay( 1 );
    }
    vTaskSuspend( NULL );
}

static void vWorker( void * p )
{
    uint32_t id = ( uint32_t ) p;
    for( uint32_t i = 0; i < W_ITERS; i++ )
    {
        xSemaphoreTake( xCount, portMAX_DELAY );
        taskENTER_CRITICAL();
        if( ++inside > maxInside ) maxInside = inside;
        taskEXIT_CRITICAL();

        xSemaphoreTakeRecursive( xRec, portMAX_DELAY );
        xSemaphoreTakeRecursive( xRec, portMAX_DELAY );
        uint32_t v = shared;
        if( ( i + id ) % 7 == 0 ) taskYIELD();
        shared = v + 1;
        xSemaphoreGiveRecursive( xRec );
        xSemaphoreGiveRecursive( xRec );

        taskENTER_CRITICAL();
        inside--;
        taskEXIT_CRITICAL();
        xSemaphoreGive( xCount );
        if( ( i & 31 ) == id ) vTaskDelay( 1 );
    }
    xSemaphoreGive( xDone );
    vTaskDelete( NULL );
}

static void vCheck( void * p )
{
    ( void ) p;
    xSemaphoreTake( xDone, portMAX_DELAY );             /* phase 1 done */
    vTaskDelete( hMed );
    vTaskDelete( hLow );
    vTaskDelete( hHigh );
    for( uint32_t w = 0; w < WORKERS; w++ )
        xTaskCreate( vWorker, "work", configMINIMAL_STACK_SIZE, ( void * ) w, 2 + ( w & 1 ), NULL );
    for( uint32_t w = 0; w < WORKERS; w++ ) xSemaphoreTake( xDone, portMAX_DELAY );
    int ok = errors == 0 && medRanDuringWindow == 0 && medRuns > 0 &&
             shared == WORKERS * W_ITERS && maxInside >= 1 && maxInside <= 2 &&
             uxSemaphoreGetCount( xCount ) == 2;
    if( !ok )
    {
        htif_puts( "errors=" ); htif_putu( errors ); htif_puts( " medWin=" ); htif_putu( medRanDuringWindow );
        htif_puts( " shared=" ); htif_putu( shared ); htif_puts( " maxInside=" ); htif_putu( maxInside ); htif_puts( "\n" );
    }
    finish( ok, "mutex_inherit" );
}

int main( void )
{
    xMutex = xSemaphoreCreateMutex();
    xRec = xSemaphoreCreateRecursiveMutex();
    xCount = xSemaphoreCreateCounting( 2, 2 );
    xDone = xSemaphoreCreateCounting( WORKERS + 1, 0 );
    configASSERT( xMutex && xRec && xCount && xDone );
    xTaskCreate( vHigh, "high", configMINIMAL_STACK_SIZE, NULL, 4, &hHigh );
    xTaskCreate( vMed, "med", configMINIMAL_STACK_SIZE, NULL, 3, &hMed );
    xTaskCreate( vLow, "low", configMINIMAL_STACK_SIZE, NULL, 1, &hLow );
    xTaskCreate( vCheck, "check", configMINIMAL_STACK_SIZE, NULL, 5, NULL );
    vTaskStartScheduler();
    return 2;
}
