/* SPDX-License-Identifier: GPL-2.0-only
 * Internal, serialized shutdown sequence. No implementation of register
 * access, queue draining, or PnP teardown is supplied here. The eventual
 * kernel hardware owner must supply these trusted, bounded operations.
 * Never export these callbacks or evidence to user mode.
 */
#pragma once
/* Use WDK integer types in kernel builds, avoiding the user-mode CRT
 * header chain. Host fixtures retain the equivalent fixed-width types. */
#ifdef PUGN_KERNEL_BUILD
#include <ntddk.h>
typedef ULONG PugNU32;
typedef ULONGLONG PugNU64;
#else
#include <stdint.h>
typedef uint32_t PugNU32;
typedef uint64_t PugNU64;
#endif
typedef char PugNU32WidthCheck[sizeof(PugNU32)==4?1:-1];
typedef char PugNU64WidthCheck[sizeof(PugNU64)==8?1:-1];
#include "PugNLifecycle.h"
enum PugNStopRegister { PugnDmaGlobal, PugnHostInterruptMask,
    PugnPcieInterruptMask, PugnDmaReset, PugnWfsysReset };
typedef struct PugNStopOps {
    /* Stop new submissions, drain outstanding software work without
     * waiting indefinitely for the device, and synchronize interrupts.
     * Return exactly 1 on success. All callbacks must be bounded. */
    int (*drain)(void *);
    int (*accessible)(void *);
    int (*read)(void *, enum PugNStopRegister, PugNU32 *);
    int (*write)(void *, enum PugNStopRegister, PugNU32);
    PugNU64 (*nowMs)(void *);
    int (*delayMs)(void *, unsigned);
} PugNStopOps;
/* Caller holds exclusive lifecycle ownership at PASSIVE_LEVEL and
 * prevents any concurrent access/remap/queue operations during stop.
 * On any uncertainty, fault; do not use this result alone for PnP teardown.
 */
int PugNStopRadio(PugNLifecycle *, enum PugNStopReason,
                  const PugNStopOps *, void *);
