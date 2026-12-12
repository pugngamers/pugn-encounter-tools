/* SPDX-License-Identifier: GPL-2.0-only */
#include "PugNFirmware.h"
#include "PugNBootPlan.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static void putBE(unsigned char *p,unsigned v) {
    p[0]=(unsigned char)(v>>24);p[1]=(unsigned char)(v>>16);
    p[2]=(unsigned char)(v>>8);p[3]=(unsigned char)v;
}
static void putLE(unsigned char *p,unsigned v) {
    p[0]=(unsigned char)v;p[1]=(unsigned char)(v>>8);
    p[2]=(unsigned char)(v>>16);p[3]=(unsigned char)(v>>24);
}
int main(void) {
    unsigned char patch[168]={0},ram[88]={0},bad[168];
    PugNFwPlan p;
    unsigned i,mask,event;
    /* 96 + 64 + 8 bytes. Synthetic data, not actual firmware. */
    putBE(patch+44,1);putBE(patch+96,2);putBE(patch+100,160);
    putBE(patch+104,8);putBE(patch+108,0x200000);putBE(patch+112,8);
    assert(PugNParsePatch(patch,sizeof(patch),&p));
    assert(p.count==1 && p.regions[0].offset==160 && p.regions[0].length==8);
    for(i=0;i<sizeof(patch);++i) {
        assert(!PugNParsePatch(patch,i,&p) && p.count==0);
    }
    memcpy(bad,patch,sizeof(patch));putBE(bad+100,159);
    assert(!PugNParsePatch(bad,sizeof(bad),&p));
    memcpy(bad,patch,sizeof(patch));putBE(bad+108,0xffffffffu);
    assert(!PugNParsePatch(bad,sizeof(bad),&p));
    memcpy(bad,patch,sizeof(patch));putBE(bad+44,65);
    assert(!PugNParsePatch(bad,sizeof(bad),&p));
    memcpy(bad,patch,sizeof(patch));putBE(bad+116,0x03000000);
    assert(!PugNParsePatch(bad,sizeof(bad),&p));
    /* 12 bytes payload, 40 byte region, 36 byte trailer. */
    putLE(ram+12+16,0x100000);putLE(ram+12+20,12);ram[12+24]=0x20;
    ram[sizeof(ram)-36+2]=1;
    assert(PugNParseRam(ram,sizeof(ram),&p));
    assert(p.count==1 && p.overridePresent && p.overrideAddress==0x100000);
    for(i=0;i<sizeof(ram);++i) {
        assert(!PugNParseRam(ram,i,&p) && p.count==0);
    }
    putLE(ram+12+20,13);assert(!PugNParseRam(ram,sizeof(ram),&p));
    putLE(ram+12+20,12);ram[36]=0x60;assert(!PugNParseRam(ram,sizeof(ram),&p));
    ram[36]=0x80;assert(!PugNParseRam(ram,sizeof(ram),&p));
    /* 12-byte payload + 28-byte release-info + region + trailer.
     * Synthetic envelope, independently exercise strict length boundaries. */
    { unsigned char image[116]={0}, changed[116];
      putLE(image+40+16,0x100000);putLE(image+40+20,12);
      image[64]=0x20;image[82]=1;image[83]=2;image[84]=1;
      image[28]=8; /* 4-byte child header + 4-byte opaque record */
      image[32]=4;image[35]=4;
      assert(PugNParseRam(image,sizeof(image),&p));
      assert(p.count==1 && p.regions[0].length==12 && p.regions[0].offset==0);
      for(i=0;i<6;++i) {
          memcpy(changed,image,sizeof(image));
          switch(i) {
          case 0: changed[28]=7;break; /* outer length short */
          case 1: changed[28]=9;break; /* outer length long */
          case 2: changed[32]=5;break; /* record overruns */
          case 3: changed[34]=1;break; /* padding overruns */
          case 4: changed[83]=1;break; /* unknown format */
          case 5: changed[84]=0;break; /* unknown format flag */
          }
          assert(!PugNParseRam(changed,sizeof(changed),&p) && !p.count);
      }
      for(i=0;i<sizeof(image);++i)
          assert(!PugNParseRam(image,i,&p));
    }
    /* Actual reference shape: 16-byte prefix, 4-byte envelope header,
     * two bounded records occupying 108 bytes, 16 opaque trailing bytes.
     * All bytes here are synthetic; no vendor firmware copied. */
    { unsigned char image[232]={0},changed[232];
      putLE(image+156+16,0x100000);putLE(image+156+20,12);
      image[180]=0x20;image[198]=1;image[199]=2;image[200]=1;
      image[28]=108;
      image[32]=82;image[34]=2;image[35]=1;
      image[120]=16;image[123]=4;
      memset(image+140,0xa5,16);
      assert(PugNParseRam(image,sizeof(image),&p));
      assert(p.count==1 && p.regions[0].offset==0 && p.regions[0].length==12);
      for(i=0;i<5;++i) {
          memcpy(changed,image,sizeof(image));
          switch(i) {
          case 0: changed[28]=107;break; /* unknown 17-byte suffix */
          case 1: changed[28]=109;break; /* unknown 15-byte suffix */
          case 2: changed[28]=125;break; /* envelope exceeds gap */
          case 3: changed[120]=17;break; /* record crosses declared end */
          case 4: changed[122]=1;break; /* padding crosses declared end */
          }
          assert(!PugNParseRam(changed,sizeof(changed),&p) && !p.count);
      }
    }
    for(mask=0;mask<128;++mask) {
        PugNBootContext b={0};
        PugNBootPreconditions a={mask&1,(mask>>1)&1,(mask>>2)&1,(mask>>3)&1,
            (mask>>4)&1,(mask>>5)&1,(mask>>6)&1};
        assert(PugNBootAdvance(&b,PugnBootValidate,&a,1)==(mask==127));
        assert(!PugNBootCanDiscover(&b));
    }
    { PugNBootPreconditions a={1,1,1,1,1,1,1};
      for(event=1;event<=8;++event) {
          PugNBootContext b={0};
          for(i=1;i<event;++i) assert(PugNBootAdvance(&b,(enum PugNBootEvent)i,&a,1));
          assert(!PugNBootAdvance(&b,(enum PugNBootEvent)event,&a,0));
          assert(b.phase==PugnBootFailed && !PugNBootCanDiscover(&b));
      }
      { PugNBootContext b={0};
        for(i=1;i<=8;++i) assert(PugNBootAdvance(&b,(enum PugNBootEvent)i,&a,1));
        assert(PugNBootCanDiscover(&b));
        assert(!PugNBootAdvance(&b,PugnBootValidate,&a,1));
      }
      { PugNBootContext b={0};
        assert(!PugNBootAdvance(&b,PugnBootRomConfirmed,&a,1));
        assert(b.phase==PugnBootFailed);
      }
    }
    puts("PASS: firmware structural fixtures, truncations, 128 boot preconditions, each boot failure and ordering");
    return 0;
}
