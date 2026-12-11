/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNRingStorage.h"
#include "PugNDescriptor.h"

typedef struct _ALLOC_CONTEXT {
    PUGN_RING_STORAGE *Storage;
    NTSTATUS Status;
} ALLOC_CONTEXT;
static int AllocatePlanned(void *opaque,const PugNAllocation *a)
{
    ALLOC_CONTEXT *ctx=(ALLOC_CONTEXT *)opaque;
    PUGN_RING_STORAGE *s=ctx->Storage;
    PUGN_DMA_BUFFER *out=NULL;
    switch (a->kind) {
    case PugnDescriptors:
        if (a->ring<PUGN_RING_COUNT) out=&s->Descriptors[a->ring];
        break;
    case PugnPacket:
        if (s->NextPacket<PUGN_PACKET_COUNT) out=&s->Packets[s->NextPacket++];
        break;
    case PugnTxMetadata:
        out=&s->TxMetadata;
        break;
    case PugnBaReserve:
        if (a->slot<PUGN_BA_COUNT) out=&s->BaReserve[a->slot];
        break;
    default: break;
    }
    if (!out || out->Object) {
        ctx->Status=STATUS_INVALID_DEVICE_STATE;
        return 0;
    }
    ctx->Status=PugNDmaArenaAllocate(&s->Arena,a->bytes,out);
    return NT_SUCCESS(ctx->Status)?1:0;
}

NTSTATUS PugNPrepareRingStorage(WDFDEVICE Device,PUGN_RING_STORAGE *s)
{
    ALLOC_CONTEXT ctx;
    NTSTATUS status;
    if (s->Lifecycle.phase!=PugnEmpty || s->Arena.Enabler || s->NextPacket)
        return STATUS_INVALID_DEVICE_STATE;
    status=PugNDmaArenaCreate(Device,&s->Arena);
    if (!NT_SUCCESS(status)) goto failed;
    ctx.Storage=s; ctx.Status=STATUS_SUCCESS;
    if (!PugNPlanAllocate(AllocatePlanned,&ctx)) {
        status=NT_SUCCESS(ctx.Status)?STATUS_UNSUCCESSFUL:ctx.Status;
        goto failed;
    }
    if (s->NextPacket!=PUGN_PACKET_COUNT ||
        s->Arena.BufferCount!=PUGN_LAYOUT_OBJECTS ||
        s->Arena.ReservedBytes!=((SIZE_T)PUGN_LAYOUT_PAGES*PUGN_PAGE_BYTES)) {
        status=STATUS_DEVICE_CONFIGURATION_ERROR;
        goto failed;
    }
    /* Prepare the complete descriptor arrays before seal; no ring
     * addresses are published and no hardware writes occur here. */
    {
        ULONG ring,slot,packet=0;
        for (ring=0;ring<PUGN_RING_COUNT;++ring) {
            PugNDescriptor *d=(PugNDescriptor *)s->Descriptors[ring].KernelAddress;
            for (slot=0;slot<PugNRingSlots(ring);++slot,++packet) {
                if (packet>=PUGN_PACKET_COUNT) {
                    status=STATUS_DEVICE_CONFIGURATION_ERROR; goto failed;
                }
                if (ring<=PugnTxFwdl) PugNInitTxDescriptor(&d[slot]);
                else if (!PugNInitRxDescriptor(&d[slot],s->Packets[packet].DeviceLogicalAddress)) {
                    status=STATUS_DEVICE_CONFIGURATION_ERROR; goto failed;
                }
            }
        }
        if (packet!=PUGN_PACKET_COUNT) {
            status=STATUS_DEVICE_CONFIGURATION_ERROR; goto failed;
        }
    }
    status=PugNDmaArenaSeal(&s->Arena);
    if (!NT_SUCCESS(status)) goto failed;
    if (!PugNPreparedReady(&s->Lifecycle,1))
        return STATUS_INVALID_DEVICE_STATE;
    return STATUS_SUCCESS;
failed:
    (void)PugNPreparedReady(&s->Lifecycle,0);
    return status;
}
