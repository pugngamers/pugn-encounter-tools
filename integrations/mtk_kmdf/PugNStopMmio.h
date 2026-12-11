/* SPDX-License-Identifier: GPL-2.0-only
 * INTERNAL kernel-only stop adapter, not a general register proxy.
 * No user mapping, IOCTL, driver-start or DMA-enable operation.
 */
#pragma once
#include "PugNDmaArena.h"
#include "PugNStop.h"

typedef struct _PUGN_STOP_MMIO {
    PUCHAR Bar0;
    SIZE_T BarLength;
    BOOLEAN InD0;
    BOOLEAN ExactPciIdentity;
    BOOLEAN SubmissionsClosed;
    BOOLEAN PollOnly;
    ULONG OutstandingWork;
    volatile LONG Removed;
} PUGN_STOP_MMIO;

/* Caller exclusively owns BAR mapping, software work and power callbacks.
 * Only valid while D0 and removal synchronization are held. The removal
 * latch is an extra refusal check, not a guarantee against surprise loss.
 * No stop result authorizes DMA memory free or PCI driver handback. */
_IRQL_requires_(PASSIVE_LEVEL)
int PugNStopMappedRadio(_Inout_ PugNLifecycle *Lifecycle,
                        _Inout_ PUGN_STOP_MMIO *Mmio,
                        enum PugNStopReason Reason);
