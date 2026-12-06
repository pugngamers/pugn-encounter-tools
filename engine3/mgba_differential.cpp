// Independently compare our CPU semantics against the pinned upstream mGBA
// instruction table. Deliberately no ROM, memory bus, or user data.
#include "thumb_cpu.hpp"
#include <mgba/internal/arm/arm.h>
#include <mgba/internal/arm/isa-thumb.h>
#include <mgba/internal/arm/isa-arm.h>
#include <mgba/internal/gba/gba.h>
#include <mgba/internal/gba/memory.h>
#include <iostream>
#include <algorithm>
#include <memory>
#include <vector>
#include <random>
int main() {
    std::mt19937 rng(0x61726d37);
    uint64_t count=0;
    const uint edges[]={0,1,0x7fffffff,0x80000000u,0xffffffffu,31,32,0xfffffffeu};
    for(uint op=0;op<65536;++op) {
        if(!supported(op))continue;
        for(unsigned trial=0;trial<32;++trial) {
            State s{}; ARMCore core{};
            core.memory.stall=[](ARMCore*,int32_t wait){return wait;};
            for(int j=0;j<8;++j) {
                s.r[j]=trial<16?edges[(trial+j)%8]:rng();
                core.gprs[j]=static_cast<int32_t>(s.r[j]);
            }
            s.flags=trial&15u;core.cpsr.packed=static_cast<int32_t>(s.flags<<28);
            step(s,op);
            _thumbTable[op>>6](&core,op);
            if(s.flags!=(static_cast<uint>(core.cpsr.packed)>>28)||s.steps!=1||s.fault) {
                std::cerr<<"flags/fault mismatch opcode "<<std::hex<<op<<" trial "<<trial
                         <<" actual NZCV "<<s.flags<<" upstream NZCV "<<(static_cast<uint>(core.cpsr.packed)>>28)
                         <<" result "<<s.r[op&7u]<<" upstream result "<<static_cast<uint>(core.gprs[op&7u])<<"\n";return 1;
            }
            for(int j=0;j<8;++j)if(s.r[j]!=static_cast<uint>(core.gprs[j])) {
                std::cerr<<"register mismatch opcode "<<std::hex<<op<<" trial "<<trial<<" r"<<j<<"\n";return 1;
            }
            ++count;
        }
    }
    std::cout<<"PASS: "<<count<<" instruction/state comparisons against mGBA 0.10.5 (registers and NZCV only)\n";
    // Additional independent ALU flag/shift edges, including all 16 NZCV combinations.
    const uint aluEdges[]={0,1,31,32,33,63,64,255,256,0x7fffffffu,0x80000000u,0xffffffffu};
    uint64_t edgeCount=0;
    for(uint k=0;k<16;++k)for(uint a:aluEdges)for(uint b:aluEdges)for(uint flags=0;flags<16;++flags){
        State s{};ARMCore core{};
        core.memory.stall=[](ARMCore*,int32_t wait){return wait;};
        s.r[0]=a;s.r[1]=b;s.flags=flags;
        core.gprs[0]=(int32_t)a;core.gprs[1]=(int32_t)b;core.cpsr.packed=(int32_t)(flags<<28);
        uint op=0x4008u|(k<<6);step(s,op);_thumbTable[op>>6](&core,op);
        if(s.r[0]!=(uint)core.gprs[0]||s.r[1]!=(uint)core.gprs[1]||s.flags!=((uint)core.cpsr.packed>>28)){
            std::cerr<<"ALU edge mismatch opcode "<<std::hex<<op<<" a "<<a<<" b "<<b<<" flags "<<flags<<"\n";return 1;
        }
        ++edgeCount;
    }
    std::cout<<"PASS: "<<edgeCount<<" independent ALU edge comparisons against mGBA (no timing)\n";
    // A7 direct upstream comparison for non-PC-writing upper-register,
    // address generation, stack adjustment and BL prefix instructions.
    uint64_t upperCount=0;
    for(uint op=0;op<65536;++op) {
        bool high=(op&0xfc00u)==0x4400u;
        uint kind=(op>>8)&3u,rd=(op&7u)|((op>>4)&8u),rs=(op>>3)&15u;
        bool highValid=high&&kind<3u&&(kind==2u||rd>=8u||rs>=8u)&&(kind==1u||rd!=15u);
        if(!highValid&&(op&0xf000u)!=0xa000u&&(op&0xff00u)!=0xb000u&&(op&0xf800u)!=0xf000u)continue;
        for(unsigned trial=0;trial<16;++trial) {
            ExtendedState s{};ARMCore core{};
            s.low.reserved=trial+1;s.low.flags=trial;
            for(uint j=0;j<15;++j)ext_write(s,j,rng());
            for(uint j=0;j<16;++j)core.gprs[j]=(int32_t)ext_read(s,j);
            core.cpsr.packed=(int32_t)(trial<<28);
            extended_step(s,op,128);
            _thumbTable[op>>6](&core,op);
            for(uint j=0;j<15;++j)if(ext_read(s,j)!=(uint)core.gprs[j]){
                std::cerr<<"upper register mismatch opcode "<<std::hex<<op<<" r"<<j<<"\n";return 1;
            }
            if(s.low.flags!=((uint)core.cpsr.packed>>28)||s.low.fault||s.low.steps!=1||s.low.reserved!=trial+2){
                std::cerr<<"upper flags/control mismatch opcode "<<std::hex<<op<<"\n";return 1;
            }
            ++upperCount;
        }
    }
    std::cout<<"PASS: "<<upperCount<<" upper-register/SP/address/BL-prefix comparisons against mGBA (no timing)\n";
    // A9 independent ARM instruction handler comparisons. AL condition here;
    // branch/condition sequencing is covered by the benchmark known trace.
    uint64_t armCount=0;
    const uint shiftEdges[]={0,1,7,31,32,33,63,64,255,256,0x80000000u,0xffffffffu};
    for(uint kind=0;kind<16;++kind)for(uint set=0;set<2;++set)for(uint form=0;form<3;++form)
    for(uint shift=0;shift<4;++shift)for(uint trial=0;trial<128;++trial){
        if(kind>=8&&kind<=11&&!set)continue;
        ExtendedState s{};s.low.reserved=2;s.low.flags=trial&15;
        s.low.r[1]=trial<12?shiftEdges[trial]:rng();
        s.low.r[2]=trial<12?shiftEdges[11-trial]:rng();
        s.low.r[3]=shiftEdges[trial%12];
        uint op=0xe0000000u|(kind<<21)|(set<<20)|((kind==13||kind==15)?0u:0x10000u);
        if(form==0)op|=0x02000000u|((trial&15)<<8)|(rng()&255u);
        else if(form==1)op|=((trial&31)<<7)|(shift<<5)|2u;
        else op|=0x310u|(shift<<5)|2u;
        ARMCore core{};
        for(uint r=0;r<16;++r)core.gprs[r]=(int32_t)arm_reg(s,r);
        core.cpsr.packed=(int32_t)(s.low.flags<<28);
        arm_step(s,op,128);
        _armTable[((op>>16)&0xff0u)|((op>>4)&15u)](&core,op);
        for(uint r=0;r<15;++r)if(arm_reg(s,r)!=(uint)core.gprs[r]){
            std::cerr<<"ARM register mismatch opcode "<<std::hex<<op<<" r"<<r<<" trial "<<trial<<"\n";return 1;
        }
        if(s.low.fault||s.low.flags!=((uint)core.cpsr.packed>>28)||s.low.steps!=1||s.low.reserved!=3){
            std::cerr<<"ARM flags/control mismatch opcode "<<std::hex<<op<<" trial "<<trial
                <<" ours "<<s.low.flags<<" reference "<<((uint)core.cpsr.packed>>28)<<"\n";return 1;
        }
        ++armCount;
    }
    std::cout<<"PASS: "<<armCount<<" ARM data processing comparisons against mGBA (no timing)\n";
    // Independent upstream memory implementation, actual Thumb opcode dispatch.
    // Pass null timing pointers to the upstream bus; no event scheduling claims.
    auto gba=std::make_unique<GBA>();
    std::vector<uint> ours(73728),upstream(73728);
    gba->memory.wram=upstream.data();
    gba->memory.iwram=upstream.data()+65536;
    ARMCore arm{};
    arm.master=&gba->d;
    arm.memory.load32=[](ARMCore* c,uint32_t a,int*){return GBALoad32(c,a,nullptr);};
    arm.memory.load16=[](ARMCore* c,uint32_t a,int*){return GBALoad16(c,a,nullptr);};
    arm.memory.load8=[](ARMCore* c,uint32_t a,int*){return GBALoad8(c,a,nullptr);};
    arm.memory.store32=[](ARMCore* c,uint32_t a,int32_t v,int*){GBAStore32(c,a,v,nullptr);};
    arm.memory.store16=[](ARMCore* c,uint32_t a,int16_t v,int*){GBAStore16(c,a,v,nullptr);};
    arm.memory.store8=[](ARMCore* c,uint32_t a,int8_t v,int*){GBAStore8(c,a,v,nullptr);};
    for(auto& w:ours)w=rng();
    std::copy(ours.begin(),ours.end(),upstream.begin());
    const uint opcodes[]={0x6008,0x6808,0x7008,0x7808,0x8008,0x8808,
        0x5088,0x5288,0x5488,0x5688,0x5888,0x5a88,0x5c88,0x5e88};
    uint64_t mappedCount=0;
    for(uint region:{0x02000000u,0x03000000u})for(uint op:opcodes)for(unsigned trial=0;trial<256;++trial) {
        State s{};
        s.r[0]=rng();
        s.r[1]=region|(rng()&0x00ffffffu); // all alignments, includes mirrors
        s.r[2]=(rng()&0xffu);
        // Prevent random register-offset addition from crossing to a different region.
        s.r[1]&=~0x100u;
        s.r[1]&=~0x200u;
        s.flags=trial&15u;
        for(int j=0;j<8;++j)arm.gprs[j]=static_cast<int32_t>(s.r[j]);
        arm.cpsr.packed=static_cast<int32_t>(s.flags<<28);arm.cycles=0;
        auto a=decode_workram(s,op);
        if(!a.valid){std::cerr<<"invalid mapped test\n";return 1;}
        auto result=apply_workram(s,a,ours[a.wordIndex]);
        if(!a.load)ours[a.wordIndex]=result;
        _thumbTable[op>>6](&arm,op);
        for(int j=0;j<8;++j)if(s.r[j]!=static_cast<uint>(arm.gprs[j])){
            std::cerr<<"mapped register mismatch opcode "<<std::hex<<op<<" trial "<<trial<<"\n";return 1;
        }
        if(s.flags!=(static_cast<uint>(arm.cpsr.packed)>>28)||s.fault||s.steps!=1||
           ours[a.wordIndex]!=upstream[a.wordIndex]){
            std::cerr<<"mapped memory/flags mismatch opcode "<<std::hex<<op<<"\n";return 1;
        }
        ++mappedCount;
    }
    if(ours!=upstream){std::cerr<<"mapped full RAM mismatch\n";return 1;}
    // A10 independent upstream ARM single-transfer and multiplication tests.
    uint64_t armRamCount=0;
    const uint armRamOps[]={0xe5812000u,0xe5912000u,0xe5c12001u,0xe5d12001u,
        0xe1c120b2u,0xe1d120b2u,0xe1d120d1u,0xe1d120f1u,
        0xe7812103u,0xe7912103u,0xe18120b3u,0xe19120b3u,
        0xe4812004u,0xe5312003u,0xe4d12001u,0xe1f120b2u};
    for(uint op:armRamOps)for(uint trial=0;trial<256;++trial){
        ExtendedState s{};s.low.flags=trial&15u;
        s.low.r[1]=(trial&1u?0x02001000u:0x03001000u)+(rng()&1023u);
        s.low.r[2]=rng();s.low.r[3]=rng()&63u;
        for(uint j=0;j<16;++j)arm.gprs[j]=(int32_t)arm_reg(s,j);
        arm.cpsr.packed=(int32_t)(s.low.flags<<28);arm.cycles=0;
        auto t=arm_decode_transfer(s,op);
        if(!t.valid){std::cerr<<"ARM invalid transfer fixture "<<std::hex<<op<<"\n";return 1;}
        uint result=arm_apply_transfer(s,t,ours[t.index]);
        if(!t.load)ours[t.index]=result;
        _armTable[((op>>16)&0xff0u)|((op>>4)&15u)](&arm,op);
        for(uint j=0;j<15;++j)if(arm_reg(s,j)!=(uint)arm.gprs[j]){
            std::cerr<<"ARM transfer register mismatch opcode "<<std::hex<<op<<" r"<<j<<"\n";return 1;
        }
        if(s.low.flags!=((uint)arm.cpsr.packed>>28)||ours[t.index]!=upstream[t.index]){
            std::cerr<<"ARM transfer RAM/flags mismatch "<<std::hex<<op<<"\n";return 1;
        }
        ++armRamCount;
    }
    if(ours!=upstream){std::cerr<<"ARM full RAM mismatch\n";return 1;}
    uint64_t mulCount=0;
    const uint mulOps[]={0xe0000392u,0xe0100392u,0xe0204392u,0xe0304392u,
        0xe0898392u,0xe0998392u,0xe0a98392u,0xe0b98392u,
        0xe0c98392u,0xe0d98392u,0xe0e98392u,0xe0f98392u};
    const uint mulEdges[]={0,1,2,0xffffu,0x10000u,0x7fffffffu,0x80000000u,0xffffffffu};
    for(uint op:mulOps)for(uint trial=0;trial<512;++trial){
        ExtendedState s{};s.low.flags=trial&15u;
        s.low.r[2]=trial<64?mulEdges[trial&7u]:rng();
        s.low.r[3]=trial<64?mulEdges[(trial>>3)&7u]:rng();
        s.low.r[4]=rng();s.r8=rng();s.r9=rng();
        ARMCore core{};
        core.memory.stall=[](ARMCore*,int32_t wait){return wait;};
        for(uint j=0;j<16;++j)core.gprs[j]=(int32_t)arm_reg(s,j);
        core.cpsr.packed=(int32_t)(s.low.flags<<28);
        // Short multiply C is undefined; match our defined preserve-C policy
        // by initializing the upstream shifter carry to incoming C.
        core.shifterCarryOut=(s.low.flags>>1)&1u;
        arm_multiply(s,op);
        _armTable[((op>>16)&0xff0u)|((op>>4)&15u)](&core,op);
        for(uint j=0;j<15;++j)if(arm_reg(s,j)!=(uint)core.gprs[j]){
            std::cerr<<"ARM multiply mismatch opcode "<<std::hex<<op<<" r"<<j<<"\n";return 1;
        }
        if(s.low.fault||s.low.steps!=1||s.low.flags!=((uint)core.cpsr.packed>>28)){
            std::cerr<<"ARM multiply flags mismatch opcode "<<std::hex<<op<<"\n";return 1;
        }
        ++mulCount;
    }
    std::cout<<"PASS: "<<armRamCount<<" ARM transfer and "<<mulCount<<" multiply comparisons against mGBA (no timing)\n";
    // Upstream real RAM multiple-transfer callbacks, bypassing timing.
    arm.memory.loadMultiple=[](ARMCore* c,uint32_t a,int mask,LSMDirection d,int*){
        return GBALoadMultiple(c,a,mask,d,nullptr);};
    arm.memory.storeMultiple=[](ARMCore* c,uint32_t a,int mask,LSMDirection d,int*){
        return GBAStoreMultiple(c,a,mask,d,nullptr);};
    uint64_t armBlockCount=0;
    for(uint pre=0;pre<2;++pre)for(uint up=0;up<2;++up)for(uint wb=0;wb<2;++wb)
    for(uint load=0;load<2;++load)for(uint trial=0;trial<256;++trial){
        ExtendedState s{};s.low.flags=trial&15u;
        for(uint r=0;r<15;++r)ext_write(s,r,rng());
        s.sp=(trial&1u?0x02002000u:0x03002000u)+((rng()&255u)<<2);
        uint mask=(rng()&0x5fffu)|1u; // exclude SP and PC
        uint op=0xe80d0000u|(pre<<24)|(up<<23)|(wb<<21)|(load<<20)|mask;
        auto b=decode_arm_block(s,op);
        if(!b.valid){std::cerr<<"invalid ARM block fixture\n";return 1;}
        for(uint r=0;r<16;++r)arm.gprs[r]=(int32_t)arm_reg(s,r);
        arm.cpsr.packed=(int32_t)(s.low.flags<<28);arm.cycles=0;
        uint address=b.startAddress;
        for(uint r=0;r<15;++r)if(b.mask&(1u<<r)){
            auto index=block_index(address);
            if(b.load)ext_write(s,r,ours[index]);else ours[index]=arm_reg(s,r);
            address+=4;
        }
        finish_arm_block(s,b);
        _armTable[((op>>16)&0xff0u)|((op>>4)&15u)](&arm,op);
        for(uint r=0;r<15;++r)if(arm_reg(s,r)!=(uint)arm.gprs[r]){
            std::cerr<<"ARM block register mismatch "<<std::hex<<op<<" r"<<r<<"\n";return 1;
        }
        if(s.low.flags!=((uint)arm.cpsr.packed>>28)||s.low.fault||s.low.steps!=1){
            std::cerr<<"ARM block flags mismatch\n";return 1;
        }
        for(uint a=b.startAddress;a<b.startAddress+4*b.count;a+=4)
            if(ours[block_index(a)]!=upstream[block_index(a)]){
                std::cerr<<"ARM block memory mismatch "<<std::hex<<op<<"\n";return 1;
            }
        ++armBlockCount;
    }
    if(ours!=upstream){std::cerr<<"ARM block full RAM mismatch\n";return 1;}
    std::cout<<"PASS: "<<armBlockCount<<" ARM block transfers against mGBA (no timing)\n";
    uint64_t b8UnalignedCount=0;
    for(uint pre=0;pre<2;++pre)for(uint up=0;up<2;++up)for(uint wb=0;wb<2;++wb)
    for(uint load=0;load<2;++load)for(uint trial=0;trial<256;++trial){
        ExtendedState s{};s.low.flags=trial&15u;
        for(uint r=0;r<15;++r)ext_write(s,r,rng());
        s.sp=(trial&1u?0x02002000u:0x03002000u)+((rng()&255u)<<2)+(trial%3u)+1u;
        uint mask=(rng()&0x5fffu)|1u; // exclude SP and PC
        uint op=0xe80d0000u|(pre<<24)|(up<<23)|(wb<<21)|(load<<20)|mask;
        auto b=decode_arm_block_bus(s,op,0u);
        if(!b.valid){std::cerr<<"invalid ARM block fixture\n";return 1;}
        for(uint r=0;r<16;++r)arm.gprs[r]=(int32_t)arm_reg(s,r);
        arm.cpsr.packed=(int32_t)(s.low.flags<<28);arm.cycles=0;
        uint address=b.startAddress;
        for(uint r=0;r<15;++r)if(b.mask&(1u<<r)){
            auto index=block_index(address);
            if(b.load)ext_write(s,r,ours[index]);else ours[index]=arm_reg(s,r);
            address+=4;
        }
        finish_arm_block_bus(s,b,0u,0x80000020u);
        _armTable[((op>>16)&0xff0u)|((op>>4)&15u)](&arm,op);
        for(uint r=0;r<15;++r)if(arm_reg(s,r)!=(uint)arm.gprs[r]){
            std::cerr<<"ARM block register mismatch "<<std::hex<<op<<" r"<<r<<"\n";return 1;
        }
        if(s.low.flags!=((uint)arm.cpsr.packed>>28)||s.low.fault||s.low.steps!=1){
            std::cerr<<"ARM block flags mismatch\n";return 1;
        }
        for(uint a=b.startAddress;a<b.startAddress+4*b.count;a+=4)
            if(ours[block_index(a)]!=upstream[block_index(a)]){
                std::cerr<<"ARM block memory mismatch "<<std::hex<<op<<"\n";return 1;
            }
        ++b8UnalignedCount;
    }
    if(ours!=upstream){std::cerr<<"ARM block full RAM mismatch\n";return 1;}
    std::cout<<"PASS: "<<b8UnalignedCount<<" unaligned ARM RAM block transfers against mGBA (no timing)\n";
    uint64_t blockCount=0;
    // Non-PC-changing block ops only; POP PC tested by independent known trace.
    for(uint op=0;op<65536;++op){
        if(!block_opcode(op)||(op&0xff00u)==0xbd00u)continue;
        for(uint trial=0;trial<4;++trial){
            ExtendedState s{};s.low.flags=trial;s.low.reserved=0;
            for(uint j=0;j<15;++j)ext_write(s,j,rng());
            uint rn=(op&0xf000u)==0xb000u?13u:(op>>8)&7u;
            ext_write(s,rn,(trial&1u?0x03001000u:0x02001000u)+((rng()&255u)<<2));
            auto b=decode_block(s,op);
            if(!b.valid)continue;
            for(uint j=0;j<16;++j)arm.gprs[j]=(int32_t)ext_read(s,j);
            arm.cpsr.packed=(int32_t)(s.low.flags<<28);arm.cycles=0;
            uint address=b.startAddress;
            for(uint r=0;r<16;++r)if(b.mask&(1u<<r)){
                auto index=block_index(address);
                if(b.load)ext_write(s,r,ours[index]);else ours[index]=ext_read(s,r);
                address+=4;
            }
            finish_block(s,b,0,32);
            _thumbTable[op>>6](&arm,op);
            for(uint j=0;j<15;++j)if(ext_read(s,j)!=(uint)arm.gprs[j]){
                std::cerr<<"block register mismatch opcode "<<std::hex<<op<<" r"<<j<<"\n";return 1;
            }
            for(uint address=b.startAddress;address<b.startAddress+b.count*4;address+=4)
                if(ours[block_index(address)]!=upstream[block_index(address)]){
                    std::cerr<<"block RAM mismatch opcode "<<std::hex<<op<<"\n";return 1;
                }
            if(s.low.fault||s.low.steps!=1||s.low.reserved!=1||
                s.low.flags!=((uint)arm.cpsr.packed>>28)){
                std::cerr<<"block state mismatch\n";return 1;
            }
            ++blockCount;
        }
    }
    if(ours!=upstream){std::cerr<<"block full RAM mismatch\n";return 1;}
    std::cout<<"PASS: "<<blockCount<<" non-PC-changing block transfers against upstream mGBA RAM and instruction handlers\n";
    // Independent mGBA LDR literal address/value check with a synthetic read callback.
    // This tests instruction semantics, not the full cartridge bus.
    arm.memory.load32=[](ARMCore*,uint32_t a,int*){return a^0x89abcdefu;};
    for(uint op=0x4800u;op<=0x4fffu;++op){
        ExtendedState s{};s.low.reserved=op&1u;s.low.flags=7;
        for(uint j=0;j<16;++j)arm.gprs[j]=(int32_t)ext_read(s,j);
        arm.cpsr.packed=(int32_t)(s.low.flags<<28);arm.cycles=0;
        uint index=literal_index(s,op);
        uint word=(0x08000000u+2u*index)^0x89abcdefu;
        apply_literal(s,op,word&0xffffu,word>>16);
        _thumbTable[op>>6](&arm,op);
        for(uint j=0;j<15;++j)if(ext_read(s,j)!=(uint)arm.gprs[j]){
            std::cerr<<"literal mismatch opcode "<<std::hex<<op<<"\n";return 1;
        }
        if(s.low.flags!=((uint)arm.cpsr.packed>>28)){std::cerr<<"literal flags mismatch\n";return 1;}
    }
    std::cout<<"PASS: 2048 literal LDR encodings against mGBA instruction address/value semantics\n";
    std::cout<<"PASS: "<<mappedCount<<" mapped Thumb memory comparisons (aligned and unaligned) against mGBA; all RAM matched (no timing)\n";
    // B14 direct independent native IRQ entry + SUBS PC,LR,#4 return.
    // Supply a harmless synthetic fetch page and no-op CPSR callback.
    static uint32_t irqFetch[64]{};
    uint64_t irqCount=0;
    for(uint trial=0;trial<1024u;++trial){
        ARMCore native{};
        native.memory.setActiveRegion=[](ARMCore* cpu,uint32_t){
            cpu->memory.activeRegion=irqFetch;cpu->memory.activeMask=0xfcu;
        };
        native.irqh.readCPSR=[](ARMCore*){};
        ExtendedState s{};IrqBank b{};
        s.padding=trial&1u;s.low.flags=trial&15u;
        uint pc=0x08000000u+4u*trial;
        s.low.reserved=mapped_half_index(pc);
        b.cpsr=(s.low.flags<<28)|(trial&2u?16u:31u)|(s.padding==0u?32u:0u)|(trial&4u?64u:0u);
        b.irqSP=0x03007fa0u;b.irqLR=rng();b.spsr=rng();
        for(uint r=0;r<15;++r){uint v=rng();ext_write(s,r,v);native.gprs[r]=(int32_t)v;}
        native.cpsr.packed=(int32_t)b.cpsr;
        native.privilegeMode=(trial&2u)?MODE_USER:MODE_SYSTEM;
        native.executionMode=s.padding?MODE_ARM:MODE_THUMB;
        native.gprs[15]=(int32_t)(pc+(s.padding?4u:2u));
        native.bankedRegisters[BANK_IRQ][0]=(int32_t)b.irqSP;
        native.bankedRegisters[BANK_IRQ][1]=(int32_t)b.irqLR;
        native.bankedSPSRs[BANK_IRQ]=(int32_t)b.spsr;
        if(!irq_enter(s,b)){std::cerr<<"B14 rejected native entry fixture\n";return 1;}
        ARMRaiseIRQ(&native);
        bool same=(uint)native.cpsr.packed==b.cpsr&&(uint)native.spsr.packed==b.spsr&&
            (uint)native.gprs[15]-4u==mapped_half_address(s.low.reserved)&&
            (uint)native.bankedRegisters[BANK_NONE][0]==b.userSP&&
            (uint)native.bankedRegisters[BANK_NONE][1]==b.userLR;
        for(uint r=0;r<15;++r)if(ext_read(s,r)!=(uint)native.gprs[r])same=false;
        if(!same){std::cerr<<"B14 native entry mismatch "<<trial<<"\n";return 1;}
        // Handler's banked SP and NZCV can change before the return.
        s.sp-=8u;native.gprs[13]=(int32_t)s.sp;
        s.low.flags=(trial+1u)&15u;b.cpsr=(b.cpsr&0x0fffffffu)|(s.low.flags<<28);
        native.cpsr.packed=(int32_t)b.cpsr;
        if(!irq_subs_return(s,b)){std::cerr<<"B14 rejected native return fixture\n";return 1;}
        const uint op=0xe25ef004u;
        _armTable[((op>>16)&0xff0u)|((op>>4)&15u)](&native,op);
        same=(uint)native.cpsr.packed==b.cpsr&&
            (uint)native.gprs[15]-(s.padding?4u:2u)==mapped_half_address(s.low.reserved)&&
            (uint)native.bankedRegisters[BANK_IRQ][0]==b.irqSP&&
            (uint)native.bankedRegisters[BANK_IRQ][1]==b.irqLR&&
            (uint)native.bankedSPSRs[BANK_IRQ]==b.spsr;
        for(uint r=0;r<15;++r)if(ext_read(s,r)!=(uint)native.gprs[r])same=false;
        if(!same){std::cerr<<"B14 native return mismatch "<<trial<<"\n";return 1;}
        irqCount+=2;
    }
    std::cout<<"PASS: "<<irqCount<<" isolated IRQ entry/return transitions against native mGBA (no cycle/event parity)\n";
}
