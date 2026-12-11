/* SPDX-License-Identifier: GPL-2.0-only */
#pragma once
#include "PugNDmaArena.h"
#include "PugNRingPlan.h"
#include "PugNLifecycle.h"
/* Embed in device-owned nonpaged context, NOT on the kernel stack. */
typedef struct _PUGN_RING_STORAGE {
    PUGN_DMA_BUFFER Descriptors[PUGN_RING_COUNT];
    PUGN_DMA_BUFFER Packets[PUGN_PACKET_COUNT];
    PUGN_DMA_BUFFER TxMetadata;
    PUGN_DMA_BUFFER BaReserve[PUGN_BA_COUNT];
    ULONG NextPacket;
    PUGN_DMA_ARENA Arena;
    PugNLifecycle Lifecycle;
} PUGN_RING_STORAGE;
/* One attempt on a zero-initialized context. No register programming. */
_IRQL_requires_(PASSIVE_LEVEL)
NTSTATUS PugNPrepareRingStorage(_In_ WDFDEVICE Device,
                               _Inout_ PUGN_RING_STORAGE *Storage);
