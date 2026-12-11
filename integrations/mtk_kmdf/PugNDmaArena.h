/* SPDX-License-Identifier: GPL-2.0-only
 * MT7922 research: device-owned DMA allocations for a future KMDF owner.
 * Not a driver entrypoint. No user mappings, IOCTLs, BAR access or PnP bind.
 * All functions require PASSIVE_LEVEL and caller serialization on a zeroed
 * device context. No hardware may reference any buffer until every required
 * allocation succeeds and the future kernel lifecycle controller permits it.
 */
#pragma once
#include <ntddk.h>
/* KMDF 1.35 wdfrequest.h uses explicitly aligned framework structs.
 * Suppress MSVC padding diagnostic only while parsing that SDK header.
 * All diagnostics remain enabled for our own source. */
#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable:4324)
#endif
#include <wdf.h>
#ifdef _MSC_VER
#pragma warning(pop)
#endif

typedef struct _PUGN_DMA_ARENA {
    WDFDMAENABLER Enabler;
    SIZE_T ReservedBytes;
    ULONG BufferCount;
    BOOLEAN Sealed;
    BOOLEAN Failed;
} PUGN_DMA_ARENA;

typedef struct _PUGN_DMA_BUFFER {
    WDFCOMMONBUFFER Object;
    PVOID KernelAddress;
    ULONG DeviceLogicalAddress;
    SIZE_T Length;
} PUGN_DMA_BUFFER;

/* Create once per device lifetime before any ring programming. */
_IRQL_requires_(PASSIVE_LEVEL)
NTSTATUS PugNDmaArenaCreate(
    _In_ WDFDEVICE Device, _Inout_ PUGN_DMA_ARENA *Arena);

/* Allocate zeroed, page-aligned storage, never expose it to user mode. */
_IRQL_requires_(PASSIVE_LEVEL)
NTSTATUS PugNDmaArenaAllocate(
    _Inout_ PUGN_DMA_ARENA *Arena, _In_ SIZE_T Length,
    _Out_ PUGN_DMA_BUFFER *Buffer);

/* Close the allocation phase. Does NOT authorize DMA start or rebind. */
_IRQL_requires_(PASSIVE_LEVEL)
NTSTATUS PugNDmaArenaSeal(_Inout_ PUGN_DMA_ARENA *Arena);

/* Intentionally no free/reset/reuse operation. WDF owns all published
 * common buffers. Future PnP/power owner must establish hardware quiescence
 * before device teardown; lifetime ownership alone cannot establish that.
 */
