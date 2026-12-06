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
