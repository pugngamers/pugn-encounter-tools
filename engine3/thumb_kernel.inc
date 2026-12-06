// Shared CPU/HLSL semantics for an isolated ARMv4T Thumb ALU subset.
// No timing, memory bus, PC, interrupts, BIOS, or actual game execution.
struct State {
    uint r[8];
    uint flags; // NZCV = bits 3..0
    uint steps;
    uint fault; // zero, or unsupported opcode + 1
    uint reserved; // A2 branch mode: halfword program-counter index
};

FN uint nz(uint v) { return ((v >> 31) << 3) | (v == 0u ? 4u : 0u); }
FN uint add_flags(uint a, uint b, uint v) {
    return nz(v) | (v < a ? 2u : 0u) | (((~(a ^ b) & (a ^ v)) >> 31) & 1u);
}
FN uint sub_flags(uint a, uint b, uint v) {
    return nz(v) | (a >= b ? 2u : 0u) | ((((a ^ b) & (a ^ v)) >> 31) & 1u);
}
FN bool legacy_supported(uint op) {
    if (op > 0xffffu) return false;
    if ((op & 0xe000u) == 0u || (op & 0xe000u) == 0x2000u) return true;
    if ((op & 0xfc00u) != 0x4000u) return false;
    uint k = (op >> 6) & 15u;
    return k == 0u || k == 1u || k == 8u || k == 10u || k == 11u ||
           k == 12u || k == 14u || k == 15u;
}
FN bool supported(uint op) {
    return legacy_supported(op)||(op<=0xffffu&&(op&0xfc00u)==0x4000u);
}
// Explicit constant register indices: FXC cannot reliably lower dynamically
// indexed local struct arrays inside a runtime compute loop (X3531).
FN uint read_reg(State s, uint index) {
    switch (index) {
        case 0u: return s.r[0]; case 1u: return s.r[1];
        case 2u: return s.r[2]; case 3u: return s.r[3];
        case 4u: return s.r[4]; case 5u: return s.r[5];
        case 6u: return s.r[6]; default: return s.r[7];
    }
}
FN void write_reg(INOUT State REF s, uint index, uint value) {
    switch (index) {
        case 0u: s.r[0]=value; break; case 1u: s.r[1]=value; break;
        case 2u: s.r[2]=value; break; case 3u: s.r[3]=value; break;
        case 4u: s.r[4]=value; break; case 5u: s.r[5]=value; break;
        case 6u: s.r[6]=value; break; default: s.r[7]=value; break;
    }
}

FN void step(INOUT State REF s, uint op) {
    if (s.fault != 0u) return;
    if (!supported(op)) { s.fault = op <= 0xffffu ? op + 1u : 0xffffffffu; return; }
    uint rd, rs, a, b, v, k, n, c;
    if ((op & 0xe000u) == 0x2000u) {
        k = (op >> 11) & 3u; rd = (op >> 8) & 7u; b = op & 255u; a = read_reg(s,rd);
        if (k == 0u) { write_reg(s,rd,b); s.flags = nz(b) | (s.flags & 3u); }
        else if (k == 2u) { v = a + b; write_reg(s,rd,v); s.flags = add_flags(a,b,v); }
        else { v = a - b; s.flags = sub_flags(a,b,v); if (k == 3u) write_reg(s,rd,v); }
    } else if ((op & 0xf800u) == 0x1800u) {
        rd = op & 7u; rs = (op >> 3) & 7u; n = (op >> 6) & 7u;
        a = read_reg(s,rs); b = (op & 0x400u) != 0u ? n : read_reg(s,n);
        if ((op & 0x200u) != 0u) { v = a - b; s.flags = sub_flags(a,b,v); }
        else { v = a + b; s.flags = add_flags(a,b,v); }
        write_reg(s,rd,v);
    } else if ((op & 0xe000u) == 0u) {
        rd = op & 7u; rs = (op >> 3) & 7u; n = (op >> 6) & 31u;
        a = read_reg(s,rs); k = (op >> 11) & 3u; c = s.flags & 2u;
        if (k == 0u) {
            v = a;
            if (n != 0u) { c = ((a >> (32u-n)) & 1u) << 1; v = a << n; }
        } else if (n == 0u) {
            c = (a >> 31) << 1;
            v = (k == 2u && c != 0u) ? 0xffffffffu : 0u;
        } else {
            c = ((a >> (n-1u)) & 1u) << 1;
            v = a >> n;
            if (k == 2u && (a & 0x80000000u) != 0u) v |= 0xffffffffu << (32u-n);
        }
        write_reg(s,rd,v); s.flags = nz(v) | c | (s.flags & 1u);
    } else {
        rd = op & 7u; rs = (op >> 3) & 7u; k = (op >> 6) & 15u;
        a = read_reg(s,rd); b = read_reg(s,rs); v = 0u;
        if (k == 10u) s.flags = sub_flags(a,b,a-b); // CMP
        else if (k == 11u) s.flags = add_flags(a,b,a+b); // CMN
        else if (k==5u || k==6u || k==9u) {
            // ADC/SBC/NEG, including carry/borrow and signed overflow.
            c=(s.flags>>1)&1u;
            if(k==5u) {
                uint partial=a+b;
                v=partial+c;
                s.flags=nz(v)|((partial<a||v<partial)?2u:0u)|((~(a^b)&(a^v))>>31);
            } else if(k==6u) {
                uint borrow=1u-c;
                v=a-b-borrow;
                s.flags=nz(v)|((a>b||(a==b&&borrow==0u))?2u:0u)|(((a^b)&(a^v))>>31);
            } else {
                v=0u-b;s.flags=sub_flags(0u,b,v);
            }
            write_reg(s,rd,v);
        } else if(k==2u || k==3u || k==4u || k==7u) {
            n=b&255u;c=s.flags&2u;v=a;
            if(n!=0u) {
                if(k==2u) { // LSL
                    if(n<32u){c=((a>>(32u-n))&1u)<<1;v=a<<n;}
                    else {c=n==32u?(a&1u)<<1:0u;v=0u;}
                } else if(k==3u) { // LSR
                    if(n<32u){c=((a>>(n-1u))&1u)<<1;v=a>>n;}
                    else {c=n==32u?(a>>31)<<1:0u;v=0u;}
                } else if(k==4u) { // ASR
                    if(n<32u){
                        c=((a>>(n-1u))&1u)<<1;v=a>>n;
                        if((a&0x80000000u)!=0u)v|=0xffffffffu<<(32u-n);
                    } else {c=(a>>31)<<1;v=c!=0u?0xffffffffu:0u;}
                } else { // ROR; nonzero multiples of 32 update carry
                    n&=31u;
                    if(n!=0u)v=(a>>n)|(a<<(32u-n));
                    c=(v>>31)<<1;
                }
            }
            write_reg(s,rd,v);s.flags=nz(v)|c|(s.flags&1u);
        } else {
            if (k == 0u || k == 8u) v = a & b;
            else if (k == 1u) v = a ^ b;
            else if (k == 12u) v = a | b;
            else if (k == 13u) v = a*b; // low 32-bit product; preserve C/V (mGBA)
            else if (k == 14u) v = a & ~b;
            else v = ~b;
            s.flags = nz(v) | (s.flags & 3u);
            if (k != 8u) write_reg(s,rd,v);
        }
    }
    s.steps += 1u;
}


// Thumb conditional branch truth table, using NZCV in bits 3..0.
FN bool branch_condition(uint condition, uint flags) {
    bool n=(flags&8u)!=0u, z=(flags&4u)!=0u, c=(flags&2u)!=0u, v=(flags&1u)!=0u;
    switch(condition) {
        case 0u: return z; case 1u: return !z;
        case 2u: return c; case 3u: return !c;
        case 4u: return n; case 5u: return !n;
        case 6u: return v; case 7u: return !v;
        case 8u: return c && !z; case 9u: return !c || z;
        case 10u: return n==v; case 11u: return n!=v;
        case 12u: return !z && n==v; case 13u: return z || n!=v;
        default: return false;
    }
}
FN void branch_step(INOUT State REF s, uint op, uint words) {
    if(s.fault!=0u)return;
    uint pc=s.reserved;
    if(pc>=words) {s.fault=0xfffffffeu;return;}
    uint next=pc+1u;
    if(op<=0xffffu && ((op&0xf800u)==0xe000u ||
       ((op&0xf000u)==0xd000u && ((op>>8)&15u)<14u))) {
        bool unconditional=(op&0xf800u)==0xe000u;
        if(unconditional || branch_condition((op>>8)&15u,s.flags)) {
            uint mask=unconditional?0x7ffu:0xffu;
            uint sign=unconditional?0x400u:0x80u;
            uint offset=op&mask;
            // Sign extend in unsigned arithmetic. PC+2 halfwords is the
            // architectural Thumb PC+4 byte base. Wrapped negative targets fail.
            next=pc+2u+((offset^sign)-sign);
        }
        if(next>=words) {s.fault=0xfffffffeu;return;}
        s.steps+=1u;
    } else {
        step(s,op);
        if(s.fault!=0u)return;
    }
    s.reserved=next;
}


// A3 deliberately bounded scratch RAM: 256 bytes mapped at EWRAM base.
// These are real Thumb immediate load/store encodings, but not a GBA bus.
// Aligned accesses only; reject out-of-range/unaligned instead of guessing
// ARM7 rotation, mirroring, or MMIO behavior.
FN bool memory_opcode(uint op) {
    return op<=0xffffu && ((op&0xe000u)==0x6000u || (op&0xf000u)==0x8000u);
}
struct MemoryAccess {
    uint wordIndex;
    uint shift;
    uint mask;
    uint rd;
    uint load;
    uint valid;
    uint rotate; // mapped RAM unaligned load, 0 for scratch/aligned
};
FN MemoryAccess decode_memory(State s,uint op) {
    MemoryAccess a;
    a.wordIndex=0u;a.shift=0u;a.mask=0u;a.rd=op&7u;
    a.load=(op>>11)&1u;a.valid=0u;a.rotate=0u;
    uint size=(op&0xf000u)==0x8000u?2u:((op&0x1000u)!=0u?1u:4u);
    uint base=read_reg(s,(op>>3)&7u);
    uint imm=((op>>6)&31u)*size;
    if(base<0x02000000u || base>=0x02000100u)return a;
    uint offset=base-0x02000000u+imm;
    if(offset>256u-size || (offset&(size-1u))!=0u)return a;
    a.wordIndex=offset>>2;a.shift=(offset&3u)*8u;
    a.mask=size==4u?0xffffffffu:(size==2u?0xffffu:0xffu);
    a.valid=1u;return a;
}
FN uint apply_memory(INOUT State REF s,MemoryAccess a,uint oldWord) {
    if(a.valid==0u){s.fault=0xfffffffdu;return oldWord;}
    uint result=oldWord;
    if(a.load!=0u)write_reg(s,a.rd,(oldWord>>a.shift)&a.mask);
    else result=(oldWord&~(a.mask<<a.shift))|((read_reg(s,a.rd)&a.mask)<<a.shift);
    s.steps+=1u;s.reserved+=1u;return result;
}


// A5: mapped EWRAM and IWRAM with mirrors, separate from the A3 scratch decoder.
// A6 adds ARM7 unaligned mapped RAM value semantics; no BIOS, ROM, MMIO or timing.
FN bool workram_opcode(uint op) {
    return memory_opcode(op)||(op<=0xffffu&&(op&0xf000u)==0x5000u);
}
FN MemoryAccess decode_workram(State s,uint op) {
    MemoryAccess a;
    a.wordIndex=0u;a.shift=0u;a.mask=0u;a.rd=op&7u;a.load=0u;a.valid=0u;a.rotate=0u;
    uint size=4u, offset=0u;
    uint base=read_reg(s,(op>>3)&7u);
    if((op&0xf000u)==0x5000u) {
        uint kind=(op>>9)&7u;
        offset=read_reg(s,(op>>6)&7u);
        // STR, STRH, STRB, LDRSB, LDR, LDRH, LDRB, LDRSH
        size=(kind==0u||kind==4u)?4u:(kind==1u||kind==5u||kind==7u)?2u:1u;
        a.load=kind>=3u?1u:0u;
        if(kind==3u||kind==7u)a.load=2u; // signed load
    } else {
        size=(op&0xf000u)==0x8000u?2u:((op&0x1000u)!=0u?1u:4u);
        offset=((op>>6)&31u)*size;
        a.load=(op>>11)&1u;
    }
    uint address=base+offset; // ARM register address addition wraps at 32 bits
    uint region=address>>24;
    if(region!=2u&&region!=3u)return a;
    // ARM7 stores align down; unsigned unaligned loads rotate the aligned value.
    // LDRSH at an odd address behaves as a signed byte load.
    if(a.load==2u&&size==2u&&(address&1u)!=0u)size=1u;
    if(a.load==1u)a.rotate=(address&(size-1u))*8u;
    address&=~(size-1u);
    uint physical=region==2u?(address&0x3ffffu):0x40000u+(address&0x7fffu);
    a.wordIndex=physical>>2;a.shift=(physical&3u)*8u;
    a.mask=size==4u?0xffffffffu:(size==2u?0xffffu:0xffu);
    a.valid=1u;return a;
}
FN uint apply_workram(INOUT State REF s,MemoryAccess a,uint oldWord) {
    if(a.load==2u) {
        uint value=(oldWord>>a.shift)&a.mask;
        uint sign=(a.mask>>1)+1u;
        write_reg(s,a.rd,(value^sign)-sign);
        s.steps+=1u;s.reserved+=1u;
        return oldWord;
    }
    if(a.load==1u&&a.rotate!=0u) {
        uint value=(oldWord>>a.shift)&a.mask;
        value=(value>>a.rotate)|(value<<(32u-a.rotate));
        write_reg(s,a.rd,value);
        s.steps+=1u;s.reserved+=1u;return oldWord;
    }
    return apply_memory(s,a,oldWord);
}


// A7 separate architectural register state. Low.reserved is the instruction
// index in a bounded immutable Thumb program mapped at 0x08000000.
// PC reads have the ARM7 Thumb +4 bias; no ARM mode/pipeline timing yet.
struct ExtendedState {
    State low;
    uint r8; uint r9; uint r10; uint r11;
    uint r12; uint sp; uint lr; uint padding;
};
FN uint ext_pc(ExtendedState s) {return 0x08000000u+2u*s.low.reserved+4u;}
FN uint ext_read(ExtendedState s,uint r) {
    if(r<8u)return read_reg(s.low,r);
    switch(r){
        case 8u:return s.r8;case 9u:return s.r9;
        case 10u:return s.r10;case 11u:return s.r11;
        case 12u:return s.r12;case 13u:return s.sp;
        case 14u:return s.lr;default:return ext_pc(s);
    }
}
FN void ext_write(INOUT ExtendedState REF s,uint r,uint value) {
    if(r<8u){write_reg(s.low,r,value);return;}
    switch(r){
        case 8u:s.r8=value;break;case 9u:s.r9=value;break;
        case 10u:s.r10=value;break;case 11u:s.r11=value;break;
        case 12u:s.r12=value;break;case 13u:s.sp=value;break;
        case 14u:s.lr=value;break;
        default:break; // PC writes must use the checked target path
    }
}
FN bool ext_target(uint address,uint words) {
    address&=~1u;
    return address>=0x08000000u && ((address-0x08000000u)>>1)<words;
}
FN bool ext_jump(INOUT ExtendedState REF s,uint target,uint words) {
    if(!ext_target(target,words)){s.low.fault=0xfffffffeu;return false;}
    s.low.reserved=((target&~1u)-0x08000000u)>>1;
    s.low.steps+=1u;return true;
}
FN void extended_step(INOUT ExtendedState REF s,uint op,uint words) {
    if(s.low.fault!=0u)return;
    if(s.low.reserved>=words){s.low.fault=0xfffffffeu;return;}
    if(op>0xffffu){s.low.fault=0xffffffffu;return;}
    uint pc=ext_pc(s);
    if((op&0xfc00u)==0x4400u) {
        uint kind=(op>>8)&3u,rd=(op&7u)|((op>>4)&8u),rs=(op>>3)&15u;
        uint b=ext_read(s,rs),a=ext_read(s,rd);
        if(kind==3u) {
            // ARMv4T BX only. Even targets require ARM mode, which is not implemented.
            if((op&0x0087u)!=0u){s.low.fault=op+1u;return;}
            if((b&1u)==0u){s.low.fault=0xfffffffcu;return;}
            ext_jump(s,b,words);return;
        }
        // Exclude the reserved low/low ADD and CMP forms; MOV low/low is supported.
        if(kind!=2u&&rd<8u&&rs<8u){s.low.fault=op+1u;return;}
        if(kind==1u)s.low.flags=sub_flags(a,b,a-b);
        else {
            uint v=kind==0u?a+b:b;
            if(rd==15u){ext_jump(s,v,words);return;}
            ext_write(s,rd,v);
        }
    } else if((op&0xf000u)==0xa000u) {
        uint base=(op&0x0800u)!=0u?s.sp:(pc&~3u);
        write_reg(s.low,(op>>8)&7u,base+((op&255u)<<2));
    } else if((op&0xff00u)==0xb000u) {
        uint delta=(op&127u)<<2;
        s.sp=(op&128u)!=0u?s.sp-delta:s.sp+delta;
    } else if((op&0xf800u)==0xf000u) {
        uint imm=op&0x7ffu;
        s.lr=pc+(((imm^0x400u)-0x400u)<<12);
    } else if((op&0xf800u)==0xf800u) {
        uint target=s.lr+((op&0x7ffu)<<1);
        if(ext_jump(s,target,words))s.lr=(pc-2u)|1u;
        return;
    } else {
        branch_step(s.low,op,words);return;
    }
    s.low.steps+=1u;s.low.reserved+=1u;
}
FN bool extended_memory_opcode(uint op) {
    return workram_opcode(op)||(op<=0xffffu&&(op&0xf000u)==0x9000u);
}
FN MemoryAccess decode_extended_memory(ExtendedState s,uint op) {
    if((op&0xf000u)==0x9000u) {
        // Convert SP-relative word transfer into an equivalent mapped address
        // decode without changing any of the architectural registers.
        State temp=s.low;
        temp.r[1]=s.sp+((op&255u)<<2);
        uint equivalent=0x6008u|((op&0x0800u))|((op>>8)&7u);
        return decode_workram(temp,equivalent);
    }
    return decode_workram(s.low,op);
}


// A8 block transfers. Only aligned, nonempty lists wholly within one work-RAM
// region. Reject STM base overlap until ARM7 writeback quirks are modeled.
struct BlockTransfer {
    uint mask; uint baseReg; uint load; uint startAddress;
    uint nextBase; uint count; uint valid;
};
FN bool block_opcode(uint op) {
    return op<=0xffffu&&((op&0xf000u)==0xc000u||(op&0xf600u)==0xb400u);
}
FN BlockTransfer decode_block(ExtendedState s,uint op) {
    BlockTransfer b;
    b.mask=op&255u;b.load=(op>>11)&1u;b.count=0u;b.valid=0u;
    bool stack=(op&0xf000u)==0xb000u;
    b.baseReg=stack?13u:(op>>8)&7u;
    if(stack&&(op&256u)!=0u)b.mask|=1u<<(b.load!=0u?15u:14u);
    uint base=ext_read(s,b.baseReg);
    for(uint r=0u;r<16u;++r)if((b.mask&(1u<<r))!=0u)b.count+=1u;
    uint bytes=b.count*4u;
    b.startAddress=stack&&b.load==0u?base-bytes:base;
    b.nextBase=stack&&b.load==0u?base-bytes:base+bytes;
    if(b.count==0u||(base&3u)!=0u)return b;
    if(!stack&&b.load==0u&&(b.mask&(1u<<b.baseReg))!=0u)return b;
    uint region=b.startAddress>>24;
    uint last=b.startAddress+bytes-1u;
    if((region!=2u&&region!=3u)||last<b.startAddress||(last>>24)!=region)return b;
    b.valid=1u;return b;
}
FN uint block_index(uint address) {
    return (address>>24)==2u?(address&0x3ffffu)>>2:65536u+((address&0x7fffu)>>2);
}
FN void finish_block(INOUT ExtendedState REF s,BlockTransfer b,uint target,uint words) {
    if(b.load==0u||(b.mask&(1u<<b.baseReg))==0u)ext_write(s,b.baseReg,b.nextBase);
    if((b.mask&0x8000u)!=0u){ext_jump(s,target,words);return;}
    s.low.steps+=1u;s.low.reserved+=1u;
}
FN bool literal_opcode(uint op){return op<=0xffffu&&(op&0xf800u)==0x4800u;}
FN uint literal_index(ExtendedState s,uint op){
    return (((ext_pc(s)&~3u)-0x08000000u)+((op&255u)<<2))>>1;
}
FN void apply_literal(INOUT ExtendedState REF s,uint op,uint lo,uint hi){
    write_reg(s.low,(op>>8)&7u,(lo&0xffffu)|((hi&0xffffu)<<16));
    s.low.steps+=1u;s.low.reserved+=1u;
}
