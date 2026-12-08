#include "thumb_cpu.hpp"
#include "replay_packet.hpp"
#include "hybrid_backend.hpp"
#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <memory>
#include <array>
#include <set>
#include <random>
#include <stdexcept>
#include <string>
#include <thread>
#include <type_traits>
#include <vector>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
#endif

using Clock=std::chrono::steady_clock;
static double seconds(Clock::time_point start) {
    return std::chrono::duration<double>(Clock::now()-start).count();
}
static void require(bool b,const char* message) { if(!b) throw std::runtime_error(message); }
static constexpr size_t ramWords=64;
static constexpr size_t workramWords=73728; // 256 KiB EWRAM + 32 KiB IWRAM
// Tile-local transposition keeps adjacent lanes' same-address accesses contiguous.
static size_t tiled_index(size_t lane,size_t word) {
    return (lane/128)*128*ramWords+word*128+lane%128;
}
static std::vector<uint> tile_ram(const std::vector<uint>& flat,size_t lanes) {
    require(flat.size()==lanes*ramWords,"invalid flat RAM");
    std::vector<uint> tiled(((lanes+127)/128)*128*ramWords,0xdeadbeefu);
    for(size_t i=0;i<lanes;++i)for(size_t w=0;w<ramWords;++w)
        tiled[tiled_index(i,w)]=flat[i*ramWords+w];
    return tiled;
}
static void untile_ram(const std::vector<uint>& tiled,std::vector<uint>& flat,size_t lanes) {
    require(flat.size()==lanes*ramWords&&tiled.size()==((lanes+127)/128)*128*ramWords,"invalid tiled RAM");
    for(size_t i=0;i<lanes;++i)for(size_t w=0;w<ramWords;++w)
        flat[i*ramWords+w]=tiled[tiled_index(i,w)];
    for(size_t i=lanes;i<((lanes+127)/128)*128;++i)for(size_t w=0;w<ramWords;++w)
        require(tiled[tiled_index(i,w)]==0xdeadbeefu,"GPU wrote padding lane");
}
static void workram_step(State& s,uint op,uint* ram,uint words) {
    if(s.fault)return;
    if(s.reserved>=words){s.fault=0xfffffffeu;return;}
    if(!workram_opcode(op)){branch_step(s,op,words);return;}
    auto a=decode_workram(s,op);
    if(!a.valid){s.fault=0xfffffffdu;return;}
    auto value=apply_workram(s,a,ram[a.wordIndex]);
    if(!a.load)ram[a.wordIndex]=value;
}
static void memory_step(State& s,uint op,uint* ram,uint words) {
    if(s.fault)return;
    if(s.reserved>=words){s.fault=0xfffffffeu;return;}
    if(!memory_opcode(op)){branch_step(s,op,words);return;}
    auto a=decode_memory(s,op);
    if(!a.valid){s.fault=0xfffffffdu;return;}
    auto value=apply_memory(s,a,ram[a.wordIndex]);
    if(!a.load)ram[a.wordIndex]=value;
}
static std::vector<ExtendedState> extended_cpu(const std::vector<ExtendedState>& in,
    const std::vector<uint>& code,uint budget,std::vector<uint>& ram) {
    require(ram.size()==in.size()*workramWords,"extended RAM dimensions");
    auto out=in;
    for(size_t i=0;i<out.size();++i) {
        auto& s=out[i];auto* mem=ram.data()+i*workramWords;
        for(uint j=0;j<budget&&!s.low.fault;++j) {
            uint pc=s.low.reserved;
            if(pc>=code.size()){s.low.fault=0xfffffffeu;break;}
            uint op=code[pc];
            if(block_opcode(op)) {
                auto b=decode_block(s,op);
                if(!b.valid){s.low.fault=0xfffffffdu;break;}
                uint target=0;
                if(b.mask&0x8000u){
                    target=mem[block_index(b.startAddress+(b.count-1u)*4u)];
                    if(!ext_target(target,(uint)code.size())){s.low.fault=0xfffffffeu;break;}
                }
                uint address=b.startAddress;
                for(uint r=0;r<16;++r)if(b.mask&(1u<<r)){
                    auto index=block_index(address);
                    if(!b.load)mem[index]=ext_read(s,r);
                    else if(r!=15)ext_write(s,r,mem[index]);
                    address+=4;
                }
                finish_block(s,b,target,(uint)code.size());
            } else if(literal_opcode(op)){
                auto index=literal_index(s,op);
                if(index>=code.size()||code.size()-index<2){s.low.fault=0xfffffffeu;break;}
                apply_literal(s,op,code[index],code[index+1]);
            } else if(extended_memory_opcode(op)) {
                auto a=decode_extended_memory(s,op);
                if(!a.valid){s.low.fault=0xfffffffdu;break;}
                auto value=apply_workram(s.low,a,mem[a.wordIndex]);
                if(!a.load)mem[a.wordIndex]=value;
            } else extended_step(s,op,(uint)code.size());
        }
    }
    return out;
}
static std::vector<ExtendedState> arm_cpu(const std::vector<ExtendedState>& in,
    const std::vector<uint>& code,uint budget,unsigned workers=1){
    auto out=in;
    workers=std::max(1u,std::min(workers,(unsigned)out.size()));
    auto work=[&](size_t first,size_t last){
        for(size_t i=first;i<last;++i)for(uint j=0;j<budget&&!out[i].low.fault;++j){
            auto& s=out[i];
            if(s.low.reserved>=code.size()){s.low.fault=0xfffffffeu;break;}
            arm_step(s,code[s.low.reserved],(uint)code.size());
        }
    };
    if(workers==1)work(0,out.size());else{
        std::vector<std::thread> ts;
        for(unsigned i=0;i<workers;++i)ts.emplace_back(work,out.size()*i/workers,out.size()*(i+1)/workers);
        for(auto& t:ts)t.join();
    }
    return out;
}
static std::vector<ExtendedState> arm_ram_cpu(const std::vector<ExtendedState>& in,
    const std::vector<uint>& code,uint budget,std::vector<uint>& ram){
    require(ram.size()==in.size()*workramWords,"ARM RAM dimensions");
    auto out=in;
    for(size_t i=0;i<out.size();++i){
        auto& s=out[i];auto* mem=ram.data()+i*workramWords;
        for(uint j=0;j<budget&&!s.low.fault;++j){
            if(s.low.reserved>=code.size()){s.low.fault=0xfffffffeu;break;}
            uint op=code[s.low.reserved];
            if(arm_executes(s,op)&&arm_mul_opcode(op))arm_multiply(s,op);
            else if(arm_executes(s,op)&&arm_transfer_opcode(op)){
                auto t=arm_decode_transfer(s,op);
                if(!t.valid){s.low.fault=0xfffffffdu;break;}
                auto value=arm_apply_transfer(s,t,mem[t.index]);
                if(!t.load)mem[t.index]=value;
            } else arm_step(s,op,(uint)code.size());
        }
    }
    return out;
}
static std::vector<ExtendedState> mixed_cpu(const std::vector<ExtendedState>& in,
    const std::vector<uint>& code,uint budget,std::vector<uint>& ram,bool biosEnabled=false,bool graphicsEnabled=false,bool timedReplay=false){
    require(!timedReplay||(biosEnabled&&graphicsEnabled),"timed replay mode");
    size_t stride=workramWords+(graphicsEnabled?512u:0u)+(timedReplay?7u:0u);
    require(ram.size()==in.size()*stride,"mixed RAM dimensions");
    require(!biosEnabled||code.size()>8192,"missing BIOS image");
    const uint romLength=(uint)code.size()-(biosEnabled?8192u:0u);
    const uint biosFlag=biosEnabled?0x40000000u:0u;
    auto out=in;
    for(size_t i=0;i<out.size();++i){
        auto& s=out[i];auto* mem=ram.data()+i*stride;
        if(timedReplay&&(!replay26_config(mem[74241u],mem[74242u],mem[74243u])||mem[74246u]>1u||(mem[74246u]!=0u&&mem[74245u]==0u))){s.low.fault=0xfffffffdu;continue;}
        for(uint j=0;j<budget&&!s.low.fault;++j){
            if(timedReplay){
                if(mem[74246u])break;
                if(mem[74245u]&&mem[74240u]>=mem[74245u]){mem[74246u]=1u;break;}
            }
            uint pc=s.low.reserved,words=romLength,addressPC=mapped_half_address(pc);
            uint limit=words|0x80000000u|biosFlag,armLimit=(words>>1)|0x80000000u|biosFlag;
            if(s.padding>1||!mapped_code_target(addressPC,s.padding==1?4u:2u,words*2u|biosFlag)){
                s.low.fault=0xfffffffeu;break;
            }
            uint op=0;
            if(ram_code_region(addressPC)){
                uint word=mem[block_index(addressPC)];
                op=s.padding==1?word:(word>>((addressPC&2u)*8u))&65535u;
            }else{
                uint fetchIndex=bios_code_region(addressPC)?romLength+(addressPC>>1):pc;
                op=code[fetchIndex]&65535u;
                if(s.padding==1)op|=(code[fetchIndex+1]&65535u)<<16;
            }
            uint replayCost=0u,nextLast=timedReplay?mem[74244u]:0u;
            if(timedReplay){
                if(register_cycle_shape(s,op)!=0xffffffffu){
                    if(!replay26_register_step(s,op,romLength,mem[74241u],mem[74242u],mem[74240u],mem[74244u],mem[74245u],mem[74246u]))break;
                    continue;
                }
                replayCost=replay26_memory_cost(s,op,romLength,mem[74241u],mem[74242u],mem[74243u],nextLast);
                if(!replayCost||mem[74240u]>0xffffffffu-replayCost){s.low.fault=0xfffffffdu;break;}
                if(replay27_blocked(mem[74240u],replayCost,mem[74245u])){mem[74246u]=1u;break;}
            }
            uint dataLimit=romLength|(bios_code_region(addressPC)?biosFlag:0u)|(graphicsEnabled?0x20000000u:0u);
            if(s.padding==1){
                s.low.reserved=pc>>1;
                if(arm_executes(s,op)&&(op&0x0ffffff0u)==0x012fff10u){
                    uint target=arm_reg(s,op&15u);s.low.reserved=pc;
                    mixed_bx_target(s,target,limit);continue;
                }
                if(arm_executes(s,op)&&arm_block_opcode(op)){
                    auto b=decode_arm_block_bus(s,op,dataLimit);
                    if(!b.valid)s.low.fault=0xfffffffdu;
                    else{
                        uint address=b.startAddress,kind=arm_block_bus_kind(address,dataLimit);
                        auto read=[&](uint a){
                            if(kind==1u||kind==4u)return mem[mixed_data_index(a)];
                            uint ix=kind==2u?romLength+(a>>1):rom_data_word(a,dataLimit)*2u;
                            return rom_join_word(code[ix],code[ix+1u]);
                        };
                        uint target=0;
                        if(b.load&&(b.mask&0x8000u)){
                            target=read(address+4u*(b.count-1u));
                            if(!arm_block_pc_target(target,armLimit)){
                                s.low.fault=0xfffffffeu;s.low.reserved=pc;break;
                            }
                        }
                        for(uint r=0;r<16;++r)if(b.mask&(1u<<r)){
                            if(!b.load)mem[mixed_data_index(address)]=arm_block_store_value(s,r);
                            else if(r!=15u)ext_write(s,r,read(address));
                            address+=4;
                        }
                        finish_arm_block_bus(s,b,target,armLimit);
                    }
                } else if(arm_executes(s,op)&&arm_mul_opcode(op))arm_multiply(s,op);
                else if(arm_executes(s,op)&&arm_transfer_opcode(op)){
                    uint address=0xffffffffu;
                    auto t=arm_decode_bus(s,op,dataLimit,address);
                    if(!t.valid)s.low.fault=0xfffffffdu;
                    else if(bios_code_region(address)||rom_data_region(address)){
                        auto index=t.index*2+(bios_code_region(address)?romLength:0u);
                        arm_apply_transfer(s,t,rom_join_word(code[index],code[index+1]));
                    } else{
                        auto value=arm_apply_transfer(s,t,mem[t.index]);
                        if(!t.load)mem[t.index]=value;
                    }
                } else arm_step(s,op,armLimit);
                s.low.reserved*=2;
            } else {
                if((op&0xff87u)==0x4700u)mixed_bx_target(s,ext_read(s,(op>>3)&15u),limit);
                else if(block_opcode(op)){
                    auto b=decode_block(s,op);
                    if(!b.valid){s.low.fault=0xfffffffdu;break;}
                    uint target=0;
                    if(b.mask&0x8000u){
                        target=mem[block_index(b.startAddress+(b.count-1)*4)];
                        if(!ext_target(target,limit)){s.low.fault=0xfffffffeu;break;}
                    }
                    uint address=b.startAddress;
                    for(uint r=0;r<16;++r)if(b.mask&(1u<<r)){
                        auto index=block_index(address);
                        if(!b.load)mem[index]=ext_read(s,r);
                        else if(r!=15)ext_write(s,r,mem[index]);
                        address+=4;
                    }
                    finish_block(s,b,target,limit);
                } else if(literal_opcode(op)){
                    uint address=(ext_pc(s)&~3u)+((op&255u)<<2);
                    if(ram_code_region(address)){
                        uint word=mem[block_index(address)];
                        apply_literal(s,op,word&65535u,word>>16);
                    }else{
                        uint index=literal_index(s,op);
                        if(bios_code_region(address)&&bios_code_region(addressPC)&&biosEnabled){
                            index=romLength+(address>>1);
                        }else if(index>=words||words-index<2){s.low.fault=0xfffffffeu;break;}
                        apply_literal(s,op,code[index],code[index+1]);
                    }
                } else if(extended_memory_opcode(op)){
                    uint address=0xffffffffu;
                    auto a=decode_extended_bus(s,op,dataLimit,address);
                    if(!a.valid){s.low.fault=0xfffffffdu;break;}
                    if(bios_code_region(address)||rom_data_region(address)){
                        auto index=a.wordIndex*2+(bios_code_region(address)?romLength:0u);
                        apply_workram(s.low,a,rom_join_word(code[index],code[index+1]));
                    } else{
                        auto value=apply_workram(s.low,a,mem[a.wordIndex]);
                        if(!a.load)mem[a.wordIndex]=value;
                    }
                } else extended_step(s,op,limit);
            }
            if(timedReplay&&!s.low.fault){mem[74240u]+=replayCost;mem[74244u]=nextLast;}
        }
    }
    return out;
}
static void vectors() {
    // Verify layout round trip, padding, and tile boundary independently of D3D.
    std::vector<uint> flat(129*ramWords);
    for(size_t i=0;i<flat.size();++i)flat[i]=(uint)i;
    auto tiled=tile_ram(flat,129);
    require(tiled[0]==0&&tiled[1]==64&&tiled[128]==1&&tiled[8192]==8192,"tile addressing");
    std::vector<uint> restored(flat.size());
    untile_ram(tiled,restored,129);require(restored==flat,"tile round trip");
    State s{}; s.r[0]=0x7fffffff; step(s,0x3001);
    require(s.r[0]==0x80000000u && s.flags==9,"ADD signed overflow");
    s={}; s.r[0]=0xffffffff; step(s,0x3001);
    require(s.r[0]==0 && s.flags==6,"ADD carry");
    s={}; step(s,0x3801); require(s.r[0]==0xffffffffu && s.flags==8,"SUB borrow");
    s={}; s.r[0]=0x80000000u; step(s,0x3801);
    require(s.r[0]==0x7fffffffu && s.flags==3,"SUB signed overflow");
    s={}; s.r[1]=0x80000000u; s.flags=1; step(s,0x0808);
    require(s.r[0]==0 && s.flags==7,"LSR zero means 32");
    s={}; s.r[1]=0x80000000u; s.flags=1; step(s,0x1008);
    require(s.r[0]==0xffffffffu && s.flags==11,"ASR zero means 32");
    s={}; s.r[1]=0; s.flags=3; step(s,0x0008);
    require(s.r[0]==0 && s.flags==7,"LSL zero preserves carry");
    s={}; s.r[0]=7; step(s,0x2807); require(s.r[0]==7 && s.flags==6,"CMP no write");
    s={};s.r[0]=0xffffffffu;s.r[1]=0;s.flags=2;step(s,0x4148);
    require(s.r[0]==0&&s.flags==6,"ADC carry from carry-in");
    s={};s.r[0]=0x80000000u;s.r[1]=0;s.flags=0;step(s,0x4188);
    require(s.r[0]==0x7fffffffu&&s.flags==3,"SBC borrow and overflow");
    s={};s.r[0]=0x80000001u;s.r[1]=32;s.flags=1;step(s,0x41c8);
    require(s.r[0]==0x80000001u&&s.flags==11,"ROR multiple of 32");
    s={};s.r[0]=0x80000000u;s.r[1]=255;step(s,0x4108);
    require(s.r[0]==0xffffffffu&&s.flags==10,"register ASR >32");
    s={};s.r[0]=0xffffffffu;s.r[1]=2;s.flags=3;step(s,0x4348);
    require(s.r[0]==0xfffffffeu&&s.flags==11,"MUL low word");
    s={};s.r[1]=0x80000000u;step(s,0x4248);
    require(s.r[0]==0x80000000u&&s.flags==9,"NEG overflow");
    auto before=s; step(s,0xe000); require(s.fault==0xe001 && s.steps==before.steps,"unsupported stops");
    auto stopped=s; step(s,0x2000); require(identical(s,stopped),"fault is sticky");
    // Independent truth-table masks indexed by the NZCV nibble.
    const uint masks[]={0xf0f0,0x0f0f,0xcccc,0x3333,0xff00,0x00ff,0xaaaa,0x5555,
                        0x0c0c,0xf3f3,0xaa55,0x55aa,0x0a05,0xf5fa};
    for(uint cond=0;cond<14;++cond)for(uint flags=0;flags<16;++flags) {
        s={};s.flags=flags;s.reserved=10;
        branch_step(s,0xd000u|(cond<<8)|3u,64);
        require(s.reserved==((masks[cond]&(1u<<flags))?15u:11u)&&s.flags==flags&&s.steps==1&&!s.fault,"conditional branch");
    }
    s={};s.reserved=4;branch_step(s,0xe7fa,8);
    require(s.reserved==0&&s.steps==1&&!s.fault,"negative branch");
    s={};branch_step(s,0xe7fc,8);
    require(s.fault==0xfffffffeu&&s.steps==0,"negative out-of-range branch");
    s={};branch_step(s,0xdf00,8);
    require(s.fault==0xdf01u&&s.steps==0,"SWI unsupported");
    s={};s.reserved=7;branch_step(s,0x2000,8);
    require(s.reserved==8&&s.steps==1&&!s.fault,"next PC");
    branch_step(s,0x2000,8);
    require(s.fault==0xfffffffeu&&s.steps==1,"fetch bounds");
    uint ram[64]={};ram[0]=0x11223344u;
    s={};s.r[1]=0x02000000u;s.flags=11;
    memory_step(s,0x680a,ram,32); // LDR r2,[r1]
    require(s.r[2]==0x11223344u&&s.flags==11,"word load");
    memory_step(s,0x3201,ram,32);
    memory_step(s,0x600a,ram,32); // STR r2,[r1]
    memory_step(s,0x704a,ram,32); // STRB r2,[r1,#1]
    memory_step(s,0x880b,ram,32); // LDRH r3,[r1]
    require(ram[0]==0x11224545u&&s.r[3]==0x4545u&&s.steps==5&&s.reserved==5,"little endian RAM trace");
    s.r[1]=0x020000ffu;
    memory_step(s,0x780b,ram,32);
    require(!s.fault&&s.r[3]==0,"last byte load");
    auto prev=s;
    memory_step(s,0x880b,ram,32);
    require(s.fault==0xfffffffdu&&s.steps==prev.steps&&s.reserved==prev.reserved,"unaligned halfword fault");
    s={};s.r[1]=0xffffffffu;
    memory_step(s,0x684a,ram,32);
    require(s.fault==0xfffffffdu&&!s.steps,"address overflow rejected");
    s={};s.r[1]=0x020000fcu;s.r[2]=0xabcdef01u;
    memory_step(s,0x600a,ram,32);
    require(ram[63]==0xabcdef01u&&!s.fault,"last word store");
    memory_step(s,0x604a,ram,32);
    require(s.fault==0xfffffffdu&&ram[63]==0xabcdef01u,"no cross-lane store");
    std::vector<uint> wram(workramWords);
    s={};s.r[1]=0x0203fffcu;s.r[2]=0x89abcdefu;s.flags=7;
    workram_step(s,0x600a,wram.data(),32);
    require(wram[65535]==0x89abcdefu&&s.flags==7,"last EWRAM word");
    s.r[1]=0x02fffffcu;
    workram_step(s,0x680b,wram.data(),32);
    require(s.r[3]==0x89abcdefu,"EWRAM mirror");
    s.r[1]=0x03007ffcu;
    workram_step(s,0x600a,wram.data(),32);
    require(wram.back()==0x89abcdefu,"last IWRAM word");
    s.r[1]=0x03fffffcu;s.r[4]=0;
    workram_step(s,0x5f0b,wram.data(),32); // LDRSH r3,[r1,r4]
    require(s.r[3]==0xffffcdefu,"signed mirrored IWRAM halfword");
    workram_step(s,0x570b,wram.data(),32); // LDRSB r3,[r1,r4]
    require(s.r[3]==0xffffffefu,"signed byte");
    s.r[4]=1;
    workram_step(s,0x5f0b,wram.data(),32);
    require(!s.fault&&s.r[3]==0xffffffcdu,"odd LDRSH sign extends byte");
    s={};s.r[1]=0x03007ffdu;
    workram_step(s,0x680b,wram.data(),32);
    require(!s.fault&&s.r[3]==0xef89abcdu,"unaligned LDR rotates word");
    workram_step(s,0x880b,wram.data(),32);
    require(s.r[3]==0xef0000cdu,"unaligned LDRH rotates zero-extended halfword");
    s.r[2]=0x12345678u;
    workram_step(s,0x600a,wram.data(),32);
    require(wram.back()==0x12345678u,"unaligned STR aligns down");
    s={};s.r[1]=0x04000000u;
    workram_step(s,0x680a,wram.data(),32);
    require(s.fault==0xfffffffdu&&!s.steps,"MMIO not implemented");
    // A7 independently known PC/stack/subroutine values.
    ExtendedState e{};e.sp=0x03007f00u;e.low.r[0]=0x11223344u;e.low.flags=9;
    extended_step(e,0x4680,32); // MOV r8,r0
    require(e.r8==0x11223344u&&e.low.flags==9,"high MOV");
    extended_step(e,0x44c0,32); // ADD r8,r8
    require(e.r8==0x22446688u&&e.low.flags==9,"high ADD");
    extended_step(e,0xa101,32); // ADD r1,PC,#4 at 0x08000004
    require(e.low.r[1]==0x0800000cu,"PC aligned address");
    extended_step(e,0xb081,32);
    require(e.sp==0x03007efcu,"SP subtraction");
    extended_step(e,0xf000,32);
    require(e.lr==0x0800000cu,"BL prefix");
    extended_step(e,0xf802,32);
    require(e.low.reserved==8&&e.lr==0x0800000du,"BL suffix link and target");
    extended_step(e,0x4770,32);
    require(e.low.reserved==6&&e.low.steps==7,"BX LR Thumb return");
    e={};e.low.r[0]=0x08000000u;
    extended_step(e,0x4700,32);
    require(e.low.fault==0xfffffffcu&&!e.low.steps,"ARM mode fail closed");
    e={};e.lr=0x09000000u;
    extended_step(e,0xf800,32);
    require(e.low.fault==0xfffffffeu&&e.lr==0x09000000u,"BL bad target atomic fault");
    e={};e.low.reserved=8;
    extended_step(e,0xf7ff,32);
    require(e.lr==0x07fff014u,"negative BL prefix");
    e={};e.sp=0x03007f00u;e.low.r[2]=0xabcdef01u;
    std::vector<uint> extRam(workramWords);
    auto ext=extended_cpu({e},{0x9201,0x9b01},2,extRam).front();
    require(ext.low.r[3]==0xabcdef01u&&extRam[65536+0x7f04/4]==0xabcdef01u,"SP relative transfer");
}
static std::vector<State> cpu_run(const std::vector<State>& in,const std::vector<uint>& program,unsigned workers,uint budget=0,std::vector<uint>* ram=nullptr,bool fullRam=false) {
    auto out=in;
    const size_t stride=fullRam?workramWords:ramWords;
    if(ram)require(ram->size()==in.size()*stride&&budget>0,"invalid CPU RAM dimensions");
    workers=std::max(1u,std::min(workers,(unsigned)in.size()));
    auto work=[&](size_t first,size_t last) {
        for(size_t i=first;i<last;++i) {
            auto& s=out[i];
            if(budget==0) {
                for(uint op:program) {step(s,op);if(s.fault)break;}
            } else {
                for(uint j=0;j<budget && !s.fault;++j) {
                    if(s.reserved>=program.size()){s.fault=0xfffffffeu;break;}
                    if(ram&&fullRam)workram_step(s,program[s.reserved],ram->data()+i*stride,(uint)program.size());
                    else if(ram)memory_step(s,program[s.reserved],ram->data()+i*stride,(uint)program.size());
                    else branch_step(s,program[s.reserved],(uint)program.size());
                }
            }
        }
    };
    if(workers==1)work(0,in.size());
    else {
        std::vector<std::thread> threads;
        for(unsigned i=0;i<workers;++i)threads.emplace_back(work,in.size()*i/workers,in.size()*(i+1)/workers);
        for(auto& t:threads)t.join();
    }
    return out;
}
template<class S>
static void compare(const std::vector<S>& a,const std::vector<S>& b) {
    require(a.size()==b.size(),"result length mismatch");
    for(size_t i=0;i<a.size();++i)
        if(!identical(a[i],b[i]))throw std::runtime_error("state mismatch at lane "+std::to_string(i));
}
static void report(const char* label,double elapsed,size_t lanes,size_t ops,const char* isa="Thumb") {
    std::cout<<label<<": "<<elapsed<<" s, "<<(double(lanes)*ops/std::max(elapsed,1e-9))/1e6
             <<" million synthetic "<<isa<<" instructions/s\n";
}
#ifdef _WIN32
static void check(HRESULT hr,const char* message) {
    if(FAILED(hr))throw std::runtime_error(std::string(message)+" HRESULT "+std::to_string((unsigned long)hr));
}
class DirectCompute {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<ID3D11ComputeShader> shader,memoryShader,workramShader,extendedShader,armShader,armRamShader,mixedShader,clockShader,timedShader,irqShader,dmaShader,fifoShader;
    // B30: immutable program buffer and reusable exact-size lane batches.
    // Each batch size has a separate cache, avoiding stale inactive lanes.
    static constexpr uint deltaCapacity=4096u,deltaBufferWords=1u+2u*deltaCapacity;
    ComPtr<ID3D11ComputeShader> deltaShader;
    struct ChainBuffers {
        ComPtr<ID3D11Buffer> input,output,ram,constants,stateRead,ramRead;
        ComPtr<ID3D11Buffer> beforeRam,delta,deltaRead;
        ComPtr<ID3D11ShaderResourceView> inputView,beforeView,ramReadView;
        ComPtr<ID3D11UnorderedAccessView> deltaView;
        ComPtr<ID3D11UnorderedAccessView> outputView,ramView;
        // Last confirmed complete readback for this exact buffer set.
        std::vector<uint> ramShadow;
    };
    std::array<std::array<ChainBuffers,16>,3> chainBatches;
    ComPtr<ID3D11Buffer> chainProgram;
    ComPtr<ID3D11ShaderResourceView> chainCodeView;
    uint chainCodeWords=0;
    std::array<HybridTransferStats,3> chainStatsByMode{};
public:
    HybridTransferStats chain_stats(size_t mode=0)const{return chainStatsByMode.at(mode);}
    void reset_chain_schedule(bool selectiveReadback){
        if(selectiveReadback&&!deltaShader){
            // Exact full-word comparison on the GPU against the just-uploaded input.
            // One bounded global list, overflow is explicit and never silently truncated.
            static const char source[]=R"hlsl(
StructuredBuffer<uint> beforeRam : register(t0);
StructuredBuffer<uint> afterRam : register(t1);
RWStructuredBuffer<uint> changes : register(u0);
cbuffer Params : register(b0) { uint lanes; uint length; uint budget; uint branchMode; };
[numthreads(128,1,1)]
void main(uint3 id : SV_DispatchThreadID){
    uint ix=id.x;
    if(ix>=lanes*74247u)return;
    uint value=afterRam[ix];
    if(value!=beforeRam[ix]){
        uint slot;
        InterlockedAdd(changes[0],1u,slot);
        if(slot<4096u){changes[1u+2u*slot]=ix;changes[2u+2u*slot]=value;}
    }
}
)hlsl";
            ComPtr<ID3DBlob> code,errors;
            auto hr=D3DCompile(source,sizeof(source)-1u,"B37 exact RAM delta",nullptr,nullptr,"main","cs_5_0",
                D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
            if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
            check(hr,"Compile exact RAM delta shader");
            check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&deltaShader),"Create exact RAM delta shader");
        }
        require(bool(chainProgram),"chain program not prepared");
        // Reuse device/shader/immutable program, but start each trial with cold RAM caches.
        for(auto& batch:chainBatches)for(auto& b:batch)b=ChainBuffers{};
        const auto uploads=chainStatsByMode[0].codeUploads,bytes=chainStatsByMode[0].codeBytes;
        chainStatsByMode={};chainStatsByMode[0].codeUploads=uploads;chainStatsByMode[0].codeBytes=bytes;
    }
    void prepare_chain(const std::vector<uint>& program){
        require(!chainProgram&&program.size()>8192u&&program.size()<=16785408u,"invalid immutable chain program");
        D3D11_BUFFER_DESC d{};d.ByteWidth=(UINT)(program.size()*sizeof(uint));
        d.Usage=D3D11_USAGE_IMMUTABLE;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        d.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;d.StructureByteStride=sizeof(uint);
        D3D11_SUBRESOURCE_DATA initial{};initial.pSysMem=program.data();
        check(device->CreateBuffer(&d,&initial,&chainProgram),"Create persistent chain program");
        D3D11_SHADER_RESOURCE_VIEW_DESC sd{};sd.Format=DXGI_FORMAT_UNKNOWN;
        sd.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;sd.Buffer.NumElements=(UINT)program.size();
        check(device->CreateShaderResourceView(chainProgram.Get(),&sd,&chainCodeView),"Create persistent chain code view");
        chainCodeWords=(uint)program.size();
        ++chainStatsByMode[0].codeUploads;chainStatsByMode[0].codeBytes=d.ByteWidth;
    }
    std::vector<ExtendedState> run_chain(const std::vector<ExtendedState>& in,uint budget,std::vector<uint>& ram,size_t mode,bool selective=false,uint chunks=1u){
        require(chunks>=1u&&chunks<=32u&&budget<=256u/chunks,"B38 invalid resident chunk workload");
        auto pathStart=Clock::now();
        require(mode<chainBatches.size(),"invalid chain upload mode");
        auto& chainStats=chainStatsByMode[mode];
        require(chainProgram&&mixedShader&&in.size()>=1u&&in.size()<=chainBatches[mode].size()&&budget&&budget<=256u&&
            ram.size()==in.size()*74247u,"invalid cached chain batch");
        const UINT stateBytes=(UINT)(in.size()*sizeof(ExtendedState)),ramBytes=(UINT)(ram.size()*sizeof(uint));
        auto& b=chainBatches[mode][in.size()-1u];
        if(!b.input){
            auto make=[&](UINT bytes,UINT stride,UINT bind,bool staging,ComPtr<ID3D11Buffer>& out){
                D3D11_BUFFER_DESC d{};d.ByteWidth=bytes;d.Usage=staging?D3D11_USAGE_STAGING:D3D11_USAGE_DEFAULT;
                d.BindFlags=bind;d.CPUAccessFlags=staging?D3D11_CPU_ACCESS_READ:0;
                if(stride){d.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;d.StructureByteStride=stride;}
                check(device->CreateBuffer(&d,nullptr,&out),"Create reusable chain buffer");
            };
            make(stateBytes,sizeof(ExtendedState),D3D11_BIND_SHADER_RESOURCE,false,b.input);
            make(stateBytes,sizeof(ExtendedState),D3D11_BIND_UNORDERED_ACCESS,false,b.output);
            make(ramBytes,sizeof(uint),D3D11_BIND_UNORDERED_ACCESS|(selective?D3D11_BIND_SHADER_RESOURCE:0u),false,b.ram);
            make(16u,0u,D3D11_BIND_CONSTANT_BUFFER,false,b.constants);
            make(stateBytes,0u,0u,true,b.stateRead);make(ramBytes,0u,0u,true,b.ramRead);
            D3D11_SHADER_RESOURCE_VIEW_DESC sd{};sd.Format=DXGI_FORMAT_UNKNOWN;
            sd.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;sd.Buffer.NumElements=(UINT)in.size();
            check(device->CreateShaderResourceView(b.input.Get(),&sd,&b.inputView),"Create reusable chain input view");
            D3D11_UNORDERED_ACCESS_VIEW_DESC ud{};ud.Format=DXGI_FORMAT_UNKNOWN;
            ud.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;ud.Buffer.NumElements=(UINT)in.size();
            check(device->CreateUnorderedAccessView(b.output.Get(),&ud,&b.outputView),"Create reusable chain output view");
            ud.Buffer.NumElements=(UINT)ram.size();
            check(device->CreateUnorderedAccessView(b.ram.Get(),&ud,&b.ramView),"Create reusable chain RAM view");
            if(selective){
                require(bool(deltaShader),"delta shader not ready");
                make(ramBytes,sizeof(uint),D3D11_BIND_SHADER_RESOURCE,false,b.beforeRam);
                make(deltaBufferWords*sizeof(uint),sizeof(uint),D3D11_BIND_UNORDERED_ACCESS,false,b.delta);
                make(deltaBufferWords*sizeof(uint),0u,0u,true,b.deltaRead);
                sd.Buffer.NumElements=(UINT)ram.size();
                check(device->CreateShaderResourceView(b.beforeRam.Get(),&sd,&b.beforeView),"Create before RAM view");
                check(device->CreateShaderResourceView(b.ram.Get(),&sd,&b.ramReadView),"Create after RAM view");
                ud.Buffer.NumElements=deltaBufferWords;
                check(device->CreateUnorderedAccessView(b.delta.Get(),&ud,&b.deltaView),"Create delta list view");
            }
            ++chainStats.bufferSets;
        }
        // Refresh ALL active state/RAM words, including stopped/faulted lanes
        // and timing fields. No reliance on previous contents or lane ordering.
        uint params[4]={(uint)in.size(),chainCodeWords,budget,14u};
        context->UpdateSubresource(b.input.Get(),0,nullptr,in.data(),0,0);
        // B31: compare against actual GPU readback, never assume native RAM is unchanged.
        // Exact batch-shape cache may reorder lanes; compare every word including timing.
        constexpr size_t pageWords=1024u;
        std::vector<std::pair<size_t,size_t>> dirty;
        size_t dirtyWords=0;
        if(mode!=0u&&b.ramShadow.size()==ram.size()){
            for(size_t first=0;first<ram.size();first+=pageWords){
                size_t end=std::min(first+pageWords,ram.size());
                if(std::memcmp(ram.data()+first,b.ramShadow.data()+first,(end-first)*sizeof(uint))==0)continue;
                dirtyWords+=end-first;
                if(!dirty.empty()&&dirty.back().second==first)dirty.back().second=end;
                else dirty.emplace_back(first,end);
            }
        }
        // Mode 2 trades a little redundant data for fewer D3D11 calls.
        // Merge gaps of <=64 KiB; if >4 ranges or >50% of RAM remain, use full upload.
        if(mode==2u&&!dirty.empty()){
            std::vector<std::pair<size_t,size_t>> merged;
            for(const auto& range:dirty){
                if(!merged.empty()&&range.first-merged.back().second<=16u*pageWords)
                    merged.back().second=range.second;
                else merged.push_back(range);
            }
            dirty.swap(merged);dirtyWords=0;
            for(const auto& range:dirty)dirtyWords+=range.second-range.first;
        }
        chainStats.ramBaselineBytes+=ramBytes;
        uint64_t actualRamBytes=0;
        if(mode==0u||b.ramShadow.size()!=ram.size()||dirtyWords>ram.size()/2u||dirty.size()>(mode==2u?4u:32u)){
            context->UpdateSubresource(b.ram.Get(),0,nullptr,ram.data(),0,0);
            actualRamBytes=ramBytes;++chainStats.fullRamUploads;
        }else{
            for(const auto& range:dirty){
                D3D11_BOX box{};
                box.left=(UINT)(range.first*sizeof(uint));box.right=(UINT)(range.second*sizeof(uint));
                box.bottom=1;box.back=1;
                context->UpdateSubresource(b.ram.Get(),0,&box,ram.data()+range.first,0,0);
                actualRamBytes+=box.right-box.left;
            }
            ++chainStats.partialRamUploads;
            chainStats.ramUpdateRanges+=dirty.size();
            if(dirty.empty())++chainStats.emptyRamUploads;
        }
        chainStats.ramUploadBytes+=actualRamBytes;
        if(selective)context->CopyResource(b.beforeRam.Get(),b.ram.Get());
        context->UpdateSubresource(b.constants.Get(),0,nullptr,params,0,0);
        ID3D11ShaderResourceView* views[]={nullptr,chainCodeView.Get(),b.inputView.Get()};
        ID3D11UnorderedAccessView* outputs[]={nullptr,b.ramView.Get(),b.outputView.Get()};
        ID3D11Buffer* cb[]={b.constants.Get()};
        ID3D11ShaderResourceView* emptyViews[3]={};ID3D11UnorderedAccessView* emptyOut[3]={};
        ID3D11Buffer* emptyCB[]={nullptr};
        // Each chunk starts with the prior GPU output. All RAM, timing and
        // sticky stop/fault fields remain resident. No host Map or upload here.
        for(uint chunk=0;chunk<chunks;++chunk){
            if(chunk)context->CopyResource(b.input.Get(),b.output.Get());
            context->CSSetShader(mixedShader.Get(),nullptr,0);
            context->CSSetConstantBuffers(0,1,cb);
            context->CSSetShaderResources(0,3,views);context->CSSetUnorderedAccessViews(0,3,outputs,nullptr);
            context->Dispatch(((UINT)in.size()+127u)/128u,1,1);
            context->CSSetShaderResources(0,3,emptyViews);context->CSSetUnorderedAccessViews(0,3,emptyOut,nullptr);
            context->CSSetConstantBuffers(0,1,emptyCB);context->CSSetShader(nullptr,nullptr,0);
        }
        // B37: scan every word against its exact pre-dispatch GPU copy.
        // No heuristics, opcode-derived dirty marks, or hash collisions.
        context->CopyResource(b.stateRead.Get(),b.output.Get());
        constexpr UINT deltaBytes=deltaBufferWords*sizeof(uint);
        uint64_t primaryBytes=stateBytes;
        bool audit=false;
        if(selective){
            const UINT zero[4]={0,0,0,0};
            context->ClearUnorderedAccessViewUint(b.deltaView.Get(),zero);
            ID3D11ShaderResourceView* deltaInputs[]={b.beforeView.Get(),b.ramReadView.Get()};
            ID3D11UnorderedAccessView* deltaOutputs[]={b.deltaView.Get()};
            context->CSSetShader(deltaShader.Get(),nullptr,0);
            context->CSSetConstantBuffers(0,1,cb);
            context->CSSetShaderResources(0,2,deltaInputs);context->CSSetUnorderedAccessViews(0,1,deltaOutputs,nullptr);
            context->Dispatch(((UINT)ram.size()+127u)/128u,1,1);
            context->CSSetShaderResources(0,3,emptyViews);context->CSSetUnorderedAccessViews(0,3,emptyOut,nullptr);
            context->CSSetConstantBuffers(0,1,emptyCB);context->CSSetShader(nullptr,nullptr,0);
            context->CopyResource(b.deltaRead.Get(),b.delta.Get());
            primaryBytes+=deltaBytes;
        }else context->CopyResource(b.ramRead.Get(),b.ram.Get());
        std::vector<ExtendedState> result(in.size());D3D11_MAPPED_SUBRESOURCE mapped{};
        check(context->Map(b.stateRead.Get(),0,D3D11_MAP_READ,0,&mapped),"Cached chain state readback");
        std::memcpy(result.data(),mapped.pData,stateBytes);context->Unmap(b.stateRead.Get(),0);
        if(selective){
            std::vector<uint> changes(deltaBufferWords);
            check(context->Map(b.deltaRead.Get(),0,D3D11_MAP_READ,0,&mapped),"Delta list readback");
            std::memcpy(changes.data(),mapped.pData,deltaBytes);context->Unmap(b.deltaRead.Get(),0);
            require(changes[0]<=ram.size(),"B37 impossible delta count");
            chainStats.deltaWords+=changes[0];
            if(changes[0]<=deltaCapacity){
                for(uint i=0;i<changes[0];++i){
                    uint ix=changes[1u+2u*i],value=changes[2u+2u*i];
                    require(ix<ram.size()&&ram[ix]!=value,"B37 invalid or duplicate delta entry");
                    ram[ix]=value;
                }
                ++chainStats.deltaReadbacks;audit=true;
            }else{
                ++chainStats.deltaOverflows;
                context->CopyResource(b.ramRead.Get(),b.ram.Get());
            }
        }
        if(!audit){
            check(context->Map(b.ramRead.Get(),0,D3D11_MAP_READ,0,&mapped),"Cached chain RAM readback");
            std::memcpy(ram.data(),mapped.pData,ramBytes);context->Unmap(b.ramRead.Get(),0);
            primaryBytes+=ramBytes;
        }
        check(device->GetDeviceRemovedReason(),"Cached chain device removed");
        if(mode!=0u)b.ramShadow=ram;
        chainStats.primaryReadbackPathSeconds+=seconds(pathStart);
        // Mandatory independent complete readback on every compact result in
        // this diagnostic. Account separately; it is NOT a production speedup.
        if(audit){
            auto auditStart=Clock::now();
            context->CopyResource(b.ramRead.Get(),b.ram.Get());
            check(context->Map(b.ramRead.Get(),0,D3D11_MAP_READ,0,&mapped),"B37 full RAM audit");
            bool equal=std::memcmp(ram.data(),mapped.pData,ramBytes)==0;
            context->Unmap(b.ramRead.Get(),0);
            require(equal,"B37 compact/full RAM readback mismatch");
            check(device->GetDeviceRemovedReason(),"B37 audit device removed");
            ++chainStats.deltaAudits;chainStats.auditReadbackBytes+=ramBytes;
            chainStats.readbackAuditSeconds+=seconds(auditStart);
        }
        ++chainStats.dispatches;chainStats.uploadBytes+=uint64_t(stateBytes)+actualRamBytes+sizeof(params);
        chainStats.readbackBaselineBytes+=uint64_t(stateBytes)+ramBytes;
        chainStats.readbackBytes+=primaryBytes;
        return result;
    }
    // Packaged bytecode is built from the same checked-out shader and include.
    // Custom shader names and source-only developer runs compile as before.
    static ComPtr<ID3DBlob> mixed_bytecode(const std::filesystem::path& source,bool allowPackaged){
        ComPtr<ID3DBlob> code,errors;
        auto packaged=source.parent_path()/"mixed_main.cso";
        if(allowPackaged&&source.filename()=="thumb_compute.hlsl"&&std::filesystem::exists(packaged)){
            check(D3DReadFileToBlob(packaged.c_str(),&code),"Read packaged mixed shader");
            std::cout<<"MIXED_SHADER source=packaged_bytecode"<<std::endl;
        }else{
            std::cout<<"MIXED_SHADER source=runtime_compile"<<std::endl;
            auto hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
                "mixed_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
            if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
            check(hr,"Compile mixed shader");
        }
        return code;
    }
    explicit DirectCompute(const std::filesystem::path& source,bool warp,int adapterIndex,bool mixedOnly=false) {
        ComPtr<IDXGIAdapter1> adapter;
        if(!warp) {
            ComPtr<IDXGIFactory1> factory;
            check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"DXGI factory");
            SIZE_T best=0;
            for(UINT i=0;;++i) {
                ComPtr<IDXGIAdapter1> candidate;
                HRESULT hr=factory->EnumAdapters1(i,&candidate);
                if(hr==DXGI_ERROR_NOT_FOUND)break;
                check(hr,"Enumerate adapter");
                DXGI_ADAPTER_DESC1 d{}; check(candidate->GetDesc1(&d),"Adapter description");
                if(d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)continue;
                std::wcout<<L"Adapter "<<i<<L": "<<d.Description<<L" ("<<(d.DedicatedVideoMemory/(1024*1024))<<L" MiB dedicated)\n";
                if(adapterIndex>=0 ? (int)i==adapterIndex : (!adapter || d.DedicatedVideoMemory>best)) {
                    adapter=candidate;best=d.DedicatedVideoMemory;
                }
            }
            require(bool(adapter),"No requested hardware D3D11 adapter");
            DXGI_ADAPTER_DESC1 d{}; check(adapter->GetDesc1(&d),"Selected adapter description");
            std::wcout<<L"Selected hardware adapter: "<<d.Description<<L"\n";
        } else std::cout<<"WARP software validation only (NOT GPU performance)\n";
        D3D_FEATURE_LEVEL requested=D3D_FEATURE_LEVEL_11_0,actual{};
        if(mixedOnly)std::cout<<"CHAIN_INIT stage=device_begin"<<std::endl;
        check(D3D11CreateDevice(adapter.Get(),warp?D3D_DRIVER_TYPE_WARP:D3D_DRIVER_TYPE_UNKNOWN,
              nullptr,0,&requested,1,D3D11_SDK_VERSION,&device,&actual,&context),"Create compute device");
        ComPtr<ID3DBlob> code,errors;
        if(mixedOnly){
            std::cout<<"CHAIN_INIT stage=compile_begin"<<std::endl;
            code=mixed_bytecode(source,true);
            std::cout<<"CHAIN_INIT stage=compile_done"<<std::endl;
            check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&mixedShader),"Create hybrid mixed shader");
            std::cout<<"CHAIN_INIT stage=shader_ready"<<std::endl;
            return;
        }
        auto hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
                 "main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile compute shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),"Create compute shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "memory_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile memory shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&memoryShader),"Create memory shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "workram_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile mapped RAM shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&workramShader),"Create mapped RAM shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "extended_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile extended Thumb shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&extendedShader),"Create extended Thumb shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "arm_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile ARM shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&armShader),"Create ARM shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "arm_ram_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile ARM RAM shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&armRamShader),"Create ARM RAM shader");
        code.Reset();errors.Reset();
        code=mixed_bytecode(source,true);
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&mixedShader),"Create mixed-mode shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "clock_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile hardware clock shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&clockShader),"Create hardware clock shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "timed_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile timed register shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&timedShader),"Create timed register shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "irq_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile IRQ transition shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&irqShader),"Create IRQ transition shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "dma_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile immediate DMA shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&dmaShader),"Create immediate DMA shader");
        code.Reset();errors.Reset();
        hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            "fifo_main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile direct sound FIFO shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&fifoShader),"Create direct sound FIFO shader");
    }
    template<class S>
    std::vector<S> run(const std::vector<S>& in,const std::vector<uint>& program,uint budget=0,std::vector<uint>* ram=nullptr,unsigned dispatches=1,bool tiled=false,bool fullRam=false,bool armMode=false,bool mixedMode=false,bool biosEnabled=false,bool clockMode=false,bool graphicsEnabled=false,bool timedMode=false,bool timedMemory=false,bool timedIo=false,bool timedControl=false,bool irqMode=false,bool timedIrq=false,bool dmaMode=false,bool timedDma=false,bool romDma=false,bool fifoMode=false,bool unifiedMode=false,bool integratedAudio=false,bool timedReplay=false) {
        constexpr bool ext=std::is_same<S,ExtendedState>::value;
        require(!timedReplay||(mixedMode&&fullRam&&biosEnabled&&graphicsEnabled&&!timedMode),"invalid timed replay dimensions");
        require(!integratedAudio||unifiedMode,"invalid integrated audio dimensions");
        require(!unifiedMode||(timedIrq&&timedDma&&romDma&&!fifoMode),"invalid unified mode dimensions");
        require(!fifoMode||(ext&&fullRam&&ram&&budget&&!tiled&&!armMode&&!mixedMode&&!biosEnabled&&!clockMode&&!graphicsEnabled&&!timedMode&&!irqMode&&!dmaMode&&!romDma),"invalid FIFO dimensions");
        require(!romDma||timedDma,"invalid ROM DMA dimensions");
        require(!timedDma||(timedControl&&(!timedIrq||unifiedMode)&&!dmaMode),"invalid timed DMA dimensions");
        require(!dmaMode||(ext&&fullRam&&ram&&budget&&!tiled&&!armMode&&!mixedMode&&!biosEnabled&&!clockMode&&!graphicsEnabled&&!timedMode&&!irqMode),"invalid DMA dimensions");
        require(!timedIrq||(timedControl&&program.size()>8196u&&((program.size()-8196u)&1u)==0u),"invalid timed IRQ dimensions");
        require(!irqMode||(ext&&ram&&budget&&!fullRam&&!tiled&&!armMode&&!mixedMode&&!biosEnabled&&!clockMode&&!graphicsEnabled&&!timedMode&&!timedControl&&!timedIo&&!timedMemory),"invalid IRQ harness dimensions");
        require(!timedControl||timedIo,"invalid timed control dimensions");
        require(!timedIo||timedMemory,"invalid timed IO dimensions");
        require(!timedMemory||(timedMode&&ram&&in.size()<=256),"invalid timed memory dimensions");
        require(!timedMode||(ext&&ram&&budget&&program.size()>4&&!tiled&&!fullRam&&!armMode&&!mixedMode&&!biosEnabled&&!clockMode&&!graphicsEnabled),"invalid timed mode dimensions");
        require(!graphicsEnabled||(mixedMode&&fullRam&&ram&&!clockMode),"invalid graphics memory dimensions");
        require(!clockMode||(ext&&budget&&!ram&&!fullRam&&!tiled&&!armMode&&!mixedMode&&!biosEnabled),"invalid clock dimensions");
        require(!biosEnabled||(mixedMode&&program.size()>8192&&!tiled),"invalid BIOS image parameters");
        require(!mixedMode||(ext&&ram&&fullRam&&budget&&!armMode),"mixed mode dimensions");
        require(!armMode||(ext&&budget&&(!ram||fullRam)),"ARM mode dimensions");
        require(!ext||armMode||clockMode||timedMode||irqMode||(fullRam&&ram&&budget),"extended mode requires mapped RAM");
        require(!fullRam||(ram&&!tiled&&in.size()<=256),"mapped RAM work limit");
        require(dispatches>=1&&dispatches<=4&&(!tiled||ram)&&
                (dispatches==1||((ram||armMode||clockMode)&&budget>0)),"invalid resident compute parameters");
        std::vector<uint> packedRam;
        if(tiled)packedRam=tile_ram(*ram,in.size());
        auto* gpuRam=tiled?&packedRam:ram;
        auto buffer=[&](UINT bytes,UINT stride,UINT bind,const void* data) {
            D3D11_BUFFER_DESC d{};d.ByteWidth=bytes;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=bind;
            d.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;d.StructureByteStride=stride;
            D3D11_SUBRESOURCE_DATA initial{};initial.pSysMem=data;
            ComPtr<ID3D11Buffer> b;
            check(device->CreateBuffer(&d,data?&initial:nullptr,&b),"Create structured buffer");return b;
        };
        UINT srcBind=D3D11_BIND_SHADER_RESOURCE|(dispatches>1?D3D11_BIND_UNORDERED_ACCESS:0);
        UINT dstBind=D3D11_BIND_UNORDERED_ACCESS|(dispatches>1?D3D11_BIND_SHADER_RESOURCE:0);
        auto src=buffer((UINT)(in.size()*sizeof(S)),sizeof(S),srcBind,in.data());
        auto code=buffer((UINT)(program.size()*sizeof(uint)),sizeof(uint),D3D11_BIND_SHADER_RESOURCE,program.data());
        auto dst=buffer((UINT)(in.size()*sizeof(S)),sizeof(S),dstBind,nullptr);
        auto srv=[&](ID3D11Buffer* b,UINT count) {
            D3D11_SHADER_RESOURCE_VIEW_DESC d{};d.Format=DXGI_FORMAT_UNKNOWN;
            d.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;d.Buffer.NumElements=count;
            ComPtr<ID3D11ShaderResourceView> v;check(device->CreateShaderResourceView(b,&d,&v),"Create SRV");return v;
        };
        auto inView=srv(src.Get(),(UINT)in.size());auto codeView=srv(code.Get(),(UINT)program.size());
        D3D11_UNORDERED_ACCESS_VIEW_DESC ud{};ud.Format=DXGI_FORMAT_UNKNOWN;ud.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;
        ud.Buffer.NumElements=(UINT)in.size();
        ComPtr<ID3D11UnorderedAccessView> outView;
        check(device->CreateUnorderedAccessView(dst.Get(),&ud,&outView),"Create UAV");
        ComPtr<ID3D11ShaderResourceView> reverseIn;
        ComPtr<ID3D11UnorderedAccessView> reverseOut;
        if(dispatches>1) {
            reverseIn=srv(dst.Get(),(UINT)in.size());
            check(device->CreateUnorderedAccessView(src.Get(),&ud,&reverseOut),"Create reverse state UAV");
        }
        ComPtr<ID3D11Buffer> ramBuffer;
        ComPtr<ID3D11UnorderedAccessView> ramView;
        if(ram) {
            require(ram->size()==in.size()*(fifoMode?73768u:timedMemory?(timedDma?(unifiedMode?(integratedAudio?98890u:98850u):98844u):workramWords+(timedIrq?26u:20u)):fullRam?workramWords+(graphicsEnabled?512u:0u)+(timedReplay?7u:0u):ramWords)&&budget>0,"invalid GPU RAM dimensions");
            ramBuffer=buffer((UINT)(gpuRam->size()*sizeof(uint)),sizeof(uint),D3D11_BIND_UNORDERED_ACCESS,gpuRam->data());
            ud.Buffer.NumElements=(UINT)gpuRam->size();
            check(device->CreateUnorderedAccessView(ramBuffer.Get(),&ud,&ramView),"Create RAM UAV");
        }
        uint params[4]={(uint)in.size(),(uint)program.size(),budget?budget:(uint)program.size(),timedReplay?14u:integratedAudio?13u:unifiedMode?12u:romDma?11u:timedDma?10u:timedIrq?9u:timedControl?8u:timedIo?7u:timedMemory?6u:graphicsEnabled?(biosEnabled?5u:4u):biosEnabled?3u:tiled?2u:budget?1u:0u};
        D3D11_BUFFER_DESC cd{};cd.ByteWidth=sizeof(params);cd.Usage=D3D11_USAGE_DEFAULT;cd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        D3D11_SUBRESOURCE_DATA pd{};pd.pSysMem=params;
        ComPtr<ID3D11Buffer> constants;check(device->CreateBuffer(&cd,&pd,&constants),"Create parameters");
        ID3D11ShaderResourceView* views[]={ext?nullptr:inView.Get(),codeView.Get(),ext?inView.Get():nullptr};
        ID3D11UnorderedAccessView* outputs[]={ext?nullptr:outView.Get(),ramView.Get(),ext?outView.Get():nullptr};
        ID3D11Buffer* cb[]={constants.Get()};
        context->CSSetShader(fifoMode?fifoShader.Get():dmaMode?dmaShader.Get():irqMode?irqShader.Get():timedMode?timedShader.Get():clockMode?clockShader.Get():mixedMode?mixedShader.Get():armMode?(ram?armRamShader.Get():armShader.Get()):ext?extendedShader.Get():fullRam?workramShader.Get():ram?memoryShader.Get():shader.Get(),nullptr,0);
        context->CSSetConstantBuffers(0,1,cb);
        ID3D11ShaderResourceView* emptyViews[3]={};ID3D11UnorderedAccessView* emptyOut[3]={};
        // Immediate context orders the dispatches. Unbind both views between
        // dispatches before swapping the read/write state buffers. RAM stays GPU-resident.
        for(unsigned pass=0;pass<dispatches;++pass) {
            views[ext?2:0]=(pass&1)?reverseIn.Get():inView.Get();
            outputs[ext?2:0]=(pass&1)?reverseOut.Get():outView.Get();
            context->CSSetShaderResources(0,ext?3:2,views);
            context->CSSetUnorderedAccessViews(0,ext?3:ram?2:1,outputs,nullptr);
            context->Dispatch(((UINT)in.size()+127)/128,1,1);
            context->CSSetShaderResources(0,ext?3:2,emptyViews);
            context->CSSetUnorderedAccessViews(0,ext?3:ram?2:1,emptyOut,nullptr);
        }
        context->CSSetShader(nullptr,nullptr,0);
        D3D11_BUFFER_DESC sd{};sd.ByteWidth=(UINT)(in.size()*sizeof(S));sd.Usage=D3D11_USAGE_STAGING;
        sd.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Buffer> staging;check(device->CreateBuffer(&sd,nullptr,&staging),"Create readback buffer");
        context->CopyResource(staging.Get(),(dispatches&1)?dst.Get():src.Get());
        std::vector<S> result(in.size());
        D3D11_MAPPED_SUBRESOURCE mapped{};check(context->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"GPU readback");
        std::memcpy(result.data(),mapped.pData,result.size()*sizeof(S));context->Unmap(staging.Get(),0);
        if(ram) {
            staging.Reset();sd.ByteWidth=(UINT)(gpuRam->size()*sizeof(uint));
            check(device->CreateBuffer(&sd,nullptr,&staging),"Create RAM readback buffer");
            context->CopyResource(staging.Get(),ramBuffer.Get());
            check(context->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"GPU RAM readback");
            std::memcpy(gpuRam->data(),mapped.pData,gpuRam->size()*sizeof(uint));
            context->Unmap(staging.Get(),0);
            if(tiled)untile_ram(packedRam,*ram,in.size());
        }
        check(device->GetDeviceRemovedReason(),"Compute device removed");return result;
    }
};
#endif

// B23: batch actual consecutive game and BIOS instruction segments by budget. Compare
// independent native endpoint state and every mapped RAM/graphics word.
static int replay_bench(const std::filesystem::path& path,const std::filesystem::path& shader,bool cpuOnly,bool warp,int adapter,const std::filesystem::path& handoffOutput){
    auto packet=replay22::read(path);
    std::vector<uint> code;
    code.reserve((packet.rom.size()+packet.bios.size())/2u);
    for(const auto* bytes:{&packet.rom,&packet.bios})
        for(size_t i=0;i<bytes->size();i+=2u)code.push_back(uint((*bytes)[i])|(uint((*bytes)[i+1u])<<8));
#ifdef _WIN32
    std::unique_ptr<DirectCompute> gpu;
    if(!cpuOnly){std::cout<<"Initializing DirectCompute and compiling shaders..."<<std::endl;gpu=std::make_unique<DirectCompute>(shader,warp,adapter);}
#else
    (void)shader;(void)warp;(void)adapter;
    require(cpuOnly,"GPU replay requires Windows");
#endif
    uint total=0,matched=0,cpuMatched=0,maxBudget=0;uint64_t instructions=0,wordsCompared=0,biosMatched=0;uint biosSegments=0,timedTotal=0,timedMatched=0;uint64_t nativeCycleTotal=0;uint prefetchTotal=0,prefetchMatched=0,fenceTotal=0,fenceMatched=0;uint64_t fenceInstructions=0;
    for(bool timed:{false,true})for(uint budget:{8u,32u,128u,256u}){
        size_t stride=replay22::stride+(timed?7u:0u);
        std::vector<ExtendedState> in,expected;
        std::vector<uint> ram,expectedRam,frames,biosSteps,cycles,prefetchFlags,deadlines;
        std::vector<size_t> recordIndices;
        for(size_t ri=0;ri<packet.records.size();++ri){
            const auto& r=packet.records[ri];if(r.budget!=budget||(r.nativeCycles!=0u)!=timed)continue;
            recordIndices.push_back(ri);
            in.push_back(r.initial);expected.push_back(r.expected);frames.push_back(r.frame);biosSteps.push_back(r.biosSteps);
            ram.insert(ram.end(),r.before.begin(),r.before.end());expectedRam.insert(expectedRam.end(),r.after.begin(),r.after.end());
            cycles.push_back(r.nativeCycles);
            if(timed){
                ram.insert(ram.end(),{0u,r.seq16,r.ns16,r.prefetch,r.initialLast,r.deadline,0u});
                expectedRam.insert(expectedRam.end(),{r.nativeCycles,r.seq16,r.ns16,r.prefetch,r.expectedLast,r.deadline,r.deadline?1u:0u});
                prefetchFlags.push_back(r.prefetch);deadlines.push_back(r.deadline);
            }
        }
        if(in.empty())continue;
        auto cpuRam=ram;auto cpu=mixed_cpu(in,code,budget,cpuRam,true,true,timed);
        auto actual=cpu;auto actualRam=cpuRam;
#ifdef _WIN32
        if(gpu){
            actualRam=ram;
            actual=gpu->run(in,code,budget/2u,&actualRam,2,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,timed);
        }
#endif
        for(size_t i=0;i<in.size();++i){
            auto start=i*stride;
            bool cpuOk=identical(cpu[i],expected[i])&&std::equal(cpuRam.begin()+start,cpuRam.begin()+start+stride,expectedRam.begin()+start);
            bool registers=identical(actual[i],expected[i]);
            bool memory=std::equal(actualRam.begin()+start,actualRam.begin()+start+replay22::stride,expectedRam.begin()+start);
            bool timing=!timed||actualRam[start+replay22::stride]==cycles[i];
            bool cursor=!timed||std::equal(actualRam.begin()+start+replay22::stride+1u,actualRam.begin()+start+replay22::stride+5u,expectedRam.begin()+start+replay22::stride+1u);
            bool fenceOk=!timed||(actualRam[start+74245u]==deadlines[i]&&actualRam[start+74246u]==(deadlines[i]?1u:0u));
            bool ok=registers&&memory&&timing&&cursor&&fenceOk;
            if(timed){++timedTotal;nativeCycleTotal+=cycles[i];if(ok&&cpuOk)++timedMatched;
                if(prefetchFlags[i]){++prefetchTotal;if(ok&&cpuOk)++prefetchMatched;}
                if(deadlines[i]){++fenceTotal;if(ok&&cpuOk){++fenceMatched;fenceInstructions+=expected[i].low.steps;}}}
            ++total;if(cpuOk)++cpuMatched;
            if(ok){++matched;instructions+=expected[i].low.steps;maxBudget=std::max(maxBudget,expected[i].low.steps);if(biosSteps[i]){++biosSegments;biosMatched+=biosSteps[i];}}
            wordsCompared+=replay22::stride;
            std::cout<<"REPLAY frame="<<frames[i]<<" budget="<<budget<<" bios_steps="<<biosSteps[i]<<" cpu="<<(cpuOk?"match":"mismatch")
                <<" registers="<<(registers?"match":"mismatch")<<" memory="<<(memory?"match":"mismatch")
                <<" completed="<<actual[i].low.steps<<" fault="<<(actual[i].low.fault?1:0);
            if(timed)std::cout<<" native_cycles="<<cycles[i]<<" modeled_cycles="<<actualRam[start+replay22::stride]<<" timing="<<(timing?"match":"mismatch")<<" prefetch_enabled="<<prefetchFlags[i]<<" prefetch_state="<<(cursor?"match":"mismatch")<<" event_deadline="<<deadlines[i]<<" fence="<<(fenceOk?"match":"mismatch")<<" stopped="<<actualRam[start+74246u];
            std::cout<<"\n";
            // Store actual readback only, after comparisons; native source packet stays unchanged.
            if(ok&&cpuOk&&!handoffOutput.empty()&&packet.records[recordIndices[i]].handoffDeadline){
                auto& record=packet.records[recordIndices[i]];
                record.expected=actual[i];record.after.assign(actualRam.begin()+start,actualRam.begin()+start+replay22::stride);
                record.nativeCycles=actualRam[start+74240u];record.expectedLast=actualRam[start+74244u];
            }
        }
    }
    std::cout<<"REPLAY_SUMMARY backend="<<(cpuOnly?"CPU":warp?"WARP":"hardware-GPU")
        <<" selected="<<total<<" cpu_matched="<<cpuMatched<<" matched="<<matched
        <<" matched_instructions="<<instructions<<" longest_matched="<<maxBudget<<" bios_segments_matched="<<biosSegments<<" bios_instructions_matched="<<biosMatched<<" memory_words_compared="<<wordsCompared<<"\n";
    bool ok=total>0&&total==matched&&total==cpuMatched;
    std::cout<<(ok?"PASS: selected consecutive instruction replay matched native endpoints.":"FAIL: replay mismatch; do not enable offload.")
        <<" Event-free segments only; no frames, encounters or hunt throughput.\n";
    std::cout<<"TIMED_REPLAY_SUMMARY selected="<<timedTotal<<" matched="<<timedMatched<<" native_cycles="<<nativeCycleTotal<<" prefetch_enabled_segments="<<prefetchTotal<<" prefetch_enabled_matched="<<prefetchMatched<<" (bounded wait/prefetch subset; no event scheduling)\n";
    std::cout<<"EVENT_FENCE_SUMMARY selected="<<fenceTotal<<" matched="<<fenceMatched<<" matched_instructions="<<fenceInstructions<<" (stop before event; no event execution)\n";
    if(ok&&!handoffOutput.empty()){
        require(!std::filesystem::exists(handoffOutput)||!std::filesystem::equivalent(path,handoffOutput),"handoff output equals input");
        replay22::write(handoffOutput,packet);
        std::cout<<"PASS: private verified readback packet prepared for native handoff; never upload it.\n";
    }
    return ok?0:2;
}


class NativeChainBackend final : public HybridBackend {
    const std::vector<uint>* prepared=nullptr;
    size_t preparedSize=0;
    uint64_t parityChecks=0;
    bool selectiveReadback=false;
#ifdef _WIN32
    std::unique_ptr<DirectCompute> gpu;
    bool parity=false;
#endif
public:
    NativeChainBackend(const std::filesystem::path& shader,bool cpuOnly,bool warp,int adapter){
        require(!(cpuOnly&&warp),"choose one chain backend");
#ifdef _WIN32
        if(!cpuOnly){
            std::cout<<"Initializing mixed-mode shader for repeated hybrid execution..."<<std::endl;
            gpu=std::make_unique<DirectCompute>(shader,warp,adapter,true);parity=warp;
        }
#else
        (void)shader;(void)warp;(void)adapter;
        require(cpuOnly,"hybrid GPU chain requires Windows");
#endif
    }
    void prepare(const std::vector<uint>& code) override {
        require(!prepared,"chain program already prepared");
        // Caller owns a const, immutable program for the backend lifetime.
        prepared=&code;preparedSize=code.size();
#ifdef _WIN32
        if(gpu)gpu->prepare_chain(code);
#endif
    }
    void reset_schedule(bool selective) override {
        require(prepared!=nullptr,"reset before prepare");
        parityChecks=0;selectiveReadback=selective;
#ifdef _WIN32
        if(gpu)gpu->reset_chain_schedule(selectiveReadback);
#endif
    }
    HybridTransferStats stats()const override {
        HybridTransferStats s{};
#ifdef _WIN32
        if(gpu){
            s=gpu->chain_stats(1u);
            const auto shared=gpu->chain_stats(0u);
            s.codeUploads=shared.codeUploads;s.codeBytes=shared.codeBytes;
        }
#endif
        s.parityChecks=parityChecks;return s;
    }
    std::vector<ExtendedState> execute_resident(const std::vector<ExtendedState>& in,
        const std::vector<uint>& code,uint chunkBudget,uint chunks,std::vector<uint>& ram) override {
        require(prepared==&code&&preparedSize==code.size()&&!selectiveReadback,"B38 resident probe requires prepared full-readback mode");
        require(chunks>=1u&&chunks<=32u&&chunkBudget>=1u&&chunkBudget<=256u/chunks,"B38 invalid probe workload");
#ifdef _WIN32
        if(gpu)return gpu->run_chain(in,chunkBudget,ram,1u,false,chunks);
#endif
        auto out=in;
        for(uint i=0;i<chunks;++i)out=mixed_cpu(out,code,chunkBudget,ram,true,true,true);
        return out;
    }
    std::vector<ExtendedState> execute(const std::vector<ExtendedState>& in,
        const std::vector<uint>& code,uint budget,std::vector<uint>& ram) override {
        require(prepared==&code&&preparedSize==code.size(),"chain program identity changed");
#ifdef _WIN32
        if(gpu){
            // B33: use the physical B32 winner, retaining full-upload fallback
            // inside the sparse planner. WARP independently compares every dispatch.
            bool verify=parity;std::vector<uint> oldRam;if(verify)oldRam=ram;
            auto result=gpu->run_chain(in,budget,ram,1u,selectiveReadback);
            if(verify){
                auto old=gpu->run(in,code,budget,&oldRam,1,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true);
                compare(old,result);require(oldRam==ram,"B30 cached/uncached batch parity");
                ++parityChecks;
            }
            return result;
        }
#endif
        return mixed_cpu(in,code,budget,ram,true,true,true);
    }
};
std::unique_ptr<HybridBackend> make_hybrid_backend(const std::filesystem::path& shader,bool cpuOnly,bool warp,int adapter){
    return std::make_unique<NativeChainBackend>(shader,cpuOnly,warp,adapter);
}
#ifndef PUGN_HYBRID_LIBRARY
int main(int argc,char** argv) try {
    size_t lanes=65536,length=512;bool cpuOnly=false,warp=false;int adapter=-1;
    std::filesystem::path replayPath,handoffOutput,compileMixedOutput;
    std::filesystem::path shader=std::filesystem::absolute(argv[0]).parent_path()/"thumb_compute.hlsl";
    for(int i=1;i<argc;++i) {
        std::string arg=argv[i];
        auto value=[&]() { if(++i>=argc)throw std::runtime_error("Missing value for "+arg);return std::string(argv[i]); };
        if(arg=="--cpu-only")cpuOnly=true;
        else if(arg=="--warp")warp=true;
        else if(arg=="--lanes")lanes=std::stoull(value());
        else if(arg=="--steps")length=std::stoull(value());
        else if(arg=="--adapter")adapter=std::stoi(value());
        else if(arg=="--shader")shader=value();
        else if(arg=="--compile-mixed")compileMixedOutput=value();
        else if(arg=="--replay")replayPath=value();
        else if(arg=="--handoff-output")handoffOutput=value();
        else throw std::runtime_error("Unknown argument: "+arg);
    }
    require(lanes>=1 && lanes<=262144 && length>=1 && length<=2048 && lanes*length<=134217728,"Benchmark work limit exceeded");
    require(!(warp&&cpuOnly),"Choose one backend");
    if(!compileMixedOutput.empty()){
#ifdef _WIN32
        auto blob=DirectCompute::mixed_bytecode(shader,false);
        check(D3DWriteBlobToFile(blob.Get(),compileMixedOutput.c_str(),TRUE),"Write mixed shader bytecode");
        std::cout<<"PASS: packaged mixed shader compiled"<<std::endl;return 0;
#else
        throw std::runtime_error("mixed shader compilation requires Windows");
#endif
    }
    if(!replayPath.empty())return replay_bench(replayPath,shader,cpuOnly,warp,adapter,handoffOutput);
    vectors();
    std::mt19937 rng(0x50334742);
    std::vector<State> input(lanes);
    for(auto& s:input) { for(auto& r:s.r)r=rng();s.flags=rng()&15; }
    std::vector<uint> encodings;
    std::vector<uint> legacy;
    for(uint op=0;op<65536;++op)if(supported(op)) {
        encodings.push_back(op);if(legacy_supported(op))legacy.push_back(op);
    }
    std::vector<uint> program(length);
    for(auto& op:program)op=legacy[rng()%legacy.size()];
    std::cout<<"A6 Thumb low-register ALU coverage: "<<encodings.size()<<" encodings (legacy benchmark preserved)\n";
    auto start=Clock::now();auto reference=cpu_run(input,program,1);report("Native CPU (one thread)",seconds(start),lanes,length);
    unsigned threads=std::min(64u,std::max(1u,std::thread::hardware_concurrency()));
    start=Clock::now();auto parallel=cpu_run(input,program,threads);
    double parallelSeconds=seconds(start);report("Native CPU (parallel)",parallelSeconds,lanes,length);compare(reference,parallel);
    for(const auto& s:reference)require(s.fault==0&&s.steps==length,"incomplete CPU result");
    std::cout<<"CPU verification: "<<lanes<<" identical independent states\n";
    // Same instruction stream, independent control flow: lanes begin with
    // different loop counts then enter a second loop at different phases.
    const std::vector<uint> branchProgram={0x2800,0xd002,0x3201,0x3801,0xe7fa,0x4063,0x3503,0xe7fc};
    auto branchInput=input;
    for(size_t i=0;i<branchInput.size();++i)branchInput[i].r[0]=(uint)(i%32);
    std::cout<<"\nA2 divergent branch workload ("<<length<<" instructions per lane)\n";
    start=Clock::now();auto branchRef=cpu_run(branchInput,branchProgram,1,(uint)length);
    report("Branch CPU (one thread)",seconds(start),lanes,length);
    start=Clock::now();auto branchParallel=cpu_run(branchInput,branchProgram,threads,(uint)length);
    double branchCpuSeconds=seconds(start);
    report("Branch CPU (parallel)",branchCpuSeconds,lanes,length);
    compare(branchRef,branchParallel);
    for(const auto& s:branchRef)require(s.fault==0&&s.steps==length&&s.reserved<branchProgram.size(),"incomplete branch result");
    // Known program results independent of the shared CPU/shader semantics.
    State known{};known.r[0]=1;
    auto knownResult=cpu_run({known},branchProgram,1,7).front();
    require(knownResult.r[0]==0&&knownResult.r[2]==1&&knownResult.reserved==5&&knownResult.steps==7&&!knownResult.fault,"branch program trace");
    // Memory benchmark uses the same lane count with independent 256-byte RAM.
    const std::vector<uint> memoryProgram={0x680a,0x3201,0x600a,0x704a,0x880b,0x2800,0xd0f8,0x3801,0xe7f6};
    auto memInput=branchInput;
    for(size_t i=0;i<lanes;++i)memInput[i].r[1]=0x02000000u+4u*(uint)(i%ramWords);
    std::vector<uint> initialRam(lanes*ramWords);
    for(auto& word:initialRam)word=rng();
    std::cout<<"\nA3 private RAM workload ("<<lanes<<" lanes, "<<initialRam.size()*sizeof(uint)/(1024.0*1024.0)<<" MiB scratch RAM)\n";
    auto refRam=initialRam;
    start=Clock::now();auto memRef=cpu_run(memInput,memoryProgram,1,(uint)length,&refRam);
    report("Memory CPU (one thread)",seconds(start),lanes,length);
    auto parallelRam=initialRam;
    start=Clock::now();auto memParallel=cpu_run(memInput,memoryProgram,threads,(uint)length,&parallelRam);
    double memCpuSeconds=seconds(start);
    report("Memory CPU (parallel)",memCpuSeconds,lanes,length);
    compare(memRef,memParallel);require(refRam==parallelRam,"CPU RAM mismatch");
    for(const auto& s:memRef)require(!s.fault&&s.steps==length,"incomplete memory result");
    // Full work RAM allocation is intentionally bounded (129*288 KiB = 36.28 MiB).
    // Use a different test, not a performance comparison with 65k tiny scratch lanes.
    const size_t fullLanes=std::min<size_t>(129,lanes);
    const uint fullSteps=(uint)std::min<size_t>(2048,length);
    std::vector<State> fullInput(fullLanes);
    std::vector<uint> fullInitial(fullLanes*workramWords);
    for(auto& w:fullInitial)w=rng();
    for(size_t i=0;i<fullLanes;++i) {
        auto& s=fullInput[i];uint ew=(uint)(i*4093%65536)*4u;
        uint iw=(uint)(i*1999%8192)*4u;
        s.r[1]=0x02000000u+ew;s.r[4]=0x03000000u+iw;s.r[5]=0;
        s.r[6]=0x02040000u+ew;s.flags=(uint)i&15u;
    }
    const std::vector<uint> fullProgram={0x680a,0x3201,0x600a,0x6022,0x6823,0x704a,0x5f63,0x6837,0xe7f6};
    auto fullRefRam=fullInitial;
    auto fullRef=cpu_run(fullInput,fullProgram,1,fullSteps*3,&fullRefRam,true);
    for(const auto& s:fullRef)require(!s.fault&&s.steps==fullSteps*3,"incomplete mapped RAM reference");
    auto fullParallelRam=fullInitial;
    auto fullParallel=cpu_run(fullInput,fullProgram,threads,fullSteps*3,&fullParallelRam,true);
    compare(fullRef,fullParallel);require(fullRefRam==fullParallelRam,"mapped CPU RAM mismatch");
    std::cout<<"\nA5 mapped GBA work RAM: "<<fullLanes<<" lanes, 288 KiB each, "
             <<fullInitial.size()*sizeof(uint)/(1024.0*1024.0)<<" MiB total\n";
    std::cout<<"Mapped CPU verification: EWRAM/IWRAM and mirrors matched.\n";
    // A7 program: high-register transfer, stack adjustment and word transfers,
    // PC-relative address, BL into a subroutine and BX LR back, loop.
    const std::vector<uint> extCode={
        0x4680,0xb081,0x9000,0x9900,0xa202,0xf000,0xf803,
        0xb001,0xe7f6,0x46c0,0x4441,0x4770};
    const size_t extLanes=std::min<size_t>(33,lanes);
    std::vector<ExtendedState> extInput(extLanes);
    std::vector<uint> extInitial(extLanes*workramWords);
    for(size_t i=0;i<extLanes;++i){
        extInput[i].low.r[0]=rng();extInput[i].sp=0x03007f00u;extInput[i].low.flags=(uint)i&15u;
    }
    auto extExpectedRam=extInitial;
    auto extExpected=extended_cpu(extInput,extCode,(uint)length*3,extExpectedRam);
    for(const auto& s:extExpected)require(!s.low.fault&&s.low.steps==length*3,"incomplete extended trace");
    auto traceRam=extInitial;
    auto trace=extended_cpu(extInput,extCode,11,traceRam);
    for(size_t i=0;i<extLanes;++i) {
        const auto& s=trace[i];
        require(s.low.reserved==0&&s.sp==0x03007f00u&&s.lr==0x0800000fu&&
            s.low.r[1]==extInput[i].low.r[0]*2u&&s.low.r[2]==0x08000014u&&
            s.low.flags==extInput[i].low.flags,"extended subroutine known trace");
    }
    std::cout<<"A7 extended CPU trace: upper registers, SP-relative RAM, BL and BX return matched.\n";
    // A8 bounded literal pool, stack return and block transfers.
    const std::vector<uint> blockCode={0x4805,0xb503,0x2000,0x2100,0xbd03,
        0xc403,0x3c08,0xcc60,0x3c08,0xe7f5,0x46c0,0x46c0,0xcdef,0x89ab};
    auto blockInput=extInput;
    for(size_t i=0;i<blockInput.size();++i){
        blockInput[i].lr=0x0800000bu;
        blockInput[i].low.r[1]=(uint)i^0x12345678u;
        blockInput[i].low.r[4]=0x02001000u+32u*(uint)i;
    }
    auto blockTraceRam=extInitial;
    auto blockTrace=extended_cpu(blockInput,blockCode,10,blockTraceRam);
    for(size_t i=0;i<blockInput.size();++i){
        const auto& s=blockTrace[i];
        require(!s.low.fault&&s.low.steps==10&&s.low.reserved==0&&s.sp==blockInput[i].sp&&
            s.low.r[0]==0x89abcdefu&&s.low.r[1]==blockInput[i].low.r[1]&&
            s.low.r[4]==blockInput[i].low.r[4]&&s.low.r[5]==s.low.r[0]&&s.low.r[6]==s.low.r[1],
            "A8 known block/literal trace");
        auto base=i*workramWords;
        auto slot=block_index(blockInput[i].low.r[4]);
        require(blockTraceRam[base+slot]==0x89abcdefu&&
            blockTraceRam[base+slot+1]==blockInput[i].low.r[1],"A8 known block RAM");
        auto stackSlot=block_index(blockInput[i].sp-12);
        require(blockTraceRam[base+stackSlot]==0x89abcdefu&&
            blockTraceRam[base+stackSlot+1]==blockInput[i].low.r[1]&&
            blockTraceRam[base+stackSlot+2]==blockInput[i].lr,"A8 known stack RAM");
    }
    auto blockExpectedRam=extInitial;
    auto blockExpected=extended_cpu(blockInput,blockCode,(uint)length*3,blockExpectedRam);
    for(const auto& s:blockExpected)require(!s.low.fault&&s.low.steps==length*3,"incomplete block trace");
    std::cout<<"A8 CPU verification: literal pool, PUSH/POP PC, STMIA/LDMIA matched known trace.\n";
    // All preflight faults must leave registers and RAM unchanged.
    std::vector<ExtendedState> blockFaults(5);
    blockFaults[0].low.reserved=0;blockFaults[0].sp=0x04000000u;
    blockFaults[1].low.reserved=1;blockFaults[1].low.r[4]=0x02000000u;
    blockFaults[2].low.reserved=2;blockFaults[2].sp=0x03007f00u;
    blockFaults[3].low.reserved=3;
    blockFaults[4].low.reserved=4;blockFaults[4].sp=0x03007f01u;
    const std::vector<uint> blockFaultCode={0xbc01,0xc410,0xbd01,0x48ff,0xb401};
    std::vector<uint> blockFaultInitial(5*workramWords,0);
    auto blockFaultRam=blockFaultInitial;
    auto blockFaultRef=extended_cpu(blockFaults,blockFaultCode,3,blockFaultRam);
    require(blockFaultRam==blockFaultInitial,"A8 fault changed RAM");
    for(size_t i=0;i<blockFaults.size();++i){
        auto expected=blockFaults[i];
        expected.low.fault=(i==2||i==3)?0xfffffffeu:0xfffffffdu;
        require(identical(expected,blockFaultRef[i]),"A8 fault changed state");
    }
    // A9 bounded ARM program, including taken/not-taken conditions, BL/BX.
    // 0 MOV r0,#5; 1 SUBS r0,#1; 2 BNE 1; 3 BL 6; 4 B 0;
    // 5 unused; 6 ADD r8,r8,#1; 7 BX LR.
    const std::vector<uint> armCode={0xe3a00005u,0xe2500001u,0x1afffffdu,
        0xeb000001u,0xeafffffau,0xe1a00000u,0xe2888001u,0xe12fff1eu};
    ExtendedState armKnown{};armKnown.r8=41;
    auto armTrace=arm_cpu({armKnown},armCode,15).front();
    require(!armTrace.low.fault&&armTrace.low.steps==15&&armTrace.low.reserved==0&&
        armTrace.low.r[0]==0&&armTrace.r8==42&&armTrace.lr==0x08000010u&&
        armTrace.low.flags==6,"A9 ARM known subroutine trace");
    ExtendedState sh{};sh.low.r[1]=1;sh.low.flags=2;
    arm_step(sh,0xe1b00061u,16); // MOVS r0,r1,RRX
    require(sh.low.r[0]==0x80000000u&&sh.low.flags==10,"ARM RRX flags");
    arm_step(sh,0xe3b02480u,16); // MOVS r2,#0x80000000
    require(sh.low.r[2]==0x80000000u&&sh.low.flags==10,"ARM rotated immediate");
    auto armBad=sh;armBad.low.r[1]=0x08000001u;
    arm_step(armBad,0xe12fff11u,16);
    require(armBad.low.fault==0xfffffffcu&&armBad.low.steps==sh.low.steps,"ARM to Thumb switch blocked");
    size_t armLanes=std::min<size_t>(lanes,65536);
    std::vector<ExtendedState> armInput(armLanes);
    for(size_t i=0;i<armLanes;++i){armInput[i].r8=(uint)i;armInput[i].low.flags=(uint)i&15;}
    uint armBudget=(uint)std::min<size_t>(length,512);
    auto armExpected=arm_cpu(armInput,armCode,armBudget*3);
    for(const auto& s:armExpected)require(!s.low.fault&&s.low.steps==armBudget*3,"ARM incomplete");
    std::cout<<"A9 CPU ARM verification: conditions, rotated operands, flags and subroutine trace matched.\n";
    // A10: word, byte, halfword, signed and unaligned reads plus multiply.
    // r1 points to EWRAM; r2 is data, r3 = 4. r8:r9 hold long product.
    const std::vector<uint> armRamCode={0xe5812000u,0xe5914000u,0xe5c12001u,
        0xe1d150b0u,0xe1d160d1u,0xe1d170f1u,0xe791a003u,0xe0010392u,
        0xe0898392u,0xeafffff5u};
    // A9-style repeated loop must retain base register; use MUL r0,r2,r3.
    auto armRamProgram=armRamCode;armRamProgram[7]=0xe0000392u;
    auto armRamInput=extInput;
    for(size_t i=0;i<armRamInput.size();++i){
        auto& s=armRamInput[i];
        s.low.r[1]=0x02001000u+16u*(uint)i;s.low.r[2]=0x89abcdefu;
        s.low.r[3]=4;s.low.flags=(uint)i&15;
    }
    auto armRamInitial=extInitial,armRamTraceMem=armRamInitial;
    auto armRamTrace=arm_ram_cpu(armRamInput,armRamProgram,10,armRamTraceMem);
    for(size_t i=0;i<armRamTrace.size();++i){
        const auto& s=armRamTrace[i];
        require(!s.low.fault&&s.low.steps==10&&s.low.reserved==0&&
            s.low.r[0]==0x26af37bcu&&s.low.r[4]==0x89abcdefu&&
            s.low.r[5]==0xefefu&&s.low.r[6]==0xffffffefu&&s.low.r[7]==0xffffffefu&&
            s.r8==0x26af37bcu&&s.r9==2u&&s.r10==0u&&s.low.flags==armRamInput[i].low.flags,
            "A10 known ARM RAM/multiply trace");
        require(armRamTraceMem[i*workramWords+block_index(s.low.r[1])]==0x89abefefu,"A10 known ARM RAM");
    }
    // Explicit writeback, rotation and invalid/conditional accesses.
    ExtendedState a10{};a10.low.r[1]=0x03001000u;a10.low.r[2]=0x11223344u;
    std::vector<uint> a10mem(workramWords);
    auto a10result=arm_ram_cpu({a10},{0xe4812004u,0xe5314003u,0xe5915000u},3,a10mem).front();
    require(!a10result.low.fault&&a10result.low.r[1]==0x03001001u&&
        a10result.low.r[4]==0x44112233u&&a10result.low.r[5]==0x44112233u,"ARM post/pre writeback and rotation");
    auto armRamExpectedMem=armRamInitial;
    auto armRamExpected=arm_ram_cpu(armRamInput,armRamProgram,armBudget*3,armRamExpectedMem);
    for(const auto& s:armRamExpected)require(!s.low.fault&&s.low.steps==armBudget*3,"ARM RAM incomplete");
    std::cout<<"A10 CPU verification: ARM RAM transfers, writeback and multiplication matched known traces.\n";
    // Shared halfword image. ARM: MOV r0,#5; MOV LR,PC; BX r7;
    // LDR r2,[r1]; STMDB SP!,{r0,r2}; LDMIA SP!,{r3,r4}; B 0.
    // Thumb at byte offset 32: ADD r0,#3; STR r0,[r1]; BX LR.
    std::vector<uint> mixedCode(20,0x46c0u);
    const uint mixedArm[]={0xe3a00005u,0xe1a0e00fu,0xe12fff17u,0xe5912000u,
        0xe92d0005u,0xe8bd0018u,0xeafffff8u};
    for(size_t i=0;i<7;++i){mixedCode[2*i]=mixedArm[i]&65535u;mixedCode[2*i+1]=mixedArm[i]>>16;}
    mixedCode[16]=0x3003u;mixedCode[17]=0x6008u;mixedCode[18]=0x4770u;
    auto mixedInput=extInput;
    for(size_t i=0;i<mixedInput.size();++i){
        auto& s=mixedInput[i];s.padding=1;s.low.r[1]=0x02002000u+4u*(uint)i;
        s.low.r[7]=0x08000021u;s.low.flags=0;
    }
    auto mixedTraceMem=extInitial;
    auto mixedTrace=mixed_cpu(mixedInput,mixedCode,10,mixedTraceMem);
    for(size_t i=0;i<mixedTrace.size();++i){
        const auto& s=mixedTrace[i];
        require(!s.low.fault&&s.low.steps==10&&s.low.reserved==0&&s.padding==1&&
            s.low.r[0]==8&&s.low.r[2]==8&&s.low.r[3]==8&&s.low.r[4]==8&&
            s.lr==0x0800000cu&&s.sp==mixedInput[i].sp&&
            mixedTraceMem[i*workramWords+block_index(s.low.r[1])]==8,
            "A11 mixed ARM/Thumb known trace");
    }
    auto mixedPartialMem=extInitial;
    auto mixedPartial=mixed_cpu(mixedInput,mixedCode,3,mixedPartialMem);
    for(const auto& s:mixedPartial)require(s.padding==0&&s.low.reserved==16&&s.low.steps==3,"A11 ARM to Thumb boundary");
    auto mixedReturn=mixed_cpu(mixedPartial,mixedCode,3,mixedPartialMem);
    for(const auto& s:mixedReturn)require(s.padding==1&&s.low.reserved==6&&s.low.steps==6,"A11 Thumb to ARM boundary");
    auto mixedExpectedMem=extInitial;
    auto mixedExpected=mixed_cpu(mixedInput,mixedCode,armBudget*3,mixedExpectedMem);
    for(const auto& s:mixedExpected)require(!s.low.fault&&s.low.steps==armBudget*3,"mixed trace incomplete");
    std::cout<<"A11 CPU verification: ARM/Thumb exchanges, shared RAM and ARM stack matched known trace.\n";
    // B4 shared ROM data image. ARM word/byte/halfword/PC literal loads,
    // then Thumb word, byte, halfword and BX return. Test two waitstate mirrors.
    std::vector<uint> romCode(32,0x46c0u);
    const uint romArm[]={0xe5912000u,0xe5d13001u,0xe1d140b2u,0xe59f501cu,0xe12fff17u};
    for(size_t i=0;i<5;++i){romCode[2*i]=romArm[i]&65535u;romCode[2*i+1]=romArm[i]>>16;}
    romCode[12]=0x6808u;romCode[13]=0x784eu;romCode[14]=0x884eu;romCode[15]=0x4770u;
    romCode[16]=0x6008u; // forbidden cartridge store
    romCode[24]=0xcdefu;romCode[25]=0x89abu;
    std::vector<ExtendedState> romInput(3);
    for(size_t i=0;i<romInput.size();++i){
        auto& s=romInput[i];s.padding=1;s.low.r[1]=0x08000030u+0x02000000u*(uint)i;
        s.low.r[7]=0x08000019u;s.lr=0x08000000u;
    }
    std::vector<uint> romRam(3*workramWords,0xdecafbadu),romRamExpected=romRam;
    auto romTrace=mixed_cpu(romInput,romCode,9,romRamExpected);
    for(const auto& s:romTrace)require(!s.low.fault&&s.low.steps==9&&s.padding==1&&
        s.low.reserved==0&&s.low.r[0]==0x89abcdefu&&s.low.r[2]==0x89abcdefu&&
        s.low.r[3]==0xcdu&&s.low.r[4]==0x89abu&&s.low.r[5]==0x89abcdefu&&s.low.r[6]==0x89abu,
        "B4 cartridge known trace");
    require(romRamExpected==romRam,"cartridge reads changed RAM");
    std::vector<ExtendedState> romFaultInput(5);
    for(auto& s:romFaultInput){s.low.reserved=12;s.low.r[1]=0x08000030u;}
    romFaultInput[0].low.reserved=16; // forbidden store
    romFaultInput[1].low.r[1]=0x08000040u; // past end
    romFaultInput[2].low.r[1]=0x0d000030u; // EEPROM region
    romFaultInput[3].low.r[1]=0x080000c4u; // GPIO
    romFaultInput[4].low.r[1]=0x08000031u; // valid rotated word read
    std::vector<uint> romFaultRam(5*workramWords,0x12345678u),romFaultExpected=romFaultRam;
    auto romFaultTrace=mixed_cpu(romFaultInput,romCode,1,romFaultExpected);
    for(size_t i=0;i<4;++i){auto expected=romFaultInput[i];expected.low.fault=0xfffffffdu;
        require(identical(expected,romFaultTrace[i]),"B4 atomic ROM rejection");}
    require(!romFaultTrace[4].low.fault&&romFaultTrace[4].low.r[0]==0xef89abcdu,
        "B4 rotated cartridge read");
    require(romFaultExpected==romFaultRam&&rom_data_word(0x080000c4u,256u)==0xffffffffu,
        "B4 ROM/GPIO protection");
    std::cout<<"B4 CPU verification: cartridge reads, mirrors, PC literal and rejection matched.\n";
    // ROM ARM BX -> RAM Thumb literal/branch -> RAM ARM ADD/BX LR -> ROM.
    std::vector<uint> ramCodeRom={0xff17u,0xe12fu,0x0000u,0xe1a0u};
    std::vector<ExtendedState> ramCodeInput(3);
    std::vector<uint> ramCodeInitial(3*workramWords,0);
    for(size_t i=0;i<ramCodeInput.size();++i){
        uint address=i==0?0x03001000u:i==1?0x02001000u:0x03009000u;
        auto& s=ramCodeInput[i];s.padding=1;s.low.r[7]=address|1u;
        s.low.r[6]=address+16u;s.lr=0x08000000u;
        auto* mem=ramCodeInitial.data()+i*workramWords;
        auto base=block_index(address);
        mem[base]=0xe0004802u; // LDR r0,[PC,#8]; B +0 -> offset 6
        mem[base+1]=0x473046c0u; // NOP; BX r6 (0x4700 | (6 << 3))
        mem[base+3]=0x12345678u+(uint)i; // literal
        mem[base+4]=0xe2800001u; // ADD
        mem[base+5]=0xe12fff1eu; // BX LR
    }
    auto ramCodeExpectedMem=ramCodeInitial;
    auto ramCodeExpected=mixed_cpu(ramCodeInput,ramCodeRom,6,ramCodeExpectedMem);
    for(size_t i=0;i<ramCodeExpected.size();++i){
        auto& s=ramCodeExpected[i];
        if(s.low.fault||s.low.steps!=6||s.padding!=1||s.low.reserved!=0||
            s.low.r[0]!=0x12345679u+(uint)i){
            std::cerr<<"B5 RAM-code lane "<<i<<" steps="<<s.low.steps<<" mode="<<s.padding
                <<" pc=0x"<<std::hex<<mapped_half_address(s.low.reserved)
                <<" r0=0x"<<s.low.r[0]<<" fault=0x"<<s.low.fault<<std::dec<<"\n";
        }
        require(!s.low.fault&&s.low.steps==6&&s.padding==1&&s.low.reserved==0&&
            s.low.r[0]==0x12345679u+(uint)i,"B5 RAM-code known trace");
    }
    require(ramCodeExpectedMem==ramCodeInitial,"B5 RAM fetch altered memory");
    auto ramPcInput=ramCodeInput;
    auto ramPcInitial=ramCodeInitial;
    for(size_t i=0;i<ramPcInput.size();++i){
        auto& s=ramPcInput[i];uint address=s.low.r[7]&~1u;
        s.low.reserved=mapped_half_index(address);
        auto* mem=ramPcInitial.data()+i*workramWords;
        auto base=block_index(address);
        mem[base]=0xe1a0200fu; // MOV r2,PC
        mem[base+1]=0xe59f0000u; // LDR r0,[PC,#0]
        mem[base+2]=0xeafffffcu; // B to offset 0
        mem[base+3]=0x89abcdefu;
    }
    auto ramPcExpectedMem=ramPcInitial;
    auto ramPcExpected=mixed_cpu(ramPcInput,ramCodeRom,9,ramPcExpectedMem);
    for(size_t i=0;i<ramPcExpected.size();++i){
        const auto& s=ramPcExpected[i];
        require(!s.low.fault&&s.low.steps==9&&s.low.reserved==ramPcInput[i].low.reserved&&
            s.low.r[2]==(ramPcInput[i].low.r[7]&~1u)+8u&&s.low.r[0]==0x89abcdefu,
            "B5 RAM PC-relative trace");
    }
    std::cout<<"B5 CPU verification: IWRAM/EWRAM code, RAM mirrors, branches, mode changes and PC-relative loads matched.\n";
    // B6: original synthetic BIOS image, not a Nintendo or mGBA BIOS.
    // Image is appended to the immutable ROM buffer, enabled explicitly.
    std::vector<uint> biosCode={0x2000u,0xe593u,0x0000u,0xe1a0u};
    const uint biosOffset=(uint)biosCode.size();
    biosCode.resize(biosOffset+8192u,0);
    auto putBios=[&](uint address,uint op){
        biosCode[biosOffset+address/2]=op&65535u;
        biosCode[biosOffset+address/2+1]=op>>16;
    };
    putBios(0x100u,0xe1a0000fu); // MOV r0,PC
    putBios(0x104u,0xe59f1004u); // LDR r1,[PC,#4] -> 0x110
    putBios(0x108u,0xe2800001u); // ADD r0,#1
    putBios(0x10cu,0xe12fff1eu); // BX LR
    putBios(0x110u,0x89abcdefu); // literal
    putBios(0x120u,0xe5832000u); // forbidden BIOS store
    putBios(0x130u,0xe1b0f00eu); // MOVS PC,LR (exception return unsupported)
    std::vector<ExtendedState> biosInput(4);
    for(auto& s:biosInput){s.padding=1;s.lr=0x08000000u;s.low.r[3]=0x110u;}
    biosInput[0].low.reserved=mapped_half_index(0x100u);
    biosInput[2].low.reserved=mapped_half_index(0x120u);
    biosInput[3].low.reserved=mapped_half_index(0x130u);
    std::vector<uint> biosRam(4*workramWords,0x13579bdfu),biosExpectedMem=biosRam;
    auto biosExpected=mixed_cpu(biosInput,biosCode,4,biosExpectedMem,true);
    require(!biosExpected[0].low.fault&&biosExpected[0].low.steps==4&&
        biosExpected[0].low.reserved==0&&biosExpected[0].low.r[0]==0x109u&&
        biosExpected[0].low.r[1]==0x89abcdefu,"B6 BIOS PC/literal trace");
    for(size_t i=1;i<biosInput.size();++i){
        auto expected=biosInput[i];expected.low.fault=i==3?0xfffffffbu:0xfffffffdu;
        require(identical(expected,biosExpected[i]),"B6 atomic protected BIOS/exception fault");
    }
    require(biosExpectedMem==biosRam,"B6 BIOS test altered RAM");
    auto disabledMem=std::vector<uint>(workramWords);
    auto disabled=mixed_cpu({biosInput[0]},ramCodeRom,1,disabledMem);
    require(disabled[0].low.fault==0xfffffffeu,"B6 missing BIOS image accepted");
    std::cout<<"B6 CPU verification: synthetic BIOS fetch/literal, protected reads, stores and exception rejection matched.\n";
    // B7: independently expected block bus results, one instruction each.
    std::vector<uint> b7BlockCode(32,0);
    auto b7PutBlock=[&](uint offset,uint op){b7BlockCode[offset/2]=op&65535u;b7BlockCode[offset/2+1]=op>>16;};
    b7PutBlock(0,0xe8b18005u); // LDMIA r1!,{r0,r2,pc}
    b7PutBlock(4,0xe8a18005u); // STMIA r1!,{r0,r2,pc}
    b7PutBlock(8,0xe8b10003u); // LDMIA r1!,{r0,r1}, no writeback
    b7PutBlock(12,0xe8f18005u); // S-bit exception return, reject
    b7PutBlock(16,0xe8b10005u); // LDMIA r1!,{r0,r2}
    b7PutBlock(24,0x11223344u);b7PutBlock(28,0x55667788u);
    std::vector<ExtendedState> b7BlockIn(7);
    std::vector<uint> b7BlockRam(7*workramWords,0x9abcdef0u);
    for(size_t i=0;i<b7BlockIn.size();++i){
        auto& s=b7BlockIn[i];s.padding=1;s.low.r[1]=0x03001000u;
        s.low.r[0]=0xabcdef01u;s.low.r[2]=0x12345678u;
        auto* mem=b7BlockRam.data()+i*workramWords;
        uint base=block_index(s.low.r[1]);
        mem[base]=0x11111111u;mem[base+1]=0x22222222u;mem[base+2]=0x08000010u;
    }
    b7BlockIn[1].low.reserved=2;
    b7BlockIn[2].low.reserved=4;
    b7BlockIn[3].low.reserved=6;
    b7BlockIn[4].low.reserved=8;b7BlockIn[4].low.r[1]=0x08000018u;
    b7BlockRam[5*workramWords+block_index(0x03001000u)+2]=0x04000000u;
    b7BlockIn[6].low.reserved=8;b7BlockIn[6].low.r[1]=0x0800003cu; // crosses ROM end
    auto b7BlockExpectedMem=b7BlockRam;
    auto b7BlockExpected=mixed_cpu(b7BlockIn,b7BlockCode,1,b7BlockExpectedMem);
    const auto& b0=b7BlockExpected[0];const auto& b1=b7BlockExpected[1];const auto& b2=b7BlockExpected[2];
    const auto& b4=b7BlockExpected[4];
    require(!b0.low.fault&&b0.low.steps==1&&b0.low.reserved==8&&b0.low.r[0]==0x11111111u&&
        b0.low.r[2]==0x22222222u&&b0.low.r[1]==0x0300100cu,"B7 LDM PC");
    uint base=block_index(0x03001000u);
    require(!b1.low.fault&&b1.low.r[1]==0x0300100cu&&
        b7BlockExpectedMem[workramWords+base]==0xabcdef01u&&
        b7BlockExpectedMem[workramWords+base+1]==0x12345678u&&
        b7BlockExpectedMem[workramWords+base+2]==0x08000010u,"B7 STM PC+12");
    require(!b2.low.fault&&b2.low.r[0]==0x11111111u&&b2.low.r[1]==0x22222222u,"B7 LDM base overlap");
    require(!b4.low.fault&&b4.low.r[0]==0x11223344u&&b4.low.r[2]==0x55667788u&&
        b4.low.r[1]==0x08000020u,"B7 ROM LDM");
    for(uint i:{3u,5u,6u}){
        auto expected=b7BlockIn[i];expected.low.fault=i==5u?0xfffffffeu:0xfffffffdu;
        require(identical(expected,b7BlockExpected[i]),"B7 atomic block fault");
    }
    auto b7CheckMem=b7BlockRam;
    b7CheckMem[workramWords+base]=0xabcdef01u;b7CheckMem[workramWords+base+1]=0x12345678u;
    b7CheckMem[workramWords+base+2]=0x08000010u;
    require(b7CheckMem==b7BlockExpectedMem,"B7 block unexpected RAM mutation");
    require(timer_counter_at(10,0,100,164,0)==74&&timer_counter_at(0xffff,0x8000,64,192,6)==0x8001&&
        timer_counter_at(0xfffe,0xfffe,0xfffffff0u,0x14u,0)==0xfffeu,
        "B7 timer arithmetic");
    std::cout<<"B7 CPU verification: block PC loads/stores, ROM loads, writeback overlap, atomic faults and timer arithmetic matched.\n";
    // B8: isolated clock model vs independent per-cycle reference.
    std::vector<ExtendedState> b8ClockIn(257);
    std::mt19937 b8rng(0x50384742u);
    const uint b8divisors[]={1u,64u,256u,1024u};
    for(size_t lane=0;lane<b8ClockIn.size();++lane){
        auto& s=b8ClockIn[lane];
        ext_write(s,0,b8rng()%280896u);ext_write(s,1,b8rng()%4097u);
        for(uint t=0;t<4;++t){
            uint control=(b8rng()&3u)|((b8rng()&1u)?64u:0u)|((b8rng()%5u)?128u:0u);
            if(t&&(b8rng()&1u))control|=4u;
            uint phase=(control&128u)&&!(control&4u)?b8rng()%b8divisors[control&3u]:0u;
            uint reload=lane%3u==0u?65535u-b8rng()%64u:b8rng()&65535u;
            uint counter=lane%2u==0u?65535u-b8rng()%64u:b8rng()&65535u;
            ext_write(s,2+t,(reload<<16)|counter);
            ext_write(s,6+t,(phase<<16)|control);
        }
    }
    // Known boundary: frame wraps; timer 0 overflow cascades through 1..3.
    auto& b8boundary=b8ClockIn[0];
    b8boundary=ExtendedState{};
    ext_write(b8boundary,0,280895u);ext_write(b8boundary,1,1u);
    for(uint t=0;t<4;++t){
        ext_write(b8boundary,2+t,0xffffffffu);
        ext_write(b8boundary,6+t,t?0xc4u:0xc0u);
    }
    auto b8single=b8boundary;clock_advance(b8single);
    require(ext_read(b8single,0)==0&&ext_read(b8single,14)==1&&b8single.low.flags==15,
        "B8 known video/timer cascade");
    for(uint t=0;t<4;++t)require(ext_read(b8single,10+t)==1&&ext_read(b8single,2+t)==0xffffffffu,
        "B8 known reload/cascade");
    auto b8ClockExpected=b8ClockIn;
    for(auto& s:b8ClockExpected)for(uint pass=0;pass<3;++pass){
        for(uint cycle=0;cycle<ext_read(s,1);++cycle){
            uint video=ext_read(s,0)+1;
            if(video==280896u){video=0;ext_write(s,14,ext_read(s,14)+1);}
            ext_write(s,0,video);
            bool carry=false;
            for(uint t=0;t<4;++t){
                uint config=ext_read(s,6+t),control=config&65535u,phase=config>>16;
                bool tick=false;
                if(control&128u){
                    if(control&4u)tick=carry;
                    else if(++phase==b8divisors[control&3u]){phase=0;tick=true;}
                }
                carry=false;
                if(tick){
                    uint packed=ext_read(s,2+t),counter=packed&65535u;
                    if(counter==65535u){
                        counter=packed>>16;carry=true;
                        ext_write(s,10+t,ext_read(s,10+t)+1);
                        if(control&64u)s.low.flags|=1u<<t;
                    }else ++counter;
                    ext_write(s,2+t,(packed&0xffff0000u)|counter);
                }
                ext_write(s,6+t,(phase<<16)|control);
            }
        }
        s.low.steps++;s.low.reserved+=ext_read(s,1);
    }
    auto b8ClockCpu=b8ClockIn;
    for(auto& s:b8ClockCpu)for(uint pass=0;pass<3;++pass)clock_advance(s);
    compare(b8ClockExpected,b8ClockCpu);
    std::vector<ExtendedState> b8ClockFaults(3,b8boundary);
    ext_write(b8ClockFaults[0],0,280896u);
    ext_write(b8ClockFaults[1],1,1048577u);
    ext_write(b8ClockFaults[2],6,0xc4u);
    auto b8FaultExpected=b8ClockFaults;
    for(auto& s:b8FaultExpected)s.low.fault=0xfffffffdu;
    auto b8FaultCpu=b8ClockFaults;for(auto& s:b8FaultCpu)clock_advance(s);
    compare(b8FaultExpected,b8FaultCpu);
    std::cout<<"B8 CPU verification: four timers, cascades, prescalers, reloads, IRQ flags, video phase and atomic faults matched independent cycle reference.\n";
    // B9: graphics memory resident per lane; block write across 1KiB mirror,
    // load back, then halfword store/load. Byte write and VRAM remain faults.
    const std::vector<uint> b9Code={
        0x0005u,0xe8a1u, // STMIA r1!,{r0,r2}
        0x0018u,0xe8b3u, // LDMIA r3!,{r3,r4} base in list
        0x20b0u,0xe1c1u, // STRH r2,[r1]
        0x50b0u,0xe1d1u, // LDRH r5,[r1]
        0x0000u,0xe5c1u  // STRB r0,[r1] unsupported
    };
    constexpr size_t b9Stride=74240;
    std::vector<ExtendedState> b9In(4);
    std::vector<uint> b9Ram(4*b9Stride,0xdeadbeefu);
    for(size_t i=0;i<b9In.size();++i){
        auto& s=b9In[i];s.padding=1;
        s.low.r[0]=0x11223344u+(uint)i;s.low.r[2]=0xaabbccddu+(uint)i;
        s.low.r[1]=(i&1u?0x07000000u:0x05000000u)+0x3fcu;
        s.low.r[3]=s.low.r[1]+0x400u;
    }
    auto b9Mem=b9Ram;
    auto b9Expected=mixed_cpu(b9In,b9Code,4,b9Mem,false,true);
    auto b9Check=b9Ram;
    for(size_t i=0;i<b9Expected.size();++i){
        const auto& s=b9Expected[i];const auto& before=b9In[i];
        uint addr=before.low.r[1];
        auto slot=i*b9Stride+graphics_word_index(addr);
        auto mirror=i*b9Stride+graphics_word_index(addr+4u);
        auto half=i*b9Stride+graphics_word_index(addr+8u);
        b9Check[slot]=before.low.r[0];b9Check[mirror]=before.low.r[2];
        b9Check[half]=(b9Check[half]&0xffff0000u)|(before.low.r[2]&65535u);
        require(!s.low.fault&&s.low.steps==4&&s.low.reserved==8&&
            s.low.r[1]==addr+8u&&s.low.r[3]==before.low.r[0]&&
            s.low.r[4]==before.low.r[2]&&s.low.r[5]==(before.low.r[2]&65535u),
            "B9 graphics memory known trace");
    }
    require(b9Mem==b9Check,"B9 graphics memory isolation");
    auto b9Fault=b9Expected;
    b9Fault[1].low.reserved=0;b9Fault[1].low.r[1]=0x06000000u;
    auto b9FaultMem=b9Mem;
    auto b9Rejected=mixed_cpu(b9Fault,b9Code,1,b9FaultMem,false,true);
    for(size_t i=0;i<b9Fault.size();++i){
        auto expected=b9Fault[i];expected.low.fault=0xfffffffdu;
        require(identical(expected,b9Rejected[i]),"B9 unsupported graphics write atomicity");
    }
    require(b9FaultMem==b9Mem,"B9 rejected write mutated graphics RAM");
    std::vector<uint> b9Disabled(workramWords,0);
    auto b9DisabledState=mixed_cpu({b9In[0]},b9Code,1,b9Disabled);
    require(b9DisabledState[0].low.fault==0xfffffffdu,"B9 disabled graphics memory");
    std::cout<<"B9 CPU verification: palette/OAM block and halfword transfers, mirrored addresses, private lane isolation and atomic faults matched.\n";
    // B10 known ARM countdown -> Thumb loop, fixed synthetic bus waits.
    // 12 ARM instructions: 12*6 + 4*14 + 8 = 136 cycles.
    // Thumb ADD and taken B: 3+3+8 = 14 cycles. Total 150.
    const std::vector<uint> b10Program={2,4,5,7,
        0x0005u,0xe3a0u,0x0001u,0xe250u,0xfffdu,0x1affu,
        0xff17u,0xe12fu,0x3101u,0xe7fdu,0x6008u,0x46c0u};
    const uint b10Words=(uint)b10Program.size()-4u;
    std::vector<ExtendedState> b10Input(33);
    std::vector<uint> b10Scratch(b10Input.size()*64u,0);
    auto b10Pack=[](const ExtendedState& hw,uint* dst){
        for(uint r=0;r<15;++r)dst[r]=ext_read(hw,r);
        dst[15]=hw.low.flags;dst[16]=hw.low.reserved;dst[17]=hw.low.steps;
        dst[18]=hw.low.fault;dst[19]=hw.padding;
    };
    for(size_t i=0;i<b10Input.size();++i){
        auto& s=b10Input[i];s.padding=1;s.low.r[7]=0x08000011u;
        s.low.r[1]=(uint)i;
        ExtendedState hw{};
        ext_write(hw,0,280800u);ext_write(hw,2,0xf000ff00u+(uint)i);
        ext_write(hw,6,0x80u);
        b10Pack(hw,b10Scratch.data()+i*64u);
    }
    auto b10Expected=b10Input;auto b10ExpectedScratch=b10Scratch;
    for(size_t i=0;i<b10Expected.size();++i){
        auto& s=b10Expected[i];ExtendedState hw{};
        for(uint r=0;r<15;++r)ext_write(hw,r,b10Scratch[i*64u+r]);
        for(uint j=0;j<14;++j){
            uint ix=4u+s.low.reserved,op=b10Program[ix]&65535u;
            if(s.padding==1u)op|=(b10Program[ix+1u]&65535u)<<16;
            require(timed_register_step(s,hw,op,b10Words,2,4,5,7),"B10 timed step rejected");
        }
        require(s.low.steps==14&&s.padding==0&&s.low.reserved==8&&
            s.low.r[0]==0&&s.low.r[1]==i+1&&hw.low.reserved==150&&
            ext_read(hw,0)==54&&ext_read(hw,14)==1&&
            ext_read(hw,2)==0xf000ff96u+(uint)i,"B10 known instruction/clock trace");
        // Unsupported Thumb memory operation cannot mutate clock or registers.
        auto before=s;before.low.reserved=10;auto stopped=before,clockBefore=hw;
        require(!timed_register_step(stopped,hw,0x6008u,b10Words,2,4,5,7),"B10 accepted memory op");
        before.low.fault=0xfffffffdu;
        require(identical(before,stopped)&&identical(clockBefore,hw),"B10 non-atomic stop");
        b10Pack(hw,b10ExpectedScratch.data()+i*64u);
    }
    std::cout<<"B10 CPU verification: bounded ARM/Thumb execution advanced independent timer/video clock by exactly 150 known cycles; unsupported operation stopped atomically.\n";
    // B11 independent fixed-wait fixture: STR, LDR, BX, STRH, LDRH, B self.
    // EWRAM: 14+15+14+8+9+11=71. IWRAM: 9+10+14+6+7+11=57.
    const std::vector<uint> b11Program={2,4,5,7,
        0x0000u,0xe581u,0x2000u,0xe591u,0xff17u,0xe12fu,
        0x804au,0x884bu,0xe7feu,0x6008u};
    constexpr size_t b11Stride=73748u;
    std::vector<ExtendedState> b11Input(5);
    std::vector<uint> b11Scratch(b11Input.size()*b11Stride,0);
    for(size_t i=0;i<b11Input.size();++i){
        auto& s=b11Input[i];s.padding=1;s.low.r[0]=0x12345678u+(uint)i;
        s.low.r[1]=(i&1u)?0x03008000u:0x02040000u;s.low.r[7]=0x0800000du;
        ExtendedState hw{};ext_write(hw,0,280880u);ext_write(hw,2,0xff00u);ext_write(hw,6,0x80u);
        b10Pack(hw,b11Scratch.data()+i*b11Stride);
        std::fill(b11Scratch.begin()+i*b11Stride+20u,b11Scratch.begin()+(i+1)*b11Stride,0x13579bdfu);
    }
    auto b11Expected=b11Input;auto b11Mem=b11Scratch;auto b11KnownMem=b11Scratch;
    for(size_t i=0;i<b11Expected.size();++i){
        auto& s=b11Expected[i];ExtendedState hw{};
        for(uint r=0;r<15;++r)ext_write(hw,r,b11Scratch[i*b11Stride+r]);
        for(uint j=0;j<6;++j){
            uint ix=4u+s.low.reserved,op=b11Program[ix]&65535u;
            if(s.padding==1u)op|=(b11Program[ix+1u]&65535u)<<16;
            if(register_cycle_shape(s,op)==0xffffffffu){
                auto a=timed_ram_access(s,op);require(a.valid,"B11 RAM access");
                auto slot=i*b11Stride+20u+a.index;uint old=b11Mem[slot],next=old;
                require(timed_ram_step(s,hw,op,old,next,4,7),"B11 timed RAM step");
                if(!a.load)b11Mem[slot]=next;
            }else require(timed_register_step(s,hw,op,10,2,4,5,7),"B11 timed control step");
        }
        uint expectedCycles=(i&1u)?57u:71u,lo=(0x5678u+(uint)i);
        require(s.low.steps==6&&s.padding==0&&s.low.reserved==8&&
            s.low.r[2]==0x12345678u+(uint)i&&s.low.r[3]==lo&&
            hw.low.reserved==expectedCycles&&ext_read(hw,0)==expectedCycles-16u&&
            ext_read(hw,14)==1&&ext_read(hw,2)==0xff00u+expectedCycles,"B11 known state/clock");
        b11KnownMem[i*b11Stride+20u+block_index(b11Input[i].low.r[1])]=lo|(lo<<16);
        b10Pack(hw,b11Mem.data()+i*b11Stride);b10Pack(hw,b11KnownMem.data()+i*b11Stride);
        auto bad=s;bad.low.r[1]=0x04000000u;auto expectedBad=bad;expectedBad.low.fault=0xfffffffdu;
        auto prior=hw;uint next=0xdeadbeefu;
        require(!timed_ram_step(bad,hw,0x6008u,next,next,4,7)&&
            identical(bad,expectedBad)&&identical(hw,prior)&&next==0xdeadbeefu,"B11 atomic MMIO stop");
    }
    require(b11Mem==b11KnownMem,"B11 known RAM isolation");
    std::cout<<"B11 CPU verification: mapped EWRAM/IWRAM transfers, 71/57-cycle totals, timer/video state and atomic MMIO rejection matched.\n";
    // B12: LDRB VCOUNT, LDRH TM3CNT_L, B self twice. Fixed bus waits.
    // 7+7+11+11=36 cycles; initial timer FFFC/reload FFF0, overflow
    // at cycles 4,20,36. Counter sampled on second instruction = FFF3.
    const std::vector<uint> b12Program={2,4,5,7,0x7808u,0x881au,0xe7feu,0x801au};
    std::vector<ExtendedState> b12Input(4);
    std::vector<uint> b12Scratch(b12Input.size()*b11Stride,0x13579bdfu);
    for(size_t i=0;i<b12Input.size();++i){
        auto& s=b12Input[i];s.low.r[1]=0x04000006u;s.low.r[3]=0x0400010cu;
        ExtendedState hw{};
        ext_write(hw,0,1230u+1232u*(uint)i);ext_write(hw,5,0xfff0fffcu);
        ext_write(hw,9,0xc0u);
        b10Pack(hw,b12Scratch.data()+i*b11Stride);
    }
    auto b12Expected=b12Input;auto b12Mem=b12Scratch;
    for(size_t i=0;i<b12Expected.size();++i){
        auto& s=b12Expected[i];ExtendedState hw{};
        for(uint r=0;r<15;++r)ext_write(hw,r,b12Scratch[i*b11Stride+r]);
        for(uint j=0;j<4;++j){
            uint op=b12Program[4u+s.low.reserved];
            bool ok=timed_io_address(s,op)!=0xffffffffu?
                timed_io_step(s,hw,op,4):timed_register_step(s,hw,op,4,2,4,5,7);
            require(ok,"B12 timed IO step");
        }
        require(s.low.steps==4&&s.low.reserved==2&&s.low.r[0]==i&&s.low.r[2]==0xfff3u&&
            hw.low.reserved==36&&ext_read(hw,0)==1266u+1232u*(uint)i&&
            ext_read(hw,5)==0xfff0fff0u&&ext_read(hw,13)==3&&hw.low.flags==8u,
            "B12 known scanline/timer trace");
        b10Pack(hw,b12Mem.data()+i*b11Stride);
        auto stop=s;stop.low.reserved=3;auto expectedStop=stop;expectedStop.low.fault=0xfffffffdu;
        auto beforeHw=hw;
        require(!timed_io_step(stop,hw,0x801au,4)&&identical(stop,expectedStop)&&identical(hw,beforeHw),
            "B12 IO write atomic rejection");
    }
    // Prefetch stall examples: seq16=2, nonseq16=4, load wait=2.
    // Stall expands to 3, then subtracts 3 and 2: effective wait=-2.
    require(prefetch_single_cycles(2,4,4,0,1,0x08000004u,0)==3u,
        "B12 known prefetch arithmetic");
    require(prefetch_single_cycles(2,4,4,5,1,0x08000004u,0)==3u,
        "B12 longer prefetch arithmetic");
    std::cout<<"B12 CPU verification: independent VCOUNT/timer reads, scanline/overflow boundaries, clock advancement and read-only MMIO faults matched.\n";
    // B13: reload, enable, read, IE, IF read, disable, IF acknowledge,
    // MOV, IME, IME read. Known cycle sum: 6+6+7+6+7+6+6+3+6+7=60.
    const std::vector<uint> b13Program={2,4,5,7,
        0x8008u,0x804au,0x880bu,0x802cu,0x886eu,0x804fu,
        0x806cu,0x2701u,0x812fu,0x8928u};
    std::vector<ExtendedState> b13Input(5);
    std::vector<uint> b13Scratch(b13Input.size()*b11Stride,0x13579bdfu);
    for(size_t i=0;i<b13Input.size();++i){
        auto& s=b13Input[i];
        s.low.r[0]=0xfff0u;s.low.r[1]=0x04000100u+4u*(uint)(i%4u);
        s.low.r[2]=0xc0u;s.low.r[4]=8u<<(i%4u);s.low.r[5]=0x04000200u;
        ExtendedState hw{};b10Pack(hw,b13Scratch.data()+i*b11Stride);
    }
    auto b13Expected=b13Input;auto b13Mem=b13Scratch;
    for(size_t i=0;i<b13Expected.size();++i){
        auto& s=b13Expected[i];ExtendedState hw{};
        for(uint j=0;j<10;++j){
            require(!timer_irq_pending(hw),"B13 unexpected pending IRQ");
            uint op=b13Program[4u+s.low.reserved];
            bool ok=timer_control_address(s,op)!=0xffffffffu?
                timed_timer_control_step(s,hw,op,4):timed_io_address(s,op)!=0xffffffffu?
                timed_io_step(s,hw,op,4):timed_register_step(s,hw,op,10,2,4,5,7);
            require(ok,"B13 timed control step");
        }
        uint t=(uint)(i%4u),irq=8u<<t;
        require(s.low.steps==10&&s.low.reserved==10&&s.low.r[0]==1&&
            s.low.r[3]==0xfff6u&&s.low.r[6]==irq&&hw.low.reserved==60&&
            ext_read(hw,0)==60&&ext_read(hw,2u+t)==0xfff0fffau&&
            ext_read(hw,6u+t)==0&&ext_read(hw,10u+t)==1&&hw.low.flags==0&&
            hw.padding==(0x10000u|irq)&&!timer_irq_pending(hw),"B13 known timer/IRQ trace");
        b10Pack(hw,b13Mem.data()+i*b11Stride);
        auto pending=hw;pending.low.flags=1u<<t;
        require(timer_irq_pending(pending),"B13 IRQ request missing");
        pending.padding&=65535u;require(!timer_irq_pending(pending),"B13 IME mask");
    }
    auto b13PendingMem=b13Scratch;
    auto b13PendingInput=b13Input;
    auto b13PendingExpected=b13Input;
    for(size_t i=0;i<b13Input.size();++i){
        b13PendingMem[i*b11Stride+15]=1u<<(i%4u);
        b13PendingMem[i*b11Stride+19]=0x10000u|(8u<<(i%4u));
        b13PendingExpected[i].low.fault=0xfffffff6u;
    }
    // Control writes preserve the prescale remainder when unchanged; changing
    // prescale uses current modeled cycle phase, and timer0 ignores cascade.
    ExtendedState b13Control{},b13Clock{};
    b13Control.low.r[1]=0x04000102u;b13Control.low.r[0]=0x85u;
    b13Clock.low.reserved=5;ext_write(b13Clock,2,0x12340000u);
    require(timed_timer_control_step(b13Control,b13Clock,0x8008u,4)&&
        ext_read(b13Clock,2)==0x12341234u&&ext_read(b13Clock,6)==0x000b0081u,
        "B13 prescale alignment/timer0 cascade mask");
    std::cout<<"B13 CPU verification: timer reload/enable/disable, IE/IF/IME, overflow acknowledgement and pending IRQ detection matched known trace.\n";
    // B14 entry/return known state fixtures, independent expected banks.
    const std::vector<uint> b14Commands={0,1};
    std::vector<ExtendedState> b14Input(65);
    std::vector<uint> b14Scratch(b14Input.size()*64u,0x13579bdfu);
    auto b14Pack=[](IrqBank b,uint* dst){
        dst[0]=b.cpsr;dst[1]=b.userSP;dst[2]=b.userLR;
        dst[3]=b.irqSP;dst[4]=b.irqLR;dst[5]=b.spsr;
    };
    auto b14Entry=b14Input,b14Expected=b14Input;
    auto b14EntryMem=b14Scratch,b14ExpectedMem=b14Scratch;
    for(size_t i=0;i<b14Input.size();++i){
        auto& s=b14Input[i];s.padding=(uint)i&1u;s.low.flags=(uint)i&15u;
        s.low.reserved=mapped_half_index(0x08000100u+4u*(uint)i);
        for(uint r=0;r<13;++r)ext_write(s,r,0x12340000u+16u*(uint)i+r);
        s.sp=0x03007000u-4u*(uint)i;s.lr=0x08001000u+4u*(uint)i;
        IrqBank b{};b.cpsr=(s.low.flags<<28)|(i&2u?16u:31u)|(s.padding==0u?32u:0u)|(i&4u?64u:0u);
        b.irqSP=0x03007fa0u;b.irqLR=0x11111111u;b.spsr=0x22222222u;
        b14Pack(b,b14Scratch.data()+i*64u);
        auto next=s;auto bank=b;
        require(irq_enter(next,bank),"B14 entry rejected");
        auto known=s;known.padding=1;known.low.reserved=mapped_half_index(0x18u);
        known.low.steps=1;known.sp=b.irqSP;known.lr=mapped_half_address(s.low.reserved)+4u;
        IrqBank knownBank=b;knownBank.userSP=s.sp;knownBank.userLR=s.lr;
        knownBank.spsr=b.cpsr;knownBank.cpsr=(b.cpsr&0xffffffc0u)|0x92u;
        require(identical(next,known)&&bank.cpsr==knownBank.cpsr&&bank.spsr==b.cpsr&&
            bank.userSP==s.sp&&bank.userLR==s.lr&&bank.irqSP==b.irqSP&&bank.irqLR==b.irqLR,
            "B14 known IRQ entry");
        b14Entry[i]=known;b14Pack(knownBank,b14EntryMem.data()+i*64u);
        require(irq_subs_return(next,bank),"B14 return rejected");
        auto returned=s;returned.low.steps=2;
        knownBank.cpsr=b.cpsr;knownBank.irqLR=known.lr;
        require(identical(next,returned)&&bank.cpsr==b.cpsr&&bank.irqLR==known.lr&&
            bank.irqSP==b.irqSP&&bank.spsr==b.cpsr,"B14 known IRQ return");
        b14Expected[i]=returned;b14Pack(knownBank,b14ExpectedMem.data()+i*64u);
        auto masked=s;auto maskedBank=b;maskedBank.cpsr|=128u;
        auto maskedExpected=masked;maskedExpected.low.fault=0xfffffff6u;
        require(!irq_enter(masked,maskedBank)&&identical(masked,maskedExpected)&&
            maskedBank.cpsr==(b.cpsr|128u)&&maskedBank.spsr==b.spsr,
            "B14 masked IRQ atomic rejection");
    }
    auto b14Masked=b14Scratch;
    auto b14MaskedExpected=b14Input;
    for(size_t i=0;i<b14Input.size();++i){b14Masked[i*64u]|=128u;b14MaskedExpected[i].low.fault=0xfffffff6u;}
    std::cout<<"B14 CPU verification: isolated USER/SYSTEM IRQ entry, banked SP/LR, SPSR restore, ARM/Thumb return and masked IRQ rejection matched known states.\n";
    // B15: synthetic ROM Thumb ADD, timer overflow, IRQ entry, BIOS STRH IF,
    // ADDS r6,#1, SUBS PC,LR,#4, then next ROM ADD. Known time 20 cycles.
    constexpr uint b15Words=4u;
    constexpr size_t b15Stride=73754u;
    std::vector<uint> b15Program={2,4,5,7,0x3001u,0x3101u,0xe7feu,0x46c0u};
    b15Program.resize(4u+b15Words+8192u,0u);
    size_t b15Vector=4u+b15Words+12u;
    b15Program[b15Vector]=0x40b0u;b15Program[b15Vector+1]=0xe1c5u;
    b15Program[b15Vector+2]=0x6001u;b15Program[b15Vector+3]=0xe296u;
    b15Program[b15Vector+4]=0xf004u;b15Program[b15Vector+5]=0xe25eu;
    std::vector<ExtendedState> b15Input(5);
    std::vector<uint> b15Scratch(b15Input.size()*b15Stride,0x13579bdfu);
    auto b15Expected=b15Input;auto b15Mem=b15Scratch;
    for(size_t i=0;i<b15Input.size();++i){
        auto& s=b15Input[i];s.low.r[1]=(uint)i;s.low.r[4]=8u;s.low.r[5]=0x04000202u;
        s.low.r[6]=10u+(uint)i;s.sp=0x03007000u-4u*(uint)i;s.lr=0x08001000u;
        ExtendedState hw{};ext_write(hw,2,0xfffeu);ext_write(hw,6,0xc0u);hw.padding=0x10008u;
        IrqBank bank{};bank.cpsr=0x3fu;bank.irqSP=0x03007fa0u;
        b10Pack(hw,b15Scratch.data()+i*b15Stride);b14Pack(bank,b15Scratch.data()+i*b15Stride+73748u);
        auto next=s;auto clock=hw;auto b=bank;
        require(timed_register_step(next,clock,0x3001u,b15Words,2,4,5,7),"B15 initial ROM ADD");
        irq_sync_status(next,b);
        require(timer_irq_pending(clock)&&timed_irq_enter(next,clock,b,b15Words),"B15 timed IRQ entry");
        require(mapped_half_address(next.low.reserved)==0x18u&&next.lr==0x08000006u&&
            next.sp==bank.irqSP&&clock.low.reserved==5u,"B15 known entry");
        const uint handler[]={0xe1c540b0u,0xe2966001u,0xe25ef004u};
        for(uint op:handler)require(timed_irq_handler_step(next,clock,b,op,b15Words,2,4,5,7),"B15 handler step");
        require(next.low.reserved==1u&&next.padding==0u&&next.sp==s.sp&&next.lr==s.lr&&
            clock.low.reserved==17u&&!timer_irq_pending(clock)&&b.cpsr==0x3fu,"B15 known return");
        require(timed_register_step(next,clock,0x3101u,b15Words,2,4,5,7),"B15 resumed ROM ADD");
        irq_sync_status(next,b);
        require(next.low.steps==6u&&next.low.reserved==2u&&next.low.r[0]==1u&&
            next.low.r[1]==i+1u&&next.low.r[6]==11u+i&&next.low.flags==0u&&
            clock.low.reserved==20u&&ext_read(clock,2)==18u&&ext_read(clock,10)==1u&&
            clock.low.flags==0u&&b.spsr==0x3fu&&b.irqLR==0x08000006u&&b.userSP==s.sp,
            "B15 known integrated IRQ/clock trace");
        b15Expected[i]=next;b10Pack(clock,b15Mem.data()+i*b15Stride);
        b14Pack(b,b15Mem.data()+i*b15Stride+73748u);
    }
    std::cout<<"B15 CPU verification: timer overflow delivered to synthetic BIOS, IF acknowledged, status/banks restored, ROM resumed in exactly 20 modeled cycles.\n";
    // B16 independent byte-wise reference; mixed widths, direction, fixed
    // addresses, mirrors, same-word halfwords and overlapping transfers.
    constexpr size_t b16Stride=73728u;
    std::vector<ExtendedState> b16Input(33);
    std::vector<uint> b16Ram(b16Input.size()*b16Stride);
    for(size_t i=0;i<b16Input.size();++i){
        auto& s=b16Input[i];
        uint bytes=i&1u?4u:2u,sm=(uint)(i/2)%3u,dm=(uint)(i/6)%3u;
        s.padding=(uint)i%4u;
        s.low.r[0]=0x02040020u+(sm==1u?8u*bytes:0u);
        s.low.r[1]=0x03008040u+(dm==1u?8u*bytes:0u);
        if(i%5u==0u){s.low.r[0]=0x02000100u;s.low.r[1]=0x02000100u+bytes;sm=dm=0;}
        s.low.r[2]=9u;s.low.r[3]=0xc000u|(bytes==4u?1024u:0u)|(sm<<7)|(dm<<5);
        for(size_t w=0;w<b16Stride;++w)
            b16Ram[i*b16Stride+w]=0x9e3779b9u*(uint)(w+1u)+0x10001u*(uint)i;
    }
    // Invalid descriptor probes: region crossing, timing mode, misalignment,
    // source mode 3, zero count, excessive count and unsupported IO target.
    b16Input[26].low.r[0]=0x02fffffcu;b16Input[26].low.r[3]=0xc400u;
    b16Input[27].low.r[3]|=0x1000u;
    b16Input[28].low.r[0]|=1u;
    b16Input[29].low.r[3]|=0x180u;
    b16Input[30].low.r[2]=0u;
    b16Input[31].low.r[2]=1025u;
    b16Input[32].low.r[1]=0x04000000u;
    auto b16Expected=b16Input;auto b16ExpectedRam=b16Ram;
    for(size_t i=0;i<b16Input.size();++i){
        auto& s=b16Expected[i];
        if(i>=26u){s.low.fault=0xfffffffdu;continue;}
        uint c=s.low.r[3],bytes=c&1024u?4u:2u,sm=(c>>7)&3u,dm=(c>>5)&3u;
        uint source=s.low.r[0],dest=s.low.r[1];
        auto phys=[](uint a){return (a>>24)==2u?(a&0x3ffffu):0x40000u+(a&0x7fffu);};
        auto* mem=b16ExpectedRam.data()+i*b16Stride;
        uint cycles=0;
        for(uint n=0;n<9u;++n){
            uint value=0;
            for(uint k=0;k<bytes;++k){
                uint off=phys(source+k);
                value|=((mem[off/4u]>>(8u*(off%4u)))&255u)<<(8u*k);
            }
            for(uint k=0;k<bytes;++k){
                uint off=phys(dest+k),shift=8u*(off%4u);
                mem[off/4u]=(mem[off/4u]&~(255u<<shift))|(((value>>(8u*k))&255u)<<shift);
            }
            cycles+=2u;
            if((source>>24)==2u)cycles+=bytes==4u?5u:2u;
            if((dest>>24)==2u)cycles+=bytes==4u?5u:2u;
            if(sm==0u)source+=bytes;else if(sm==1u)source-=bytes;
            if(dm==0u)dest+=bytes;else if(dm==1u)dest-=bytes;
        }
        s.low.r[0]=source;s.low.r[1]=dest;s.low.r[2]=0;s.low.r[3]=c&0x7fffu;
        s.low.r[4]=1u<<(8u+s.padding);s.low.r[5]=9;s.low.r[6]=cycles;s.low.r[7]=1;s.low.steps=9;
    }
    auto b16Cpu=b16Input;auto b16CpuRam=b16Ram;
    for(uint pass=0;pass<3u;++pass)for(size_t i=0;i<b16Cpu.size();++i){
        auto& s=b16Cpu[i];
        if(s.low.fault||(s.low.r[3]&0x8000u)==0u)continue;
        if(!dma_valid(s)){s.low.fault=0xfffffffdu;continue;}
        for(uint k=0;k<3u&&s.low.r[2]!=0u;++k){
            uint a=s.low.r[0],d=s.low.r[1],bytes=s.low.r[3]&1024u?4u:2u;
            auto* mem=b16CpuRam.data()+i*b16Stride;
            uint value=dma_read_unit(mem[block_index(a)],a,bytes);
            uint ix=block_index(d);
            mem[ix]=dma_write_unit(mem[ix],value,d,bytes);
            dma_finish_unit(s);
        }
    }
    compare(b16Expected,b16Cpu);
    require(b16ExpectedRam==b16CpuRam,"B16 byte reference memory mismatch");
    std::cout<<"B16 CPU verification: immediate DMA halfword/word transfers, increment/decrement/fixed addresses, overlap, mirrors, completion flags and atomic faults matched byte reference.\n";
    // B17 known CPU program: three MMIO stores -> three DMA beats -> ADD.
    // Test mirrored palette, VRAM and OAM, and a fixed-source IWRAM copy.
    // The fourth lane requests an IRQ: completion is latched, CPU stops.
    constexpr size_t b17Stride=98844u,b17Desc=98836u;
    const std::vector<uint> b17Program={2,4,5,7,0x6018u,0x6059u,0x609au,0x3401u};
    std::vector<ExtendedState> b17In(4);
    std::vector<uint> b17Ram(b17In.size()*b17Stride,0xdeadbeefu);
    for(size_t i=0;i<b17In.size();++i){
        auto& s=b17In[i];s.low.r[0]=i==3?0x03000000u:0x02000000u;
        s.low.r[1]=i==0?0x05000400u:i==1?0x06018000u:i==2?0x07000400u:0x03000020u;
        s.low.r[2]=(i==1?0x84000000u:i==3?0xc1000000u:0x80000000u)|3u;
        s.low.r[3]=0x040000d4u;
        ExtendedState hw{};b10Pack(hw,b17Ram.data()+i*b17Stride);
        auto* mem=b17Ram.data()+i*b17Stride;
        std::fill(mem+b17Desc,mem+b17Desc+8,0u);
        uint ix=20u+block_index(s.low.r[0]);
        mem[ix]=0x22221111u;mem[ix+1]=0x44443333u;mem[ix+2]=0x66665555u;
    }
    auto b17Expected=b17In;auto b17Mem=b17Ram;auto b17Known=b17Ram;
    for(size_t i=0;i<b17In.size();++i){
        auto& s=b17Expected[i];ExtendedState hw{},d{};d.padding=3u;
        for(uint op:{0x6018u,0x6059u,0x609au})
            require(dma17_program(s,hw,d,op,4,0u),"B17 MMIO setup");
        uint bytes=i==1?4u:2u;
        auto* mem=b17Mem.data()+i*b17Stride;
        for(uint n=0;n<3u;++n){
            uint a=d.low.r[0],dst=d.low.r[1],ix=20u+dma17_index(dst);
            uint value=dma_read_unit(mem[20u+block_index(a)],a,bytes);
            uint result=dma_write_unit(mem[ix],value,dst,bytes);
            require(dma17_beat(d,hw,2,4,5,7),"B17 DMA beat");mem[ix]=result;
        }
        if(i==3){require(d.low.r[4]==0x800u,"B17 IRQ latch");s.low.fault=0xfffffff6u;}
        else require(timed_register_step(s,hw,0x3401u,4,2,4,5,7),"B17 resumed CPU");
        uint elapsed=i==1?45u:i==3?24u:33u;
        require(hw.low.reserved==elapsed&&ext_read(hw,0)==elapsed&&
            s.low.steps==(i==3?3u:4u)&&s.low.reserved==(i==3?3u:4u)&&
            s.low.r[4]==(i==3?0u:1u)&&d.low.r[2]==0u&&
            (d.low.r[3]&0x8000u)==0u&&d.low.r[5]==3u&&d.low.r[7]==1u,
            "B17 known CPU/DMA/clock sequence");
        auto* known=b17Known.data()+i*b17Stride;
        uint index=i==0?73728u:i==1?90624u:i==2?73984u:65544u;
        if(i==1){known[20u+index]=0x22221111u;known[21u+index]=0x44443333u;known[22u+index]=0x66665555u;}
        else if(i==3){known[20u+index]=0x11111111u;known[21u+index]=0xdead1111u;}
        else{known[20u+index]=0x22221111u;known[21u+index]=0xdead3333u;}
        b10Pack(hw,mem);b10Pack(hw,known);
        for(uint r=0;r<8u;++r){mem[b17Desc+r]=d.low.r[r];known[b17Desc+r]=d.low.r[r];}
        auto before=s;before.low.fault=0;before.low.reserved=2;
        before.low.r[2]=0x90000003u;
        auto stopped=before;auto prior=d;auto priorClock=hw;
        require(!dma17_program(stopped,hw,d,0x609au,4,0u)&&stopped.low.fault==0xfffffffdu&&
            identical(prior,d)&&identical(priorClock,hw),"B17 unsupported delayed DMA atomic stop");
    }
    require(b17Mem==b17Known,"B17 known graphics/VRAM mirror contents");
    std::cout<<"B17 CPU verification: DMA3 MMIO setup, CPU stall, mirrored palette/OAM/VRAM writes, clock advancement, resume and completion IRQ stop matched known sequence.\n";
    // B18: FireRed-sized 1200-unit ROM-to-IWRAM copies in both widths.
    // Source at 0x08020000 exercises initial nonseq and immutable ROM bounds.
    std::vector<uint> b18Program={2,4,5,7,0x6018u,0x6059u,0x609au,0x3401u};
    constexpr uint b18Offset=0x20000u,b18Count=1200u;
    constexpr uint b18Words=b18Offset/2u+b18Count*2u;
    b18Program.resize(4u+b18Words,0u);
    for(uint j=0;j<b18Count*2u;++j)b18Program[4u+b18Offset/2u+j]=(j*73u+0x1234u)&65535u;
    std::vector<ExtendedState> b18Input(4);
    std::vector<uint> b18Ram(b18Input.size()*b17Stride,0xdeadbeefu);
    auto b18Expected=b18Input;auto b18Mem=b18Ram;auto b18Known=b18Ram;
    for(size_t i=0;i<b18Input.size();++i){
        auto& s=b18Input[i];s.low.r[0]=0x08000000u+b18Offset;
        s.low.r[1]=0x03008000u;
        s.low.r[2]=(i==0?0x80000000u:0x84000000u)|b18Count;
        s.low.r[3]=0x040000d4u;
        if(i==2)s.low.r[0]+=4u; // 32-bit copy crosses end.
        if(i==3)s.low.r[0]=0x080000c4u; // GPIO, must reject.
        ExtendedState hw{},d{};d.padding=3;
        auto* original=b18Ram.data()+i*b17Stride;
        b10Pack(hw,original);std::fill(original+b17Desc,original+b17Desc+8,0u);
        auto* mem=b18Mem.data()+i*b17Stride;
        auto* known=b18Known.data()+i*b17Stride;
        std::copy(original,original+b17Stride,mem);std::copy(original,original+b17Stride,known);
        auto next=s;
        require(dma17_program(next,hw,d,0x6018u,4,b18Words)&&
            dma17_program(next,hw,d,0x6059u,4,b18Words),"B18 address setup");
        auto before=hw,prior=d;
        bool started=dma17_program(next,hw,d,0x609au,4,b18Words);
        if(i>=2){
            require(!started&&next.low.fault==0xfffffffdu&&identical(hw,before)&&identical(d,prior),
                "B18 ROM preflight atomic stop");
        }else{
            require(started,"B18 valid ROM setup");
            uint bytes=i==0?2u:4u;
            for(uint j=0;j<b18Count;++j){
                uint ri=4u+((d.low.r[0]-0x08000000u)>>1);
                uint value=b18Program[ri];
                if(bytes==4u)value|=b18Program[ri+1u]<<16;
                uint ix=20u+dma17_index(d.low.r[1]);
                mem[ix]=dma_write_unit(mem[ix],value,d.low.r[1],bytes);
                require(dma17_beat(d,hw,2,4,5,7),"B18 ROM beat");
            }
            // Independent known destination words, no shared address decoder.
            uint words=i==0?b18Count/2u:b18Count;
            for(uint w=0;w<words;++w){
                uint lo=(2u*w*73u+0x1234u)&65535u;
                uint hi=((2u*w+1u)*73u+0x1234u)&65535u;
                known[20u+65536u+w]=lo|(hi<<16);
            }
            require(timed_register_step(next,hw,0x3401u,b18Words,2,4,5,7),"B18 resume");
            uint elapsed=18u+3u+(i==0?4802u:8402u);
            require(hw.low.reserved==elapsed&&ext_read(hw,0)==elapsed&&
                d.low.r[6]==elapsed-21u&&d.low.r[5]==b18Count&&d.low.r[2]==0u&&
                d.low.r[7]==1u&&next.low.steps==4u&&next.low.r[4]==1u,
                "B18 known ROM transfer cycles");
        }
        b18Expected[i]=next;b10Pack(hw,mem);b10Pack(hw,known);
        for(uint r=0;r<8;++r)mem[b17Desc+r]=known[b17Desc+r]=d.low.r[r];
    }
    require(b18Mem==b18Known,"B18 immutable ROM known destination contents");
    std::cout<<"B18 CPU verification: 1200-unit halfword/word cartridge DMA into mirrored IWRAM, fixed wait costs, CPU resume, bounds/GPIO atomic rejection matched known sequence.\n";
    // B19: two queues, timer0 every 2 cycles and timer1 every 3 cycles,
    // 64 ticks, independent byte-by-byte queue reference, four valid lanes
    // and one invalid refill that must reject both queue updates and clock.
    constexpr size_t b19Stride=73768u,b19A=73728u,b19B=73748u;
    std::vector<ExtendedState> b19Input(5);
    std::vector<uint> b19Ram(b19Input.size()*b19Stride,0u);
    std::vector<ExtendedState> b19InitA(5),b19InitB(5);
    for(size_t i=0;i<b19Input.size();++i){
        auto& hw=b19Input[i];
        ext_write(hw,0,280880u);ext_write(hw,2,0xfffefffeu);ext_write(hw,3,0xfffdfffdu);
        ext_write(hw,6,0x80u);ext_write(hw,7,0x80u);
        auto* mem=b19Ram.data()+i*b19Stride;
        for(uint w=0;w<73728u;++w)mem[w]=0x9e3779b9u*(w+1u)+0x1020304u*(uint)i;
        auto& a=b19InitA[i];auto& b=b19InitB[i];
        a.r8=(uint)(i*7u)&31u;a.r9=16u;a.r10=0x03008000u;
        a.low.flags=1u;a.padding=0u;
        b.r8=29u;b.r9=i==0?0u:32u;b.r10=0x02040000u;
        b.low.flags=i==1?0u:1u;b.padding=i==2?0u:1u;
        for(uint w=0;w<8u;++w){
            a.low.r[w]=0x04030201u+0x04040404u*w;
            b.low.r[w]=0x84838281u+0x04040404u*w;
        }
        if(i==4){a.r10=0x04000000u;ext_write(hw,2,0xfffeffffu);}
        b10Pack(a,mem+b19A);b10Pack(b,mem+b19B);
    }
    auto b19Expected=b19Input;auto b19ExpectedMem=b19Ram;
    for(size_t i=0;i<b19Input.size();++i){
        auto& hw=b19Expected[i];
        if(i==4){hw.low.fault=0xfffffffdu;continue;}
        auto* mem=b19ExpectedMem.data()+i*b19Stride;
        // Reference uses byte-addressed circular storage, independent of
        // the shared FIFO functions. Timer periods are known constants.
        auto reference=[&](ExtendedState q){
            uint bytes[32]{};
            for(uint k=0;k<32u;++k)bytes[k]=(q.low.r[k/4u]>>(8u*(k%4u)))&255u;
            uint period=q.padding==0u?2u:3u;
            for(uint t=period;t<=64u;t+=period){
                if(q.r9){q.lr=bytes[q.r8];q.r8=(q.r8+1u)%32u;--q.r9;++q.r11;}
                else ++q.r12;
                ++q.low.steps;
                if(q.low.flags&&q.r9<=16u){
                    for(uint k=0;k<16u;++k){
                        uint addr=q.r10+k,off=(addr>>24)==2u?(addr&0x3ffffu):0x40000u+(addr&0x7fffu);
                        bytes[(q.r8+q.r9)%32u]=(mem[off/4u]>>(8u*(off%4u)))&255u;++q.r9;
                    }
                    q.r10+=16u;++q.sp;
                }
            }
            for(uint w=0;w<8u;++w)
                q.low.r[w]=bytes[w*4u]|(bytes[w*4u+1u]<<8)|(bytes[w*4u+2u]<<16)|(bytes[w*4u+3u]<<24);
            return q;
        };
        b10Pack(reference(b19InitA[i]),mem+b19A);b10Pack(reference(b19InitB[i]),mem+b19B);
        ext_write(hw,0,48u);ext_write(hw,1,1u);ext_write(hw,3,0xfffdfffeu);
        ext_write(hw,10,32u);ext_write(hw,11,21u);ext_write(hw,14,1u);
        hw.low.reserved=64u;hw.low.steps=64u;
    }
    auto b19Cpu=b19Input;auto b19CpuMem=b19Ram;
    for(size_t i=0;i<b19Input.size();++i){
        auto& hw=b19Cpu[i];auto a=b19InitA[i],b=b19InitB[i];
        auto* mem=b19CpuMem.data()+i*b19Stride;
        auto refill=[&](ExtendedState& q){
            uint addr=q.r10;
            fifo19_refill(q,mem[block_index(addr)],mem[block_index(addr+4u)],
                mem[block_index(addr+8u)],mem[block_index(addr+12u)]);
        };
        for(uint t=0;t<64u;++t){
            uint mask=0u;
            if(!fifo19_tick(hw,a,b,mask)){hw.low.fault=0xfffffffdu;break;}
            if(mask&1u)refill(a);if(mask&2u)refill(b);
        }
        b10Pack(a,mem+b19A);b10Pack(b,mem+b19B);
    }
    compare(b19Expected,b19Cpu);
    require(b19ExpectedMem==b19CpuMem,"B19 independent byte queue reference mismatch");
    std::cout<<"B19 CPU verification: dual timer-selected audio FIFO queues, 32-byte ring wrapping, four-word work-RAM refills, disabled refill/underflow, and atomic bad-source rejection matched independent byte reference.\n";
    // B20: three setup stores (18 cycles), three EWRAM->palette
    // halfword beats (12 cycles), IRQ entry (2), BIOS ack/add/return
    // (12), resumed ROM ADD (3). Timer overflow at cycle 20, during
    // DMA; DMA completion IRQ at cycle 30. Three lanes vary IF sources.
    constexpr uint b20Words=6u;
    constexpr size_t b20Stride=98850u,b20Bank=98844u;
    std::vector<uint> b20Program={2,4,5,7,0x6018u,0x6059u,0x609au,0x3701u,0xe7feu,0x46c0u};
    b20Program.resize(4u+b20Words+8192u,0u);
    uint b20Vector=4u+b20Words+12u;
    b20Program[b20Vector]=0x40b0u;b20Program[b20Vector+1]=0xe1c5u;
    b20Program[b20Vector+2]=0x6001u;b20Program[b20Vector+3]=0xe296u;
    b20Program[b20Vector+4]=0xf004u;b20Program[b20Vector+5]=0xe25eu;
    std::vector<ExtendedState> b20Input(3);
    std::vector<uint> b20Ram(b20Input.size()*b20Stride,0xdeadbeefu);
    auto b20Expected=b20Input;auto b20Mem=b20Ram;
    auto b20MidExpected=b20Input;auto b20MidMem=b20Ram;
    for(size_t i=0;i<b20Input.size();++i){
        auto& s=b20Input[i];
        s.low.r[0]=0x02000000u;s.low.r[1]=0x05000000u;
        s.low.r[2]=(i==1?0x80000000u:0xc0000000u)|3u;
        s.low.r[3]=0x040000d4u;s.low.r[4]=0x808u;s.low.r[5]=0x04000202u;
        s.low.r[6]=10u+(uint)i;s.low.r[7]=20u+(uint)i;
        s.sp=0x03007000u-4u*(uint)i;s.lr=0x08001000u;
        ExtendedState hw{},d{};d.padding=3u;
        ext_write(hw,2,0xffecu);ext_write(hw,6,i==2?0x80u:0xc0u);
        hw.padding=0x10808u;
        IrqBank bank{};bank.cpsr=0x3fu;bank.irqSP=0x03007fa0u;
        auto* original=b20Ram.data()+i*b20Stride;
        b10Pack(hw,original);b14Pack(bank,original+b20Bank);
        std::fill(original+b17Desc,original+b17Desc+8,0u);
        original[20u]=0x22221111u;original[21u]=0x44443333u;
        auto* mem=b20Mem.data()+i*b20Stride;
        auto* mid=b20MidMem.data()+i*b20Stride;
        std::copy(original,original+b20Stride,mem);std::copy(original,original+b20Stride,mid);
        auto next=s;
        for(uint op:{0x6018u,0x6059u,0x609au}){
            require(dma17_program(next,hw,d,op,4,b20Words),"B20 setup");
            irq_sync_status(next,bank);
        }
        require(hw.low.reserved==18u&&!timer_irq_pending(hw),"B20 setup timing");
        for(uint j=0;j<3u;++j){
            uint a=d.low.r[0],dst=d.low.r[1];
            uint ix=20u+dma17_index(dst);
            uint value=dma_read_unit(mem[20u+block_index(a)],a,2u);
            uint result=dma_write_unit(mem[ix],value,dst,2u);
            require(dma17_beat(d,hw,2,4,5,7),"B20 DMA beat");
            mem[ix]=result;dma20_latch(hw,d);
            if(j==1u){
                require(next.low.steps==3u&&next.low.reserved==3u&&
                    d.low.r[2]==1u&&hw.low.reserved==26u&&modeled_if(hw)==(i==2?0u:8u),
                    "B20 pending timer during active DMA");
                b20MidExpected[i]=next;
                std::copy(mem,mem+b20Stride,mid);b10Pack(hw,mid);b14Pack(bank,mid+b20Bank);
                for(uint r=0;r<8u;++r)mid[b17Desc+r]=d.low.r[r];
            }
        }
        uint expectedIF=i==0?0x808u:i==1?8u:0x800u;
        require(hw.low.reserved==30u&&modeled_if(hw)==expectedIF&&timer_irq_pending(hw)&&
            d.low.r[2]==0u&&d.low.r[4]==0u&&d.low.r[6]==12u&&d.low.r[7]==1u&&
            mem[20u+73728u]==0x22221111u&&mem[21u+73728u]==0xdead3333u,
            "B20 known DMA completion");
        require(timed_irq_enter(next,hw,bank,b20Words)&&next.lr==0x0800000au&&
            hw.low.reserved==32u,"B20 IRQ after DMA");
        for(uint op:{0xe1c540b0u,0xe2966001u,0xe25ef004u})
            require(timed_irq_handler_step(next,hw,bank,op,b20Words,2,4,5,7),"B20 handler");
        require(!timer_irq_pending(hw)&&modeled_if(hw)==0u&&next.low.reserved==3u&&
            next.padding==0u&&hw.low.reserved==44u,"B20 return after acknowledgement");
        require(timed_register_step(next,hw,0x3701u,b20Words,2,4,5,7),"B20 CPU resume");
        irq_sync_status(next,bank);
        require(next.low.steps==8u&&next.low.reserved==4u&&next.low.r[6]==11u+i&&
            next.low.r[7]==21u+i&&next.sp==s.sp&&next.lr==s.lr&&bank.cpsr==0x3fu&&
            bank.spsr==0x3fu&&bank.irqLR==0x0800000au&&
            hw.low.reserved==47u&&ext_read(hw,0)==47u&&ext_read(hw,2)==27u&&
            ext_read(hw,10)==1u&&hw.low.flags==0u,"B20 known combined sequence");
        // Selective acknowledgement must preserve the other source.
        auto ack=hw;ack.low.flags=0x801u;modeled_if_ack(ack,8u);
        require(modeled_if(ack)==0x800u,"B20 timer-only ack");modeled_if_ack(ack,0x800u);
        require(modeled_if(ack)==0u,"B20 DMA-only ack");
        b20Expected[i]=next;b10Pack(hw,mem);b14Pack(bank,mem+b20Bank);
        for(uint r=0;r<8u;++r)mem[b17Desc+r]=d.low.r[r];
    }
    std::cout<<"B20 CPU verification: combined DMA3 and timer IRQ, bus ownership until DMA completion, simultaneous IF flags, acknowledgement and CPU resume matched known 47-cycle trace.\n";
    // B21 extends B20's three lanes with preconfigured audio queues.
    // Timer0 overflows once at cycle 20; timer1 every ten cycles (four).
    // A has 16 initial bytes and refills once; B starts empty and refills twice. Audio work units
    // consume no modeled cycles; 11 base units + 5 sample units = 16.
    constexpr size_t b21Stride=98890u,b21A=98850u,b21B=98870u;
    auto b21Input=b20Input,b21Expected=b20Expected;
    std::vector<uint> b21Ram(b21Input.size()*b21Stride,0u),b21Mem=b21Ram;
    for(size_t i=0;i<b21Input.size();++i){
        auto* original=b21Ram.data()+i*b21Stride;
        auto* expected=b21Mem.data()+i*b21Stride;
        std::copy_n(b20Ram.data()+i*b20Stride,b20Stride,original);
        std::copy_n(b20Mem.data()+i*b20Stride,b20Stride,expected);
        // Timer1 independent of timer0: enabled, no interrupt, period 10.
        original[3]=0xfff6fff6u;original[7]=0x80u;
        expected[3]=0xfff6fffdu;expected[7]=0x80u;expected[11]=4u;
        // Independent source words in IWRAM, not touched by DMA3.
        for(uint w=0;w<12u;++w){
            uint val=0x04030201u+0x04040404u*w+0x01010101u*(uint)i;
            original[20u+65536u+w]=expected[20u+65536u+w]=val;
        }
        ExtendedState a{},b{};
        a.r9=16u;a.r10=0x03000000u;a.low.flags=1u;
        b.r10=0x03000010u;b.low.flags=1u;b.padding=1u;
        for(uint w=0;w<4;++w)a.low.r[w]=0x14131211u+0x04040404u*w;
        b10Pack(a,original+b21A);b10Pack(b,original+b21B);
        auto qa=a,qb=b;
        // Feed independently known timer deltas into the shared service.
        ExtendedState hw{};ext_write(hw,10u,1u);ext_write(hw,11u,4u);
        auto service=[&](ExtendedState& q){
            uint mask=0u;
            require(fifo21_prepare(hw,q,mask),"B21 pending sample");
            if(mask){
                uint ix=20u+block_index(q.r10);
                fifo19_refill(q,original[ix],original[ix+1u],original[ix+2u],original[ix+3u]);
            }
        };
        service(qa);
        for(uint n=0;n<4u;++n)service(qb);
        // Check exact bytes, ring positions, consumption and refill counts.
        // A consumes initial 0x11, appends 16 bytes at indices 16..31.
        // B underflows at t=10 and refills to 16 bytes. At t=20 it
        // consumes one byte and refills again to 31. The t=30 and t=40
        // samples leave 29 bytes and two completed bursts.
        require(qa.r8==1u&&qa.r9==31u&&qa.r11==1u&&qa.r12==0u&&qa.lr==0x11u&&
            qa.sp==1u&&qa.r10==0x03000010u&&qa.low.reserved==1u&&qa.low.steps==1u&&
            qb.r8==3u&&qb.r9==29u&&qb.r11==3u&&qb.r12==1u&&qb.lr==0x13u+i&&
            qb.sp==2u&&qb.r10==0x03000030u&&qb.low.reserved==4u&&qb.low.steps==4u,
            "B21 known queue state");
        for(uint w=0;w<4u;++w){
            require(qa.low.r[w]==a.low.r[w]&&qa.low.r[w+4u]==original[20u+65536u+w]&&
                qb.low.r[w]==original[20u+65540u+w]&&
                qb.low.r[w+4u]==original[20u+65544u+w],"B21 known queue bytes");
        }
        require(fifo21_pending(hw,qa)==0u&&fifo21_pending(hw,qb)==0u,"B21 fully drained");
        b10Pack(qa,expected+b21A);b10Pack(qb,expected+b21B);
        auto bad=a;bad.r10=0x04000000u;auto unchanged=bad;uint mask=0u;
        require(!fifo21_prepare(hw,bad,mask)&&identical(bad,unchanged),"B21 invalid refill atomic rejection");
    }
    // Bad source: first B pulse occurs during second setup store at t=12.
    // Fault at the next work unit; the already committed CPU/clock remains.
    std::vector<ExtendedState> b21BadInput{b21Input[0]};
    std::vector<uint> b21BadRam(b21Ram.begin(),b21Ram.begin()+b21Stride);
    b21BadRam[b21B+10u]=0x04000000u;
    std::cout<<"B21 CPU verification: independently counted pending timer samples, exact audio bytes, dual refills, overflow accounting and atomic invalid-source rejection matched known sequence.\n";
    // B25: known Thumb literal + RAM blocks and ARM palette blocks +
    // immutable ROM word. Default ROM fetch wait counts; no prefetch.
    constexpr size_t b25Stride=74247u;
    std::vector<uint> b25Code(32u+8192u,0u);
    b25Code[0]=0x4803u;b25Code[1]=0xc105u;b25Code[2]=0xcb30u;b25Code[3]=0x3601u;
    b25Code[8]=0x5678u;b25Code[9]=0x1234u;
    const uint b25Arm[]={0xe8a10005u,0xe8b30030u,0xe5976000u,0xe2866001u};
    for(uint i=0;i<4u;++i){b25Code[16u+2u*i]=b25Arm[i]&65535u;b25Code[17u+2u*i]=b25Arm[i]>>16;}
    std::vector<ExtendedState> b25In(2);
    b25In[0].low.r[1]=b25In[0].low.r[3]=0x03000000u;b25In[0].low.r[2]=0x11223344u;
    b25In[1].padding=1u;b25In[1].low.reserved=16u;
    b25In[1].low.r[0]=0x89abcdefu;b25In[1].low.r[1]=b25In[1].low.r[3]=0x05000000u;
    b25In[1].low.r[2]=0x11223344u;b25In[1].low.r[7]=0x08000010u;
    std::vector<uint> b25Ram(2u*b25Stride,0xdeadbeefu);
    for(size_t i=0;i<2u;++i){
        auto at=i*b25Stride+74240u;
        b25Ram[at]=0u;b25Ram[at+1u]=2u;b25Ram[at+2u]=4u;b25Ram[at+3u]=0u;b25Ram[at+4u]=0u;b25Ram[at+5u]=0u;b25Ram[at+6u]=0u;
    }
    auto b25Expected=b25In;auto b25Mem=b25Ram;
    auto& bt=b25Expected[0];
    bt.low.r[0]=bt.low.r[4]=0x12345678u;bt.low.r[5]=0x11223344u;
    bt.low.r[1]+=8u;bt.low.r[3]+=8u;bt.low.r[6]=1u;bt.low.steps=4u;bt.low.reserved=4u;
    b25Mem[65536u]=0x12345678u;b25Mem[65537u]=0x11223344u;b25Mem[74240u]=32u;
    auto& ba=b25Expected[1];
    ba.low.r[1]+=8u;ba.low.r[3]+=8u;ba.low.r[4]=0x89abcdefu;ba.low.r[5]=0x11223344u;
    ba.low.r[6]=0x12345679u;ba.low.steps=4u;ba.low.reserved=24u;
    b25Mem[b25Stride+73728u]=0x89abcdefu;b25Mem[b25Stride+73729u]=0x11223344u;
    b25Mem[b25Stride+74240u]=48u;
    auto b25CpuMem=b25Ram;
    compare(b25Expected,mixed_cpu(b25In,b25Code,4,b25CpuMem,true,true,true));
    require(b25CpuMem==b25Mem,"B25 known timed mapped memory/cycle mismatch");
    auto b25BadCode=b25Code;b25BadCode[0]=0xbd01u; // PC block load excluded
    std::vector<ExtendedState> b25BadIn{b25In[0]};b25BadIn[0].sp=0x03000000u;
    auto b25BadExpected=b25BadIn;b25BadExpected[0].low.fault=0xfffffffdu;
    std::vector<uint> b25BadRam(b25Ram.begin(),b25Ram.begin()+b25Stride);
    auto b25BadCpu=b25BadRam;
    compare(b25BadExpected,mixed_cpu(b25BadIn,b25BadCode,1,b25BadCpu,true,true,true));
    require(b25BadCpu==b25BadRam,"B25 unsupported block changed memory or elapsed cycles");
    std::cout<<"B25 CPU verification: timed mapped literals, RAM/palette blocks, immutable ROM reads, exact 32/48-cycle totals and atomic PC block rejection matched known trace.\n";
    std::vector<uint> b26Code(16u+8192u,0u);
    b26Code[0]=0x6808u;b26Code[1]=0x681au;b26Code[2]=0xe000u;b26Code[4]=0x3401u;
    std::vector<ExtendedState> b26In(2);
    std::vector<uint> b26Ram(2u*b25Stride,0u);
    for(size_t i=0;i<2u;++i){
        b26In[i].low.r[1]=0x03000000u;b26In[i].low.r[3]=0x02000000u;
        auto base=i*b25Stride;
        b26Ram[base]=0x12345678u;b26Ram[base+65536u]=0xabcdef01u;
        b26Ram[base+74241u]=i?2u:1u;b26Ram[base+74242u]=i?4u:3u;b26Ram[base+74243u]=1u;
    }
    auto b26Mid=b26In;auto b26MidRam=b26Ram;
    for(size_t i=0;i<2u;++i){
        b26Mid[i].low.r[0]=0xabcdef01u;b26Mid[i].low.r[2]=0x12345678u;
        b26Mid[i].low.reserved=2u;b26Mid[i].low.steps=2u;
        b26MidRam[i*b25Stride+74240u]=i?6u:4u;
        b26MidRam[i*b25Stride+74244u]=i?0x0800000au:0x08000010u;
    }
    auto b26Expected=b26Mid;auto b26Mem=b26MidRam;
    for(size_t i=0;i<2u;++i){
        b26Expected[i].low.r[4]=1u;b26Expected[i].low.reserved=5u;b26Expected[i].low.steps=4u;
        b26Mem[i*b25Stride+74240u]=i?20u:14u;b26Mem[i*b25Stride+74244u]=0u;
    }
    auto b26CpuMem=b26Ram;
    compare(b26Mid,mixed_cpu(b26In,b26Code,2,b26CpuMem,true,true,true));
    require(b26CpuMem==b26MidRam,"B26 persistent prefetch cursor/cycles");
    compare(b26Expected,mixed_cpu(b26Mid,b26Code,2,b26CpuMem,true,true,true));
    require(b26CpuMem==b26Mem,"B26 branch prefetch reset");
    std::cout<<"B26 CPU verification: configurable primary ROM waits, persistent prefetch cursor, 14/20-cycle totals and branch reset matched known trace.\n";
    std::vector<ExtendedState> b27In{b26In[0],b26In[0],b26In[1]};
    std::vector<uint> b27Ram;
    b27Ram.insert(b27Ram.end(),b26Ram.begin(),b26Ram.begin()+b25Stride);
    b27Ram.insert(b27Ram.end(),b26Ram.begin(),b26Ram.end());
    b27Ram[74245u]=2u;b27Ram[b25Stride+74245u]=4u;b27Ram[2u*b25Stride+74245u]=7u;
    auto b27Expected=b27In;auto b27Mem=b27Ram;
    b27Expected[1].low.r[0]=0xabcdef01u;b27Expected[1].low.reserved=1u;b27Expected[1].low.steps=1u;
    b27Mem[b25Stride+74240u]=2u;b27Mem[b25Stride+74244u]=0x08000004u;
    b27Expected[2]=b26Mid[1];b27Mem[2u*b25Stride+74240u]=6u;b27Mem[2u*b25Stride+74244u]=0x0800000au;
    for(size_t i=0;i<3u;++i)b27Mem[i*b25Stride+74246u]=1u;
    auto b27Cpu=b27Ram;
    compare(b27Expected,mixed_cpu(b27In,b26Code,8,b27Cpu,true,true,true));
    require(b27Cpu==b27Mem,"B27 prefetch/branch event fence");
    compare(b27Expected,mixed_cpu(b27Expected,b26Code,8,b27Cpu,true,true,true));
    require(b27Cpu==b27Mem,"B27 stopped lane resumed unexpectedly");
    std::vector<ExtendedState> b27StoreIn{b25In[0]};
    std::vector<uint> b27StoreRam(b25Ram.begin(),b25Ram.begin()+b25Stride);
    b27StoreRam[74245u]=21u;
    auto b27StoreExpected=b27StoreIn;auto b27StoreMem=b27StoreRam;
    b27StoreExpected[0].low.r[0]=0x12345678u;
    b27StoreExpected[0].low.reserved=1u;b27StoreExpected[0].low.steps=1u;
    b27StoreMem[74240u]=14u;b27StoreMem[74246u]=1u;
    auto b27StoreCpu=b27StoreRam;
    compare(b27StoreExpected,mixed_cpu(b27StoreIn,b25Code,4,b27StoreCpu,true,true,true));
    require(b27StoreCpu==b27StoreMem,"B27 blocked block-store atomicity");
    std::cout<<"B27 CPU verification: exact/crossing event fences, zero/partial execution, blocked prefetch/branch/block store and sticky stop matched known states.\n";
    if(!cpuOnly) {
#ifdef _WIN32
        DirectCompute gpu(shader,warp,adapter);
        // Exercise every supported encoding in isolated blocks, including flag edges.
        std::vector<State> probeStates(257);
        for(auto& s:probeStates){ for(auto& r:s.r)r=rng();s.flags=rng()&15; }
        std::vector<uint> faults={0x2001,0xe000,0x2000};
        compare(cpu_run(probeStates,faults,1),gpu.run(probeStates,faults));
        for(size_t offset=0;offset<encodings.size();offset+=512) {
            std::vector<uint> ops(encodings.begin()+offset,encodings.begin()+std::min(encodings.size(),offset+512));
            compare(cpu_run(probeStates,ops,1),gpu.run(probeStates,ops));
        }
        // Warmup and shader compilation excluded, but buffer allocation, upload,
        // dispatch and readback included in reported end-to-end duration.
        double best=1e99;
        for(int trial=0;trial<3;++trial) {
            start=Clock::now();auto actual=gpu.run(input,program);double elapsed=seconds(start);
            compare(reference,actual);best=std::min(best,elapsed);
        }
        report(warp?"WARP software (best of 3)":"Hardware GPU (best of 3)",best,lanes,length);
        std::cout<<"Compute verification: every register, flag, step count and fault matched.\n";
        if(!warp)std::cout<<"Synthetic CPU-parallel/GPU ratio: "<<parallelSeconds/best<<"x (not game or hunt speed)\n";
        std::vector<State> branchFaults(257);
        for(size_t i=0;i<branchFaults.size();++i) {
            branchFaults[i].reserved=(uint)(i%4);
            branchFaults[i].flags=(uint)i&15;
        }
        const std::vector<uint> faultProgram={0xe7fc,0xdf00,0x2000,0xe7fe};
        compare(cpu_run(branchFaults,faultProgram,1,9),gpu.run(branchFaults,faultProgram,9));
        std::vector<double> timings;
        for(int trial=0;trial<3;++trial) {
            start=Clock::now();auto actual=gpu.run(branchInput,branchProgram,(uint)length);
            double elapsed=seconds(start);compare(branchRef,actual);timings.push_back(elapsed);
        }
        std::sort(timings.begin(),timings.end());
        report(warp?"Branch WARP (median of 3)":"Branch GPU (median of 3)",timings[1],lanes,length);
        std::cout<<"Branch verification: every register, NZCV, PC, step count and fault matched.\n";
        if(!warp)std::cout<<"Branch CPU-parallel/GPU ratio: "<<branchCpuSeconds/timings[1]<<"x (not game or hunt speed)\n";
        // Explicit GPU fault and boundary probes. Each lane has independent RAM.
        std::vector<State> memoryProbes(257);
        for(size_t i=0;i<memoryProbes.size();++i) {
            auto& s=memoryProbes[i];s.r[2]=(uint)i^0x98765432u;
            s.r[1]=i%4==0?0x020000fcu:i%4==1?0x020000ffu:i%4==2?0xffffffffu:0x02000000u;
        }
        const std::vector<uint> memoryFaultProgram={0x600a,0x604a,0x680b,0x780b,0xe7fe};
        std::vector<uint> faultRam(memoryProbes.size()*ramWords,0x11223344u),gpuFaultRam=faultRam;
        compare(cpu_run(memoryProbes,memoryFaultProgram,1,9,&faultRam),gpu.run(memoryProbes,memoryFaultProgram,9,&gpuFaultRam));
        require(faultRam==gpuFaultRam,"GPU fault RAM mismatch");
        timings.clear();
        for(int trial=0;trial<3;++trial) {
            auto actualRam=initialRam;
            start=Clock::now();auto actual=gpu.run(memInput,memoryProgram,(uint)length,&actualRam);
            double elapsed=seconds(start);
            compare(memRef,actual);require(refRam==actualRam,"GPU RAM mismatch");timings.push_back(elapsed);
        }
        std::sort(timings.begin(),timings.end());
        report(warp?"Memory WARP (median of 3)":"Memory GPU (median of 3)",timings[1],lanes,length);
        std::cout<<"Memory verification: every state and every private RAM word matched.\n";
        if(!warp)std::cout<<"Memory CPU-parallel/GPU ratio: "<<memCpuSeconds/timings[1]<<"x (not game or hunt speed)\n";
        // A4: compare the exact same instruction budget over multiple dispatches.
        // Default 4 chunks, cap total work at the existing 134M instructions limit.
        const unsigned chunks=(unsigned)std::min<size_t>(4,134217728/(lanes*length));
        const uint total=(uint)(chunks*length);
        std::cout<<"\nA4 resident RAM workload ("<<chunks<<" chunks, "<<total<<" instructions/lane)\n";
        // Test continuation and sticky faults at odd/even dispatch counts and
        // non-multiple-of-128 lanes, including tiled padding.
        for(unsigned passes:{2u,3u,4u}) {
            std::vector<uint> expectedRam(memoryProbes.size()*ramWords,0x12345678u);
            auto expected=cpu_run(memoryProbes,memoryFaultProgram,1,9*passes,&expectedRam);
            for(bool tile:{false,true}) {
                std::vector<uint> actualRam(memoryProbes.size()*ramWords,0x12345678u);
                compare(expected,gpu.run(memoryProbes,memoryFaultProgram,9,&actualRam,passes,tile));
                require(expectedRam==actualRam,"resident fault RAM mismatch");
            }
        }
        auto expectedRam=initialRam;
        auto expected=cpu_run(memInput,memoryProgram,1,total,&expectedRam);
        for(const auto& s:expected)require(!s.fault&&s.steps==total,"incomplete resident reference");
        // A4 timing uses the median of three on ALL paths, not CPU single trial vs GPU best.
        auto measure=[&](const char* label,int variant) {
            std::vector<double> samples;
            for(int trial=0;trial<3;++trial) {
                auto actualRam=initialRam;
                std::vector<State> actual;
                auto began=Clock::now();
                if(variant==0)actual=cpu_run(memInput,memoryProgram,threads,total,&actualRam);
                else if(variant==1) {
                    actual=gpu.run(memInput,memoryProgram,(uint)length,&actualRam);
                    for(unsigned pass=1;pass<chunks;++pass)
                        actual=gpu.run(actual,memoryProgram,(uint)length,&actualRam);
                } else actual=gpu.run(memInput,memoryProgram,(uint)length,&actualRam,chunks,variant==3);
                samples.push_back(seconds(began));
                compare(expected,actual);require(expectedRam==actualRam,"A4 final RAM mismatch");
            }
            std::sort(samples.begin(),samples.end());
            report(label,samples[1],lanes,total);
            return samples[1];
        };
        double cpuResident=measure("Resident CPU parallel (median of 3)",0);
        double transfers=measure("Repeated upload/readback (median of 3)",1);
        double resident=measure("Resident lane-major (median of 3)",2);
        double tiledResident=measure("Resident tiled RAM (median of 3)",3);
        std::cout<<"Resident verification: every state, RAM word and padded lane matched.\n";
        if(!warp) {
            std::cout<<"Resident transfer amortization: "<<transfers/resident<<"x\n";
            std::cout<<"Resident tiled vs lane-major: "<<resident/tiledResident<<"x\n";
            std::cout<<"Resident CPU-parallel/GPU ratio (best layout): "<<cpuResident/std::min(resident,tiledResident)<<"x (not game or hunt speed)\n";
        }
        // A6: verify each of the 16 register ALU operations independently across
        // carry/overflow and shift boundary inputs; sequential blocks alone can
        // mask transient differences.
        const uint edgeValues[]={0,1,31,32,33,63,64,255,256,0x7fffffffu,0x80000000u,0xffffffffu};
        std::vector<State> aluProbes;
        for(uint a:edgeValues)for(uint b:edgeValues)for(uint flags=0;flags<16;++flags){
            State s{};s.r[0]=a;s.r[1]=b;s.flags=flags;aluProbes.push_back(s);
        }
        for(uint op=0;op<16;++op){
            std::vector<uint> single={0x4008u|(op<<6)};
            compare(cpu_run(aluProbes,single,1),gpu.run(aluProbes,single));
        }
        std::cout<<"Expanded GPU ALU verification: "<<aluProbes.size()*16
                 <<" independent edge-case states matched.\n";
        // Full 288 KiB/lane, three resident chunks, exact final full RAM compare.
        auto fullActualRam=fullInitial;
        auto fullActual=gpu.run(fullInput,fullProgram,fullSteps,&fullActualRam,3,false,true);
        compare(fullRef,fullActual);require(fullRefRam==fullActualRam,"mapped GPU RAM mismatch");
        // Targeted signed loads, unaligned rotation and unimplemented MMIO probes.
        std::vector<State> mapProbes(4);
        for(auto& s:mapProbes){s.r[2]=0x89abcdefu;s.r[4]=0;}
        mapProbes[0].r[1]=0x02fffffcu;mapProbes[1].r[1]=0x03fffffcu;
        mapProbes[2].r[1]=0x04000000u;mapProbes[3].r[1]=0x03000001u;
        const std::vector<uint> mapProgram={0x600a,0x5f0b,0x570f,0xe7fe};
        std::vector<uint> mapExpectedRam(4*workramWords,0x11223344u),mapActualRam=mapExpectedRam;
        compare(cpu_run(mapProbes,mapProgram,1,8,&mapExpectedRam,true),
                gpu.run(mapProbes,mapProgram,4,&mapActualRam,2,false,true));
        require(mapExpectedRam==mapActualRam,"mapped GPU fault RAM mismatch");
        // Independently exercise every alignment and RAM region, with immediate
        // and register-offset opcodes. Compare entire RAM after each program.
        std::vector<State> unaligned(8);
        for(size_t i=0;i<unaligned.size();++i) {
            unaligned[i].r[1]=(i<4?0x02fffffcu:0x03fffffcu)+(uint)(i%4);
            unaligned[i].r[2]=0x89abcdefu;unaligned[i].r[4]=0;
        }
        std::vector<uint> unalignedProgram={0x600a,0x680b,0x880b,0x5f0b,0x570b,0x800a,0x700a,0xe7fe};
        std::vector<uint> unalignedRam(8*workramWords,0x11223344u),unalignedGpu=unalignedRam;
        compare(cpu_run(unaligned,unalignedProgram,1,16,&unalignedRam,true),
                gpu.run(unaligned,unalignedProgram,8,&unalignedGpu,2,false,true));
        require(unalignedRam==unalignedGpu,"unaligned mapped RAM mismatch");
        std::cout<<"Unaligned GPU work RAM verification: rotated loads, signed loads and aligned stores matched.\n";
        std::cout<<"Mapped GPU verification: every register, PC, fault and all "<<fullActualRam.size()
                 <<" work RAM words matched across three resident dispatches.\n";
        auto extActualRam=extInitial;
        compare(extExpected,gpu.run(extInput,extCode,(uint)length,&extActualRam,3,false,true));
        require(extExpectedRam==extActualRam,"extended RAM mismatch");
        std::vector<ExtendedState> extFaults(3);
        extFaults[0].lr=0x08000000u; // ARM switch
        extFaults[1].lr=0x09000001u; // outside program
        extFaults[2].lr=0x08000001u; // valid self-loop
        std::vector<uint> extFaultRam(3*workramWords),extGpuFaultRam=extFaultRam;
        const std::vector<uint> extFaultCode={0x4770};
        compare(extended_cpu(extFaults,extFaultCode,9,extFaultRam),
                gpu.run(extFaults,extFaultCode,3,&extGpuFaultRam,3,false,true));
        require(extFaultRam==extGpuFaultRam,"extended fault RAM mismatch");
        std::cout<<"A7 extended GPU verification: all registers, PC, SP, LR, RAM and faults matched for "
                 <<extLanes<<" lanes across three resident dispatches.\n";
        auto blockActualRam=extInitial;
        compare(blockExpected,gpu.run(blockInput,blockCode,(uint)length,&blockActualRam,3,false,true));
        require(blockExpectedRam==blockActualRam,"A8 GPU block RAM mismatch");
        auto blockGpuFaultRam=blockFaultInitial;
        compare(blockFaultRef,gpu.run(blockFaults,blockFaultCode,1,&blockGpuFaultRam,3,false,true));
        require(blockGpuFaultRam==blockFaultRam,"A8 GPU preflight RAM mismatch");
        std::cout<<"A8 GPU verification: literal loads, PUSH/POP PC, STMIA/LDMIA and atomic faults matched.\n";
        // Exercise all 16 ARM DP groups and varied shifter encodings as isolated
        // operations. This catches transient flag or register discrepancies.
        std::vector<ExtendedState> armProbe(129);
        for(size_t i=0;i<armProbe.size();++i){
            auto& s=armProbe[i];s.low.flags=(uint)i&15;
            s.low.r[1]=rng();s.low.r[2]=rng();s.low.r[3]=(uint)i;
        }
        uint armCases=0;
        for(uint k=0;k<16;++k)for(uint shift=0;shift<4;++shift)for(uint form=0;form<3;++form){
            uint op=0xe0100000u|(k<<21)|((k==13||k==15)?0u:0x10000u);
            if(form==0)op|=0x02000000u|(shift<<8)|0x81u;
            else if(form==1)op|=(shift<<5)|2u;
            else op|=0x310u|(shift<<5)|2u;
            std::vector<uint> one={op};
            compare(arm_cpu(armProbe,one,1),gpu.run(armProbe,one,1,nullptr,1,false,false,true));
            ++armCases;
        }
        std::vector<double> armCpuTimes,armGpuTimes;
        for(int trial=0;trial<3;++trial){
            auto began=Clock::now();
            auto cpu=arm_cpu(armInput,armCode,armBudget*3,threads);
            armCpuTimes.push_back(seconds(began));compare(armExpected,cpu);
            began=Clock::now();
            auto actual=gpu.run(armInput,armCode,armBudget,nullptr,3,false,false,true);
            armGpuTimes.push_back(seconds(began));compare(armExpected,actual);
        }
        std::sort(armCpuTimes.begin(),armCpuTimes.end());std::sort(armGpuTimes.begin(),armGpuTimes.end());
        report("ARM CPU parallel (median of 3)",armCpuTimes[1],armLanes,armBudget*3,"ARM");
        report(warp?"ARM WARP (median of 3)":"ARM GPU (median of 3)",armGpuTimes[1],armLanes,armBudget*3,"ARM");
        if(!warp)std::cout<<"ARM CPU-parallel/GPU ratio: "<<armCpuTimes[1]/armGpuTimes[1]<<"x (synthetic only)\n";
        std::cout<<"A9 GPU ARM verification: "<<armCases*armProbe.size()<<" isolated states and "
                 <<armLanes<<" resident subroutine lanes matched.\n";
        auto armRamActualMem=armRamInitial;
        compare(armRamExpected,gpu.run(armRamInput,armRamProgram,armBudget,&armRamActualMem,3,false,true,true));
        require(armRamExpectedMem==armRamActualMem,"ARM GPU full RAM mismatch");
        std::vector<ExtendedState> mulProbes(129);
        for(size_t i=0;i<mulProbes.size();++i){
            auto& s=mulProbes[i];s.low.r[2]=i%3==0?0xffffffffu:rng();
            s.low.r[3]=i%3==1?0x80000000u:rng();s.low.r[4]=rng();
            s.r8=rng();s.r9=rng();s.low.flags=(uint)i&15u;
        }
        // Keep memory allocations bounded: 9 lanes per isolated case, all
        // product groups with/without accumulation and flag setting.
        mulProbes.resize(9);
        const std::vector<uint> mulOps={0xe0000392u,0xe0100392u,0xe0204392u,0xe0304392u,
            0xe0898392u,0xe0998392u,0xe0a98392u,0xe0b98392u,
            0xe0c98392u,0xe0d98392u,0xe0e98392u,0xe0f98392u};
        for(uint op:mulOps){
            std::vector<uint> mr(mulProbes.size()*workramWords),mg=mr;
            std::vector<uint> one={op};
            compare(arm_ram_cpu(mulProbes,one,1,mr),gpu.run(mulProbes,one,1,&mg,1,false,true,true));
            require(mr==mg,"multiply changed RAM");
        }
        std::vector<ExtendedState> ramFaults(4);
        for(auto& s:ramFaults){s.low.r[1]=0x04000000u;s.low.r[2]=0x12345678u;}
        ramFaults[0].low.reserved=0; // MMIO store
        ramFaults[1].low.reserved=1; // conditional EQ store skipped
        ramFaults[2].low.reserved=2; // invalid load writeback overlap
        ramFaults[3].low.reserved=3;ramFaults[3].low.r[1]=0x03000000u;
        const std::vector<uint> ramFaultCode={0xe5812000u,0x05812000u,0xe5b11004u,0xe5914000u};
        std::vector<uint> rf(4*workramWords),rg=rf;
        auto rfExpected=arm_ram_cpu(ramFaults,ramFaultCode,1,rf);
        require(rfExpected[0].low.fault==0xfffffffdu&&rfExpected[1].low.steps==1&&
            !rfExpected[1].low.fault&&rfExpected[2].low.fault==0xfffffffdu&&
            rfExpected[3].low.steps==1,"ARM fault/conditional known outcomes");
        compare(rfExpected,gpu.run(ramFaults,ramFaultCode,1,&rg,1,false,true,true));
        require(rf==rg,"ARM GPU invalid transfer RAM mismatch");
        std::cout<<"A10 GPU verification: ARM mapped RAM, multiply groups, conditions and faults matched across "
                 <<armRamInput.size()<<" resident lanes.\n";
        auto mixedActualMem=extInitial;
        compare(mixedExpected,gpu.run(mixedInput,mixedCode,armBudget,&mixedActualMem,3,false,true,false,true));
        require(mixedExpectedMem==mixedActualMem,"mixed GPU RAM mismatch");
        auto mixedBoundaryMem=extInitial;
        auto mixedBoundary=gpu.run(mixedInput,mixedCode,3,&mixedBoundaryMem,1,false,true,false,true);
        auto mixedBoundaryRefMem=extInitial;
        compare(mixed_cpu(mixedInput,mixedCode,3,mixedBoundaryRefMem),mixedBoundary);
        compare(mixedReturn,gpu.run(mixedBoundary,mixedCode,3,&mixedBoundaryMem,1,false,true,false,true));
        require(mixedBoundaryMem==mixedPartialMem,"mixed boundary RAM mismatch");
        // Faults for invalid branch targets, misaligned ARM fetch and invalid block.
        std::vector<ExtendedState> mixFaults(4);
        mixFaults[0].padding=1;mixFaults[0].low.reserved=4;mixFaults[0].low.r[7]=0x09000001u;
        mixFaults[1].padding=1;mixFaults[1].low.reserved=1;
        mixFaults[2].padding=1;mixFaults[2].low.reserved=8;mixFaults[2].sp=0x04000010u;
        mixFaults[3].padding=0;mixFaults[3].low.reserved=18;mixFaults[3].lr=0x09000000u;
        std::vector<uint> mixF(4*workramWords),mixG=mixF;
        auto mixRef=mixed_cpu(mixFaults,mixedCode,3,mixF);
        for(size_t i=0;i<mixFaults.size();++i){
            auto expected=mixFaults[i];expected.low.fault=i==2?0xfffffffdu:0xfffffffeu;
            require(identical(expected,mixRef[i]),"mixed fault atomic state");
        }
        compare(mixRef,gpu.run(mixFaults,mixedCode,1,&mixG,3,false,true,false,true));
        require(mixF==mixG,"mixed fault RAM");
        std::cout<<"A11 GPU verification: ARM/Thumb mode exchanges, ARM block transfers, shared RAM, dispatch boundaries and atomic faults matched for "
                 <<mixedInput.size()<<" resident lanes.\n";
        auto romRamActual=romRam;
        compare(romTrace,gpu.run(romInput,romCode,3,&romRamActual,3,false,true,false,true));
        require(romRamActual==romRamExpected,"B4 GPU cartridge RAM mismatch");
        auto romFaultActual=romFaultRam;
        compare(romFaultTrace,gpu.run(romFaultInput,romCode,1,&romFaultActual,1,false,true,false,true));
        require(romFaultActual==romFaultExpected,"B4 GPU cartridge fault RAM mismatch");
        std::cout<<"B4 GPU verification: immutable cartridge loads, mirrors, PC literal, rotation and fault protection matched.\n";
        auto ramCodeActualMem=ramCodeInitial;
        compare(ramCodeExpected,gpu.run(ramCodeInput,ramCodeRom,2,&ramCodeActualMem,3,false,true,false,true));
        require(ramCodeActualMem==ramCodeExpectedMem,"B5 GPU RAM code memory mismatch");
        auto ramPcActualMem=ramPcInitial;
        compare(ramPcExpected,gpu.run(ramPcInput,ramCodeRom,3,&ramPcActualMem,3,false,true,false,true));
        require(ramPcActualMem==ramPcExpectedMem,"B5 GPU RAM PC memory mismatch");
        std::cout<<"B5 GPU verification: private IWRAM/EWRAM instruction fetch, RAM mirrors, PC-relative operations and mode changes matched.\n";
        auto biosActualMem=biosRam;
        compare(biosExpected,gpu.run(biosInput,biosCode,1,&biosActualMem,4,false,true,false,true,true));
        require(biosActualMem==biosExpectedMem,"B6 GPU BIOS RAM mismatch");
        std::cout<<"B6 GPU verification: optional BIOS image execution, literal access, protected reads/stores and exception faults matched.\n";
        auto b7BlockActualMem=b7BlockRam;
        compare(b7BlockExpected,gpu.run(b7BlockIn,b7BlockCode,1,&b7BlockActualMem,1,false,true,false,true));
        require(b7BlockActualMem==b7BlockExpectedMem,"B7 GPU block bus RAM mismatch");
        std::cout<<"B7 GPU verification: ARM block PC loads/stores, immutable ROM loads, base overlap and atomic faults matched.\n";
        compare(b8ClockExpected,gpu.run(b8ClockIn,{0u},1,nullptr,3,false,false,false,false,false,true));
        compare(b8FaultExpected,gpu.run(b8ClockFaults,{0u},1,nullptr,1,false,false,false,false,false,true));
        std::cout<<"B8 GPU verification: independent four-timer and video clock model matched cycle reference across three resident dispatches.\n";
        auto b9ActualMem=b9Ram;
        compare(b9Expected,gpu.run(b9In,b9Code,2,&b9ActualMem,2,false,true,false,true,false,false,true));
        require(b9ActualMem==b9Mem,"B9 GPU graphics memory mismatch");
        compare(b9Rejected,gpu.run(b9Fault,b9Code,1,&b9ActualMem,1,false,true,false,true,false,false,true));
        require(b9ActualMem==b9Mem,"B9 GPU graphics fault mutated memory");
        std::cout<<"B9 GPU verification: private palette and OAM memory, block/halfword transfers, mirrors and atomic faults matched.\n";
        auto b10ActualScratch=b10Scratch;
        compare(b10Expected,gpu.run(b10Input,b10Program,7,&b10ActualScratch,2,false,false,false,false,false,false,false,true));
        require(b10ActualScratch==b10ExpectedScratch,"B10 GPU clock mismatch");
        auto b10FaultInput=b10Expected;
        for(auto& s:b10FaultInput)s.low.reserved=10;
        auto b10FaultExpected=b10FaultInput;
        for(auto& s:b10FaultExpected)s.low.fault=0xfffffffdu;
        compare(b10FaultExpected,gpu.run(b10FaultInput,b10Program,1,&b10ActualScratch,1,false,false,false,false,false,false,false,true));
        require(b10ActualScratch==b10ExpectedScratch,"B10 GPU fault changed clock");
        std::cout<<"B10 GPU verification: mixed register/control instruction cycles, private clock state, dispatch boundary and atomic stop matched known trace.\n";
        auto b11Actual=b11Scratch;
        compare(b11Expected,gpu.run(b11Input,b11Program,2,&b11Actual,3,false,false,false,false,false,false,false,true,true));
        require(b11Actual==b11Mem,"B11 GPU RAM/clock mismatch");
        auto b11Stop=b11Expected;
        for(auto& s:b11Stop){s.low.reserved=9;s.low.r[1]=0x04000000u;}
        auto b11StopExpected=b11Stop;
        for(auto& s:b11StopExpected)s.low.fault=0xfffffffdu;
        compare(b11StopExpected,gpu.run(b11Stop,b11Program,1,&b11Actual,1,false,false,false,false,false,false,false,true,true));
        require(b11Actual==b11Mem,"B11 rejected MMIO changed RAM/clock");
        std::cout<<"B11 GPU verification: timed mapped RAM transfers, per-lane clock and memory, resident dispatch boundaries and atomic MMIO rejection matched.\n";
        auto b12Actual=b12Scratch;
        compare(b12Expected,gpu.run(b12Input,b12Program,2,&b12Actual,2,false,false,false,false,false,false,false,true,true,true));
        require(b12Actual==b12Mem,"B12 GPU MMIO clock/RAM mismatch");
        auto b12Stop=b12Expected;
        for(auto& s:b12Stop)s.low.reserved=3;
        auto b12StopExpected=b12Stop;
        for(auto& s:b12StopExpected)s.low.fault=0xfffffffdu;
        compare(b12StopExpected,gpu.run(b12Stop,b12Program,1,&b12Actual,1,false,false,false,false,false,false,false,true,true,true));
        require(b12Actual==b12Mem,"B12 rejected write mutated RAM/clock");
        std::cout<<"B12 GPU verification: independent read-only MMIO clock, scanline/timer values, overflow and atomic write rejection matched known trace.\n";
        auto b13Actual=b13Scratch;
        compare(b13Expected,gpu.run(b13Input,b13Program,5,&b13Actual,2,false,false,false,false,false,false,false,true,true,true,true));
        require(b13Actual==b13Mem,"B13 GPU timer control/IRQ state mismatch");
        auto b13PendingActual=b13PendingMem;
        compare(b13PendingExpected,gpu.run(b13PendingInput,b13Program,1,&b13PendingActual,1,false,false,false,false,false,false,false,true,true,true,true));
        require(b13PendingActual==b13PendingMem,"B13 IRQ stop mutated hardware");
        std::cout<<"B13 GPU verification: timer configuration, IE/IF/IME, overflow acknowledgement and pending IRQ stop matched known trace.\n";
        auto b14Actual=b14Scratch;
        compare(b14Entry,gpu.run(b14Input,b14Commands,1,&b14Actual,1,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b14Actual==b14EntryMem,"B14 GPU entry banks");
        b14Actual=b14Scratch;
        compare(b14Expected,gpu.run(b14Input,b14Commands,1,&b14Actual,2,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b14Actual==b14ExpectedMem,"B14 GPU return banks");
        auto b14MaskedActual=b14Masked;
        compare(b14MaskedExpected,gpu.run(b14Input,b14Commands,1,&b14MaskedActual,1,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b14MaskedActual==b14Masked,"B14 masked IRQ altered banks");
        std::cout<<"B14 GPU verification: isolated IRQ entry and SUBS PC,LR,#4 return, private banked SP/LR/SPSR and masked IRQ faults matched across resident dispatches.\n";
        auto b15Actual=b15Scratch;
        compare(b15Expected,gpu.run(b15Input,b15Program,2,&b15Actual,3,false,false,false,false,false,false,false,true,true,true,true,false,true));
        require(b15Actual==b15Mem,"B15 GPU integrated IRQ bank/clock/RAM mismatch");
        // Unsupported synthetic BIOS instruction must not change clock or banks.
        auto b15BadProgram=b15Program;b15BadProgram[b15Vector]=0x0090u;b15BadProgram[b15Vector+1]=0xe000u;
        auto b15Partial=b15Scratch;
        auto b15Stopped=gpu.run(b15Input,b15Program,2,&b15Partial,1,false,false,false,false,false,false,false,true,true,true,true,false,true);
        for(auto& s:b15Stopped)s.low.fault=0xfffffffbu;
        auto b15BadActual=b15Scratch;
        compare(b15Stopped,gpu.run(b15Input,b15BadProgram,3,&b15BadActual,1,false,false,false,false,false,false,false,true,true,true,true,false,true));
        require(b15Partial==b15BadActual,"B15 rejected handler mutated state");
        std::cout<<"B15 GPU verification: continuous timed timer IRQ entry, synthetic BIOS instructions, acknowledgement, return and resumed ROM matched across three resident dispatches.\n";
        auto b16Actual=b16Ram;
        compare(b16Expected,gpu.run(b16Input,{0u},3,&b16Actual,3,false,true,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b16Actual==b16ExpectedRam,"B16 GPU DMA full memory mismatch");
        std::cout<<"B16 GPU verification: private immediate DMA memory, address progression, completion/IRQ flags and atomic faults matched independent byte reference across three resident dispatches.\n";
        auto b17Actual=b17Ram;
        // 7 work units: 3 stores + 3 beats + one CPU instruction/IRQ stop.
        compare(b17Expected,gpu.run(b17In,b17Program,7,&b17Actual,1,false,false,false,false,false,false,false,true,true,true,true,false,false,false,true));
        require(b17Actual==b17Mem,"B17 GPU integrated DMA state mismatch");
        b17Actual=b17Ram;
        auto b17Partial=gpu.run(b17In,b17Program,2,&b17Actual,3,false,false,false,false,false,false,false,true,true,true,true,false,false,false,true);
        compare(b17Expected,gpu.run(b17Partial,b17Program,1,&b17Actual,1,false,false,false,false,false,false,false,true,true,true,true,false,false,false,true));
        require(b17Actual==b17Mem,"B17 GPU partitioned DMA state mismatch");
        std::cout<<"B17 GPU verification: timed DMA3 MMIO activation, CPU stall, graphics/VRAM memory, clock and completion boundary matched known sequence.\n";
        auto b18Actual=b18Ram;
        // 3 setup + 1200 beats + 1 resumed instruction = 1204.
        compare(b18Expected,gpu.run(b18Input,b18Program,301,&b18Actual,4,false,false,false,false,false,false,false,true,true,true,true,false,false,false,true,true));
        require(b18Actual==b18Mem,"B18 GPU ROM DMA RAM/clock mismatch");
        std::cout<<"B18 GPU verification: immutable cartridge DMA, 1200-unit halfword/word copies, private RAM, fixed clock costs, CPU resume and atomic invalid-range rejection matched across four dispatches.\n";
        auto b19Actual=b19Ram;
        compare(b19Expected,gpu.run(b19Input,{0u},16,&b19Actual,4,false,true,false,false,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b19Actual==b19ExpectedMem,"B19 GPU dual FIFO queue/RAM mismatch");
        std::cout<<"B19 GPU verification: dual private audio queues, timer-selected consumption, four-word refills, clock and atomic rejection matched byte reference across four resident dispatches.\n";
        auto b20Actual=b20Ram;
        // 11 work units, then split across a mid-DMA boundary.
        compare(b20Expected,gpu.run(b20Input,b20Program,11,&b20Actual,1,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true));
        require(b20Actual==b20Mem,"B20 unified GPU memory/clock/banks mismatch");
        b20Actual=b20Ram;
        auto b20Partial=gpu.run(b20Input,b20Program,5,&b20Actual,1,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true);
        compare(b20MidExpected,b20Partial);
        require(b20Actual==b20MidMem,"B20 mid-DMA interrupt boundary mismatch");
        compare(b20Expected,gpu.run(b20Partial,b20Program,2,&b20Actual,3,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true));
        require(b20Actual==b20Mem,"B20 unified partition mismatch");
        std::cout<<"B20 GPU verification: unified DMA3/timer IRQ execution, deferred entry during active DMA, shared IF acknowledgement, synthetic BIOS return and CPU resume matched known trace across dispatch boundaries.\n";
        auto b21Actual=b21Ram;
        compare(b21Expected,gpu.run(b21Input,b20Program,4,&b21Actual,4,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true,true));
        require(b21Actual==b21Mem,"B21 integrated audio memory/clock/bank mismatch");
        // Deliberately split exactly at a pending sample boundary.
        b21Actual=b21Ram;
        auto b21Partial=gpu.run(b21Input,b20Program,2,&b21Actual,1,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true,true);
        for(size_t i=0;i<b21Input.size();++i){
            require(b21Partial[i].low.steps==2u&&b21Actual[i*b21Stride+11u]==1u&&
                b21Actual[i*b21Stride+b21B+16u]==0u,"B21 pending across dispatch");
        }
        compare(b21Expected,gpu.run(b21Partial,b20Program,7,&b21Actual,2,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true,true));
        require(b21Actual==b21Mem,"B21 partitioned scheduler mismatch");
        auto b21BadActual=b21BadRam;
        auto b21Before=gpu.run(b21BadInput,b20Program,2,&b21BadActual,1,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true,true);
        auto b21BadExpected=b21Before;b21BadExpected[0].low.fault=0xfffffffdu;
        auto b21BeforeMem=b21BadActual;
        compare(b21BadExpected,gpu.run(b21Before,b20Program,1,&b21BadActual,1,false,false,false,false,false,false,false,true,true,true,true,false,true,false,true,true,false,true,true));
        require(b21BadActual==b21BeforeMem,"B21 invalid audio changed committed hardware");
        std::cout<<"B21 GPU verification: shared CPU/DMA/IRQ clock with dual timer-driven audio queues, pending samples across dispatches, exact queue bytes and invalid refill stop matched known trace.\n";
        auto b25Actual=b25Ram;
        compare(b25Expected,gpu.run(b25In,b25Code,2,&b25Actual,2,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b25Actual==b25Mem,"B25 GPU timed mapped memory/cycle mismatch");
        auto b25BadActual=b25BadRam;
        compare(b25BadExpected,gpu.run(b25BadIn,b25BadCode,1,&b25BadActual,1,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b25BadActual==b25BadRam,"B25 GPU unsupported block changed memory or elapsed cycles");
        std::cout<<"B25 GPU verification: timed literals, RAM/palette block transfers, ROM reads, fixed cycle totals and atomic PC block rejection matched across resident dispatches.\n";
        auto b26Actual=b26Ram;
        compare(b26Mid,gpu.run(b26In,b26Code,2,&b26Actual,1,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b26Actual==b26MidRam,"B26 GPU prefetch cursor mismatch");
        compare(b26Expected,gpu.run(b26Mid,b26Code,2,&b26Actual,1,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b26Actual==b26Mem,"B26 GPU branch reset mismatch");
        b26Actual=b26Ram;
        compare(b26Expected,gpu.run(b26In,b26Code,2,&b26Actual,2,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b26Actual==b26Mem,"B26 resident prefetch mismatch");
        std::cout<<"B26 GPU verification: configurable wait counts, persistent prefetch cursor and branch reset matched known trace across resident dispatches.\n";
        auto b27Actual=b27Ram;
        compare(b27Expected,gpu.run(b27In,b26Code,2,&b27Actual,4,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b27Actual==b27Mem,"B27 resident event fence mismatch");
        compare(b27Expected,gpu.run(b27Expected,b26Code,2,&b27Actual,2,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b27Actual==b27Mem,"B27 GPU sticky stop mismatch");
        auto b27StoreActual=b27StoreRam;
        compare(b27StoreExpected,gpu.run(b27StoreIn,b25Code,1,&b27StoreActual,4,false,true,false,true,true,false,true,false,false,false,false,false,false,false,false,false,false,false,false,true));
        require(b27StoreActual==b27StoreMem,"B27 GPU blocked store mutated state");
        std::cout<<"B27 GPU verification: event fence exact/crossing stops, sticky lanes and unchanged prefetch/register/RAM state matched across resident dispatches.\n";
#else
        throw std::runtime_error("DirectCompute requires Windows; rerun with --cpu-only");
#endif
    }
    std::cout<<"PASS: mixed ARM/Thumb mapped RAM-code, cartridge-data and optional BIOS prototype; no GBA frames or encounters executed.\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<"FAILED: "<<e.what()<<"\n";return 1; }

#endif // PUGN_HYBRID_LIBRARY
