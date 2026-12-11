/* SPDX-License-Identifier: GPL-2.0-only
 * Register semantics derived from pinned NekoDrop MT7922 reference:
 * mtkradio/src/mtk_regs.h and mtk_dev.cpp at b8173a9ac5766c9a1c46d295ccb93404c7dcbef2.
 * No register offsets, mappings, privilege operations or live I/O here.
 */
#include "PugNStop.h"
#define DMA_ENABLE ((1u<<0)|(1u<<2))
#define DMA_BUSY ((1u<<1)|(1u<<3))
#define DMA_DISABLE (DMA_ENABLE|(1u<<15)|(1u<<21)|(1u<<27)|(1u<<28))
#define DMA_RESET ((1u<<4)|(1u<<5))
#define WFSYS_RESET_N (1u<<0)
#define WFSYS_INIT_DONE (1u<<4)

static int readValid(const PugNStopOps *o,void *c,enum PugNStopRegister r,uint32_t *v)
{
    return o->accessible(c)==1 && o->read(c,r,v)==1 &&
           *v!=0xffffffffu && *v!=0xdeadfeedu;
}
static int writeChecked(const PugNStopOps *o,void *c,enum PugNStopRegister r,uint32_t v)
{
    return o->accessible(c)==1 && o->write(c,r,v)==1;
}
static int poll(const PugNStopOps *o,void *c,enum PugNStopRegister r,
                uint32_t mask,uint32_t expected,unsigned budget)
{
    uint64_t start=o->nowMs(c), last=start, now;
    unsigned i;
    uint32_t v;
    /* Bound iteration count independently of a stalled monotonic clock.
     * A callback which blocks indefinitely is not supported by this API. */
    for (i=0;i<=budget;++i) {
        now=o->nowMs(c);
        if (now<last || now-start>budget) return 0;
        last=now;
        if (!readValid(o,c,r,&v)) return 0;
        if ((v&mask)==expected) return 1;
        if (i==budget || o->delayMs(c,1)!=1) return 0;
    }
    return 0;
}
static int delayAtLeast(const PugNStopOps *o,void *c,unsigned ms)
{
    uint64_t start=o->nowMs(c), end;
    if (o->delayMs(c,ms)!=1) return 0;
    end=o->nowMs(c);
    return end>=start && end-start>=ms && end-start<=ms+500u;
}
static int updateBits(const PugNStopOps *o,void *c,enum PugNStopRegister r,
                      uint32_t clear,uint32_t set)
{
    uint32_t v;
    return readValid(o,c,r,&v) && writeChecked(o,c,r,(v&~clear)|set);
}
int PugNStopRadio(PugNLifecycle *s,enum PugNStopReason reason,
                  const PugNStopOps *o,void *c)
{
    PugNStopEvidence e={0};
    if (!PugNBeginStop(s,reason)) return 0;
    if (!o || !o->drain || !o->accessible || !o->read || !o->write ||
        !o->nowMs || !o->delayMs) goto failed;
    if (o->drain(c)!=1 || o->accessible(c)!=1) goto failed;
    e.submissionsDrained=1;
    e.interruptsAndWorkersDrained=1;
    /* Mask both interrupt sources, then disable DMA and prove idle before
     * reset. Verify masked readbacks, not merely write return values. */
    if (!writeChecked(o,c,PugnHostInterruptMask,0) ||
        !writeChecked(o,c,PugnPcieInterruptMask,0) ||
        !poll(o,c,PugnHostInterruptMask,0xffffffffu,0,10) ||
        !poll(o,c,PugnPcieInterruptMask,0xffffffffu,0,10) ||
        !updateBits(o,c,PugnDmaGlobal,DMA_DISABLE,0) ||
        !poll(o,c,PugnDmaGlobal,DMA_ENABLE|DMA_BUSY,0,500)) goto failed;
    /* Reset WFDMA logic, then follow the pinned WFSYS reset sequence. */
    if (!updateBits(o,c,PugnDmaReset,DMA_RESET,0) ||
        !poll(o,c,PugnDmaReset,DMA_RESET,0,10) ||
        !updateBits(o,c,PugnDmaReset,0,DMA_RESET) ||
        !poll(o,c,PugnDmaReset,DMA_RESET,DMA_RESET,10) ||
        !updateBits(o,c,PugnWfsysReset,WFSYS_RESET_N,0) ||
        !poll(o,c,PugnWfsysReset,WFSYS_RESET_N,0,10) ||
        !delayAtLeast(o,c,50) ||
        !updateBits(o,c,PugnWfsysReset,0,WFSYS_RESET_N) ||
        !poll(o,c,PugnWfsysReset,WFSYS_RESET_N|WFSYS_INIT_DONE,
              WFSYS_RESET_N|WFSYS_INIT_DONE,2000) ||
        !delayAtLeast(o,c,50)) goto failed;
    /* Recheck fresh readbacks AFTER reset. A timeout, invalid read or
     * re-enabled DMA faults the context. No subsequent restart is allowed. */
    if (!poll(o,c,PugnDmaGlobal,DMA_ENABLE|DMA_BUSY,0,0) ||
        !poll(o,c,PugnHostInterruptMask,0xffffffffu,0,0) ||
        !poll(o,c,PugnPcieInterruptMask,0xffffffffu,0,0) ||
        !poll(o,c,PugnWfsysReset,WFSYS_RESET_N|WFSYS_INIT_DONE,
              WFSYS_RESET_N|WFSYS_INIT_DONE,0) ||
        o->accessible(c)!=1) goto failed;
    e.dmaIdleVerified=1;
    e.resetVerified=1;
    e.busAccessible=1;
    return PugNCompleteStop(s,&e);
failed:
    return PugNCompleteStop(s,0);
}
