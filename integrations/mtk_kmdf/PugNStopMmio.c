/* SPDX-License-Identifier: GPL-2.0-only
 * MT7922 register map from pinned NekoDrop b8173a9ac5766c9a1c46d295ccb93404c7dcbef2,
 * mtkradio/src/mtk_regs.h and MtkDevice::remap_l1/translate_addr.
 * Requires owner-supplied translated BAR0 and exact PCI identity.
 */
#include "PugNStopMmio.h"
#define BAR_BYTES 0x100000u
#define PCIE_PM 0x10194u
#define LPCTL 0xe0010u
#define LPCTL_FW_OWN (1u<<2)
#define L1_REMAP 0xfe24cu
#define L1_WINDOW 0x40000u
#define L1_MASK 0xffffu
#define CHIP_ID_BASE 0x7001u
#define CHIP_ID_OFFSET (L1_WINDOW+0x200u)
#define RESET_BASE 0x1800u
#define RESET_OFFSET (L1_WINDOW+0x140u)

static int present(PUGN_STOP_MMIO *m)
{
    return m->Bar0 && m->BarLength==BAR_BYTES && m->InD0 &&
           m->ExactPciIdentity && InterlockedCompareExchange(&m->Removed,0,0)==0;
}
static int readOffset(PUGN_STOP_MMIO *m,ULONG offset,ULONG *v)
{
    if (!present(m) || (offset&3u) || offset>BAR_BYTES-sizeof(ULONG)) return 0;
    *v=READ_REGISTER_ULONG((volatile ULONG *)(m->Bar0+offset));
    return present(m) && *v!=0xffffffffu && *v!=0xdeadfeedu;
}
static int writeOffset(PUGN_STOP_MMIO *m,ULONG offset,ULONG value)
{
    if (!present(m) || (offset&3u) || offset>BAR_BYTES-sizeof(ULONG)) return 0;
    WRITE_REGISTER_ULONG((volatile ULONG *)(m->Bar0+offset),value);
    return present(m);
}
static int accessible(void *context)
{
    PUGN_STOP_MMIO *m=context;
    ULONG pm,lp;
    return readOffset(m,PCIE_PM,&pm) && readOffset(m,LPCTL,&lp) &&
           (lp&LPCTL_FW_OWN)==0;
}
static int selectL1(PUGN_STOP_MMIO *m,ULONG base)
{
    ULONG old,actual;
    if (!readOffset(m,L1_REMAP,&old)) return 0;
    if ((old&L1_MASK)!=base &&
        !writeOffset(m,L1_REMAP,(old&~L1_MASK)|base)) return 0;
    return readOffset(m,L1_REMAP,&actual) && (actual&L1_MASK)==base;
}
/* The only register IDs accepted by the stop sequencer. No external
 * offsets, no user-supplied register values. L1 must be verified anew. */
static int stopOffset(PUGN_STOP_MMIO *m,enum PugNStopRegister r,ULONG *offset)
{
    switch (r) {
    case PugnDmaGlobal: *offset=0xd4208u; return 1;
    case PugnHostInterruptMask: *offset=0xd4204u; return 1;
    case PugnPcieInterruptMask: *offset=0x10188u; return 1;
    case PugnDmaReset: *offset=0xd4100u; return 1;
    case PugnWfsysReset:
        if (!selectL1(m,RESET_BASE)) return 0;
        *offset=RESET_OFFSET; return 1;
    default: return 0;
    }
}
static int readReg(void *context,enum PugNStopRegister r,PugNU32 *v)
{
    PUGN_STOP_MMIO *m=context; ULONG offset;
    return accessible(m) && stopOffset(m,r,&offset) && readOffset(m,offset,v);
}
static int writeReg(void *context,enum PugNStopRegister r,PugNU32 value)
{
    PUGN_STOP_MMIO *m=context; ULONG offset,flush;
    return accessible(m) && stopOffset(m,r,&offset) &&
           writeOffset(m,offset,value) && readOffset(m,offset,&flush);
}
static int drain(void *context)
{
    PUGN_STOP_MMIO *m=context;
    /* This initial owner has no registered interrupts or data workers.
     * Future datapath must implement actual synchronization/drain before
     * enabling it; a busy/non-poll-only owner always refuses this path. */
    m->SubmissionsClosed=TRUE;
    return m->PollOnly && m->OutstandingWork==0 &&
           InterlockedCompareExchange(&m->Removed,0,0)==0;
}
static PugNU64 nowMs(void *context)
{
    ULONG64 qpc;
    UNREFERENCED_PARAMETER(context);
    return KeQueryInterruptTimePrecise(&qpc)/10000u;
}
static int delayMs(void *context,unsigned ms)
{
    LARGE_INTEGER interval;
    if (ms==0 || ms>50 || !present((PUGN_STOP_MMIO *)context)) return 0;
    interval.QuadPart=-((LONGLONG)ms*10000);
    return KeDelayExecutionThread(KernelMode,FALSE,&interval)==STATUS_SUCCESS &&
           present((PUGN_STOP_MMIO *)context);
}
static const PugNStopOps ops={drain,accessible,readReg,writeReg,nowMs,delayMs};

int PugNStopMappedRadio(PugNLifecycle *s,PUGN_STOP_MMIO *m,enum PugNStopReason reason)
{
    ULONG saved=0,chip=0,actual=0;
    int result=0, savedValid=0;
    m->SubmissionsClosed=TRUE;
    if (reason==PugnRemoved) {
        (void)PugNBeginStop(s,reason); return 0;
    }
    if (s->phase!=PugnActive && s->phase!=PugnPublishing) return 0;
    /* Never take ownership from firmware or force a reset here.
     * A firmware-owned or inaccessible radio cannot be cleanly stopped
     * by this adapter. Preserve uncertainty and block retry. */
    if (!drain(m) || !accessible(m) || !readOffset(m,L1_REMAP,&saved))
        goto fault;
    savedValid=1;
    if (!selectL1(m,CHIP_ID_BASE) || !readOffset(m,CHIP_ID_OFFSET,&chip) ||
        (chip&0xffffu)!=0x7922u) goto fault;
    result=PugNStopRadio(s,reason,&ops,m);
    /* Restore original L1 window only if still accessible; if it is not,
     * even a successful stop cannot be retained as clean evidence. */
    if (!accessible(m) || !writeOffset(m,L1_REMAP,saved) ||
        !readOffset(m,L1_REMAP,&actual) || actual!=saved) goto fault;
    if (!result) goto fault;
    return 1;
fault:
    /* On failed identity check, make a best-effort window restoration only
     * while still accessible. Never issue reset writes on that path. */
    if (savedValid && accessible(m))
        (void)writeOffset(m,L1_REMAP,saved);
    s->phase=PugnFault; s->reason=reason;
    return 0;
}
