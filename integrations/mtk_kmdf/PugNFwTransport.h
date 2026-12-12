/* SPDX-License-Identifier: GPL-2.0-only
 * Firmware-only MCU transaction coordinator. No MMIO, DMA publication,
 * generic user commands, or device binding. All callbacks are private
 * kernel-owner contracts; current implementation is exercised by fixtures.
 */
#pragma once
#include "PugNFirmware.h"
#include "PugNReceipt.h"
#define PUGN_MCU_FRAME_MAX 76u
#define PUGN_FW_CHUNK 4096u
enum PugNMcuCommand { PugnMcuTarget=1,PugnMcuStart=2,PugnMcuPatchTarget=5,
    PugnMcuPatchFinish=7,PugnMcuSemaphore=16 };
typedef struct PugNFwTxEvidence {
    PugNReceipt receipt; /* software correlation, not a hardware tag */
    unsigned completedBytes,verified;
} PugNFwTxEvidence;
typedef struct PugNMcuReply {
    PugNFwTxEvidence tx;
    unsigned sequence,command,status,schemaVerified;
} PugNMcuReply;
typedef struct PugNFwTransportOps {
    /* Exchange must independently establish TX DMA completion, parse
     * the real RX event and match response type, sequence and status
     * against the command schema. These are NOT raw wire reply fields.
     * Callback implementation must enforce the passed timeout. A late
     * return is independently rejected; that cannot interrupt a hung callback.
     * Legacy ROM replies do not necessarily contain a command echo or status;
     * never synthesize these fields from the request without verified evidence. */
    int (*exchange)(void *,const unsigned char *,size_t,unsigned,const PugNReceipt *,PugNMcuReply *);
    int (*scatter)(void *,const unsigned char *,size_t,unsigned,const PugNReceipt *,PugNFwTxEvidence *);
    int (*ready)(void *,unsigned);
    int (*cancelled)(void *);
    PugNU64 (*nowMs)(void *);
} PugNFwTransportOps;
typedef struct PugNFwSession {
    unsigned sequence,started,failed,completed,semHeld;
    PugNU64 startedMs,lastMs;
    PugNReceiptLedger receipts;
} PugNFwSession;
/* The future owner must verify approved immutable bytes and exact digest
 * allowlist, approved destination addresses, ROM and ring readiness, and
 * actual DMA isolation BEFORE constructing a session. No owner currently
 * exists. Never expose this routine through a generic user-mode interface.
 * One attempt per device epoch; no retry after uncertain completion. */
int PugNFwTransfer(PugNFwSession *,const PugNFwTransportOps *,void *,
    const unsigned char *,size_t,const PugNFwPlan *,
    const unsigned char *,size_t,const PugNFwPlan *);
