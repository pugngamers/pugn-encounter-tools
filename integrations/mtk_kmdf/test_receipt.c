/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNReceipt.h"
#include <assert.h>
#include <stdio.h>
static PugNReceipt begin(PugNReceiptLedger *l) {
    PugNReceipt r={0};
    assert(PugNReceiptBegin(l,PugnReceiptCommand,68,1,16,&r));
    return r;
}
int main(void) {
    unsigned i,mask;
    for(mask=0;mask<4;++mask) {
        PugNReceiptLedger l={0};PugNReceipt r=begin(&l);
        if(mask&1) assert(PugNReceiptTx(&l,&r,68,1));
        if(mask&2) assert(PugNReceiptReply(&l,&r,1,16,1));
        assert(PugNReceiptRetire(&l,&r)==(mask==3));
        assert(l.fault==(mask!=3));
    }
    {PugNReceiptLedger l={0};PugNReceipt r=begin(&l);
     assert(PugNReceiptReply(&l,&r,1,16,1));
     assert(PugNReceiptTx(&l,&r,68,1));assert(PugNReceiptRetire(&l,&r));}
    {PugNReceiptLedger l={0};PugNReceipt old={0},r={0};
     for(i=0;i<4096;++i) {
        assert(PugNReceiptBegin(&l,PugnReceiptScatter,4096,0,0,&r));
        assert(r.ticket==(PugNU64)i+1);
        if(!i) old=r;
        assert(PugNReceiptTx(&l,&r,4096,1));assert(PugNReceiptRetire(&l,&r));
     }
     assert(PugNReceiptBegin(&l,PugnReceiptScatter,4096,0,0,&r));
     assert(!PugNReceiptTx(&l,&old,4096,1));assert(l.closed&&l.fault);}
    for(i=0;i<12;++i) {
        PugNReceiptLedger l={0};PugNReceipt r=begin(&l),bad=r;
        switch(i) {
        case 0: assert(!PugNReceiptTx(&l,&r,67,1));break;
        case 1: assert(!PugNReceiptTx(&l,&r,68,0));break;
        case 2: assert(!PugNReceiptReply(&l,&r,2,16,1));break;
        case 3: assert(!PugNReceiptReply(&l,&r,1,7,1));break;
        case 4: assert(!PugNReceiptReply(&l,&r,1,16,0));break;
        case 5: assert(PugNReceiptTx(&l,&r,68,1));assert(!PugNReceiptTx(&l,&r,68,1));break;
        case 6: assert(PugNReceiptReply(&l,&r,1,16,1));assert(!PugNReceiptReply(&l,&r,1,16,1));break;
        case 7: ++bad.ticket;assert(!PugNReceiptTx(&l,&bad,68,1));break;
        case 8: ++bad.bytes;assert(!PugNReceiptTx(&l,&bad,69,1));break;
        case 9: assert(!PugNReceiptBegin(&l,PugnReceiptCommand,68,2,16,&bad));break;
        case 10:PugNReceiptClose(&l);assert(!PugNReceiptTx(&l,&r,68,1));break;
        case 11:assert(!PugNReceiptReply(&l,&r,1,16,2));break;
        }
        assert(l.fault && l.closed && l.pending.ticket==r.ticket);
        assert(!PugNReceiptBegin(&l,PugnReceiptScatter,1,0,0,&bad));
    }
    {PugNReceiptLedger l={0};PugNReceipt r={0};
     l.issued=~(PugNU64)0;assert(!PugNReceiptBegin(&l,PugnReceiptScatter,1,0,0,&r));}
    {PugNReceiptLedger l={0};PugNReceipt r={0};
     PugNReceiptClose(&l);assert(l.closed&&!l.fault);
     assert(!PugNReceiptBegin(&l,PugnReceiptScatter,1,0,0,&r));}
    puts("PASS: receipt accounting, 4096 scatter retirements, stale ticket, 12 faults, completion ordering, close and overflow");
    return 0;
}
