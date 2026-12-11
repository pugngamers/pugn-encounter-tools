/* SPDX-License-Identifier: GPL-2.0-only
 * Pure descriptor preparation, no BAR/ring publication.
 */
#pragma once
#include "PugNStop.h"
typedef struct PugNDescriptor {
    PugNU32 buf0,ctrl,buf1,info;
} PugNDescriptor;
typedef char PugNDescriptorWidthCheck[sizeof(PugNDescriptor)==16?1:-1];
static inline void PugNInitTxDescriptor(PugNDescriptor *d)
{
    d->buf0=0; d->ctrl=0x80000000u; d->buf1=0; d->info=0;
}
static inline int PugNInitRxDescriptor(PugNDescriptor *d,PugNU32 addr)
{
    if ((addr&0xfffu)!=0 || addr>0xfffff000u) return 0;
    d->buf0=addr; d->ctrl=4096u<<16; d->buf1=0; d->info=0;
    return 1;
}
