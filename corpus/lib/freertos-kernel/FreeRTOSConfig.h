/* FreeRTOS configuration for Spike's default platform (RV32, M-mode only, CLINT at 0x02000000).
 * Spike's mtime is not a wall clock: it advances by 1 per 100 retired instructions, but also by a whole
 * 5000-instruction batch (50 units) whenever a trap or WFI ends a simulation batch early. A tick of
 * 1000 mtime units is therefore ~100k instructions of straight-line code, or ~20 traps/WFIs, whichever
 * comes first. configCPU_CLOCK_HZ is only used by the port to size that mtimecmp increment. The idle
 * hook executes WFI, so idle time is cheap in instructions. */
#ifndef FREERTOS_CONFIG_H
#define FREERTOS_CONFIG_H

#define configMTIME_BASE_ADDRESS              ( 0x02000000UL + 0xBFF8UL )
#define configMTIMECMP_BASE_ADDRESS           ( 0x02000000UL + 0x4000UL )

#define configCPU_CLOCK_HZ                    1000000UL
#define configTICK_RATE_HZ                    ( ( TickType_t ) 1000 )
#define configUSE_PREEMPTION                  1
#define configUSE_TIME_SLICING                1
#define configUSE_PORT_OPTIMISED_TASK_SELECTION 0
#define configUSE_TICKLESS_IDLE               0
#define configMAX_PRIORITIES                  8
#define configMINIMAL_STACK_SIZE              ( ( unsigned short ) 256 )
#define configMAX_TASK_NAME_LEN               12
#define configTICK_TYPE_WIDTH_IN_BITS         TICK_TYPE_WIDTH_32_BITS
#define configIDLE_SHOULD_YIELD               1
#define configTASK_NOTIFICATION_ARRAY_ENTRIES 2
#define configQUEUE_REGISTRY_SIZE             0
#define configENABLE_BACKWARD_COMPATIBILITY   0
#define configNUM_THREAD_LOCAL_STORAGE_POINTERS 0
#define configSTACK_DEPTH_TYPE                uint32_t
#define configMESSAGE_BUFFER_LENGTH_TYPE      size_t
#define configENABLE_FPU                      0
#define configENABLE_VPU                      0

#define configSUPPORT_STATIC_ALLOCATION       0
#define configSUPPORT_DYNAMIC_ALLOCATION      1
#define configTOTAL_HEAP_SIZE                 ( ( size_t ) ( 64 * 1024 ) )
#define configAPPLICATION_ALLOCATED_HEAP      0

#define configUSE_IDLE_HOOK                   1
#define configUSE_TICK_HOOK                   0
#define configCHECK_FOR_STACK_OVERFLOW        2
#define configUSE_MALLOC_FAILED_HOOK          1
#define configUSE_DAEMON_TASK_STARTUP_HOOK    0

#define configGENERATE_RUN_TIME_STATS         0
#define configUSE_TRACE_FACILITY              1
#define configUSE_STATS_FORMATTING_FUNCTIONS  0

#define configUSE_CO_ROUTINES                 0
#define configUSE_MUTEXES                     1
#define configUSE_RECURSIVE_MUTEXES           1
#define configUSE_COUNTING_SEMAPHORES         1
#define configUSE_QUEUE_SETS                  1
#define configUSE_TASK_NOTIFICATIONS          1
#define configUSE_EVENT_GROUPS                1
#define configUSE_STREAM_BUFFERS              1

#define configUSE_TIMERS                      1
#define configTIMER_TASK_PRIORITY             ( configMAX_PRIORITIES - 1 )
#define configTIMER_QUEUE_LENGTH              8
#define configTIMER_TASK_STACK_DEPTH          ( configMINIMAL_STACK_SIZE * 2 )

#define INCLUDE_vTaskPrioritySet              1
#define INCLUDE_uxTaskPriorityGet             1
#define INCLUDE_vTaskDelete                   1
#define INCLUDE_vTaskSuspend                  1
#define INCLUDE_xResumeFromISR                1
#define INCLUDE_vTaskDelayUntil               1
#define INCLUDE_vTaskDelay                    1
#define INCLUDE_xTaskGetSchedulerState        1
#define INCLUDE_xTaskGetCurrentTaskHandle     1
#define INCLUDE_uxTaskGetStackHighWaterMark   1
#define INCLUDE_xTaskGetIdleTaskHandle        1
#define INCLUDE_eTaskGetState                 1
#define INCLUDE_xTimerPendFunctionCall        1
#define INCLUDE_xTaskAbortDelay               1
#define INCLUDE_xTaskGetHandle                1
#define INCLUDE_xSemaphoreGetMutexHolder      1

#ifndef __ASSEMBLER__
void vAssertCalled( const char * file, int line );
#define configASSERT( x )    do { if( ( x ) == 0 ) vAssertCalled( __FILE__, __LINE__ ); } while( 0 )
#endif

#endif /* FREERTOS_CONFIG_H */
