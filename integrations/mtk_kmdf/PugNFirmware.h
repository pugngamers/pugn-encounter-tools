/* SPDX-License-Identifier: GPL-2.0-only
 * Allocation-free MT7922 firmware structural preflight. This is NOT
 * firmware authentication, a loader, or permission to execute an image.
 * Use a privately owned immutable buffer and a reviewed digest allowlist
 * before a future kernel transport can consume a plan.
 */
#pragma once
#include "PugNStop.h"
#include <stddef.h>
#define PUGN_FW_MAX_BYTES (8u*1024u*1024u)
#define PUGN_FW_MAX_REGIONS 64u
#define PUGN_FW_PATCH_HEADER 96u
#define PUGN_FW_PATCH_SECTION 64u
#define PUGN_FW_RAM_TRAILER 36u
#define PUGN_FW_RAM_SECTION 40u
typedef struct PugNFwRegion {
    PugNU32 offset,length,address,flags;
} PugNFwRegion;
typedef struct PugNFwPlan {
    unsigned count;
    unsigned overridePresent;
    PugNU32 overrideAddress;
    PugNFwRegion regions[PUGN_FW_MAX_REGIONS];
} PugNFwPlan;
/* Return 1 only after every region has been checked. On failure count=0.
 * The source buffer must remain immutable; no unchecked pointer retained.
 * Caller stores plans in nonpaged device context, not a kernel stack. */
int PugNParsePatch(const unsigned char *,size_t,PugNFwPlan *);
int PugNParseRam(const unsigned char *,size_t,PugNFwPlan *);
