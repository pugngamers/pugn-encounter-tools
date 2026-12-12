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
/* Connac2 format v2 release-info envelope, as read by Linux mt792x_core.c.
 * The first 16 bytes are opaque; then a four-byte little-endian length,
 * padding and tag header, followed by bounded records of the same shape.
 * Nothing in this envelope becomes a downloadable region or capability.
 * Linux bounds the record length by the table boundary, not equality.
 * Research policy accepts only exact exhaustion or the observed 16-byte
 * opaque suffix. Neither prefix nor suffix is downloaded or interpreted. */
static int validReleaseInfo(const unsigned char *data,size_t bytes) {
    size_t offset=20,end,length,pad;
    if (!data || bytes<20 || bytes>4096) return 0;
    length=(size_t)data[16]|((size_t)data[17]<<8);
    if (!length || length>bytes-20) return 0;
    if (bytes-20-length!=0 && bytes-20-length!=16) return 0;
    end=20+length;
    while(offset<end) {
        if(end-offset<4) return 0;
        length=(size_t)data[offset]|((size_t)data[offset+1]<<8);
        pad=data[offset+2];
        offset+=4;
        if(length>end-offset || pad>end-offset-length) return 0;
        offset+=length+pad;
    }
    return offset==end;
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
    /* A nonempty gap must be an explicitly bounded v2 release-info
     * envelope, not arbitrary padding. It is excluded from the plan.
     * Legacy exact-boundary fixtures remain accepted. */
    if (!downloads) goto invalid;
    if (payloadOffset!=table &&
        (data[bytes-PUGN_FW_RAM_TRAILER+3u]!=2 ||
         data[bytes-PUGN_FW_RAM_TRAILER+4u]!=1 ||
         !validReleaseInfo(data+payloadOffset,table-payloadOffset)))
        goto invalid;
    out->count=downloads;
    return 1;
invalid:
    clearPlan(out); return 0;
}
