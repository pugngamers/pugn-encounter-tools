/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNDmaArena.h"

/* Full upstream ring layout uses about 5 MiB of 4 KiB pages. Round each
 * common buffer to a page and bound the total to accommodate alignment
 * and metadata without the original process-owned low-PFN scanning. */
#define PUGN_MAX_BUFFER ((SIZE_T)64 * 1024)
#define PUGN_MAX_ARENA ((SIZE_T)16 * 1024 * 1024)
#define PUGN_MAX_BUFFERS 4096u
#define PUGN_DMA32_MAX 0xffffffffULL

NTSTATUS PugNDmaArenaCreate(WDFDEVICE Device, PUGN_DMA_ARENA *Arena)
{
    WDF_DMA_ENABLER_CONFIG config;
    NTSTATUS status;
    if (Arena->Enabler || Arena->Sealed || Arena->Failed ||
        Arena->ReservedBytes || Arena->BufferCount)
        return STATUS_INVALID_DEVICE_STATE;

    /* Framework-provided bus addresses, not PFNs or physical addresses
     * obtained from a user process. Keep normal IOMMU/HVCI policy intact. */
    WdfDeviceSetAlignmentRequirement(Device, PAGE_SIZE - 1);
    WDF_DMA_ENABLER_CONFIG_INIT(&config,
        WdfDmaProfileScatterGatherDuplex, PUGN_MAX_BUFFER);
    status = WdfDmaEnablerCreate(Device, &config,
        WDF_NO_OBJECT_ATTRIBUTES, &Arena->Enabler);
    if (!NT_SUCCESS(status)) {
        Arena->Enabler = NULL;
        Arena->Failed = TRUE;
    }
    return status;
}

NTSTATUS PugNDmaArenaAllocate(PUGN_DMA_ARENA *Arena, SIZE_T Length,
                             PUGN_DMA_BUFFER *Buffer)
{
    SIZE_T rounded;
    WDFCOMMONBUFFER common = NULL;
    PHYSICAL_ADDRESS logical;
    PVOID address;
    ULONGLONG base;
    NTSTATUS status;

    RtlZeroMemory(Buffer, sizeof(*Buffer));
    if (!Arena->Enabler || Arena->Sealed || Arena->Failed)
        return STATUS_INVALID_DEVICE_STATE;
    if (!Length || Length > PUGN_MAX_BUFFER) {
        Arena->Failed = TRUE;
        return STATUS_INVALID_BUFFER_SIZE;
    }
    rounded = (Length + PAGE_SIZE - 1) & ~((SIZE_T)PAGE_SIZE - 1);
    if (Arena->BufferCount >= PUGN_MAX_BUFFERS ||
        Arena->ReservedBytes > PUGN_MAX_ARENA - rounded) {
        Arena->Failed = TRUE;
        return STATUS_INSUFFICIENT_RESOURCES;
    }
    status = WdfCommonBufferCreate(Arena->Enabler, rounded,
        WDF_NO_OBJECT_ATTRIBUTES, &common);
    if (!NT_SUCCESS(status)) {
        Arena->Failed = TRUE;
        return status;
    }
    logical = WdfCommonBufferGetAlignedLogicalAddress(common);
    address = WdfCommonBufferGetAlignedVirtualAddress(common);
    base = (ULONGLONG)logical.QuadPart;
    /* Check the entire span, not just the first address. No truncation
     * of >32-bit device logical addresses or unaligned ring storage. */
    if (!address || base > PUGN_DMA32_MAX ||
        (base & (PAGE_SIZE - 1)) != 0 ||
        ((ULONG_PTR)address & (PAGE_SIZE - 1)) != 0 ||
        ((ULONGLONG)rounded - 1) > PUGN_DMA32_MAX - base ||
        WdfCommonBufferGetLength(common) < rounded) {
        /* Only the just-created, never-published object is deleted here. */
        WdfObjectDelete(common);
        Arena->Failed = TRUE;
        return STATUS_DEVICE_CONFIGURATION_ERROR;
    }
    RtlZeroMemory(address, rounded);
    Arena->ReservedBytes += rounded;
    Arena->BufferCount++;
    Buffer->Object = common;
    Buffer->KernelAddress = address;
    Buffer->DeviceLogicalAddress = (ULONG)base;
    Buffer->Length = Length;
    return STATUS_SUCCESS;
}

NTSTATUS PugNDmaArenaSeal(PUGN_DMA_ARENA *Arena)
{
    if (!Arena->Enabler || Arena->Failed || Arena->Sealed ||
        Arena->BufferCount == 0)
        return STATUS_INVALID_DEVICE_STATE;
    Arena->Sealed = TRUE;
    return STATUS_SUCCESS;
}
