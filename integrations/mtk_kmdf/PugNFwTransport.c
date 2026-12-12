/* SPDX-License-Identifier: GPL-2.0-only
 * Command wire layout and download sequence derived from pinned NekoDrop
 * b8173a9ac5766c9a1c46d295ccb93404c7dcbef2 mtk_dev.cpp and mtk_regs.h.
 */
#include "PugNFwTransport.h"
#define FW_BUDGET_MS 60000u
static void put32(unsigned char *p,PugNU32 v) {
    p[0]=(unsigned char)v;p[1]=(unsigned char)(v>>8);
    p[2]=(unsigned char)(v>>16);p[3]=(unsigned char)(v>>24);
}
static unsigned budget(PugNFwSession *s,const PugNFwTransportOps *o,
                       void *c,unsigned limit) {
    PugNU64 now=o->nowMs(c),left;
    if (now<s->lastMs || now-s->startedMs>=FW_BUDGET_MS || o->cancelled(c))
        return 0;
    s->lastMs=now;left=FW_BUDGET_MS-(now-s->startedMs);
    return left<limit?(unsigned)left:limit;
}
/* Callbacks must obey their deadlines themselves. Also reject late
 * success after return; an owner may never accept a timed-out operation. */
static int completedWithin(PugNFwSession *s,const PugNFwTransportOps *o,
                           void *c,PugNU64 began,unsigned timeout) {
    PugNU64 ended=o->nowMs(c);
    if (ended<began || ended-began>=timeout) return 0;
    return budget(s,o,c,1)!=0;
}
static int command(PugNFwSession *s,const PugNFwTransportOps *o,void *c,
                   unsigned cmd,unsigned words,PugNU32 a,PugNU32 b,PugNU32 d,
                   unsigned *status) {
    unsigned char frame[PUGN_MCU_FRAME_MAX]={0};
    PugNMcuReply reply={0};
    PugNReceipt receipt={0};
    unsigned timeout=budget(s,o,c,3000),size=64u+words*4u;
    if (!timeout || words>3u || s->sequence>=15u) return 0;
    /* Never reuse a 4-bit MCU sequence in the initial ROM epoch. If an
     * image needs more than 15 commands, this conservative reference
     * refuses it until stale response handling is physically validated. */
    ++s->sequence;
    put32(frame,0x41000000u|size);
    put32(frame+4,0x80010000u);
    frame[32]=(unsigned char)(size-32u);
    frame[35]=0x80; /* MCU port 1, queue 0x20 -> 0x8000 */
    frame[36]=(unsigned char)cmd;frame[37]=0xa0;frame[38]=2;
    frame[39]=(unsigned char)s->sequence;
    put32(frame+64,a);
    if (words>=2u) put32(frame+68,b);
    if (words>=3u) put32(frame+72,d);
    if (!PugNReceiptBegin(&s->receipts,PugnReceiptCommand,size,s->sequence,cmd,&receipt))
        return 0;
    {
        PugNU64 began=s->lastMs;
        if (o->exchange(c,frame,size,timeout,&receipt,&reply)!=1 ||
            !completedWithin(s,o,c,began,timeout)) return 0;
    }
    if (reply.status>255u ||
        !PugNReceiptTx(&s->receipts,&reply.tx.receipt,reply.tx.completedBytes,reply.tx.verified) ||
        !PugNReceiptReply(&s->receipts,&reply.tx.receipt,reply.sequence,reply.command,reply.schemaVerified) ||
        !PugNReceiptRetire(&s->receipts,&receipt)) return 0;
    *status=reply.status;
    return 1;
}
static int samePlan(const PugNFwPlan *a,const PugNFwPlan *b) {
    unsigned i;
    if (a->count!=b->count || a->overridePresent!=b->overridePresent ||
        a->overrideAddress!=b->overrideAddress) return 0;
    for(i=0;i<a->count;++i) {
        const PugNFwRegion *x=&a->regions[i],*y=&b->regions[i];
        if (x->offset!=y->offset || x->length!=y->length ||
            x->address!=y->address || x->flags!=y->flags) return 0;
    }
    return 1;
}
static int sendRegions(PugNFwSession *s,const PugNFwTransportOps *o,void *c,
                       const unsigned char *data,size_t bytes,
                       const PugNFwPlan *p,int patch) {
    unsigned i,status;
    for(i=0;i<p->count;++i) {
        const PugNFwRegion *r=&p->regions[i];
        PugNU32 mode=0x80000000u,offset=0;
        unsigned cmd=(r->address==0x200000u || r->address==0x900000u)?
            PugnMcuPatchTarget:PugnMcuTarget;
        if (r->offset>bytes || !r->length || r->length>bytes-r->offset) return 0;
        if (patch) {
            if (r->flags!=0xffffffffu && (r->flags>>24)==1u)
                mode|=9u|((r->flags&3u)<<1);
            else if (r->flags!=0xffffffffu && (r->flags>>24)==2u)
                mode|=0x49u;
        } else {
            if (r->flags&1u) mode|=9u|(r->flags&6u);
            if (r->flags&16u) mode|=64u;
        }
        if (!command(s,o,c,cmd,3,r->address,r->length,mode,&status) || status)
            return 0;
        while(offset<r->length) {
            PugNU32 n=r->length-offset;
            unsigned timeout=budget(s,o,c,1000);
            PugNU64 began=s->lastMs;
            PugNReceipt receipt={0};
            PugNFwTxEvidence tx={0};
            if (n>PUGN_FW_CHUNK) n=PUGN_FW_CHUNK;
            if (!timeout || !PugNReceiptBegin(&s->receipts,PugnReceiptScatter,n,0,0,&receipt) ||
                o->scatter(c,data+r->offset+offset,n,timeout,&receipt,&tx)!=1 ||
                !completedWithin(s,o,c,began,timeout) ||
                !PugNReceiptTx(&s->receipts,&tx.receipt,tx.completedBytes,tx.verified) ||
                !PugNReceiptRetire(&s->receipts,&receipt)) return 0;
            offset+=n;
        }
    }
    return 1;
}
int PugNFwTransfer(PugNFwSession *s,const PugNFwTransportOps *o,void *c,
    const unsigned char *patch,size_t patchBytes,const PugNFwPlan *patchPlan,
    const unsigned char *ram,size_t ramBytes,const PugNFwPlan *ramPlan)
{
    PugNFwPlan scratch;
    unsigned status;
    /* Scratch is about 1 KiB; never call recursively. The future owner
     * must separately review total kernel stack use. */
    if (!s || s->started || s->failed || s->completed) return 0;
    s->started=1;
    if (!o || !o->exchange || !o->scatter || !o->ready ||
        !o->cancelled || !o->nowMs || !patchPlan || !ramPlan ||
        s->sequence || s->semHeld || s->receipts.issued || s->receipts.pending.ticket ||
        s->receipts.closed || s->receipts.fault || s->receipts.txSeen || s->receipts.replySeen) goto fail;
    if (!PugNParsePatch(patch,patchBytes,&scratch) || !samePlan(&scratch,patchPlan) ||
        !PugNParseRam(ram,ramBytes,&scratch) || !samePlan(&scratch,ramPlan))
        goto fail;
    /* Worst case: acquire, each patch region, finish, release,
     * each RAM region, start. Refuse before any command if too many. */
    if (patchPlan->count+ramPlan->count+4u>15u) goto fail;
    s->startedMs=o->nowMs(c);s->lastMs=s->startedMs;
    if (!command(s,o,c,PugnMcuSemaphore,1,1,0,0,&status)) goto fail;
    /* A preloaded patch is intentionally refused: a fresh ROM session
     * is required for this reference, not assumed from a semaphore reply. */
    if (status!=2u) goto fail;
    s->semHeld=1;
    if (!sendRegions(s,o,c,patch,patchBytes,patchPlan,1) ||
        !command(s,o,c,PugnMcuPatchFinish,1,0,0,0,&status) || status ||
        !command(s,o,c,PugnMcuSemaphore,1,0,0,0,&status) || status!=3u)
        goto fail;
    s->semHeld=0;
    if (!sendRegions(s,o,c,ram,ramBytes,ramPlan,0) ||
        !command(s,o,c,PugnMcuStart,2,ramPlan->overridePresent?1u:0u,
                 ramPlan->overrideAddress,0,&status) || status)
        goto fail;
    {
        unsigned timeout=budget(s,o,c,1500);
        PugNU64 began=s->lastMs;
        if (!timeout || o->ready(c,timeout)!=1 ||
            !completedWithin(s,o,c,began,timeout)) goto fail;
    }
    PugNReceiptClose(&s->receipts);
    if (s->receipts.fault) goto fail;
    s->completed=1;return 1;
fail:
    /* Never transmit another command after ambiguous response or timeout.
     * The owner must stop and reset using the independent shutdown path;
     * semHeld records the last confirmed acquisition, not certainty that
     * the semaphore is currently held. No automatic release/retry. */
    PugNReceiptClose(&s->receipts);
    s->failed=1;return 0;
}
