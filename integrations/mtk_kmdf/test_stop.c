/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNStop.h"
#include <assert.h>
#include <stdio.h>
typedef struct Fixture {
    uint32_t regs[5]; uint64_t now;
    unsigned calls,failAt,stuckBusy,invalidRead,rearm,stalled;
    unsigned resetWrites;
} Fixture;
static int check(Fixture *f) { return ++f->calls!=f->failAt; }
static int drain(void *c) { return check(c); }
static int accessible(void *c) { return check(c); }
static int readreg(void *c,enum PugNStopRegister r,uint32_t *v) {
    Fixture *f=c;
    if (!check(f)) return 0;
    *v=f->invalidRead?0xffffffffu:f->regs[r];
    if (r==PugnDmaGlobal && f->stuckBusy) *v|=2u;
    if (r==PugnDmaGlobal && f->rearm && f->resetWrites==2) *v|=1u;
    return 1;
}
static int writereg(void *c,enum PugNStopRegister r,uint32_t v) {
    Fixture *f=c;
    if (!check(f)) return 0;
    f->regs[r]=v;
    if (r==PugnWfsysReset) {
        ++f->resetWrites;
        if (v&1u) f->regs[r]|=16u;
        else f->regs[r]&=~16u;
    }
    return 1;
}
static uint64_t now(void *c) { return ((Fixture*)c)->now; }
static int delay(void *c,unsigned ms) {
    Fixture *f=c; if (!check(f)) return 0;
    if (!f->stalled) f->now+=ms;
    return 1;
}
static const PugNStopOps ops={drain,accessible,readreg,writereg,now,delay};
static int run(Fixture *f) {
    PugNLifecycle s={0};
    int result;
    f->regs[PugnDmaGlobal]=5u;
    f->regs[PugnHostInterruptMask]=0x100;
    f->regs[PugnPcieInterruptMask]=0x10;
    f->regs[PugnDmaReset]=0x30;
    f->regs[PugnWfsysReset]=0x11;
    assert(PugNPreparedReady(&s,1) && PugNBeginPublication(&s));
    assert(PugNPublicationSucceeded(&s));
    result=PugNStopRadio(&s,PugnClientLost,&ops,f);
    assert(s.phase==(result?PugnQuiesced:PugnFault));
    assert(!PugNMaySubmit(&s) && !PugNBeginPublication(&s));
    return result;
}
int main(void) {
    unsigned i; Fixture good={0};
    assert(run(&good));
    for(i=1;i<=good.calls;++i) {
        Fixture f={0}; f.failAt=i; assert(!run(&f));
    }
    { Fixture f={0}; f.stuckBusy=1; assert(!run(&f)); assert(f.now<=500); assert(!f.resetWrites); }
    { Fixture f={0}; f.invalidRead=1; assert(!run(&f)); assert(!f.resetWrites); }
    { Fixture f={0}; f.rearm=1; assert(!run(&f)); }
    { Fixture f={0}; f.stalled=1; assert(!run(&f)); }
    { Fixture f={0}; f.stalled=1; f.stuckBusy=1; assert(!run(&f)); assert(f.calls<3000); }
    printf("PASS: stop sequencer, %u callback failure positions, stuck DMA, invalid readback, post-reset DMA, stalled clock\n",good.calls);
    return 0;
}
