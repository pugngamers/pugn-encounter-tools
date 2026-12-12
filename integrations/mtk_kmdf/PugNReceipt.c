/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNReceipt.h"
static int fault(PugNReceiptLedger *l) {
    if(l) { l->fault=1;l->closed=1; }
    return 0;
}
static int match(PugNReceiptLedger *l,const PugNReceipt *r) {
    return l && r && !l->closed && !l->fault && l->pending.ticket &&
        r->ticket==l->pending.ticket && r->kind==l->pending.kind &&
        r->bytes==l->pending.bytes && r->sequence==l->pending.sequence &&
        r->command==l->pending.command;
}
int PugNReceiptBegin(PugNReceiptLedger *l,unsigned kind,unsigned bytes,
                      unsigned sequence,unsigned command,PugNReceipt *out) {
    if (!l || !out || l->closed || l->fault || l->pending.ticket ||
        l->issued==~(PugNU64)0) return fault(l);
    if (kind==PugnReceiptCommand) {
        if (!sequence || sequence>15 || !command || command>255 ||
            bytes<64 || bytes>76 || (bytes&3u)) return fault(l);
    } else if (kind==PugnReceiptScatter) {
        if (!bytes || bytes>4096 || sequence || command) return fault(l);
    } else return fault(l);
    l->pending.ticket=++l->issued;
    l->pending.kind=kind;l->pending.bytes=bytes;
    l->pending.sequence=sequence;l->pending.command=command;
    l->txSeen=0;l->replySeen=0;
    *out=l->pending;
    return 1;
}
/* Only the owner may assert independently verified completion. The actual
 * device observation and descriptor ownership/barrier rules are unresolved. */
int PugNReceiptTx(PugNReceiptLedger *l,const PugNReceipt *r,
                   unsigned completedBytes,unsigned verified) {
    if(!match(l,r) || l->txSeen || verified!=1 || completedBytes!=r->bytes)
        return fault(l);
    l->txSeen=1;return 1;
}
/* The independent schema result is a necessary condition, not an inferred
 * command echo. Never derive observed fields from the request. */
int PugNReceiptReply(PugNReceiptLedger *l,const PugNReceipt *r,
                      unsigned sequence,unsigned command,unsigned schemaVerified) {
    if(!match(l,r) || r->kind!=PugnReceiptCommand || l->replySeen ||
        schemaVerified!=1 || sequence!=r->sequence || command!=r->command)
        return fault(l);
    l->replySeen=1;return 1;
}
int PugNReceiptRetire(PugNReceiptLedger *l,const PugNReceipt *r) {
    if(!match(l,r) || !l->txSeen ||
        (r->kind==PugnReceiptCommand && !l->replySeen)) return fault(l);
    l->pending.ticket=0;
    l->txSeen=0;l->replySeen=0;
    return 1;
}
void PugNReceiptClose(PugNReceiptLedger *l) {
    if(!l) return;
    if(l->pending.ticket) l->fault=1;
    l->closed=1;
    /* Never clear pending on uncertain stop. Closed is not DMA quiescence. */
}
