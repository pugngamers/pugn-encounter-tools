/* SPDX-License-Identifier: GPL-2.0-only
 * Startup sequencing policy for future kernel-owned radio. No hardware
 * operations or callable activation function. Test fixtures only.
 */
#pragma once
enum PugNBootPhase {
    PugnBootEmpty=0,PugnBootPreflight,PugnBootRomReady,PugnBootRingsReady,
    PugnBootPatchReady,PugnBootRamReady,PugnBootFirmwareReady,
    PugnBootMacReady,PugnBootPassiveReady,PugnBootFailed
};
enum PugNBootEvent {
    PugnBootValidate=1,PugnBootRomConfirmed,PugnBootRingsConfirmed,
    PugnBootPatchConfirmed,PugnBootRamConfirmed,PugnBootReadyConfirmed,
    PugnBootMacConfirmed,PugnBootPassiveConfirmed
};
typedef struct PugNBootContext { enum PugNBootPhase phase; } PugNBootContext;
typedef struct PugNBootPreconditions {
    /* Kernel owner facts, never provided by an IOCTL/client. This is
     * only a policy contract, not a producer of trusted evidence. */
    unsigned exactChipAndBar;
    unsigned firmwareDigestsApproved;
    unsigned completeImmutablePlans;
    unsigned dmaStorageSealed;
    unsigned deviceDmaIsolationVerified;
    unsigned teardownAndRecoveryReviewed;
    unsigned regulatoryPolicyApproved;
} PugNBootPreconditions;
static inline int PugNBootPreflightAllowed(const PugNBootPreconditions *p)
{
    return p && p->exactChipAndBar==1 && p->firmwareDigestsApproved==1 &&
        p->completeImmutablePlans==1 && p->dmaStorageSealed==1 &&
        p->deviceDmaIsolationVerified==1 && p->teardownAndRecoveryReviewed==1 &&
        p->regulatoryPolicyApproved==1;
}
static inline int PugNBootAdvance(PugNBootContext *b,enum PugNBootEvent event,
                                  const PugNBootPreconditions *p,int confirmed)
{
    if (b->phase==PugnBootFailed) return 0;
    if (!PugNBootPreflightAllowed(p) || confirmed!=1 ||
        b->phase>=PugnBootPassiveReady || (unsigned)event!=(unsigned)b->phase+1u) {
        b->phase=PugnBootFailed; return 0;
    }
    b->phase=(enum PugNBootPhase)event;
    return 1;
}
/* Never interpret passive discovery readiness as permission to transmit,
 * free DMA buffers, or rebind the vendor driver. */
static inline int PugNBootCanDiscover(const PugNBootContext *b)
{
    return b->phase==PugnBootPassiveReady;
}
