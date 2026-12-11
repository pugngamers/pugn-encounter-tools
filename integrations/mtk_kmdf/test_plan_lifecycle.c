/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNRingPlan.h"
#include "PugNLifecycle.h"
#include <assert.h>
#include <stdio.h>
typedef struct Fixture {
    unsigned calls, failAt, desc, packets, meta, ba, pages;
    unsigned ringPackets[PUGN_RING_COUNT];
} Fixture;
static int allocate(void *opaque,const PugNAllocation *a) {
    Fixture *f=(Fixture*)opaque;
    ++f->calls;
    if (f->calls==f->failAt) return 0;
    assert(a->ring<PUGN_RING_COUNT);
    assert(a->bytes>0 && a->bytes<=65536);
    f->pages+=(unsigned)((a->bytes+4095)/4096);
    switch (a->kind) {
    case PugnDescriptors:
        ++f->desc;
        assert(a->bytes==16u*PugNRingSlots(a->ring)); break;
    case PugnPacket:
        assert(a->slot==f->ringPackets[a->ring]++);
        assert(a->bytes==4096); ++f->packets; break;
    case PugnTxMetadata:
        assert(a->bytes==16384); ++f->meta; break;
    case PugnBaReserve:
        assert(a->slot==f->ba++ && a->bytes==4096); break;
    default: assert(0);
    }
    return 1;
}
int main(void) {
    unsigned i,mask,reason;
    Fixture f={0};
    assert(PugNPlanAllocate(allocate,&f));
    assert(f.calls==PUGN_LAYOUT_OBJECTS && f.pages==PUGN_LAYOUT_PAGES);
    assert(f.desc==6 && f.packets==1040 && f.meta==1 && f.ba==256);
    for (i=1;i<=PUGN_LAYOUT_OBJECTS;++i) {
        Fixture fail={0}; PugNLifecycle s={0};
        fail.failAt=i;
        assert(!PugNPlanAllocate(allocate,&fail));
        assert(fail.calls==i);
        assert(!PugNPreparedReady(&s,0) && s.phase==PugnFault);
        assert(!PugNBeginPublication(&s));
    }
    for (reason=PugnNormalStop;reason<=PugnRemoved;++reason) {
        for (mask=0;mask<32;++mask) {
            PugNLifecycle s={0};
            PugNStopEvidence e={mask&1,(mask>>1)&1,(mask>>2)&1,(mask>>3)&1,(mask>>4)&1};
            assert(PugNPreparedReady(&s,1));
            assert(!PugNMaySubmit(&s));
            assert(PugNBeginPublication(&s));
            /* Partial publication failure has not reached Active. */
            if (reason!=PugnPublishFailed) {
                assert(PugNPublicationSucceeded(&s));
                assert(PugNMaySubmit(&s));
            }
            if (reason==PugnRemoved) {
                assert(!PugNBeginStop(&s,(enum PugNStopReason)reason));
                assert(s.phase==PugnFault && !PugNCompleteStop(&s,&e));
            } else {
                assert(PugNBeginStop(&s,(enum PugNStopReason)reason));
                assert(!PugNMaySubmit(&s));
                assert(PugNCompleteStop(&s,&e)==(mask==31));
                assert(PugNHasCleanStop(&s)==(mask==31));
            }
            assert(!PugNBeginPublication(&s) && !PugNPreparedReady(&s,1));
        }
    }
    { PugNLifecycle s={0}; PugNStopEvidence e={1,1,1,1,1};
      assert(PugNPreparedReady(&s,1)); assert(PugNBeginPublication(&s));
      assert(PugNBeginStop(&s,PugnClientLost));
      assert(!PugNBeginStop(&s,PugnRemoved));
      assert(!PugNCompleteStop(&s,&e) && s.phase==PugnFault); }
    { PugNLifecycle s={0}; PugNStopEvidence e={1,1,1,1,1};
      assert(PugNPreparedReady(&s,1)); assert(PugNBeginPublication(&s));
      assert(PugNBeginStop(&s,PugnNormalStop)); assert(PugNCompleteStop(&s,&e));
      assert(PugNHasCleanStop(&s)); assert(!PugNBeginStop(&s,PugnRemoved));
      assert(!PugNHasCleanStop(&s) && s.phase==PugnFault); }
    printf("PASS: %u allocation failure positions, 160 stop cases, removal during and after stop\n",PUGN_LAYOUT_OBJECTS);
    return 0;
}
