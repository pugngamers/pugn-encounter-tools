/* SPDX-License-Identifier: GPL-2.0-only
 * Wire layout derived from NekoDrop pinned b8173a9ac5766c9a1c46d295ccb93404c7dcbef2
 * mtkradio/src/mtk_patch.h (BSD-3-Clause-Clear, Copyright (C) 2023
 * MediaTek Inc.) and mtk_regs.h / mtk_dev.cpp (GPL-2.0-only).
 * New parser: explicit endian reads, no packed pointer casts, bounded plan.
 */
#include "PugNFirmware.h"
static PugNU32 be32(const unsigned char *p)
{
    return ((PugNU32)p[0]<<24)|((PugNU32)p[1]<<16)|
           ((PugNU32)p[2]<<8)|(PugNU32)p[3];
}
static PugNU32 le32(const unsigned char *p)
{
    return (PugNU32)p[0]|((PugNU32)p[1]<<8)|
           ((PugNU32)p[2]<<16)|((PugNU32)p[3]<<24);
}
static void clearPlan(PugNFwPlan *p)
{
    unsigned i;
    p->count=0; p->overridePresent=0; p->overrideAddress=0;
    for(i=0;i<PUGN_FW_MAX_REGIONS;++i) {
        p->regions[i].offset=0; p->regions[i].length=0;
        p->regions[i].address=0; p->regions[i].flags=0;
    }
}
static int validSpan(PugNU32 address,PugNU32 length)
{
    return length!=0 && length-1u<=0xffffffffu-address;
}
int PugNParsePatch(const unsigned char *data,size_t bytes,PugNFwPlan *out)
{
    unsigned count,i,j;
    size_t payload;
    if (!out) return 0;
    clearPlan(out);
    if (!data || bytes<PUGN_FW_PATCH_HEADER || bytes>PUGN_FW_MAX_BYTES)
        return 0;
    count=be32(data+44);
    if (!count || count>PUGN_FW_MAX_REGIONS ||
        count>(bytes-PUGN_FW_PATCH_HEADER)/PUGN_FW_PATCH_SECTION) return 0;
    payload=PUGN_FW_PATCH_HEADER+(size_t)count*PUGN_FW_PATCH_SECTION;
    for(i=0;i<count;++i) {
        const unsigned char *d=data+PUGN_FW_PATCH_HEADER+(size_t)i*PUGN_FW_PATCH_SECTION;
        PugNU32 offset=be32(d+4),size=be32(d+8),address=be32(d+12);
        PugNU32 length=be32(d+16),key=be32(d+20);
        if ((be32(d)&0xffffu)!=2u || offset<payload || offset>bytes ||
            size>bytes-offset || length>size || !validSpan(address,length))
            goto invalid;
        /* Reject unrecognized encryption modes. Format validation does not
         * confer trust or decide which device addresses may be written. */
        if (key!=0xffffffffu && (key>>24)>2u) goto invalid;
        for(j=0;j<i;++j) {
            const PugNFwRegion *r=&out->regions[j];
            if ((PugNU64)offset<((PugNU64)r->offset+r->length) &&
                (PugNU64)r->offset<((PugNU64)offset+length)) goto invalid;
        }
        out->regions[i].offset=offset; out->regions[i].length=length;
        out->regions[i].address=address; out->regions[i].flags=key;
    }
    out->count=count;
    return 1;
invalid:
    clearPlan(out); return 0;
}
int PugNParseRam(const unsigned char *data,size_t bytes,PugNFwPlan *out)
{
    unsigned count,i,downloads=0;
    size_t table,payloadOffset=0;
    if (!out) return 0;
    clearPlan(out);
    if (!data || bytes<PUGN_FW_RAM_TRAILER || bytes>PUGN_FW_MAX_BYTES) return 0;
    count=data[bytes-PUGN_FW_RAM_TRAILER+2u];
    if (!count || count>PUGN_FW_MAX_REGIONS ||
        count>(bytes-PUGN_FW_RAM_TRAILER)/PUGN_FW_RAM_SECTION) return 0;
    table=bytes-PUGN_FW_RAM_TRAILER-(size_t)count*PUGN_FW_RAM_SECTION;
    for(i=0;i<count;++i) {
        const unsigned char *d=data+table+(size_t)i*PUGN_FW_RAM_SECTION;
        PugNU32 address=le32(d+16),length=le32(d+20);
        unsigned flags=d[24];
        if (payloadOffset>table || length>table-payloadOffset || !length)
            goto invalid;
        /* Unknown feature flags are not interpreted. Non-download regions
         * still occupy payload bytes but are not firmware commands. */
        if ((flags&~0x77u)!=0u) goto invalid;
        if (!(flags&0x40u)) {
            if (!validSpan(address,length)) goto invalid;
            if (flags&0x20u) {
                if (out->overridePresent || address==0) goto invalid;
                out->overridePresent=1; out->overrideAddress=address;
            }
            out->regions[downloads].offset=(PugNU32)payloadOffset;
            out->regions[downloads].length=length;
            out->regions[downloads].address=address;
            out->regions[downloads].flags=flags;
            ++downloads;
        } else if (flags&0x20u) goto invalid;
        payloadOffset+=length;
    }
    /* Require an exact payload/table boundary; no accidental download of
     * metadata or unexplained padding. Actual OEM image compatibility must
     * be checked, and a different documented format needs a separate parser. */
    if (!downloads || payloadOffset!=table) goto invalid;
    out->count=downloads;
    return 1;
invalid:
    clearPlan(out); return 0;
}
