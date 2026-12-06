// Independently compare our CPU semantics against the pinned upstream mGBA
// instruction table. Deliberately no ROM, memory bus, or user data.
#include "thumb_cpu.hpp"
#include <mgba/internal/arm/arm.h>
#include <mgba/internal/arm/isa-thumb.h>
#include <iostream>
#include <random>
int main() {
    std::mt19937 rng(0x61726d37);
    uint64_t count=0;
    const uint edges[]={0,1,0x7fffffff,0x80000000u,0xffffffffu,31,32,0xfffffffeu};
    for(uint op=0;op<65536;++op) {
        if(!supported(op))continue;
        for(unsigned trial=0;trial<32;++trial) {
            State s{}; ARMCore core{};
            for(int j=0;j<8;++j) {
                s.r[j]=trial<16?edges[(trial+j)%8]:rng();
                core.gprs[j]=static_cast<int32_t>(s.r[j]);
            }
            s.flags=trial&15u;core.cpsr.packed=static_cast<int32_t>(s.flags<<28);
            step(s,op);
            _thumbTable[op>>6](&core,op);
            if(s.flags!=(static_cast<uint>(core.cpsr.packed)>>28)||s.steps!=1||s.fault) {
                std::cerr<<"flags/fault mismatch opcode "<<std::hex<<op<<" trial "<<trial<<"\n";return 1;
            }
            for(int j=0;j<8;++j)if(s.r[j]!=static_cast<uint>(core.gprs[j])) {
                std::cerr<<"register mismatch opcode "<<std::hex<<op<<" trial "<<trial<<" r"<<j<<"\n";return 1;
            }
            ++count;
        }
    }
    std::cout<<"PASS: "<<count<<" instruction/state comparisons against mGBA 0.10.5 (registers and NZCV only)\n";
}
