#define FN
#define INOUT inout
#define REF
#include "thumb_kernel.inc"
StructuredBuffer<State> initial : register(t0);
StructuredBuffer<uint> program : register(t1);
RWStructuredBuffer<State> outputStates : register(u0);
cbuffer Params : register(b0) { uint lanes; uint length; uint budget; uint branchMode; };
[numthreads(128,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (id.x >= lanes) return;
    State s = initial[id.x];
    // Runtime loop; the shared register accessors use constant indices.
    [loop] for (uint i=0; i<budget; ++i) {
        uint pc=branchMode!=0u?s.reserved:i;
        if(pc>=length) {s.fault=0xfffffffeu;break;}
        if(branchMode!=0u)branch_step(s,program[pc],length);
        else step(s,program[pc]);
        if(s.fault!=0u) break;
    }
    outputStates[id.x] = s;
}


RWStructuredBuffer<uint> scratchRam : register(u1);
[numthreads(128,1,1)]
void memory_main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=lanes)return;
    State s=initial[id.x];
    [loop] for(uint i=0;i<budget;++i) {
        if(s.fault!=0u)break;
        uint pc=s.reserved;
        if(pc>=length){s.fault=0xfffffffeu;break;}
        uint op=program[pc];
        if(memory_opcode(op)) {
            MemoryAccess a=decode_memory(s,op);
            if(a.valid==0u){s.fault=0xfffffffdu;break;}
            uint index=branchMode==2u ? (id.x/128u)*8192u+a.wordIndex*128u+(id.x%128u) : id.x*64u+a.wordIndex;
            uint value=apply_memory(s,a,scratchRam[index]);
            if(a.load==0u)scratchRam[index]=value;
        } else branch_step(s,op,length);
    }
    outputStates[id.x]=s;
}


[numthreads(128,1,1)]
void workram_main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=lanes)return;
    State s=initial[id.x];
    [loop] for(uint i=0;i<budget;++i) {
        if(s.fault!=0u)break;
        uint pc=s.reserved;
        if(pc>=length){s.fault=0xfffffffeu;break;}
        uint op=program[pc];
        if(workram_opcode(op)) {
            MemoryAccess a=decode_workram(s,op);
            if(a.valid==0u){s.fault=0xfffffffdu;break;}
            uint index=id.x*73728u+a.wordIndex;
            uint value=apply_workram(s,a,scratchRam[index]);
            if(a.load==0u)scratchRam[index]=value;
        } else branch_step(s,op,length);
    }
    outputStates[id.x]=s;
}


StructuredBuffer<ExtendedState> extendedInitial : register(t2);
RWStructuredBuffer<ExtendedState> extendedOutput : register(u2);
[numthreads(128,1,1)]
void extended_main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    [loop] for(uint i=0;i<budget;++i) {
        if(s.low.fault!=0u)break;
        uint pc=s.low.reserved;
        if(pc>=length){s.low.fault=0xfffffffeu;break;}
        uint op=program[pc];
        if(block_opcode(op)) {
            BlockTransfer b=decode_block(s,op);
            if(b.valid==0u){s.low.fault=0xfffffffdu;break;}
            uint base=id.x*73728u;
            uint target=0u;
            if((b.mask&0x8000u)!=0u){
                target=scratchRam[base+block_index(b.startAddress+(b.count-1u)*4u)];
                if(!ext_target(target,length)){s.low.fault=0xfffffffeu;break;}
            }
            uint address=b.startAddress;
            [loop] for(uint r=0u;r<16u;++r)if((b.mask&(1u<<r))!=0u){
                uint index=base+block_index(address);
                if(b.load==0u)scratchRam[index]=ext_read(s,r);
                else if(r!=15u)ext_write(s,r,scratchRam[index]);
                address+=4u;
            }
            finish_block(s,b,target,length);
        } else if(literal_opcode(op)){
            uint index=literal_index(s,op);
            if(index>=length||length-index<2u){s.low.fault=0xfffffffeu;break;}
            apply_literal(s,op,program[index],program[index+1u]);
        } else if(extended_memory_opcode(op)) {
            MemoryAccess a=decode_extended_memory(s,op);
            if(a.valid==0u){s.low.fault=0xfffffffdu;break;}
            uint index=id.x*73728u+a.wordIndex;
            uint value=apply_workram(s.low,a,scratchRam[index]);
            if(a.load==0u)scratchRam[index]=value;
        } else extended_step(s,op,length);
    }
    extendedOutput[id.x]=s;
}


[numthreads(128,1,1)]
void arm_main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    [loop] for(uint i=0;i<budget;++i){
        if(s.low.fault!=0u)break;
        uint pc=s.low.reserved;
        if(pc>=length){s.low.fault=0xfffffffeu;break;}
        arm_step(s,program[pc],length);
    }
    extendedOutput[id.x]=s;
}


[numthreads(128,1,1)]
void arm_ram_main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    [loop] for(uint i=0;i<budget;++i){
        if(s.low.fault!=0u)break;
        uint pc=s.low.reserved;
        if(pc>=length){s.low.fault=0xfffffffeu;break;}
        uint op=program[pc];
        if(arm_executes(s,op)&&arm_mul_opcode(op))arm_multiply(s,op);
        else if(arm_executes(s,op)&&arm_transfer_opcode(op)){
            ArmTransfer t=arm_decode_transfer(s,op);
            if(t.valid==0u){s.low.fault=0xfffffffdu;break;}
            uint index=id.x*73728u+t.index;
            uint value=arm_apply_transfer(s,t,scratchRam[index]);
            if(t.load==0u)scratchRam[index]=value;
        } else arm_step(s,op,length);
    }
    extendedOutput[id.x]=s;
}


[numthreads(128,1,1)]
void mixed_main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    bool timedReplay=branchMode==14u;
    bool graphicsEnabled=branchMode>=4u;
    uint base=id.x*(timedReplay?74247u:graphicsEnabled?74240u:73728u);
    bool biosEnabled=branchMode==3u||branchMode==5u||timedReplay;
    uint elapsed=0u,seq16=2u,ns16=4u,prefetch=0u,last=0u,deadline=0u,stopped=0u;
    if(timedReplay){
        elapsed=scratchRam[base+74240u];seq16=scratchRam[base+74241u];ns16=scratchRam[base+74242u];
        prefetch=scratchRam[base+74243u];last=scratchRam[base+74244u];
        deadline=scratchRam[base+74245u];stopped=scratchRam[base+74246u];
        if(!replay26_config(seq16,ns16,prefetch)||stopped>1u||(stopped!=0u&&deadline==0u)){s.low.fault=0xfffffffdu;extendedOutput[id.x]=s;return;}
    }
    uint romLength=biosEnabled?length-8192u:length;
    uint biosFlag=biosEnabled?0x40000000u:0u;
    [loop] for(uint i=0;i<budget;++i){
        if(s.low.fault!=0u||stopped!=0u)break;
        if(timedReplay&&deadline!=0u&&elapsed>=deadline){stopped=1u;break;}
        uint pc=s.low.reserved,addressPC=mapped_half_address(pc);
        uint limit=romLength|0x80000000u|biosFlag,armLimit=(romLength>>1)|0x80000000u|biosFlag;
        if(s.padding>1u||!mapped_code_target(addressPC,s.padding==1u?4u:2u,romLength*2u|biosFlag)){
            s.low.fault=0xfffffffeu;break;
        }
        uint op=0u;
        if(ram_code_region(addressPC)){
            uint word=scratchRam[base+block_index(addressPC)];
            op=s.padding==1u?word:(word>>((addressPC&2u)*8u))&65535u;
        }else{
            uint fetchIndex=bios_code_region(addressPC)?romLength+(addressPC>>1):pc;
            op=program[fetchIndex]&65535u;
            if(s.padding==1u)op|=(program[fetchIndex+1u]&65535u)<<16;
        }
        uint replayCost=0u,nextLast=last;
        if(timedReplay){
            if(register_cycle_shape(s,op)!=0xffffffffu){
                if(!replay26_register_step(s,op,romLength,seq16,ns16,elapsed,last,deadline,stopped))break;
                continue;
            }
            replayCost=replay26_memory_cost(s,op,romLength,seq16,ns16,prefetch,nextLast);
            if(replayCost==0u||elapsed>0xffffffffu-replayCost){s.low.fault=0xfffffffdu;break;}
            if(replay27_blocked(elapsed,replayCost,deadline)){stopped=1u;break;}
        }
        // BIOS data is only visible to code currently executing inside BIOS.
        uint dataLimit=romLength|(bios_code_region(addressPC)?biosFlag:0u)|(graphicsEnabled?0x20000000u:0u);
        if(s.padding==1u){
            s.low.reserved=pc>>1;
            if(arm_executes(s,op)&&(op&0x0ffffff0u)==0x012fff10u){
                uint target=arm_reg(s,op&15u);
                s.low.reserved=pc;
                mixed_bx_target(s,target,limit);
                continue;
            }
            if(arm_executes(s,op)&&arm_block_opcode(op)){
                ArmBlock b=decode_arm_block_bus(s,op,dataLimit);
                if(b.valid==0u)s.low.fault=0xfffffffdu;
                else {
                    uint address=b.startAddress,kind=arm_block_bus_kind(address,dataLimit);
                    uint target=0u;
                    if(b.load!=0u&&(b.mask&0x8000u)!=0u){
                        uint a=address+4u*(b.count-1u);
                        if(kind==1u||kind==4u)target=scratchRam[base+mixed_data_index(a)];
                        else{
                            uint ix=kind==2u?romLength+(a>>1):rom_data_word(a,dataLimit)*2u;
                            target=rom_join_word(program[ix],program[ix+1u]);
                        }
                        if(!arm_block_pc_target(target,armLimit)){
                            s.low.fault=0xfffffffeu;s.low.reserved=pc;break;
                        }
                    }
                    [loop] for(uint r=0u;r<16u;++r)if((b.mask&(1u<<r))!=0u){
                        if(b.load==0u)scratchRam[base+mixed_data_index(address)]=arm_block_store_value(s,r);
                        else if(r!=15u){
                            uint value=0u;
                            if(kind==1u||kind==4u)value=scratchRam[base+mixed_data_index(address)];
                            else{
                                uint ix=kind==2u?romLength+(address>>1):rom_data_word(address,dataLimit)*2u;
                                value=rom_join_word(program[ix],program[ix+1u]);
                            }
                            ext_write(s,r,value);
                        }
                        address+=4u;
                    }
                    finish_arm_block_bus(s,b,target,armLimit);
                }
            } else if(arm_executes(s,op)&&arm_mul_opcode(op))arm_multiply(s,op);
            else if(arm_executes(s,op)&&arm_transfer_opcode(op)){
                uint address=0xffffffffu;
                ArmTransfer t=arm_decode_bus(s,op,dataLimit,address);
                if(t.valid==0u)s.low.fault=0xfffffffdu;
                else if(bios_code_region(address)||rom_data_region(address)){
                    uint index=t.index*2u+(bios_code_region(address)?romLength:0u);
                    arm_apply_transfer(s,t,rom_join_word(program[index],program[index+1u]));
                } else{
                    uint index=base+t.index;
                    uint value=arm_apply_transfer(s,t,scratchRam[index]);
                    if(t.load==0u)scratchRam[index]=value;
                }
            } else arm_step(s,op,armLimit);
            s.low.reserved*=2u;
        } else {
            if((op&0xff87u)==0x4700u){
                mixed_bx_target(s,ext_read(s,(op>>3)&15u),limit);
            } else if(block_opcode(op)){
                BlockTransfer b=decode_block(s,op);
                if(b.valid==0u){s.low.fault=0xfffffffdu;break;}
                uint target=0u;
                if((b.mask&0x8000u)!=0u){
                    target=scratchRam[base+block_index(b.startAddress+(b.count-1u)*4u)];
                    if(!ext_target(target,limit)){s.low.fault=0xfffffffeu;break;}
                }
                uint address=b.startAddress;
                [loop] for(uint r=0u;r<16u;++r)if((b.mask&(1u<<r))!=0u){
                    uint index=base+block_index(address);
                    if(b.load==0u)scratchRam[index]=ext_read(s,r);
                    else if(r!=15u)ext_write(s,r,scratchRam[index]);
                    address+=4u;
                }
                finish_block(s,b,target,limit);
            } else if(literal_opcode(op)){
                uint address=(ext_pc(s)&~3u)+((op&255u)<<2);
                if(ram_code_region(address)){
                    uint word=scratchRam[base+block_index(address)];
                    apply_literal(s,op,word&65535u,word>>16);
                }else{
                    uint index=literal_index(s,op);
                    if(bios_code_region(address)&&bios_code_region(addressPC)&&biosEnabled){
                        index=romLength+(address>>1);
                    }else if(index>=romLength||romLength-index<2u){s.low.fault=0xfffffffeu;break;}
                    apply_literal(s,op,program[index],program[index+1u]);
                }
            } else if(extended_memory_opcode(op)){
                uint address=0xffffffffu;
                MemoryAccess a=decode_extended_bus(s,op,dataLimit,address);
                if(a.valid==0u){s.low.fault=0xfffffffdu;break;}
                if(bios_code_region(address)||rom_data_region(address)){
                    uint index=a.wordIndex*2u+(bios_code_region(address)?romLength:0u);
                    apply_workram(s.low,a,rom_join_word(program[index],program[index+1u]));
                } else{
                    uint index=base+a.wordIndex;
                    uint value=apply_workram(s.low,a,scratchRam[index]);
                    if(a.load==0u)scratchRam[index]=value;
                }
            } else extended_step(s,op,limit);
        }
        if(timedReplay&&s.low.fault==0u){elapsed+=replayCost;last=nextLast;}
    }
    if(timedReplay){scratchRam[base+74240u]=elapsed;scratchRam[base+74244u]=last;scratchRam[base+74246u]=stopped;}
    extendedOutput[id.x]=s;
}

[numthreads(128,1,1)]
void clock_main(uint3 id : SV_DispatchThreadID){
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    [loop] for(uint i=0u;i<budget;++i){
        clock_advance(s);
        if(s.low.fault!=0u)break;
    }
    extendedOutput[id.x]=s;
}

// B10 private clock storage uses the existing 64-word scratch stride.
// Words 0..14: clock registers; 15..19: flags, elapsed, steps, fault, padding.
// The program prefix supplies explicit fixed wait counts for this test path.
ExtendedState fifo19_load(uint base){
    // FXC requires a fully initialized inout struct. Load every member
    // directly rather than forcing an unroll of dynamic register setters.
    ExtendedState q;
    q.low.r[0]=scratchRam[base+0u];
    q.low.r[1]=scratchRam[base+1u];
    q.low.r[2]=scratchRam[base+2u];
    q.low.r[3]=scratchRam[base+3u];
    q.low.r[4]=scratchRam[base+4u];
    q.low.r[5]=scratchRam[base+5u];
    q.low.r[6]=scratchRam[base+6u];
    q.low.r[7]=scratchRam[base+7u];
    q.r8=scratchRam[base+8u];
    q.r9=scratchRam[base+9u];
    q.r10=scratchRam[base+10u];
    q.r11=scratchRam[base+11u];
    q.r12=scratchRam[base+12u];
    q.sp=scratchRam[base+13u];
    q.lr=scratchRam[base+14u];
    q.low.flags=scratchRam[base+15u];q.low.reserved=scratchRam[base+16u];
    q.low.steps=scratchRam[base+17u];q.low.fault=scratchRam[base+18u];q.padding=scratchRam[base+19u];
    return q;
}
void fifo19_save(uint base,ExtendedState q){
    scratchRam[base+0u]=q.low.r[0];
    scratchRam[base+1u]=q.low.r[1];
    scratchRam[base+2u]=q.low.r[2];
    scratchRam[base+3u]=q.low.r[3];
    scratchRam[base+4u]=q.low.r[4];
    scratchRam[base+5u]=q.low.r[5];
    scratchRam[base+6u]=q.low.r[6];
    scratchRam[base+7u]=q.low.r[7];
    scratchRam[base+8u]=q.r8;
    scratchRam[base+9u]=q.r9;
    scratchRam[base+10u]=q.r10;
    scratchRam[base+11u]=q.r11;
    scratchRam[base+12u]=q.r12;
    scratchRam[base+13u]=q.sp;
    scratchRam[base+14u]=q.lr;
    scratchRam[base+15u]=q.low.flags;scratchRam[base+16u]=q.low.reserved;
    scratchRam[base+17u]=q.low.steps;scratchRam[base+18u]=q.low.fault;scratchRam[base+19u]=q.padding;
}
void fifo19_read_burst(uint base,inout ExtendedState q){
    uint address=q.r10;
    fifo19_refill(q,scratchRam[base+block_index(address)],scratchRam[base+block_index(address+4u)],
        scratchRam[base+block_index(address+8u)],scratchRam[base+block_index(address+12u)]);
}

bool fifo21_service(uint ramBase,ExtendedState hw,inout ExtendedState q){
    uint refill=0u;
    if(!fifo21_prepare(hw,q,refill))return false;
    if(refill!=0u)fifo19_read_burst(ramBase,q);
    return true;
}
[numthreads(128,1,1)]
void timed_main(uint3 id : SV_DispatchThreadID){
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x],hw=s;
    bool ramEnabled=branchMode>=6u;
    bool audioEnabled=branchMode==13u;
    bool unified=branchMode==12u||audioEnabled;
    bool dmaEnabled=branchMode==10u||branchMode==11u||unified;
    bool romDmaEnabled=branchMode==11u||unified;
    bool irqEnabled=branchMode==9u||unified;
    bool ioEnabled=branchMode>=7u;
    bool controlEnabled=branchMode>=8u;
    uint base=id.x*(audioEnabled?98890u:unified?98850u:dmaEnabled?98844u:irqEnabled?73754u:ramEnabled?73748u:64u),words=length-4u-(irqEnabled?8192u:0u);
    uint bankOffset=unified?98844u:73748u;
    ExtendedState qa=s,qb=s;
    if(audioEnabled){
        qa=fifo19_load(base+98850u);qb=fifo19_load(base+98870u);
    }
    ExtendedState d=s;d.padding=3u;d.low.steps=0u;
    if(dmaEnabled){
        [unroll] for(uint r=0u;r<8u;++r)d.low.r[r]=scratchRam[base+98836u+r];
    }
    IrqBank bank;
    bank.cpsr=0u;bank.userSP=0u;bank.userLR=0u;bank.irqSP=0u;bank.irqLR=0u;bank.spsr=0u;
    if(irqEnabled){
        uint bi=base+bankOffset;
        bank.cpsr=scratchRam[bi];bank.userSP=scratchRam[bi+1u];bank.userLR=scratchRam[bi+2u];
        bank.irqSP=scratchRam[bi+3u];bank.irqLR=scratchRam[bi+4u];bank.spsr=scratchRam[bi+5u];
    }
    [unroll] for(uint r=0u;r<15u;++r)ext_write(hw,r,scratchRam[base+r]);
    hw.low.flags=scratchRam[base+15u];hw.low.reserved=scratchRam[base+16u];
    hw.low.steps=scratchRam[base+17u];hw.low.fault=scratchRam[base+18u];hw.padding=scratchRam[base+19u];
    [loop] for(uint i=0u;i<budget;++i){
        if(s.low.fault!=0u)break;
        // Drain pending timer samples before the next CPU/DMA work unit.
        // A then B is a deterministic model, not native audio arbitration.
        if(audioEnabled){
            if(!fifo19_valid(qa)||!fifo19_valid(qb)){s.low.fault=0xfffffffdu;break;}
            if(fifo21_pending(hw,qa)!=0u){
                if(!fifo21_service(base+20u,hw,qa)){s.low.fault=0xfffffffdu;break;}
                continue;
            }
            if(fifo21_pending(hw,qb)!=0u){
                if(!fifo21_service(base+20u,hw,qb)){s.low.fault=0xfffffffdu;break;}
                continue;
            }
        }
        if(dmaEnabled){
            if((d.low.r[3]&0x8000u)!=0u){
                uint a=d.low.r[0],dst=d.low.r[1],bytes=(d.low.r[3]&1024u)!=0u?4u:2u;
                uint count=d.low.r[2],control=d.low.r[3],sm=(control>>7)&3u,dm=(control>>5)&3u;
                if(count==0u||count>4096u||(control&~0xc5e0u)!=0u||sm>=3u||dm>=3u||
                    !dma18_source(a,sm,bytes,count,romDmaEnabled?words:0u)||!dma17_destination(dst,dm,bytes,count)){
                    s.low.fault=0xfffffffdu;break;
                }
                uint ix=base+20u+dma17_index(dst);
                uint value=0u;
                if(a>=0x08000000u&&a<0x0a000000u){
                    uint ri=4u+((a-0x08000000u)>>1);
                    value=program[ri]&65535u;
                    if(bytes==4u)value|=(program[ri+1u]&65535u)<<16;
                }else value=dma_read_unit(scratchRam[base+20u+block_index(a)],a,bytes);
                uint result=dma_write_unit(scratchRam[ix],value,dst,bytes);
                if(!dma17_beat(d,hw,program[0],program[1],program[2],program[3])){s.low.fault=0xfffffffdu;break;}
                scratchRam[ix]=result;
                if(unified)dma20_latch(hw,d);
                continue;
            }
            if(unified)dma20_latch(hw,d);
            else if(d.low.r[4]!=0u){s.low.fault=0xfffffff6u;break;}
        }
        if(irqEnabled){
            if(!irq_state_valid(s,bank)){s.low.fault=0xfffffff6u;break;}
            if(timer_irq_pending(hw)&&(bank.cpsr&128u)==0u){
                if(!timed_irq_enter(s,hw,bank,words))break;
                continue;
            }
            uint address=mapped_half_address(s.low.reserved);
            if((bank.cpsr&31u)==18u){
                if(!bios_code_region(address)||(address&3u)!=0u||address>0x3ffcu){
                    s.low.fault=0xfffffffeu;break;
                }
                uint ix=4u+words+(address>>1);
                uint handlerOp=(program[ix]&65535u)|((program[ix+1u]&65535u)<<16);
                if(!timed_irq_handler_step(s,hw,bank,handlerOp,words,program[0],program[1],program[2],program[3]))break;
                continue;
            }
            uint mode=bank.cpsr&31u;
            if(mode!=16u&&mode!=31u){s.low.fault=0xfffffff6u;break;}
        }else if(controlEnabled&&timer_irq_pending(hw)){s.low.fault=0xfffffff6u;break;}
        uint pc=s.low.reserved;
        if(s.padding>1u||pc>=words||(s.padding==1u&&((pc&1u)!=0u||words-pc<2u))){
            s.low.fault=0xfffffffeu;break;
        }
        uint op=program[4u+pc]&65535u;
        if(s.padding==1u)op|=(program[5u+pc]&65535u)<<16;
        if(dmaEnabled&&dma17_mmio(s,op)!=0xffffffffu){
            if(!dma17_program(s,hw,d,op,program[1],romDmaEnabled?words:0u))break;
        }else if(controlEnabled&&timer_control_address(s,op)!=0xffffffffu){
            if(!timed_timer_control_step(s,hw,op,program[1]))break;
        }else if(ioEnabled&&timed_io_address(s,op)!=0xffffffffu){
            if(!timed_io_step(s,hw,op,program[1]))break;
        }else if(ramEnabled&&register_cycle_shape(s,op)==0xffffffffu){
            TimedRamAccess a=timed_ram_access(s,op);
            if(a.valid==0u||a.index>=73728u){s.low.fault=0xfffffffdu;break;}
            uint ix=base+20u+a.index,oldWord=scratchRam[ix],newWord=oldWord;
            if(!timed_ram_step(s,hw,op,oldWord,newWord,program[1],program[3]))break;
            if(a.load==0u)scratchRam[ix]=newWord;
        }else if(!timed_register_step(s,hw,op,words,program[0],program[1],program[2],program[3]))break;
        if(irqEnabled)irq_sync_status(s,bank);
    }
    if(audioEnabled){fifo19_save(base+98850u,qa);fifo19_save(base+98870u,qb);}
    if(dmaEnabled){
        [unroll] for(uint r=0u;r<8u;++r)scratchRam[base+98836u+r]=d.low.r[r];
    }
    if(irqEnabled){
        uint bi=base+bankOffset;
        scratchRam[bi]=bank.cpsr;scratchRam[bi+1u]=bank.userSP;scratchRam[bi+2u]=bank.userLR;
        scratchRam[bi+3u]=bank.irqSP;scratchRam[bi+4u]=bank.irqLR;scratchRam[bi+5u]=bank.spsr;
    }
    [unroll] for(uint r=0u;r<15u;++r)scratchRam[base+r]=ext_read(hw,r);
    scratchRam[base+15u]=hw.low.flags;scratchRam[base+16u]=hw.low.reserved;
    scratchRam[base+17u]=hw.low.steps;scratchRam[base+18u]=hw.low.fault;scratchRam[base+19u]=hw.padding;
    extendedOutput[id.x]=s;
}

// Separate B14 state-transition harness: command 0=IRQ entry, 1=SUBS return.
// One private six-word bank record per 64-word scratch lane.
[numthreads(128,1,1)]
void irq_main(uint3 id : SV_DispatchThreadID){
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    uint base=id.x*64u;
    IrqBank b;
    b.cpsr=scratchRam[base];b.userSP=scratchRam[base+1u];b.userLR=scratchRam[base+2u];
    b.irqSP=scratchRam[base+3u];b.irqLR=scratchRam[base+4u];b.spsr=scratchRam[base+5u];
    [loop] for(uint i=0u;i<budget;++i){
        if(s.low.fault!=0u||s.low.steps>=length)break;
        uint command=program[s.low.steps];
        if(command==0u){if(!irq_enter(s,b))break;}
        else if(command==1u){if(!irq_subs_return(s,b))break;}
        else{s.low.fault=0xfffffffbu;break;}
    }
    scratchRam[base]=b.cpsr;scratchRam[base+1u]=b.userSP;scratchRam[base+2u]=b.userLR;
    scratchRam[base+3u]=b.irqSP;scratchRam[base+4u]=b.irqLR;scratchRam[base+5u]=b.spsr;
    extendedOutput[id.x]=s;
}

// B16 resident DMA work units. Preflight the entire remaining range before
// any writes. A single lane transfers serially to preserve overlap semantics.
[numthreads(128,1,1)]
void dma_main(uint3 id : SV_DispatchThreadID){
    if(id.x>=lanes)return;
    ExtendedState s=extendedInitial[id.x];
    uint base=id.x*73728u;
    if(s.low.fault==0u&&(s.low.r[3]&0x8000u)!=0u){
        if(!dma_valid(s))s.low.fault=0xfffffffdu;
        else {
            [loop] for(uint i=0u;i<budget&&s.low.r[2]!=0u;++i){
                uint a=s.low.r[0],d=s.low.r[1],bytes=(s.low.r[3]&1024u)!=0u?4u:2u;
                uint value=dma_read_unit(scratchRam[base+block_index(a)],a,bytes);
                uint ix=base+block_index(d);
                scratchRam[ix]=dma_write_unit(scratchRam[ix],value,d,bytes);
                dma_finish_unit(s);
            }
        }
    }
    extendedOutput[id.x]=s;
}

// B19 two private audio queues and shared timer clock per lane. Read-only
// work RAM at words 0..73727, queue records at 73728 and 73748.
[numthreads(128,1,1)]
void fifo_main(uint3 id : SV_DispatchThreadID){
    if(id.x>=lanes)return;
    uint base=id.x*73768u;
    ExtendedState hw=extendedInitial[id.x],a=fifo19_load(base+73728u),b=fifo19_load(base+73748u);
    [loop] for(uint i=0u;i<budget;++i){
        if(hw.low.fault!=0u)break;
        uint mask=0u;
        if(!fifo19_tick(hw,a,b,mask)){hw.low.fault=0xfffffffdu;break;}
        if((mask&1u)!=0u)fifo19_read_burst(base,a);
        if((mask&2u)!=0u)fifo19_read_burst(base,b);
    }
    fifo19_save(base+73728u,a);fifo19_save(base+73748u,b);
    extendedOutput[id.x]=hw;
}
