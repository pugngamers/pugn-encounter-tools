/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNFwTransport.h"
#include <assert.h>
#include <stdio.h>
typedef struct Fixture {
    unsigned calls,failAt,wrongSeq,wrongCmd,badStatus,commands,scatters;
    unsigned cancelled,lateAt,backwardAt,cancelAt;
    PugNU64 now;
} Fixture;
static int next(Fixture *f,unsigned timeout) {
    assert(timeout>0 && timeout<=3000);++f->calls;
    if(f->calls==f->lateAt) f->now+=timeout;
    else if(f->calls==f->backwardAt) f->now-=1;
    else ++f->now;
    if(f->calls==f->cancelAt) f->cancelled=1;
    return f->calls!=f->failAt;
}
static int exchange(void *c,const unsigned char *b,size_t n,unsigned timeout,PugNMcuReply *r) {
    Fixture *f=c;unsigned cmd=b[36];
    assert(n>=68 && n<=76 && b[0]==n && b[35]==0x80 && b[37]==0xa0);
    assert(b[39]==++f->commands);
    if (!next(f,timeout)) return 0;
    r->sequence=b[39]+f->wrongSeq;r->command=cmd+f->wrongCmd;
    r->status=f->badStatus?255u:cmd==PugnMcuSemaphore?(b[64]?2u:3u):0u;
    return 1;
}
static int scatter(void *c,const unsigned char *data,size_t n,unsigned timeout) {
    Fixture *f=c;assert(data && n && n<=4096);++f->scatters;return next(f,timeout);
}
static int ready(void *c,unsigned timeout) {return next(c,timeout);}
static int cancelled(void *c) {return ((Fixture *)c)->cancelled!=0;}
static PugNU64 now(void *c) {return ((Fixture *)c)->now;}
static const PugNFwTransportOps ops={exchange,scatter,ready,cancelled,now};
static int run(Fixture *f,int alter) {
    unsigned char patch[168]={0},ram[88]={0};
    PugNFwPlan pp,rp;PugNFwSession s={0};int result;
    f->now=100;
    patch[47]=1;patch[99]=2;patch[103]=160;patch[107]=8;patch[109]=0x20;patch[115]=8;
    ram[30]=0x10;ram[32]=12;ram[54]=1;
    assert(PugNParsePatch(patch,sizeof(patch),&pp));
    assert(PugNParseRam(ram,sizeof(ram),&rp));
    if(alter) ++pp.regions[0].address;
    result=PugNFwTransfer(&s,&ops,f,patch,sizeof(patch),&pp,ram,sizeof(ram),&rp);
    assert(s.started && (result?s.completed&&!s.failed:s.failed&&!s.completed));
    assert(!PugNFwTransfer(&s,&ops,f,patch,sizeof(patch),&pp,ram,sizeof(ram),&rp));
    return result;
}
int main(void) {
    unsigned i;Fixture good={0};
    assert(run(&good,0));assert(good.commands==6 && good.scatters==2 && good.calls==9);
    for(i=1;i<=good.calls;++i) {Fixture f={0};f.failAt=i;assert(!run(&f,0));assert(f.calls==i);}
    for(i=1;i<=good.calls;++i) {
        Fixture late={0},backward={0},cancel={0};
        late.lateAt=i;assert(!run(&late,0));assert(late.calls==i);
        backward.backwardAt=i;assert(!run(&backward,0));assert(backward.calls==i);
        cancel.cancelAt=i;assert(!run(&cancel,0));assert(cancel.calls==i);
    }
    {Fixture f={0};f.wrongSeq=1;assert(!run(&f,0));assert(f.calls==1);}
    {Fixture f={0};f.wrongCmd=1;assert(!run(&f,0));assert(f.calls==1);}
    {Fixture f={0};f.badStatus=1;assert(!run(&f,0));assert(f.calls==1);}
    {Fixture f={0};f.cancelled=1;assert(!run(&f,0));assert(!f.calls);}
    {Fixture f={0};assert(!run(&f,1));assert(!f.calls);}
    puts("PASS: firmware transaction coordination, 9 operation failures and 27 late/clock/cancellation cases, mismatched replies, changed plan, retry refusal");
    return 0;
}
