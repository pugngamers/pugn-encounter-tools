/* SPDX-License-Identifier: GPL-2.0-only
 * Portable one-shot lifecycle core. Caller serializes ALL operations, and
 * exclusively owns device queues and hardware evidence. No I/O, timers,
 * PnP callbacks, user IOCTLs or authorization to bind hardware here.
 */
#pragma once
enum PugNPhase {
    PugnEmpty=0, PugnPrepared, PugnPublishing, PugnActive,
    PugnStopping, PugnQuiesced, PugnFault
};
enum PugNStopReason {
    PugnNormalStop=1, PugnClientLost, PugnPowerDown,
    PugnPublishFailed, PugnRemoved
};
typedef struct PugNLifecycle {
    enum PugNPhase phase;
    enum PugNStopReason reason;
} PugNLifecycle;
typedef struct PugNStopEvidence {
    /* Only a future in-kernel hardware owner may construct these.
     * Never deserialize them from user mode or infer from process exit. */
    unsigned submissionsDrained;
    unsigned interruptsAndWorkersDrained;
    unsigned dmaIdleVerified;
    unsigned resetVerified;
    unsigned busAccessible;
} PugNStopEvidence;
static inline int PugNPreparedReady(PugNLifecycle *s, int allBuffersSealed) {
    if (s->phase!=PugnEmpty) return 0;
    s->phase=allBuffersSealed==1?PugnPrepared:PugnFault;
    return s->phase==PugnPrepared;
}
static inline int PugNBeginPublication(PugNLifecycle *s) {
    if (s->phase!=PugnPrepared) return 0;
    /* Mark potentially DMA-active BEFORE the first ring register write.
     * Even a partial failure must follow shutdown, never free/retry. */
    s->phase=PugnPublishing;
    return 1;
}
static inline int PugNPublicationSucceeded(PugNLifecycle *s) {
    if (s->phase!=PugnPublishing) return 0;
    s->phase=PugnActive;
    return 1;
}
static inline int PugNMaySubmit(const PugNLifecycle *s) {
    return s->phase==PugnActive;
}
static inline int PugNBeginStop(PugNLifecycle *s, enum PugNStopReason reason) {
    if (reason<PugnNormalStop || reason>PugnRemoved) return 0;
    if (s->phase!=PugnPrepared && s->phase!=PugnPublishing &&
        s->phase!=PugnActive && s->phase!=PugnStopping) return 0;
    /* Removal during stop invalidates prior in-flight evidence. No rebind.
     * Physical removal handling still belongs to the future PnP driver. */
    if (reason==PugnRemoved) {
        s->reason=reason; s->phase=PugnFault; return 0;
    }
    if (s->phase==PugnStopping) return 0;
    s->reason=reason;
    s->phase=PugnStopping;
    return 1;
}
static inline int PugNCompleteStop(PugNLifecycle *s,const PugNStopEvidence *e) {
    if (s->phase!=PugnStopping) return 0;
    if (!e || e->submissionsDrained!=1 || e->interruptsAndWorkersDrained!=1 ||
        e->dmaIdleVerified!=1 || e->resetVerified!=1 || e->busAccessible!=1) {
        s->phase=PugnFault; return 0;
    }
    s->phase=PugnQuiesced;
    return 1;
}
/* This is one prerequisite, NOT permission to release WDF resources or
 * rebind the vendor driver. PnP/bus-level guarantees are separate. */
static inline int PugNHasCleanStop(const PugNLifecycle *s) {
    return s->phase==PugnQuiesced;
}
