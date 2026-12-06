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
// High-bit execution limit tags the mixed mapped-code mode only.
FN bool ram_code_region(uint address){
    uint region=address>>24;return region==2u||region==3u;
}
// Bit 30 is an explicit opt-in for a separate 16 KiB immutable BIOS image.
// It is never interpreted as extra cartridge capacity.
FN bool bios_code_region(uint address){return address<0x4000u;}
FN uint mapped_rom_bytes(uint limit,uint scale){
    return ((limit&0x3fffffffu)*scale)|(limit&0x40000000u);
}
FN bool mapped_code_target(uint address,uint bytes,uint romBytes){
    if((address&(bytes-1u))!=0u)return false;
    if(ram_code_region(address))return true;
    if(bios_code_region(address))return (romBytes&0x40000000u)!=0u&&address<=0x4000u-bytes;
    romBytes&=0x3fffffffu;
    return address>=0x08000000u&&address-0x08000000u<romBytes&&
        romBytes-(address-0x08000000u)>=bytes;
}
FN uint mapped_half_index(uint address){return (address-0x08000000u)>>1;}
FN uint mapped_half_address(uint index){return 0x08000000u+2u*index;}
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
        if((words&0x80000000u)!=0u){
            if(!mapped_code_target(mapped_half_address(next),2u,mapped_rom_bytes(words,2u))){
                s.fault=0xfffffffeu;return;
            }
            next&=0x7fffffffu;
        } else if(next>=words) {s.fault=0xfffffffeu;return;}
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
// B4: bounded immutable cartridge data reads. The shared image uses one
// uint per halfword. Exclude EEPROM/e-reader region and GPIO header words.
// No cartridge writes or out-of-image/open-bus reads.
// B9 optional graphics data memory: 1 KiB palette + 1 KiB OAM per lane.
FN bool graphics_data_region(uint address){
    return (address>>24)==5u||(address>>24)==7u;
}
FN uint graphics_word_index(uint address){
    return 73728u+((address>>24)==7u?256u:0u)+((address&1023u)>>2);
}
FN uint mixed_data_index(uint address){
    if(graphics_data_region(address))return graphics_word_index(address);
    return (address>>24)==2u?(address&0x3ffffu)>>2:65536u+((address&0x7fffu)>>2);
}
FN bool rom_data_region(uint address){uint region=address>>24;return region>=8u&&region<=12u;}
FN uint rom_data_word(uint address,uint halfwords){
    halfwords&=0x1fffffffu;
    if(!rom_data_region(address))return 0xffffffffu;
    uint offset=address&0x01fffffcu;
    if(offset==0xc4u||offset==0xc8u)return 0xffffffffu;
    uint index=offset>>1;
    if(index>=halfwords||halfwords-index<2u)return 0xffffffffu;
    return index>>1;
}
FN uint rom_join_word(uint lo,uint hi){return (lo&65535u)|((hi&65535u)<<16);}
FN MemoryAccess decode_workram_bus(State s,uint op,uint romHalfwords,INOUT uint REF busAddress) {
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
    busAddress=address;
    uint region=address>>24;
    uint romWord=rom_data_word(address,romHalfwords);
    bool cartridge=a.load!=0u&&romWord!=0xffffffffu;
    bool bios=a.load!=0u&&(romHalfwords&0x40000000u)!=0u&&bios_code_region(address);
    bool graphics=(romHalfwords&0x20000000u)!=0u&&graphics_data_region(address)&&size>=2u;
    // Byte writes and signed-byte behavior are not modeled for graphics RAM.
    if(graphics&&a.load==2u&&(address&1u)!=0u)graphics=false;
    if(region!=2u&&region!=3u&&!cartridge&&!bios&&!graphics)return a;
    // ARM7 stores align down; unsigned unaligned loads rotate the aligned value.
    // LDRSH at an odd address behaves as a signed byte load.
    if(a.load==2u&&size==2u&&(address&1u)!=0u)size=1u;
    if(a.load==1u)a.rotate=(address&(size-1u))*8u;
    address&=~(size-1u);
    uint physical=graphics?(graphics_word_index(address)*4u+(address&3u)):bios?address:cartridge?(address&0x01ffffffu):region==2u?(address&0x3ffffu):0x40000u+(address&0x7fffu);
    a.wordIndex=physical>>2;a.shift=(physical&3u)*8u;
    a.mask=size==4u?0xffffffffu:(size==2u?0xffffu:0xffu);
    a.valid=1u;return a;
}
FN MemoryAccess decode_workram(State s,uint op){
    uint address=0xffffffffu;return decode_workram_bus(s,op,0u,address);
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
    if((words&0x80000000u)!=0u)return mapped_code_target(address,2u,mapped_rom_bytes(words,2u));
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
FN MemoryAccess decode_extended_bus(ExtendedState s,uint op,uint romHalfwords,INOUT uint REF busAddress) {
    if((op&0xf000u)==0x9000u) {
        // Convert SP-relative word transfer into an equivalent mapped address
        // decode without changing any of the architectural registers.
        State temp=s.low;
        temp.r[1]=s.sp+((op&255u)<<2);
        uint equivalent=0x6008u|((op&0x0800u))|((op>>8)&7u);
        return decode_workram_bus(temp,equivalent,romHalfwords,busAddress);
    }
    return decode_workram_bus(s.low,op,romHalfwords,busAddress);
}
FN MemoryAccess decode_extended_memory(ExtendedState s,uint op){
    uint address=0xffffffffu;return decode_extended_bus(s,op,0u,address);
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


// A9 ARM-mode prototype: same extended register storage, separate word-index PC.
FN uint arm_pc(ExtendedState s){return 0x08000008u+4u*s.low.reserved;}
FN uint arm_reg(ExtendedState s,uint r){return r==15u?arm_pc(s):ext_read(s,r);}
FN bool arm_jump(INOUT ExtendedState REF s,uint target,uint words){
    target&=~3u;
    if((words&0x80000000u)!=0u?
        !mapped_code_target(target,4u,mapped_rom_bytes(words,4u)):
        (target<0x08000000u||((target-0x08000000u)>>2)>=words)){
        s.low.fault=0xfffffffeu;return false;
    }
    s.low.reserved=(target-0x08000000u)>>2;s.low.steps+=1u;return true;
}
struct ArmShift {uint value;uint carry;};
FN ArmShift arm_shift(uint value,uint kind,uint n,uint carry,bool reg){
    ArmShift a;a.value=value;a.carry=carry;
    if(n==0u&&reg)return a;
    if(kind==0u){
        if(n==0u)return a;
        if(n<32u){a.carry=(value>>(32u-n))&1u;a.value=value<<n;}
        else {a.carry=n==32u?value&1u:0u;a.value=0u;}
    } else if(kind==1u){
        if(n==0u)n=32u;
        if(n<32u){a.carry=(value>>(n-1u))&1u;a.value=value>>n;}
        else {a.carry=n==32u?value>>31:0u;a.value=0u;}
    } else if(kind==2u){
        if(n==0u)n=32u;
        if(n<32u){
            a.carry=(value>>(n-1u))&1u;a.value=value>>n;
            if((value>>31)!=0u)a.value|=0xffffffffu<<(32u-n);
        } else {a.carry=value>>31;a.value=0u-a.carry;}
    } else {
        if(n==0u){a.carry=value&1u;a.value=(value>>1)|(carry<<31);}
        else {n&=31u;if(n!=0u)a.value=(value>>n)|(value<<(32u-n));a.carry=a.value>>31;}
    }
    return a;
}
FN bool arm_dp_opcode(uint op){
    if((op&0x0c000000u)!=0u)return false;
    uint k=(op>>21)&15u;
    if(k>=8u&&k<=11u&&(op&0x00100000u)==0u)return false;
    if((op&0x02000000u)==0u&&(op&0x90u)==0x90u)return false;
    // Do not accept ARMv5 or miscellaneous encodings through the DP decoder.
    if(k>=8u&&k<=11u&&((op>>12)&15u)!=0u)return false;
    if((k==13u||k==15u)&&((op>>16)&15u)!=0u)return false;
    return true;
}
FN void arm_step(INOUT ExtendedState REF s,uint op,uint words){
    if(s.low.fault!=0u)return;
    if(s.low.reserved>=words){s.low.fault=0xfffffffeu;return;}
    uint cond=op>>28;
    if(cond==15u){s.low.fault=0xfffffffbu;return;}
    if(cond!=14u&&!branch_condition(cond,s.low.flags)){
        s.low.reserved+=1u;s.low.steps+=1u;return;
    }
    if((op&0x0e000000u)==0x0a000000u){
        uint imm=op&0x00ffffffu;
        uint target=arm_pc(s)+(((imm^0x00800000u)-0x00800000u)<<2);
        uint link=arm_pc(s)-4u;
        if(arm_jump(s,target,words)&&(op&0x01000000u)!=0u)s.lr=link;
        return;
    }
    if((op&0x0ffffff0u)==0x012fff10u){
        uint target=arm_reg(s,op&15u);
        if((target&1u)!=0u){s.low.fault=0xfffffffcu;return;}
        arm_jump(s,target,words);return;
    }
    if(!arm_dp_opcode(op)){s.low.fault=0xfffffffbu;return;}
    uint kind=(op>>21)&15u,rn=(op>>16)&15u,rd=(op>>12)&15u;
    bool setFlags=(op&0x00100000u)!=0u;
    bool test=kind>=8u&&kind<=11u;
    if(rd==15u&&setFlags&&!test){s.low.fault=0xfffffffbu;return;} // SPSR restore unavailable
    uint a=arm_reg(s,rn),carry=(s.low.flags>>1)&1u;
    ArmShift sh;
    if((op&0x02000000u)!=0u){
        uint n=((op>>8)&15u)*2u;
        sh.value=op&255u;sh.carry=carry;
        if(n!=0u){sh.value=(sh.value>>n)|(sh.value<<(32u-n));sh.carry=sh.value>>31;}
    } else {
        bool reg=(op&16u)!=0u;
        uint rm=op&15u,rs=(op>>8)&15u;
        if(reg&&(rm==15u||rs==15u||rn==15u)){s.low.fault=0xfffffffbu;return;}
        uint n=reg?(arm_reg(s,rs)&255u):((op>>7)&31u);
        sh=arm_shift(arm_reg(s,rm),(op>>5)&3u,n,carry,reg);
    }
    uint b=sh.value,v=0u,f=0u;
    bool arithmetic=false;
    if(kind==0u||kind==8u)v=a&b;
    else if(kind==1u||kind==9u)v=a^b;
    else if(kind==2u||kind==10u){v=a-b;f=sub_flags(a,b,v);arithmetic=true;}
    else if(kind==3u){v=b-a;f=sub_flags(b,a,v);arithmetic=true;}
    else if(kind==4u||kind==11u){v=a+b;f=add_flags(a,b,v);arithmetic=true;}
    else if(kind==5u){
        uint partial=a+b;v=partial+carry;
        f=nz(v)|((partial<a||v<partial)?2u:0u)|((~(a^b)&(a^v))>>31);arithmetic=true;
    } else if(kind==6u||kind==7u){
        uint lhs=kind==6u?a:b,rhs=kind==6u?b:a,borrow=1u-carry;
        v=lhs-rhs-borrow;
        f=nz(v)|((lhs>rhs||(lhs==rhs&&borrow==0u))?2u:0u)|(((lhs^rhs)&(lhs^v))>>31);arithmetic=true;
    } else if(kind==12u)v=a|b;
    else if(kind==13u)v=b;
    else if(kind==14u)v=a&~b;
    else v=~b;
    if(!test&&rd==15u){arm_jump(s,v,words);return;}
    if(!test)ext_write(s,rd,v);
    if(setFlags||test)s.low.flags=arithmetic?f:nz(v)|(sh.carry<<1)|(s.low.flags&1u);
    s.low.reserved+=1u;s.low.steps+=1u;
}


// A10 ARM work-RAM accesses and multiply. Kept separate from A9 arithmetic
// benchmark so adding memory decoding does not alter that workload.
FN bool arm_executes(ExtendedState s,uint op){
    uint cond=op>>28;
    return cond==14u||(cond<14u&&branch_condition(cond,s.low.flags));
}
FN bool arm_mul_opcode(uint op){
    return (op&0x0fc000f0u)==0x00000090u||(op&0x0f8000f0u)==0x00800090u;
}
FN void arm_multiply(INOUT ExtendedState REF s,uint op){
    uint hi=(op>>16)&15u,lo=(op>>12)&15u,rs=(op>>8)&15u,rm=op&15u;
    bool wide=(op&0x00800000u)!=0u,acc=(op&0x00200000u)!=0u;
    bool set=(op&0x00100000u)!=0u;
    // Reject architecturally unpredictable register combinations.
    if(hi==15u||rs==15u||rm==15u||hi==rm||
        (wide&&(lo==15u||lo==hi||lo==rm))||
        (!wide&&((acc&&lo==15u)||(!acc&&lo!=0u)))){
        s.low.fault=0xfffffffbu;return;
    }
    uint a=arm_reg(s,rm),b=arm_reg(s,rs);
    uint low=a*b,high=0u;
    if(wide){
        // Exact 32x32 -> 64 using 16-bit partial products; SM5 has no uint64.
        uint a0=a&65535u,a1=a>>16,b0=b&65535u,b1=b>>16;
        uint p0=a0*b0,p1=a1*b0,p2=a0*b1;
        uint middle=(p0>>16)+(p1&65535u)+(p2&65535u);
        high=a1*b1+(p1>>16)+(p2>>16)+(middle>>16);
        if((op&0x00400000u)!=0u){
            if((a>>31)!=0u)high-=b;
            if((b>>31)!=0u)high-=a;
        }
        if(acc){
            uint old=low;low+=arm_reg(s,lo);
            high+=arm_reg(s,hi)+(low<old?1u:0u);
        }
        ext_write(s,lo,low);ext_write(s,hi,high);
        if(set)s.low.flags=((high>>31)<<3)|((high|low)==0u?4u:0u)|(s.low.flags&3u);
    } else {
        if(acc)low+=arm_reg(s,lo);
        ext_write(s,hi,low);
        // ARM7 short-multiply C is architecturally undefined; preserve incoming C.
        if(set)s.low.flags=nz(low)|(s.low.flags&3u);
    }
    s.low.steps+=1u;s.low.reserved+=1u;
}
struct ArmTransfer {
    uint rd;uint rn;uint load;uint writeback;
    uint nextBase;uint index;uint shift;uint mask;uint rotate;uint valid;
};
FN bool arm_transfer_opcode(uint op){
    return (op&0x0c000000u)==0x04000000u||
        ((op&0x0e000090u)==0x00000090u&&(op&0x60u)!=0u);
}
FN ArmTransfer arm_decode_bus(ExtendedState s,uint op,uint romHalfwords,INOUT uint REF busAddress){
    ArmTransfer t;
    t.rd=(op>>12)&15u;t.rn=(op>>16)&15u;t.load=(op>>20)&1u;
    t.writeback=0u;t.nextBase=0u;t.index=0u;t.shift=0u;t.mask=0u;t.rotate=0u;t.valid=0u;
    bool pre=(op&0x01000000u)!=0u,up=(op&0x00800000u)!=0u,wb=(op&0x00200000u)!=0u;
    t.writeback=(!pre||wb)?1u:0u;
    if((t.rn==15u&&(romHalfwords==0u||t.writeback!=0u||t.load==0u))||t.rd==15u||
        (!pre&&wb)||(t.load!=0u&&t.writeback!=0u&&t.rn==t.rd))return t;
    uint size=4u,offset=0u;
    if((op&0x0c000000u)==0x04000000u){
        size=(op&0x00400000u)!=0u?1u:4u;
        if((op&0x02000000u)!=0u){
            uint rm=op&15u;
            if((op&16u)!=0u||rm==15u)return t;
            ArmShift sh=arm_shift(arm_reg(s,rm),(op>>5)&3u,(op>>7)&31u,(s.low.flags>>1)&1u,false);
            offset=sh.value;
        } else offset=op&4095u;
    } else {
        uint kind=(op>>5)&3u;
        if(kind==0u||(t.load==0u&&kind!=1u))return t;
        size=kind==2u?1u:2u;
        if(kind!=1u)t.load=2u;
        if((op&0x00400000u)!=0u)offset=((op>>4)&240u)|(op&15u);
        else {
            if((op&0xf00u)!=0u||(op&15u)==15u)return t;
            offset=arm_reg(s,op&15u);
        }
    }
    uint base=arm_reg(s,t.rn);
    t.nextBase=up?base+offset:base-offset;
    uint address=pre?t.nextBase:base;
    busAddress=address;
    uint region=address>>24,romWord=rom_data_word(address,romHalfwords);
    bool cartridge=t.load!=0u&&romWord!=0xffffffffu;
    bool bios=t.load!=0u&&(romHalfwords&0x40000000u)!=0u&&bios_code_region(address);
    bool graphics=(romHalfwords&0x20000000u)!=0u&&graphics_data_region(address)&&size>=2u;
    if(graphics&&t.load==2u&&(address&1u)!=0u)graphics=false;
    if(region!=2u&&region!=3u&&!cartridge&&!bios&&!graphics)return t;
    if(t.load==2u&&size==2u&&(address&1u)!=0u)size=1u;
    if(t.load==1u)t.rotate=(address&(size-1u))*8u;
    address&=~(size-1u);
    t.index=graphics?graphics_word_index(address):bios?(address>>2):cartridge?romWord:block_index(address);t.shift=(address&3u)*8u;
    t.mask=size==4u?0xffffffffu:size==2u?65535u:255u;
    t.valid=1u;return t;
}
FN ArmTransfer arm_decode_transfer(ExtendedState s,uint op){
    uint address=0xffffffffu;return arm_decode_bus(s,op,0u,address);
}
FN uint arm_apply_transfer(INOUT ExtendedState REF s,ArmTransfer t,uint oldWord){
    uint result=oldWord;
    if(t.load!=0u){
        uint value=(oldWord>>t.shift)&t.mask;
        if(t.load==2u){uint sign=(t.mask>>1)+1u;value=(value^sign)-sign;}
        else if(t.rotate!=0u)value=(value>>t.rotate)|(value<<(32u-t.rotate));
        ext_write(s,t.rd,value);
    } else result=(oldWord&~(t.mask<<t.shift))|((arm_reg(s,t.rd)&t.mask)<<t.shift);
    if(t.writeback!=0u)ext_write(s,t.rn,t.nextBase);
    s.low.steps+=1u;s.low.reserved+=1u;
    return result;
}


// A11: mixed-mode bounded program uses halfword PC indices in both modes;
// padding is repurposed as 0=Thumb, 1=ARM only in this execution path.
// Convert to the legacy ARM word index locally, never across dispatches.
FN bool mixed_bx_target(INOUT ExtendedState REF s,uint target,uint halfwords){
    uint mode=(target&1u)!=0u?0u:1u;
    uint address=target& (mode==1u?~3u:~1u);
    uint index=(address-0x08000000u)>>1;
    if((halfwords&0x80000000u)!=0u?
       !mapped_code_target(address,mode==1u?4u:2u,mapped_rom_bytes(halfwords,2u)):
       (address<0x08000000u||index>=halfwords||(mode==1u&&halfwords-index<2u))){
        s.low.fault=0xfffffffeu;return false;
    }
    s.padding=mode;s.low.reserved=index;s.low.steps+=1u;return true;
}
FN bool arm_block_opcode(uint op){return (op&0x0e000000u)==0x08000000u;}
struct ArmBlock {
    uint mask;uint rn;uint load;uint wb;uint startAddress;uint nextBase;uint count;uint valid;
};
FN ArmBlock decode_arm_block(ExtendedState s,uint op){
    ArmBlock b;
    b.mask=op&65535u;b.rn=(op>>16)&15u;b.load=(op>>20)&1u;b.wb=(op>>21)&1u;
    b.count=0u;b.valid=0u;b.startAddress=0u;b.nextBase=0u;
    if(b.rn==15u||b.mask==0u||(b.mask&0x8000u)!=0u||(op&0x00400000u)!=0u||
       (b.wb!=0u&&(b.mask&(1u<<b.rn))!=0u))return b;
    for(uint r=0u;r<15u;++r)if((b.mask&(1u<<r))!=0u)b.count+=1u;
    uint base=arm_reg(s,b.rn),bytes=b.count*4u;
    bool up=(op&0x00800000u)!=0u,pre=(op&0x01000000u)!=0u;
    b.startAddress=up?base+(pre?4u:0u):base-bytes+(pre?0u:4u);
    b.nextBase=up?base+bytes:base-bytes;
    uint region=b.startAddress>>24,last=b.startAddress+bytes-1u;
    if((base&3u)!=0u||(region!=2u&&region!=3u)||last<b.startAddress||(last>>24)!=region)return b;
    b.valid=1u;return b;
}
FN void finish_arm_block(INOUT ExtendedState REF s,ArmBlock b){
    if(b.wb!=0u)ext_write(s,b.rn,b.nextBase);
    s.low.steps+=1u;s.low.reserved+=1u;
}

// B7: ordinary ARM block transfers with immutable bus reads and non-S PC
// transfers. All ranges/targets preflighted before any register or RAM change.
FN uint arm_block_bus_kind(uint address,uint dataLimit){
    if(ram_code_region(address))return 1u;
    if(graphics_data_region(address)&&(dataLimit&0x20000000u)!=0u)return 4u;
    if(bios_code_region(address)&&(dataLimit&0x40000000u)!=0u)return 2u;
    if(rom_data_word(address,dataLimit)!=0xffffffffu)return 3u;
    return 0u;
}
FN ArmBlock decode_arm_block_bus(ExtendedState s,uint op,uint dataLimit){
    ArmBlock b;
    b.mask=op&65535u;b.rn=(op>>16)&15u;b.load=(op>>20)&1u;b.wb=(op>>21)&1u;
    b.count=0u;b.valid=0u;b.startAddress=0u;b.nextBase=0u;
    if(b.rn==15u||b.mask==0u||(op&0x00400000u)!=0u)return b;
    if(b.wb!=0u&&(b.mask&(1u<<b.rn))!=0u){
        if(b.load!=0u)b.wb=0u; // native LDM suppresses writeback with base in list
        else if((b.mask&((1u<<b.rn)-1u))!=0u)return b; // ambiguous STM base overlap
    }
    for(uint r=0u;r<16u;++r)if((b.mask&(1u<<r))!=0u)b.count+=1u;
    uint base=arm_reg(s,b.rn),bytes=b.count*4u;
    bool up=(op&0x00800000u)!=0u,pre=(op&0x01000000u)!=0u;
    b.startAddress=up?base+(pre?4u:0u):base-bytes+(pre?0u:4u);
    b.nextBase=up?base+bytes:base-bytes;
    if((base&3u)!=0u){
        if(!ram_code_region(b.startAddress))return b;
        b.startAddress&=~3u;
    }
    uint last=b.startAddress+bytes-1u;
    if(last<b.startAddress||(last>>24)!=(b.startAddress>>24))return b;
    uint kind=arm_block_bus_kind(b.startAddress,dataLimit);
    if(kind==0u||(b.load==0u&&kind!=1u&&kind!=4u))return b;
    for(uint i=0u;i<b.count;++i)
        if(arm_block_bus_kind(b.startAddress+4u*i,dataLimit)!=kind)return b;
    b.valid=1u;return b;
}
FN bool arm_block_pc_target(uint target,uint armLimit){
    // ARMv4T LDM without S stays ARM; exclude halfword-misaligned targets.
    return (target&2u)==0u&&mapped_code_target(target&~3u,4u,mapped_rom_bytes(armLimit,4u));
}
FN uint arm_block_store_value(ExtendedState s,uint r){
    return r==15u?arm_pc(s)+4u:arm_reg(s,r);
}
FN void finish_arm_block_bus(INOUT ExtendedState REF s,ArmBlock b,uint target,uint armLimit){
    if(b.wb!=0u)ext_write(s,b.rn,b.nextBase);
    if(b.load!=0u&&(b.mask&0x8000u)!=0u){arm_jump(s,target,armLimit);return;}
    s.low.steps+=1u;s.low.reserved+=1u;
}
// Timer arithmetic between native event boundaries; not an event scheduler.
// now and last are wrapping CPU cycle counters, prescaleShift is 0/6/8/10.
// Caller must establish that elapsed cycles are nonnegative and no event
// (including cascades, writes, IRQs or overflow callbacks) is being skipped.
FN uint timer_counter_at(uint counter,uint reload,uint last,uint now,uint prescaleShift){
    uint tickMask=(1u<<prescaleShift)-1u;
    uint ticks=((now&~tickMask)-last)>>prescaleShift;
    uint value=(counter&65535u)+ticks;
    if(value>=65536u)value=(reload&65535u)+(value-65536u)%(65536u-(reload&65535u));
    return value;
}

// B8 independent fixed-configuration hardware-clock kernel. This uses the
// ExtendedState storage ABI only; it is NOT an architectural register file.
// r0=video phase in 1232*228-cycle frame, r1=elapsed cycles per advance,
// r2..5=packed reload:counter, r6..9=packed divider phase:control,
// r10..13=cumulative overflows, r14=completed frames, flags=timer IRQ bits,
// reserved=elapsed cycle total modulo 2^32. No CPU/MMIO writes or DMA events.
FN uint clock_divisor(uint control){
    uint k=control&3u;
    return k==0u?1u:k==1u?64u:k==2u?256u:1024u;
}
FN void clock_advance(INOUT ExtendedState REF s){
    if(s.low.fault!=0u)return;
    uint elapsed=ext_read(s,1u),video=ext_read(s,0u);
    if(elapsed>1048576u||video>=280896u){s.low.fault=0xfffffffdu;return;}
    // Validate all lanes' configuration before touching any field.
    for(uint t=0u;t<4u;++t){
        uint config=ext_read(s,6u+t),control=config&65535u,phase=config>>16;
        bool cascade=(control&4u)!=0u;
        if((control&~0xc7u)!=0u||(t==0u&&cascade)||
            phase>=clock_divisor(control)||((cascade||(control&128u)==0u)&&phase!=0u)){
            s.low.fault=0xfffffffdu;return;
        }
    }
    uint total=video+elapsed;
    ext_write(s,0u,total%280896u);
    ext_write(s,14u,ext_read(s,14u)+total/280896u);
    uint preceding=0u;
    for(uint t=0u;t<4u;++t){
        uint config=ext_read(s,6u+t),control=config&65535u,phase=config>>16;
        uint packed=ext_read(s,2u+t),counter=packed&65535u,reload=packed>>16;
        uint ticks=0u,overflows=0u;
        if((control&128u)!=0u){
            if((control&4u)!=0u)ticks=preceding;
            else{
                uint divisor=clock_divisor(control),sum=phase+elapsed;
                ticks=sum/divisor;phase=sum%divisor;
            }
            uint value=counter+ticks;
            if(value>=65536u){
                uint period=65536u-reload,remainder=value-65536u;
                overflows=1u+remainder/period;
                value=reload+remainder%period;
            }
            counter=value;
        }
        ext_write(s,2u+t,(reload<<16)|counter);
        ext_write(s,6u+t,(phase<<16)|control);
        ext_write(s,10u+t,ext_read(s,10u+t)+overflows);
        if(overflows!=0u&&(control&64u)!=0u)s.low.flags|=1u<<t;
        preceding=overflows;
    }
    s.low.reserved+=elapsed;s.low.steps+=1u;
}

// B10 bounded register/control timing. Wait counts exclude the base bus cycle.
// No memory transfers, multiplication, exceptions or hardware events here.
// Return 0xffffffff for unsupported timing; bit 8 indicates pipeline refill.
FN uint register_cycle_shape(ExtendedState s,uint op){
    if(s.padding==1u){
        if((op>>28)==15u)return 0xffffffffu;
        if(!arm_executes(s,op))return 0u;
        if((op&0x0ffffff0u)==0x012fff10u||
            (op&0x0e000000u)==0x0a000000u)return 256u;
        if(!arm_dp_opcode(op)||arm_mul_opcode(op)||arm_transfer_opcode(op))return 0xffffffffu;
        uint kind=(op>>21)&15u,rd=(op>>12)&15u;
        bool test=kind>=8u&&kind<=11u;
        if(rd==15u&&!test&&(op&0x00100000u)!=0u)return 0xffffffffu;
        uint internal=((op&0x02000010u)==16u)?1u:0u;
        return internal|((rd==15u&&!test)?256u:0u);
    }
    if(s.padding!=0u||op>65535u)return 0xffffffffu;
    if((op&0xff87u)==0x4700u)return 256u;
    if((op&0xfc00u)==0x4400u){
        uint kind=(op>>8)&3u,rd=(op&7u)|((op>>4)&8u);
        if(kind==3u)return 0xffffffffu;
        return ((kind==0u||kind==2u)&&rd==15u)?256u:0u;
    }
    if((op&0xfc00u)==0x4000u){
        uint kind=(op>>6)&15u;
        if(kind==13u)return 0xffffffffu;
        return (kind==2u||kind==3u||kind==4u||kind==7u)?1u:0u;
    }
    if((op&0xf800u)==0xe000u||(op&0xf800u)==0xf800u)return 256u;
    if((op&0xf000u)==0xd000u){
        uint cond=(op>>8)&15u;
        if(cond>=14u)return 0xffffffffu;
        return branch_condition(cond,s.low.flags)?256u:0u;
    }
    if(op<0x4000u||(op&0xf000u)==0xa000u||
        (op&0xff00u)==0xb000u||(op&0xf800u)==0xf000u)return 0u;
    return 0xffffffffu;
}
FN uint register_cycle_cost(uint shape,uint currentSeq,uint targetSeq,uint targetNonseq){
    return 1u+currentSeq+(shape&255u)+((shape&256u)!=0u?2u+targetSeq+targetNonseq:0u);
}
FN bool timed_register_step(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,uint op,
    uint words,uint seq16,uint nonseq16,uint seq32,uint nonseq32){
    // Fixed primary ROM only. Clock and CPU commit together on success.
    if(s.low.fault!=0u)return false;
    if(seq16>32u||nonseq16>32u||seq32>32u||nonseq32>32u||
        hw.low.fault!=0u||s.padding>1u){s.low.fault=0xfffffffdu;return false;}
    uint shape=register_cycle_shape(s,op);
    if(shape==0xffffffffu){s.low.fault=0xfffffffdu;return false;}
    ExtendedState next=s,clock=hw;
    uint seq=s.padding==1u?seq32:seq16;
    if(s.padding==1u){
        next.low.reserved>>=1;
        if(arm_executes(next,op)&&(op&0x0ffffff0u)==0x012fff10u){
            uint target=arm_reg(next,op&15u);next.low.reserved=s.low.reserved;
            mixed_bx_target(next,target,words);
        }else{
            arm_step(next,op,words>>1);
            next.low.reserved*=2u;
        }
    }else if((op&0xff87u)==0x4700u){
        mixed_bx_target(next,ext_read(next,(op>>3)&15u),words);
    }else extended_step(next,op,words);
    if(next.low.fault!=0u){s.low.fault=next.low.fault;return false;}
    uint targetSeq=next.padding==1u?seq32:seq16;
    uint targetNonseq=next.padding==1u?nonseq32:nonseq16;
    ext_write(clock,1u,register_cycle_cost(shape,seq,targetSeq,targetNonseq));
    clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    s=next;hw=clock;return true;
}

// B11: fixed-wait, no-prefetch single-transfer timing. The fetch is
// nonsequential after a data transfer; loads add one internal cycle.
FN uint single_transfer_cycles(uint fetchNonseq,uint dataWait,uint load){
    return 2u+fetchNonseq+dataWait+(load!=0u?1u:0u);
}
struct TimedRamAccess {uint index;uint valid;uint load;uint mask;uint address;};
FN TimedRamAccess timed_ram_access(ExtendedState s,uint op){
    TimedRamAccess a;
    a.index=0u;a.valid=0u;a.load=0u;a.mask=0u;a.address=0xffffffffu;
    uint address=0xffffffffu;
    if(s.padding==1u){
        if(!arm_executes(s,op)||!arm_transfer_opcode(op))return a;
        s.low.reserved>>=1;
        ArmTransfer t=arm_decode_bus(s,op,0u,address);
        a.index=t.index;a.valid=t.valid;a.load=t.load;a.mask=t.mask;
    }else if(s.padding==0u&&extended_memory_opcode(op)){
        MemoryAccess t=decode_extended_bus(s,op,0u,address);
        a.index=t.wordIndex;a.valid=t.valid;a.load=t.load;a.mask=t.mask;
    }
    a.address=address;return a;
}
FN bool timed_ram_step(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,uint op,
    uint oldWord,INOUT uint REF newWord,uint nonseq16,uint nonseq32){
    if(s.low.fault!=0u)return false;
    TimedRamAccess a=timed_ram_access(s,op);
    if(a.valid==0u||a.index>=73728u||nonseq16>32u||nonseq32>32u||hw.low.fault!=0u){
        s.low.fault=0xfffffffdu;return false;
    }
    // Fixed default EWRAM waits: 2 for 8/16-bit, 5 for 32-bit.
    // IWRAM waits are zero. Odd signed halfword accesses retain halfword timing.
    uint wait=(a.address>>24)==2u?(a.mask==0xffffffffu?5u:2u):0u;
    ExtendedState next=s,clock=hw;uint result=oldWord;
    if(next.padding==1u){
        next.low.reserved>>=1;
        ArmTransfer t=arm_decode_transfer(next,op);
        result=arm_apply_transfer(next,t,oldWord);next.low.reserved*=2u;
    }else{
        MemoryAccess t=decode_extended_memory(next,op);
        result=apply_workram(next.low,t,oldWord);
    }
    ext_write(clock,1u,single_transfer_cycles(s.padding==1u?nonseq32:nonseq16,wait,a.load));
    clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    s=next;hw=clock;newWord=result;return true;
}
// Fixed-wait multiword timing matching the pinned reference's bus accounting.
// PC refills and any dynamic stall are deliberately outside this helper.
FN uint block_transfer_cycles(uint fetchNonseq,uint dataSeq,uint dataNonseq,uint count,uint load){
    return 1u+fetchNonseq+count*(1u+dataSeq)+dataSeq-dataNonseq+(load!=0u?1u:0u);
}

// B12: restricted read-only MMIO on the independent fixed-configuration clock.
// Sample at instruction entry. Real GBA bus sampling and event delivery are
// not established by this model. No MMIO stores, IRQ delivery or DMA.
FN uint timed_io_address(ExtendedState s,uint op){
    if(s.padding!=0u||!extended_memory_opcode(op))return 0xffffffffu;
    bool byte=(op&0xf800u)==0x7800u||(op&0xfe00u)==0x5c00u;
    bool half=(op&0xf800u)==0x8800u||(op&0xfe00u)==0x5a00u;
    if(!byte&&!half)return 0xffffffffu;
    uint address=0xffffffffu;
    decode_extended_bus(s,op,0u,address);
    if(address==0x04000006u)return address;
    if(half&&address>=0x04000100u&&address<=0x0400010cu&&(address&3u)==0u)return address;
    return 0xffffffffu;
}
FN bool timed_io_step(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,uint op,uint fetchNonseq){
    if(s.low.fault!=0u)return false;
    uint address=timed_io_address(s,op);
    if(address==0xffffffffu||fetchNonseq>32u||hw.low.fault!=0u){
        s.low.fault=0xfffffffdu;return false;
    }
    ExtendedState next=s,clock=hw;
    uint value=address==0x04000006u?ext_read(hw,0u)/1232u:
        ext_read(hw,2u+((address-0x04000100u)>>2))&65535u;
    if((op&0xf800u)==0x7800u||(op&0xfe00u)==0x5c00u)value&=255u;
    ext_write(next,op&7u,value);
    next.low.reserved+=1u;next.low.steps+=1u;
    ext_write(clock,1u,single_transfer_cycles(fetchNonseq,0u,1u));
    clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    s=next;hw=clock;return true;
}
// Pinned native prefetch stall arithmetic, evaluated from pre-step snapshots.
// A diagnostic helper only: does not advance a persistent prefetch queue.
FN uint prefetch_single_cycles(uint seq16,uint nonseq16,uint fetchNonseq,
    uint dataWait,uint load,uint pipelinePc,uint lastPrefetchedPc){
    int wait=int(dataWait)+(load!=0u?2:1);
    uint distance=lastPrefetchedPc-pipelinePc;
    int capacity=8;
    if(distance<16u)capacity-=int(distance>>1);
    int stall=int(seq16)+1,loads=1;
    for(int i=0;i<7&&stall<wait&&loads<capacity;++i){
        stall+=int(seq16);++loads;
    }
    if(stall>wait)wait=stall;
    wait-=int(nonseq16)-int(seq16)+1;
    wait-=stall-1;
    return uint(int(fetchNonseq)+1+wait);
}

// B13: bounded timer configuration and timer-only interrupt register model.
// hw.padding: low 16 = IE, bit 16 = IME. hw.low.flags bits 0..3 = timer IF.
// Writes take effect at instruction entry; no asynchronous IRQ delivery.
// B20 extends the clock record with DMA IF bits 8..11. Timer flags
// remain in the low nibble for compatibility with B8-B19.
FN uint modeled_if(ExtendedState hw){
    return ((hw.low.flags&15u)<<3)|(hw.low.flags&0xf00u);
}
FN void modeled_if_ack(INOUT ExtendedState REF hw,uint value){
    hw.low.flags&=~(((value>>3)&15u)|(value&0xf00u));
}
FN bool timer_irq_pending(ExtendedState hw){
    return (hw.padding&0x10000u)!=0u&&
        ((hw.padding&65535u)&modeled_if(hw))!=0u;
}
FN uint timer_control_address(ExtendedState s,uint op){
    if(s.padding!=0u||!extended_memory_opcode(op))return 0xffffffffu;
    bool load=(op&0xf800u)==0x8800u||(op&0xfe00u)==0x5a00u;
    bool store=(op&0xf800u)==0x8000u||(op&0xfe00u)==0x5200u;
    if(!load&&!store)return 0xffffffffu;
    uint address=0xffffffffu;
    decode_extended_bus(s,op,0u,address);
    if(address==0x04000200u||address==0x04000202u||address==0x04000208u)return address;
    if(address>=0x04000100u&&address<=0x0400010eu&&(address&1u)==0u&&
        (store||(address&2u)!=0u))return address;
    return 0xffffffffu;
}
FN bool timed_timer_control_step(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,uint op,uint fetchNonseq){
    if(s.low.fault!=0u)return false;
    uint address=timer_control_address(s,op);
    if(address==0xffffffffu||fetchNonseq>32u||hw.low.fault!=0u){
        s.low.fault=0xfffffffdu;return false;
    }
    bool load=(op&0xf800u)==0x8800u||(op&0xfe00u)==0x5a00u;
    uint value=ext_read(s,op&7u)&65535u;
    ExtendedState next=s,clock=hw;
    if(address==0x04000200u){
        if(load)value=hw.padding&65535u;
        else clock.padding=(hw.padding&0x10000u)|value;
    }else if(address==0x04000202u){
        if(load)value=modeled_if(hw);
        else modeled_if_ack(clock,value);
    }else if(address==0x04000208u){
        if(load)value=(hw.padding>>16)&1u;
        else clock.padding=(hw.padding&65535u)|((value&1u)<<16);
    }else{
        uint t=(address-0x04000100u)>>2;
        uint packed=ext_read(hw,2u+t),config=ext_read(hw,6u+t);
        if((address&2u)==0u){
            ext_write(clock,2u+t,(value<<16)|(packed&65535u));
        }else if(load){
            value=config&65535u;
        }else{
            uint control=value&(t==0u?0xc3u:0xc7u),old=config&65535u;
            uint phase=config>>16;
            if((control&128u)!=0u&&(old&128u)==0u)
                ext_write(clock,2u+t,(packed&0xffff0000u)|(packed>>16));
            if((control&128u)==0u||(control&4u)!=0u)phase=0u;
            else if(((control^old)&0x87u)!=0u)
                phase=hw.low.reserved&(clock_divisor(control)-1u);
            ext_write(clock,6u+t,(phase<<16)|control);
        }
    }
    if(load)ext_write(next,op&7u,value);
    next.low.reserved+=1u;next.low.steps+=1u;
    ext_write(clock,1u,single_transfer_cycles(fetchNonseq,0u,load?1u:0u));
    clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    s=next;hw=clock;return true;
}

// B14 isolated IRQ architectural transitions. PC is the mixed mapped
// halfword index, not the native pipeline PC. Only USER/SYSTEM <-> IRQ.
// The active bank lives in s.sp/s.lr; inactive banks in the bank record.
// No BIOS execution, event timing, FIQ, nested IRQ, or exception delivery
// integrated into timed_main. A separate transition harness exercises this.
struct IrqBank {uint cpsr;uint userSP;uint userLR;uint irqSP;uint irqLR;uint spsr;};
FN bool irq_state_valid(ExtendedState s,IrqBank b){
    return s.padding<=1u&&s.low.flags==(b.cpsr>>28)&&
        s.padding==((b.cpsr&32u)!=0u?0u:1u);
}
FN bool irq_enter(INOUT ExtendedState REF s,INOUT IrqBank REF b){
    if(s.low.fault!=0u)return false;
    uint mode=b.cpsr&31u;
    if(!irq_state_valid(s,b)||(mode!=16u&&mode!=31u)||(b.cpsr&128u)!=0u){
        s.low.fault=0xfffffff6u;return false;
    }
    uint pc=mapped_half_address(s.low.reserved);
    if((pc&(s.padding==1u?3u:1u))!=0u){
        s.low.fault=0xfffffffeu;return false;
    }
    b.userSP=s.sp;b.userLR=s.lr;b.spsr=b.cpsr;
    s.sp=b.irqSP;s.lr=pc+4u;
    b.cpsr=(b.cpsr&~63u)|0x92u;
    s.padding=1u;s.low.reserved=mapped_half_index(0x18u);
    s.low.steps+=1u;return true;
}
FN bool irq_subs_return(INOUT ExtendedState REF s,INOUT IrqBank REF b){
    if(s.low.fault!=0u)return false;
    uint mode=b.spsr&31u;
    if(!irq_state_valid(s,b)||(b.cpsr&31u)!=18u||s.padding!=1u||
        (mode!=16u&&mode!=31u)){
        s.low.fault=0xfffffff6u;return false;
    }
    uint pc=s.lr-4u,alignment=(b.spsr&32u)!=0u?1u:3u;
    if((pc&alignment)!=0u){s.low.fault=0xfffffffeu;return false;}
    b.irqSP=s.sp;b.irqLR=s.lr;
    s.sp=b.userSP;s.lr=b.userLR;b.cpsr=b.spsr;
    s.low.flags=b.cpsr>>28;s.padding=(b.cpsr&32u)!=0u?0u:1u;
    s.low.reserved=mapped_half_index(pc);s.low.steps+=1u;return true;
}

// B15: integrate a bounded synthetic BIOS IRQ handler with timed execution.
// Fixed ROM waits; BIOS fetch waits zero. IRQ entry is a separate work unit.
// Only ordinary non-PC ARM data processing, immediate STRH to timer IF,
// and exact SUBS PC,LR,#4 are accepted in the synthetic BIOS handler.
// No actual BIOS image is bundled or claimed compatible.
FN bool timed_irq_enter(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,
    INOUT IrqBank REF bank,uint words){
    if(s.low.fault!=0u)return false;
    if(!timer_irq_pending(hw)||(bank.cpsr&128u)!=0u||s.low.reserved>=words){
        s.low.fault=0xfffffff6u;return false;
    }
    ExtendedState next=s,clock=hw;IrqBank b=bank;
    if(!irq_enter(next,b)){s.low.fault=next.low.fault;return false;}
    ext_write(clock,1u,2u);clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    s=next;hw=clock;bank=b;return true;
}
FN bool timed_irq_handler_step(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,
    INOUT IrqBank REF bank,uint op,uint words,uint seq16,uint nonseq16,uint seq32,uint nonseq32){
    if(s.low.fault!=0u)return false;
    uint pc=mapped_half_address(s.low.reserved);
    if(!irq_state_valid(s,bank)||(bank.cpsr&31u)!=18u||(bank.cpsr&128u)==0u||
        s.padding!=1u||!bios_code_region(pc)||(pc&3u)!=0u||
        seq16>32u||nonseq16>32u||seq32>32u||nonseq32>32u){
        s.low.fault=0xfffffff6u;return false;
    }
    ExtendedState next=s,clock=hw;IrqBank b=bank;uint cost=0u;
    if(op==0xe25ef004u){
        if(!irq_subs_return(next,b)){s.low.fault=next.low.fault;return false;}
        uint target=mapped_half_address(next.low.reserved);
        if(target<0x08000000u||next.low.reserved>=words||
            (next.padding==1u&&words-next.low.reserved<2u)){
            s.low.fault=0xfffffffeu;return false;
        }
        cost=register_cycle_cost(256u,0u,next.padding==0u?seq16:seq32,
            next.padding==0u?nonseq16:nonseq32);
    }else if((op&0xfff000f0u)==0xe1c000b0u){
        // STRH Rd,[Rn,#imm], AL, pre-index/add, no writeback.
        uint rn=(op>>16)&15u,rd=(op>>12)&15u;
        uint offset=((op>>4)&240u)|(op&15u);
        if(rn==15u||rd==15u||ext_read(s,rn)+offset!=0x04000202u){
            s.low.fault=0xfffffffdu;return false;
        }
        modeled_if_ack(clock,ext_read(s,rd));
        next.low.reserved+=2u;next.low.steps+=1u;cost=2u;
    }else{
        uint shape=register_cycle_shape(s,op);
        if(shape==0xffffffffu||(shape&256u)!=0u||!arm_dp_opcode(op)||
            arm_transfer_opcode(op)||arm_mul_opcode(op)){
            s.low.fault=0xfffffffbu;return false;
        }
        next.low.reserved>>=1;
        arm_step(next,op,0xc0000000u|(words>>1));
        next.low.reserved*=2u;
        if(next.low.fault!=0u){s.low.fault=next.low.fault;return false;}
        b.cpsr=(b.cpsr&0x0fffffffu)|(next.low.flags<<28);
        cost=register_cycle_cost(shape,0u,0u,0u);
    }
    ext_write(clock,1u,cost);clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    s=next;hw=clock;bank=b;return true;
}
FN void irq_sync_status(ExtendedState s,INOUT IrqBank REF bank){
    bank.cpsr=(bank.cpsr&0x0fffffdfu)|(s.low.flags<<28)|(s.padding==0u?32u:0u);
}

// B16 restricted immediate DMA descriptor. State r0/r1=current byte
// addresses, r2=remaining units, r3=control, r4=completion IF bits,
// r5=completed units, r6=modeled bus cycles, r7=completion count.
// padding=channel 0..3. Explicit nonzero count <=1024, work RAM only.
// No MMIO trigger, delayed start, repeat, FIFO, cartridge or PPU traffic.
// The cost is a fixed-wait bus model, NOT measured native DMA timing.
FN uint dma_next(uint address,uint mode,uint bytes){
    return mode==0u?address+bytes:mode==1u?address-bytes:address;
}
FN bool dma_range(uint address,uint mode,uint bytes,uint count){
    if(!ram_code_region(address)||(address&(bytes-1u))!=0u)return false;
    uint span=(count-1u)*bytes;
    uint last=mode==0u?address+span:mode==1u?address-span:address;
    return (last>>24)==(address>>24);
}
FN bool dma_valid(ExtendedState s){
    uint control=s.low.r[3],count=s.low.r[2];
    uint srcMode=(control>>7)&3u,dstMode=(control>>5)&3u;
    uint bytes=(control&1024u)!=0u?4u:2u;
    return s.padding<4u&&(control&0x8000u)!=0u&&(control&~0xc5e0u)==0u&&
        count>0u&&count<=1024u&&srcMode<3u&&dstMode<3u&&
        dma_range(s.low.r[0],srcMode,bytes,count)&&dma_range(s.low.r[1],dstMode,bytes,count);
}
FN uint dma_read_unit(uint word,uint address,uint bytes){
    return bytes==4u?word:(word>>((address&2u)*8u))&65535u;
}
FN uint dma_write_unit(uint word,uint value,uint address,uint bytes){
    if(bytes==4u)return value;
    uint shift=(address&2u)*8u,mask=65535u<<shift;
    return (word&~mask)|((value&65535u)<<shift);
}
FN uint dma_ram_wait(uint address,uint bytes){
    return (address>>24)==2u?(bytes==4u?5u:2u):0u;
}
FN void dma_finish_unit(INOUT ExtendedState REF s){
    uint control=s.low.r[3],bytes=(control&1024u)!=0u?4u:2u;
    s.low.r[6]+=2u+dma_ram_wait(s.low.r[0],bytes)+dma_ram_wait(s.low.r[1],bytes);
    s.low.r[0]=dma_next(s.low.r[0],(control>>7)&3u,bytes);
    s.low.r[1]=dma_next(s.low.r[1],(control>>5)&3u,bytes);
    --s.low.r[2];++s.low.r[5];++s.low.steps;
    if(s.low.r[2]==0u){
        s.low.r[3]&=~0x8000u;++s.low.r[7];
        if((control&0x4000u)!=0u)s.low.r[4]|=1u<<(8u+s.padding);
    }
}

// B17: one-shot immediate DMA3 triggered by a bounded Thumb MMIO store.
// RAM sources, RAM/palette/OAM/VRAM destinations. No renderer contention,
// cartridge source, repeat/FIFO or autonomous DMA IRQ delivery.
FN uint dma17_index(uint address){
    if((address>>24)==6u){
        uint offset=address&0x1ffffu;
        if(offset>=0x18000u)offset-=0x8000u;
        return 74240u+(offset>>2);
    }
    return mixed_data_index(address);
}
FN bool dma17_destination(uint address,uint mode,uint bytes,uint count){
    uint region=address>>24;
    if(region!=2u&&region!=3u&&region!=5u&&region!=6u&&region!=7u)return false;
    if((address&(bytes-1u))!=0u)return false;
    uint span=(count-1u)*bytes,last=mode==0u?address+span:mode==1u?address-span:address;
    return (last>>24)==region;
}
FN uint dma17_mmio(ExtendedState s,uint op){
    if(s.padding!=0u||((op&0xf800u)!=0x6000u&&(op&0xfe00u)!=0x5000u))return 0xffffffffu;
    uint address=0xffffffffu;
    decode_extended_bus(s,op,0u,address);
    return address==0x040000d4u||address==0x040000d8u||address==0x040000dcu?address:0xffffffffu;
}
// B18 bounded immutable primary cartridge source. Only incrementing
// ROM transfers, aligned, entirely inside supplied image, excluding GPIO.
FN bool dma18_rom_source(uint address,uint mode,uint bytes,uint count,uint words){
    if(words==0u||words>0x1000000u||count==0u||count>4096u||mode!=0u||
        address<0x08000000u||address>=0x0a000000u||(address&(bytes-1u))!=0u)return false;
    uint off=address-0x08000000u,size=count*bytes,limit=words*2u;
    if(off>=limit||size>limit-off)return false;
    if(off<0xccu&&off+size>0xc4u)return false;
    return true;
}
FN bool dma18_source(uint address,uint mode,uint bytes,uint count,uint words){
    return dma_range(address,mode,bytes,count)||dma18_rom_source(address,mode,bytes,count,words);
}
FN bool dma17_program(INOUT ExtendedState REF s,INOUT ExtendedState REF hw,
    INOUT ExtendedState REF d,uint op,uint fetchNonseq,uint romWords){
    uint address=dma17_mmio(s,op);
    if(s.low.fault!=0u)return false;
    if(address==0xffffffffu||fetchNonseq>32u||(d.low.r[3]&0x8000u)!=0u){
        s.low.fault=0xfffffffdu;return false;
    }
    ExtendedState next=d,clock=hw;
    uint value=ext_read(s,op&7u);
    if(address==0x040000d4u)next.low.r[0]=value;
    else if(address==0x040000d8u)next.low.r[1]=value;
    else{
        uint count=value&65535u,control=value>>16;
        uint bytes=(control&1024u)!=0u?4u:2u,sm=(control>>7)&3u,dm=(control>>5)&3u;
        if((control&0x8000u)==0u||(control&~0xc5e0u)!=0u||
            count==0u||count>4096u||sm>=3u||dm>=3u||
            !dma18_source(next.low.r[0],sm,bytes,count,romWords)||
            !dma17_destination(next.low.r[1],dm,bytes,count)){
            s.low.fault=0xfffffffdu;return false;
        }
        next.low.r[2]=count;next.low.r[3]=control;
        next.low.r[5]=0u;next.low.r[6]=0u;
    }
    ext_write(clock,1u,single_transfer_cycles(fetchNonseq,0u,0u));
    clock_advance(clock);
    if(clock.low.fault!=0u){s.low.fault=clock.low.fault;return false;}
    d=next;hw=clock;s.low.reserved+=1u;s.low.steps+=1u;return true;
}
FN bool dma17_beat(INOUT ExtendedState REF d,INOUT ExtendedState REF hw,uint romSeq16,uint romNonseq16,uint romSeq32,uint romNonseq32){
    ExtendedState next=d,clock=hw;
    uint control=d.low.r[3],bytes=(control&1024u)!=0u?4u:2u;
    uint region=d.low.r[1]>>24;
    uint extra=(bytes==4u&&(region==5u||region==6u))?1u:0u;
    // Explicit fixed ROM waits, first beat nonsequential; next beats
    // sequential except at 128 KiB boundaries. No native timing parity claim.
    if(d.low.r[0]>=0x08000000u&&d.low.r[0]<0x0a000000u){
        bool first=d.low.r[5]==0u||(d.low.r[0]&0x1ffffu)==0u;
        uint wait=bytes==4u?(first?romNonseq32:romSeq32):(first?romNonseq16:romSeq16);
        if(wait>32u)return false;
        extra+=wait;
    }
    uint cost=2u+dma_ram_wait(d.low.r[0],bytes)+dma_ram_wait(d.low.r[1],bytes)+extra;
    dma_finish_unit(next);next.low.r[6]+=extra;
    ext_write(clock,1u,cost);clock_advance(clock);
    if(clock.low.fault!=0u)return false;
    d=next;hw=clock;return true;
}

// B19 bounded dual direct-sound queue model. Each queue is 32 bytes packed
// in r0..7; r8=head byte, r9=occupancy, r10=DMA source byte address,
// r11=consumed bytes, r12=underflows, SP=refill count, LR=last sample byte.
// padding=timer selector (0 or 1), flags bit0=refill enabled.
// One modeled sample per selected timer overflow. At <=16 bytes after
// consumption, service four incrementing work-RAM words as one atomic burst.
// This deliberately abstracts native word staging, audio mixing, DMA bus
// occupancy, immediate FIFO writes, sound-control MMIO and actual scheduling.
FN bool fifo19_valid(ExtendedState q){
    return q.padding<2u&&q.r8<32u&&q.r9<=32u&&q.low.flags<=1u&&q.low.fault==0u;
}
FN void fifo19_sample(INOUT ExtendedState REF q){
    if(q.r9!=0u){
        uint pos=q.r8;
        q.lr=(ext_read(q,pos>>2)>>((pos&3u)*8u))&255u;
        q.r8=(pos+1u)&31u;--q.r9;++q.r11;
    }else ++q.r12; // preserve last byte on empty in this model
    ++q.low.steps;
}
FN bool fifo19_need(ExtendedState q,bool pulse){
    return pulse&&q.low.flags==1u&&q.r9<=16u;
}
FN void fifo19_push_word(INOUT ExtendedState REF q,uint word){
    for(uint k=0u;k<4u;++k){
        uint pos=(q.r8+q.r9)&31u,shift=(pos&3u)*8u,mask=255u<<shift;
        uint old=ext_read(q,pos>>2);
        ext_write(q,pos>>2,(old&~mask)|(((word>>(8u*k))&255u)<<shift));
        ++q.r9;
    }
}
FN void fifo19_refill(INOUT ExtendedState REF q,uint w0,uint w1,uint w2,uint w3){
    fifo19_push_word(q,w0);fifo19_push_word(q,w1);
    fifo19_push_word(q,w2);fifo19_push_word(q,w3);
    q.r10+=16u;++q.sp;
}
// Prepare both queues and one clock tick in copies before any RAM access.
// Caller commits the copies only after successful preflight and refills.
FN bool fifo19_tick(INOUT ExtendedState REF hw,INOUT ExtendedState REF a,
    INOUT ExtendedState REF b,INOUT uint REF requestMask){
    requestMask=0u;
    if(hw.low.fault!=0u||!fifo19_valid(a)||!fifo19_valid(b))return false;
    ExtendedState clock=hw,qa=a,qb=b;
    ext_write(clock,1u,1u);clock_advance(clock);
    if(clock.low.fault!=0u)return false;
    bool pa=ext_read(clock,10u+qa.padding)!=ext_read(hw,10u+qa.padding);
    bool pb=ext_read(clock,10u+qb.padding)!=ext_read(hw,10u+qb.padding);
    if(pa)fifo19_sample(qa);
    if(pb)fifo19_sample(qb);
    uint mask=(fifo19_need(qa,pa)?1u:0u)|(fifo19_need(qb,pb)?2u:0u);
    if(((mask&1u)!=0u&&!dma_range(qa.r10,0u,4u,4u))||
        ((mask&2u)!=0u&&!dma_range(qb.r10,0u,4u,4u)))return false;
    hw=clock;a=qa;b=qb;requestMask=mask;return true;
}

// B20: transfer completed DMA IF into the common interrupt latch. DMA
// work takes priority over IRQ entry until the final beat has committed.
FN void dma20_latch(INOUT ExtendedState REF hw,INOUT ExtendedState REF d){
    hw.low.flags|=d.low.r[4]&0xf00u;
    d.low.r[4]&=~0xf00u;
}

// B21: service one pending timer overflow per scheduler work unit.
// Queue reserved field is the last consumed cumulative timer overflow.
// Unsigned counter comparison handles wrapping; the caller bounds backlog.
// Audio service is deliberately zero modeled cycles, NOT DMA bus arbitration.
FN uint fifo21_pending(ExtendedState hw,ExtendedState q){
    return ext_read(hw,10u+q.padding)-q.low.reserved;
}
FN bool fifo21_prepare(ExtendedState hw,INOUT ExtendedState REF q,INOUT uint REF refill){
    refill=0u;
    if(!fifo19_valid(q)||hw.low.fault!=0u)return false;
    uint pending=fifo21_pending(hw,q);
    if(pending==0u||pending>1048576u)return false;
    ExtendedState next=q;
    fifo19_sample(next);++next.low.reserved;
    if(fifo19_need(next,true)){
        if(!dma_range(next.r10,0u,4u,4u))return false;
        refill=1u;
    }
    q=next;return true;
}

// B24: fixed-default-wait mapped timing subset. No event delivery,
// prefetch stalls, block/multiply timing, or crossing fetch regions.
// Native capture checks wait metadata, not measured cycle results.
FN uint replay24_wait(uint region,bool arm,bool nonseq){
    if(region==0u||region==3u)return 0u;
    if(region==2u)return arm?5u:2u;
    if(region==8u||region==9u)return arm?(nonseq?7u:5u):(nonseq?4u:2u);
    return 0xffffffffu;
}
FN uint replay24_cost(ExtendedState before,ExtendedState after,uint op){
    uint region=mapped_half_address(before.low.reserved)>>24;
    if(region!=(mapped_half_address(after.low.reserved)>>24))return 0u;
    uint seq=replay24_wait(region,before.padding==1u,false);
    uint ns=replay24_wait(region,before.padding==1u,true);
    if(seq>32u||ns>32u)return 0u;
    uint shape=register_cycle_shape(before,op);
    if(shape!=0xffffffffu){
        return register_cycle_cost(shape,seq,replay24_wait(region,after.padding==1u,false),
            replay24_wait(region,after.padding==1u,true));
    }
    TimedRamAccess a=timed_ram_access(before,op);
    if(a.valid==0u||a.index>=73728u)return 0u;
    uint wait=replay24_wait(a.address>>24,a.mask==0xffffffffu,true);
    if(wait>32u)return 0u;
    return single_transfer_cycles(ns,wait,a.load);
}
FN bool replay24_step(INOUT ExtendedState REF s,uint op,uint words,uint oldWord,
    INOUT uint REF newWord,INOUT uint REF elapsed){
    ExtendedState next=s;
    uint result=oldWord,limit=words|0xc0000000u,armLimit=(words>>1)|0xc0000000u;
    uint shape=register_cycle_shape(s,op);
    if(shape!=0xffffffffu){
        if(s.padding==1u){
            next.low.reserved>>=1;
            if(arm_executes(next,op)&&(op&0x0ffffff0u)==0x012fff10u){
                uint target=arm_reg(next,op&15u);next.low.reserved=s.low.reserved;
                mixed_bx_target(next,target,limit);
            }else{arm_step(next,op,armLimit);next.low.reserved*=2u;}
        }else if((op&0xff87u)==0x4700u)mixed_bx_target(next,ext_read(next,(op>>3)&15u),limit);
        else extended_step(next,op,limit);
    }else{
        TimedRamAccess a=timed_ram_access(s,op);
        if(a.valid==0u||a.index>=73728u){s.low.fault=0xfffffffdu;return false;}
        if(next.padding==1u){
            next.low.reserved>>=1;
            ArmTransfer t=arm_decode_transfer(next,op);
            result=arm_apply_transfer(next,t,oldWord);next.low.reserved*=2u;
        }else{
            MemoryAccess t=decode_extended_memory(next,op);
            result=apply_workram(next.low,t,oldWord);
        }
    }
    if(next.low.fault!=0u){s.low.fault=next.low.fault;return false;}
    uint cost=replay24_cost(s,next,op);
    if(cost==0u||elapsed>0xffffffffu-cost){s.low.fault=0xfffffffdu;return false;}
    s=next;newWord=result;elapsed+=cost;return true;
}

// B25: preflight timed mapped memory instructions using existing untimed
// bus decoders. Fixed default waits only; no prefetch, PC block loads,
// multiply timing, dynamic wait changes, or hardware events.
FN uint replay25_data_wait(uint region,bool word,bool nonseq){
    if(region==5u)return word?1u:0u;
    if(region==7u)return 0u;
    if(region==10u||region==11u)return word?9u:4u;
    if(region==12u)return word?(nonseq?13u:17u):(nonseq?4u:8u);
    return replay24_wait(region,word,nonseq);
}
// B26 configurable primary cartridge wait counts and persistent prefetch
// cursor. The cursor is the pinned mGBA model's last prefetched PC, not
// a physical FIFO implementation. Configuration is immutable per segment.
FN bool replay26_config(uint seq16,uint ns16,uint enabled){
    return (seq16==1u||seq16==2u)&&(ns16==2u||ns16==3u||ns16==4u||ns16==8u)&&enabled<=1u;
}
FN uint replay26_wait(uint region,bool word,bool nonseq,uint seq16,uint ns16){
    if(region==8u||region==9u){
        if(word)return nonseq?ns16+1u+seq16:2u*seq16+1u;
        return nonseq?ns16:seq16;
    }
    return replay25_data_wait(region,word,nonseq);
}
FN uint replay26_stall(uint seq16,uint ns16,uint fetchNs,uint dataNs,uint load,
    uint pipelinePC,INOUT uint REF last){
    uint distance=last-pipelinePC,prior=distance<16u?distance>>1:0u;
    uint capacity=8u-prior,stall=seq16+1u,loads=1u;
    uint wait=dataNs+(load!=0u?2u:1u);
    for(uint i=0u;i<7u&&stall<wait&&loads<capacity;++i){stall+=seq16;++loads;}
    uint cost=prefetch_single_cycles(seq16,ns16,fetchNs,dataNs,load,pipelinePC,last);
    last=pipelinePC+2u*(loads+prior-1u);return cost;
}
FN uint replay26_memory_cost(ExtendedState s,uint op,uint words,uint seq16,uint ns16,uint enabled,
    INOUT uint REF last){
    if(s.padding>1u)return 0u;
    uint pc=mapped_half_address(s.low.reserved),region=pc>>24;
    uint width=s.padding==1u?4u:2u,ns=replay26_wait(region,s.padding==1u,true,seq16,ns16);
    if(ns>32u||((pc+width)>>24)!=region||
        !mapped_code_target(pc+width,width,words*2u|0x40000000u))return 0u;
    uint limit=words|(bios_code_region(pc)?0x40000000u:0u)|0x20000000u;
    uint address=0xffffffffu,count=0u,load=0u,mask=0u;
    if(s.padding==1u){
        if(!arm_executes(s,op))return 0u;
        s.low.reserved>>=1;
        if(arm_block_opcode(op)){
            ArmBlock b=decode_arm_block_bus(s,op,limit);
            if(b.valid==0u||(b.mask&0x8000u)!=0u)return 0u;
            address=b.startAddress;count=b.count;load=b.load;mask=0xffffffffu;
        }else if(arm_transfer_opcode(op)){
            ArmTransfer t=arm_decode_bus(s,op,limit,address);
            if(t.valid==0u)return 0u;
            load=t.load;mask=t.mask;
        }else return 0u;
    }else if(block_opcode(op)){
        BlockTransfer b=decode_block(s,op);
        if(b.valid==0u||(b.mask&0x8000u)!=0u)return 0u;
        address=b.startAddress;count=b.count;load=b.load;mask=0xffffffffu;
    }else if(literal_opcode(op)){
        address=(ext_pc(s)&~3u)+((op&255u)<<2);
        if(!ram_code_region(address)&&!(bios_code_region(pc)&&bios_code_region(address))){
            uint ix=literal_index(s,op);
            if(ix>=words||words-ix<2u||rom_data_word(address,limit)==0xffffffffu)return 0u;
        }
        load=1u;mask=0xffffffffu;
    }else if(extended_memory_opcode(op)){
        MemoryAccess a=decode_extended_bus(s,op,limit,address);
        if(a.valid==0u)return 0u;
        load=a.load;mask=a.mask;
    }else return 0u;
    uint dataRegion=address>>24;
    uint dataNs=replay26_wait(dataRegion,mask==0xffffffffu,true,seq16,ns16);
    if(dataNs>32u)return 0u;
    if(count!=0u){
        if(enabled!=0u&&region>=8u)return 0u; // block stalls not modeled
        uint dataSeq=replay26_wait(dataRegion,true,false,seq16,ns16);
        if(dataSeq>32u)return 0u;
        uint cost=block_transfer_cycles(ns,dataSeq,dataNs,count,load);
        return cost<=128u?cost:0u;
    }
    if(enabled!=0u&&region>=8u&&dataRegion<8u){
        // Only ordinary Thumb single transfers in prefetch mode. The
        // pipeline PC at the bus callback is architectural PC+4.
        if(s.padding!=0u)return 0u;
        return replay26_stall(seq16,ns16,ns,dataNs,load,pc+4u,last);
    }
    return single_transfer_cycles(ns,dataNs,load);
}
FN uint replay26_register_cost(ExtendedState before,ExtendedState after,uint op,uint seq16,uint ns16){
    uint region=mapped_half_address(before.low.reserved)>>24;
    if(region!=(mapped_half_address(after.low.reserved)>>24))return 0u;
    uint shape=register_cycle_shape(before,op);
    if(shape==0xffffffffu)return 0u;
    uint seq=replay26_wait(region,before.padding==1u,false,seq16,ns16);
    uint targetSeq=replay26_wait(region,after.padding==1u,false,seq16,ns16);
    uint targetNs=replay26_wait(region,after.padding==1u,true,seq16,ns16);
    if(seq>32u||targetSeq>32u||targetNs>32u)return 0u;
    return register_cycle_cost(shape,seq,targetSeq,targetNs);
}
// B27: exclusive cycle fence. Zero disables the fence. A blocked
// instruction must not update any architectural or timing state.
FN bool replay27_blocked(uint elapsed,uint cost,uint deadline){
    return deadline!=0u&&(elapsed>=deadline||cost>=deadline-elapsed);
}
FN bool replay26_register_step(INOUT ExtendedState REF s,uint op,uint words,uint seq16,uint ns16,
    INOUT uint REF elapsed,INOUT uint REF last,uint deadline,INOUT uint REF stopped){
    ExtendedState next=s;
    uint limit=words|0xc0000000u,armLimit=(words>>1)|0xc0000000u;
    if(s.padding==1u){
        next.low.reserved>>=1;
        if(arm_executes(next,op)&&(op&0x0ffffff0u)==0x012fff10u){
            uint target=arm_reg(next,op&15u);next.low.reserved=s.low.reserved;
            mixed_bx_target(next,target,limit);
        }else{arm_step(next,op,armLimit);next.low.reserved*=2u;}
    }else if((op&0xff87u)==0x4700u)mixed_bx_target(next,ext_read(next,(op>>3)&15u),limit);
    else extended_step(next,op,limit);
    if(next.low.fault!=0u){s.low.fault=next.low.fault;return false;}
    uint cost=replay26_register_cost(s,next,op,seq16,ns16);
    if(cost==0u||elapsed>0xffffffffu-cost){s.low.fault=0xfffffffdu;return false;}
    if(replay27_blocked(elapsed,cost,deadline)){stopped=1u;return false;}
    if((register_cycle_shape(s,op)&256u)!=0u)last=0u;
    s=next;elapsed+=cost;return true;
}
