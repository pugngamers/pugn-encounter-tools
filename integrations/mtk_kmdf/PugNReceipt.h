/* SPDX-License-Identifier: GPL-2.0-only
 * Host-tested transaction accounting only. No DMA, registers, wire decoder,
 * hardware activation, or user-mode evidence input.
 * All callers must serialize access under the eventual kernel owner lock.
 */
#pragma once
#include "PugNStop.h"
enum PugNReceiptKind { PugnReceiptCommand=1, PugnReceiptScatter=2 };
typedef struct PugNReceipt {
    PugNU64 ticket;
    unsigned kind,bytes,sequence,command;
} PugNReceipt;
typedef struct PugNReceiptLedger {
    PugNReceipt pending;
    PugNU64 issued;
    unsigned closed,fault,txSeen,replySeen;
} PugNReceiptLedger;
/* Start with zero initialization, one epoch only. No reset/reuse API.
 * Tickets are software correlation only, never device-generated proof.
 * No physical access is authorized by these routines. */
int PugNReceiptBegin(PugNReceiptLedger *,unsigned,unsigned,unsigned,unsigned,PugNReceipt *);
int PugNReceiptTx(PugNReceiptLedger *,const PugNReceipt *,unsigned,unsigned);
int PugNReceiptReply(PugNReceiptLedger *,const PugNReceipt *,unsigned,unsigned,unsigned);
int PugNReceiptRetire(PugNReceiptLedger *,const PugNReceipt *);
void PugNReceiptClose(PugNReceiptLedger *);
