/* SPDX-License-Identifier: GPL-2.0-only
 * Allocation-only layout, pinned to MT7922 full rings in NekoDrop
 * b8173a9ac5766c9a1c46d295ccb93404c7dcbef2. No register addresses or I/O.
 * Portable for exact same-source host tests. */
#pragma once
#include <stddef.h>
#define PUGN_RING_COUNT 6u
#define PUGN_PACKET_COUNT 1040u
#define PUGN_BA_COUNT 256u
#define PUGN_TXWI_COUNT 256u
#define PUGN_DESCRIPTOR_BYTES 16u
#define PUGN_TXWI_BYTES 64u
#define PUGN_PAGE_BYTES 4096u
#define PUGN_LAYOUT_OBJECTS (PUGN_RING_COUNT+PUGN_PACKET_COUNT+PUGN_BA_COUNT+1u)
#define PUGN_LAYOUT_PAGES 1307u
enum PugNRing { PugnTxData, PugnTxMcu, PugnTxFwdl, PugnRxMcu, PugnRxMcuWa, PugnRxData };
enum PugNBufferKind { PugnDescriptors, PugnPacket, PugnTxMetadata, PugnBaReserve };
typedef struct PugNAllocation {
    enum PugNBufferKind kind;
    unsigned ring;
    unsigned slot;
    size_t bytes;
} PugNAllocation;
typedef int (*PugNAllocateOne)(void *context, const PugNAllocation *allocation);
static inline unsigned PugNRingSlots(unsigned ring) {
    static const unsigned slots[PUGN_RING_COUNT]={256,64,64,16,128,512};
    return ring<PUGN_RING_COUNT?slots[ring]:0u;
}
/* Stop on first failure. Nothing here publishes a device address. The
 * actual WDF owner retains already allocated objects until safe teardown. */
static inline int PugNPlanAllocate(PugNAllocateOne allocate, void *context) {
    PugNAllocation a;
    unsigned ring,slot;
    if (!allocate) return 0;
    for (ring=0; ring<PUGN_RING_COUNT; ++ring) {
        a.kind=PugnDescriptors; a.ring=ring; a.slot=0;
        a.bytes=(size_t)PugNRingSlots(ring)*PUGN_DESCRIPTOR_BYTES;
        if (!allocate(context,&a)) return 0;
        a.kind=PugnPacket; a.bytes=PUGN_PAGE_BYTES;
        for (slot=0;slot<PugNRingSlots(ring);++slot) {
            a.slot=slot;
            if (!allocate(context,&a)) return 0;
        }
    }
    /* Contiguous 16 KiB metadata slab, each entry 64-byte aligned.
     * Offsets are computed by the future kernel ring owner, not the client. */
    a.kind=PugnTxMetadata; a.ring=PugnTxData; a.slot=0;
    a.bytes=PUGN_TXWI_COUNT*PUGN_TXWI_BYTES;
    if (!allocate(context,&a)) return 0;
    /* Retain pinned layout's BA storage even though initial protocol is
     * non-aggregating. Allocation does not enable BA. */
    a.kind=PugnBaReserve; a.ring=PugnTxData; a.bytes=PUGN_PAGE_BYTES;
    for (slot=0;slot<PUGN_BA_COUNT;++slot) {
        a.slot=slot;
        if (!allocate(context,&a)) return 0;
    }
    return 1;
}
