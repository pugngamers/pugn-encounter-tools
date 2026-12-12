/* SPDX-License-Identifier: GPL-2.0-only
 * HOST ONLY: reference image transfer rehearsal. All completions are
 * synthetic; no device, firmware execution, DMA or radio interface.
 */
#include "PugNFwTransport.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
enum { Command=1, Scatter, Ready, MaxEvents=512 };
typedef struct Event {
    unsigned kind,command,status,words;
    PugNU32 address,length;
    const unsigned char *data;
} Event;
typedef struct Fixture {
    Event events[MaxEvents];
    unsigned count,calls,failAt,commands,chunks;
    size_t bytes;
    PugNU64 now;
} Fixture;
static unsigned char *readFile(const char *path,size_t expected) {
    FILE *f=fopen(path,"rb");
    unsigned char *b;
    assert(f && expected<=PUGN_FW_MAX_BYTES);
    b=malloc(expected);assert(b);
    assert(fread(b,1,expected,f)==expected && fgetc(f)==EOF && !ferror(f));
    assert(!fclose(f));return b;
}
static void add(Fixture *f,Event e) {
    assert(f->count<MaxEvents);f->events[f->count++]=e;
}
static void command(Fixture *f,unsigned cmd,unsigned words,unsigned status,
                    PugNU32 address,PugNU32 length) {
    Event e={Command,cmd,status,words,address,length,NULL};
    add(f,e);
}
static void region(Fixture *f,const unsigned char *bytes,const PugNFwRegion *r,
                   unsigned expectedOffset,unsigned expectedLength) {
    unsigned off=0;
    assert(r->offset==expectedOffset && r->length==expectedLength);
    command(f,(r->address==0x200000u || r->address==0x900000u)?
        PugnMcuPatchTarget:PugnMcuTarget,3,0,r->address,r->length);
    while(off<expectedLength) {
        unsigned n=expectedLength-off;
        Event e={Scatter,0,0,0,0,0,NULL};
        if(n>4096) n=4096;
        e.data=bytes+expectedOffset+off;e.length=n;add(f,e);off+=n;
    }
}
static Event *next(Fixture *f,unsigned kind,unsigned timeout) {
    assert(timeout && timeout<=3000 && f->calls<f->count);
    assert(f->events[f->calls].kind==kind);
    ++f->now;++f->calls;
    return &f->events[f->calls-1];
}
static PugNU32 le32(const unsigned char *b) {
    return (PugNU32)b[0]|((PugNU32)b[1]<<8)|((PugNU32)b[2]<<16)|((PugNU32)b[3]<<24);
}
static int exchange(void *ctx,const unsigned char *b,size_t n,unsigned timeout,
                    const PugNReceipt *ticket,PugNMcuReply *reply) {
    Fixture *f=ctx;Event *e=next(f,Command,timeout);
    assert(n==64u+4u*e->words && b[36]==e->command && b[39]==++f->commands);
    assert(ticket->kind==PugnReceiptCommand && ticket->bytes==n &&
           ticket->sequence==b[39] && ticket->command==e->command);
    assert(le32(b+64)==e->address);
    if(e->words>=2) assert(le32(b+68)==e->length);
    if(f->calls==f->failAt) return 0;
    reply->tx.receipt=*ticket;reply->tx.completedBytes=(unsigned)n;reply->tx.verified=1;
    reply->sequence=b[39];reply->command=e->command;reply->status=e->status;
    reply->schemaVerified=1; /* simulation only, never device evidence */
    return 1;
}
static int scatter(void *ctx,const unsigned char *b,size_t n,unsigned timeout,
                   const PugNReceipt *ticket,PugNFwTxEvidence *tx) {
    Fixture *f=ctx;Event *e=next(f,Scatter,timeout);
    assert(n==e->length && !memcmp(b,e->data,n));
    assert(ticket->kind==PugnReceiptScatter && ticket->bytes==n);
    if(f->calls==f->failAt) return 0;
    ++f->chunks;f->bytes+=n;
    tx->receipt=*ticket;tx->completedBytes=(unsigned)n;tx->verified=1;
    return 1;
}
static int ready(void *ctx,unsigned timeout) {
    Fixture *f=ctx;(void)next(f,Ready,timeout);
    return f->calls!=f->failAt;
}
static int cancelled(void *ctx) {(void)ctx;return 0;}
static PugNU64 now(void *ctx) {return ((Fixture *)ctx)->now;}
static const PugNFwTransportOps ops={exchange,scatter,ready,cancelled,now};
int main(int argc,char **argv) {
    static const unsigned ramLengths[]={341904,292816,15312,8144,97232};
    const size_t patchBytes=137632,ramBytes=1233748;
    unsigned char *patch,*ram;
    PugNFwPlan pp,rp;
    Fixture f={0};
    unsigned i,off=0,failAt;
    Event last={Ready,0,0,0,0,0,NULL};
    if(argc!=3) return 2;
    patch=readFile(argv[1],patchBytes);ram=readFile(argv[2],ramBytes);
    assert(PugNParsePatch(patch,patchBytes,&pp) && pp.count==1);
    assert(PugNParseRam(ram,ramBytes,&rp) && rp.count==5 && rp.overridePresent==1);
    command(&f,PugnMcuSemaphore,1,2,1,0);
    region(&f,patch,&pp.regions[0],160,137472);
    command(&f,PugnMcuPatchFinish,1,0,0,0);
    command(&f,PugnMcuSemaphore,1,3,0,0);
    for(i=0;i<5;++i) {
        region(&f,ram,&rp.regions[i],off,ramLengths[i]);off+=ramLengths[i];
    }
    command(&f,PugnMcuStart,2,0,1,rp.overrideAddress);add(&f,last);
    assert(f.count==231);
    for(failAt=0;failAt<=f.count;++failAt) {
        PugNFwSession s={0};
        int ok;
        f.calls=0;f.commands=0;f.chunks=0;f.bytes=0;f.now=100;f.failAt=failAt;
        ok=PugNFwTransfer(&s,&ops,&f,patch,patchBytes,&pp,ram,ramBytes,&rp);
        assert(s.receipts.closed);
        if(!failAt) {
            assert(ok && s.completed && !s.failed && !s.semHeld);
            assert(f.calls==231 && f.commands==10 && f.chunks==220 && f.bytes==892880);
            assert(s.receipts.issued==230 && !s.receipts.pending.ticket && !s.receipts.fault);
        } else {
            assert(!ok && s.failed && !s.completed && f.calls==failAt);
        }
        assert(!PugNFwTransfer(&s,&ops,&f,patch,patchBytes,&pp,ram,ramBytes,&rp));
        assert(f.calls==(failAt?failAt:231));
    }
    free(patch);free(ram);
    puts("REFERENCE_TRANSFER_PASS synthetic only: 10 commands, 220 chunks, 892880 payload bytes, 231 injected operation failures, no retry");
    return 0;
}
