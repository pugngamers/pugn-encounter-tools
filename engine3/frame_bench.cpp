// Standalone native mGBA frame baseline. No profile, save, config or ROM writes.
#include "thumb_cpu.hpp"
#include "replay_packet.hpp"
#include "hybrid_backend.hpp"
#include <mgba/core/core.h>
#include <mgba/internal/arm/arm.h>
#include <mgba/internal/gba/gba.h>
#include <mgba/internal/gba/io.h>
#include <mgba/internal/gba/timer.h>
#include <mgba/core/blip_buf.h>
#include <mgba/core/log.h>
#include <mgba-util/vfs.h>
#include <algorithm>
#include <array>
#include <map>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

using Clock=std::chrono::steady_clock;
static void require(bool ok,const char* what){if(!ok)throw std::runtime_error(what);}
static void quiet(mLogger*,int,mLogLevel,const char*,va_list){}
static void put32(std::vector<uint8_t>& r,size_t offset,uint32_t v){
    for(unsigned i=0;i<4;++i)r.at(offset+i)=uint8_t(v>>(8*i));
}
static std::vector<uint8_t> fixture(){
    // Original tiny ARM loop, no commercial ROM or BIOS bytes.
    // 512 KiB avoids multiboot interpretation. Header branch -> 0xc0.
    std::vector<uint8_t> r(512*1024);
    put32(r,0,0xea00002eu);r[0xb2]=0x96;
    const char title[]="PUGNTEST";
    std::copy(title,title+8,r.begin()+0xa0);
    const char game[]="PUGN";
    std::copy(game,game+4,r.begin()+0xac);
    put32(r,0xc0,0xe3a01402u); // MOV r1,0x02000000
    put32(r,0xc4,0xe3a00000u); // MOV r0,0
    put32(r,0xc8,0xe2800001u); // ADD r0,r0,1
    put32(r,0xcc,0xe5810000u); // STR r0,[r1]
    put32(r,0xd0,0xeafffffcu); // B 0xc8
    unsigned sum=0;
    for(size_t i=0xa0;i<=0xbc;++i)sum+=r[i];
    r[0xbd]=uint8_t(0u-sum-0x19u);
    return r;
}
struct Instance {
    mCore* core=nullptr;
    bool configured=false;
    std::vector<color_t> pixels;
    Instance(const std::vector<uint8_t>& rom,int mode,const std::vector<uint8_t>& state={},
             const std::vector<uint8_t>& bios={},bool explicitBios=false){
        core=mCoreCreate(mPLATFORM_GBA);
        require(core!=nullptr,"mGBA core creation failed");
        if(!core->init(core)){std::free(core);core=nullptr;throw std::runtime_error("mGBA init failed");}
        try{
            // Private memory-backed VFile, no file paths available to the core.
            VFile* vf=VFileMemChunk(rom.data(),rom.size());
            require(vf!=nullptr,"private ROM allocation failed");
            if(!core->isROM(vf)){vf->close(vf);throw std::runtime_error("not a recognized GBA ROM");}
            if(!core->loadROM(core,vf)){vf->close(vf);throw std::runtime_error("ROM load failed");}
            mCoreInitConfig(core,"pugn-frame-baseline");
            configured=true;
            auto* cfg=&core->config;
            mCoreConfigSetOverrideIntValue(cfg,"frameskip",mode==7?7:0);
            mCoreConfigSetOverrideIntValue(cfg,"skipBios",1);
            if(explicitBios)mCoreConfigSetOverrideIntValue(cfg,"useBios",0);
            mCoreConfigSetOverrideIntValue(cfg,"audioSync",0);
            mCoreConfigSetOverrideIntValue(cfg,"videoSync",0);
            mCoreConfigSetOverrideIntValue(cfg,"threadedVideo",0);
            mCoreConfigSetOverrideIntValue(cfg,"mute",1);
            mCoreConfigSetOverrideValue(cfg,"idleOptimization","detect");
            // Do NOT call mCoreLoadConfig (reads installed config from disk).
            mCoreConfigMap(cfg,&core->opts);
            core->loadConfig(core,cfg);
            unsigned w=0,h=0;core->desiredVideoDimensions(core,&w,&h);
            require(w==240&&h==160,"unexpected GBA dimensions");
            if(mode!=-1){
                pixels.resize(size_t(w)*h);
                core->setVideoBuffer(core,pixels.data(),w);
            }
            if(!bios.empty()){
                require(explicitBios&&bios.size()==16384u,"invalid explicit GBA BIOS length");
                VFile* bv=VFileMemChunk(bios.data(),bios.size());
                require(bv!=nullptr,"private BIOS allocation failed");
                if(!core->loadBIOS(core,bv,0)){bv->close(bv);throw std::runtime_error("mGBA rejected supplied BIOS");}
            }
            core->reset(core);
            if(!state.empty()){
                // Strict raw-state format, exact version, BIOS and cartridge CRC.
                // Upstream allows different ROM revisions with a warning; we don't.
                require(state.size()==core->stateSize(core),"state is not an exact-size native mGBA raw state");
                std::vector<uint8_t> current(core->stateSize(core));
                require(core->saveState(core,current.data()),"reference state serialization failed");
                require(current.size()>=12,"state header too short");
                auto word=[](const std::vector<uint8_t>& bytes,size_t off){
                    return uint32_t(bytes[off])|(uint32_t(bytes[off+1])<<8u)|
                        (uint32_t(bytes[off+2])<<16u)|(uint32_t(bytes[off+3])<<24u);
                };
                const bool version=word(state,0)==word(current,0),
                    biosMatch=word(state,4)==word(current,4),romMatch=word(state,8)==word(current,8);
                if(!version||!biosMatch||!romMatch){
                    std::cout<<std::hex<<std::setfill('0')
                        <<"STATE_HEADER version_expected="<<std::setw(8)<<word(current,0)<<" version_actual="<<std::setw(8)<<word(state,0)
                        <<" bios_expected="<<std::setw(8)<<word(current,4)<<" bios_actual="<<std::setw(8)<<word(state,4)
                        <<" rom_expected="<<std::setw(8)<<word(current,8)<<" rom_actual="<<std::setw(8)<<word(state,8)
                        <<std::dec<<std::setfill(' ')<<std::endl;
                }
                require(version,"state version mismatch: export checkpoint with matching mGBA 0.10.x core");
                require(romMatch,"state ROM CRC mismatch: use exactly the ROM used to create checkpoint");
                require(biosMatch,"state BIOS checksum mismatch: supply the same local BIOS used to create checkpoint");
                require(core->loadState(core,state.data()),"native state restore failed");
            }
            core->setKeys(core,0);
        } catch(...){close();throw;}
    }
    ~Instance(){close();}
    Instance(const Instance&)=delete;
    Instance& operator=(const Instance&)=delete;
    void close(){
        if(!core)return;
        if(configured)mCoreConfigDeinit(&core->config);
        core->deinit(core);core=nullptr;
    }
    void frame(){
        core->runFrame(core);
        for(int ch=0;ch<2;++ch){
            auto* audio=core->getAudioChannel(core,ch);
            if(audio)blip_clear(audio);
        }
    }
};
// B60: publish only to an explicitly requested NEW directory. Never overwrite
// an input checkpoint, ROM, battery save, or previous result.
static void export_verified_checkpoint(const std::filesystem::path& dir,
        const std::vector<uint8_t>& bytes,const std::string& report){
    require(!dir.empty()&&!bytes.empty(),"missing target export path or bytes");
    require(std::filesystem::create_directory(dir),"target export directory must be new (parent must exist)");
    auto temporary=dir/"verified-target.partial";
    {
        std::ofstream f(temporary,std::ios::binary|std::ios::out);
        require(bool(f),"cannot create target checkpoint");
        f.write(reinterpret_cast<const char*>(bytes.data()),std::streamsize(bytes.size()));
        f.close();require(bool(f),"target checkpoint write failed");
    }
    std::vector<uint8_t> check(bytes.size());
    {
        std::ifstream f(temporary,std::ios::binary);
        require(bool(f.read(reinterpret_cast<char*>(check.data()),std::streamsize(check.size())))
            &&f.peek()==std::char_traits<char>::eof()&&check==bytes,"target checkpoint disk readback mismatch");
    }
    {
        std::ofstream f(dir/"verification.txt",std::ios::out);
        require(bool(f),"cannot create target verification report");
        f<<report;f.close();require(bool(f),"target verification report write failed");
    }
    // Final checkpoint name appears only after complete write/readback and report.
    std::filesystem::rename(temporary,dir/"verified-target.ss0");
    std::cout<<"TARGET_EXPORT status=EXPORTED bytes="<<bytes.size()<<" directory="<<dir.string()<<std::endl;
}
#include "pokefinder_bridge.hpp"
#include "starter_probe.hpp"
#include "wild_probe.hpp"
#include "static_probe.hpp"
#include "fishing_probe.hpp"
// B3: real-ROM single-step differential using the verified shared A11
// instruction semantics. All writes are predictions only. Native mGBA alone
// advances the real instance. No ROM bytes, registers or state are exported.
struct Prediction {
    ExtendedState s{};
    uint index[16]{},value[16]{},writes=0,flagMask=15u;
    uint dataAddress=0xffffffffu,blockAddress=0xffffffffu,blockCount=0;
    bool blockLoad=false,blockUnaligned=false;
    const char* group="other";
    bool eligible=false;
};
static uint ram_address(uint index){
    if(index>=73984u)return 0x07000000u+4u*(index-73984u);
    if(index>=73728u)return 0x05000000u+4u*(index-73728u);
    return index<65536u?0x02000000u+4u*index:0x03000000u+4u*(index-65536u);
}
static uint native_word(mCore* core,uint index){return core->rawRead32(core,ram_address(index),0);}
static const char* region_name(uint address){
    switch(address>>24){
        case 0:return address<0x4000u?"BIOS":"region-00-other";
        case 2:return "EWRAM";case 3:return "IWRAM";case 4:return "MMIO";
        case 5:return "palette";case 6:return "VRAM";case 7:return "OAM";
        case 8:return "ROM-08";case 9:return "ROM-09";case 10:case 11:return "ROM-waitstate-1";
        case 12:return "ROM-waitstate-2";case 13:return "ROM-or-EEPROM";
        case 14:case 15:return "cartridge-save";default:return "other";
    }
}
static uint cartridge_word(const std::vector<uint8_t>& rom,uint index){
    auto off=size_t(index)*4;require(off+3<rom.size(),"cartridge data index");
    return uint(rom[off])|(uint(rom[off+1])<<8)|(uint(rom[off+2])<<16)|(uint(rom[off+3])<<24);
}
static void predicted_write(Prediction& p,uint index,uint value){
    require(p.writes<16,"prediction write limit");
    p.index[p.writes]=index;p.value[p.writes]=value;++p.writes;
}
static Prediction predict(mCore* core,const std::vector<uint8_t>& rom,bool thumb,uint pc,uint op){
    Prediction p;
    auto* cpu=static_cast<ARMCore*>(core->cpu);
    auto& s=p.s;
    uint halfwords=(uint)rom.size()/2;
    uint limit=halfwords|0xc0000000u,armLimit=(halfwords>>1)|0xc0000000u;
    uint dataLimit=halfwords|(bios_code_region(pc)?0x40000000u:0u)|0x20000000u;
    if(!mapped_code_target(pc,thumb?2u:4u,(uint)rom.size()|0x40000000u)){
        p.group="outside-mapped-code";return p;
    }
    s.low.reserved=mapped_half_index(pc);s.padding=thumb?0u:1u;
    for(uint r=0;r<15;++r)ext_write(s,r,(uint)cpu->gprs[r]);
    s.low.flags=(uint)cpu->cpsr.packed>>28;
    if(!thumb){
        s.low.reserved>>=1;
        if(!arm_executes(s,op)){
            p.group="ARM-condition-skipped";
            arm_step(s,op,armLimit);
        } else if((op&0x0ffffff0u)==0x012fff10u){
            p.group="ARM-BX";uint target=arm_reg(s,op&15u);
            s.low.reserved*=2;mixed_bx_target(s,target,limit);
            p.eligible=!s.low.fault;return p;
        } else if(arm_mul_opcode(op)){
            p.group="ARM-multiply";arm_multiply(s,op);
            if((op&0x00900000u)==0x00100000u)p.flagMask=13u; // undefined short multiply C
        } else if(arm_block_opcode(op)){
            p.group="ARM-block-transfer";
            auto b=decode_arm_block_bus(s,op,dataLimit);
            if(b.count){
                p.blockAddress=b.startAddress;p.blockCount=b.count;
                p.blockLoad=b.load!=0u;p.blockUnaligned=(arm_reg(s,b.rn)&3u)!=0u;
            }
            if(!b.valid){
                if(op&0x00400000u)p.group="ARM-block-S-fallback";
                else if((op&65535u)==0u)p.group="ARM-block-empty-fallback";
                else if(((op>>16)&15u)==15u)p.group="ARM-block-PC-base-fallback";
                else if((op&0x00200000u)&&(op&(1u<<((op>>16)&15u))))p.group="ARM-block-base-overlap-fallback";
                else p.group="ARM-block-bus-or-alignment-fallback";
                return p;
            }
            uint address=b.startAddress,kind=arm_block_bus_kind(address,dataLimit);
            auto read=[&](uint a){
                if(kind==1u||kind==4u)return native_word(core,mixed_data_index(a));
                if(kind==2u)return core->rawRead32(core,a,0);
                return cartridge_word(rom,rom_data_word(a,dataLimit));
            };
            uint target=0;
            if(b.load&&(b.mask&0x8000u)){
                target=read(address+4u*(b.count-1u));
                if(!arm_block_pc_target(target,armLimit)){p.group="ARM-block-PC-target-fallback";return p;}
            }
            if(kind==2u)p.group="ARM-block-BIOS-load";
            else if(kind==3u)p.group="ARM-block-ROM-load";
            else if(kind==4u)p.group=(address>>24)==5u?"ARM-block-palette":"ARM-block-OAM";
            else if(b.mask&0x8000u)p.group="ARM-block-PC-transfer";
            for(uint r=0;r<16;++r)if(b.mask&(1u<<r)){
                if(!b.load)predicted_write(p,mixed_data_index(address),arm_block_store_value(s,r));
                else if(r!=15u)ext_write(s,r,read(address));
                address+=4;
            }
            finish_arm_block_bus(s,b,target,armLimit);
        } else if(arm_transfer_opcode(op)){
            p.group="ARM-work-RAM-transfer";
            auto t=arm_decode_bus(s,op,dataLimit,p.dataAddress);
            if(!t.valid){p.group="ARM-other-memory-or-unsupported-transfer";return p;}
            if(bios_code_region(p.dataAddress)){
                p.group="ARM-BIOS-data";
                arm_apply_transfer(s,t,core->rawRead32(core,t.index*4u,0));
            }else if(rom_data_region(p.dataAddress)){
                p.group="ARM-ROM-data";arm_apply_transfer(s,t,cartridge_word(rom,t.index));
            } else{
                if(graphics_data_region(p.dataAddress))p.group="ARM-graphics-memory";
                auto value=arm_apply_transfer(s,t,native_word(core,t.index));
                if(!t.load)predicted_write(p,t.index,value);
            }
        } else {
            if((op&0x0e000000u)==0x0a000000u)p.group="ARM-branch";
            else if((op&0x0fbf0fffu)==0x010f0000u)p.group="ARM-status-read";
            else if((op&0x0db0f000u)==0x0120f000u)p.group="ARM-status-write";
            else if((op&0x0f000000u)==0x0f000000u)p.group="ARM-SWI";
            else if(arm_dp_opcode(op)){
                p.group=((op&0x0010f000u)==0x0010f000u)?"ARM-PC-flags-or-exception-return":"ARM-data-processing";
            }else p.group="ARM-other";
            arm_step(s,op,armLimit);
        }
        s.low.reserved*=2;
    } else {
        if((op&0xff87u)==0x4700u){
            p.group="Thumb-BX";mixed_bx_target(s,ext_read(s,(op>>3)&15u),limit);
        } else if(block_opcode(op)){
            p.group="Thumb-block-transfer";auto b=decode_block(s,op);
            if(!b.valid){p.group="Thumb-block-fallback";return p;}
            uint target=0;
            if(b.mask&0x8000u){
                target=native_word(core,block_index(b.startAddress+(b.count-1u)*4u));
                if(!ext_target(target,limit)){p.group="Thumb-block-target-fallback";return p;}
            }
            uint address=b.startAddress;
            for(uint r=0;r<16;++r)if(b.mask&(1u<<r)){
                uint index=block_index(address);
                if(!b.load)predicted_write(p,index,ext_read(s,r));
                else if(r!=15)ext_write(s,r,native_word(core,index));
                address+=4;
            }
            finish_block(s,b,target,limit);
        } else if(literal_opcode(op)){
            uint address=(ext_pc(s)&~3u)+((op&255u)<<2);
            p.dataAddress=address;
            if(ram_code_region(address)){
                p.group="Thumb-RAM-literal";
                uint word=native_word(core,block_index(address));
                apply_literal(s,op,word&65535u,word>>16);
            }else if(bios_code_region(address)&&bios_code_region(pc)){
                p.group="Thumb-BIOS-literal";
                uint word=core->rawRead32(core,address,0);
                apply_literal(s,op,word&65535u,word>>16);
            }else{
                p.group="Thumb-ROM-literal";
                uint index=literal_index(s,op);
                if(index>=halfwords||halfwords-index<2)return p;
                uint word=cartridge_word(rom,index>>1);
                apply_literal(s,op,word&65535u,word>>16);
            }
        } else if(extended_memory_opcode(op)){
            p.group="Thumb-work-RAM-transfer";auto a=decode_extended_bus(s,op,dataLimit,p.dataAddress);
            if(!a.valid){p.group="Thumb-other-memory-or-unsupported-transfer";return p;}
            if(bios_code_region(p.dataAddress)){
                p.group="Thumb-BIOS-data";
                apply_workram(s.low,a,core->rawRead32(core,a.wordIndex*4u,0));
            }else if(rom_data_region(p.dataAddress)){
                p.group="Thumb-ROM-data";apply_workram(s.low,a,cartridge_word(rom,a.wordIndex));
            } else{
                if(graphics_data_region(p.dataAddress))p.group="Thumb-graphics-memory";
                auto value=apply_workram(s.low,a,native_word(core,a.wordIndex));
                if(!a.load)predicted_write(p,a.wordIndex,value);
            }
        } else {
            p.group=(op&0xff00u)==0xdf00u?"Thumb-SWI":"Thumb-register-or-control";
            extended_step(s,op,limit);
        }
    }
    p.eligible=!s.low.fault;return p;
}
struct TimingProbe {uint rd=0,value=0,kind=0;};
static TimingProbe timing_probe(mCore* core,bool thumb,uint op,uint address){
    TimingProbe p;
    if(!thumb||(address!=0x04000006u&&address!=0x0400010cu))return p;
    bool byte=(op&0xf800u)==0x7800u||(op&0xfe00u)==0x5c00u;
    bool half=(op&0xf800u)==0x8800u||(op&0xfe00u)==0x5a00u;
    if(!byte&&!half)return p;
    auto* gba=static_cast<GBA*>(core->board);
    p.rd=op&7u;
    if(address==0x04000006u){
        p.kind=1;p.value=gba->memory.io[REG_VCOUNT>>1];
    }else if(half){
        auto& t=gba->timers[3];
        p.value=gba->memory.io[REG_TM3CNT_LO>>1];
        if(GBATimerFlagsIsEnable(t.flags)&&!GBATimerFlagsIsCountUp(t.flags)){
            uint shift=GBATimerFlagsGetPrescaleBits(t.flags);
            if(shift!=0&&shift!=6&&shift!=8&&shift!=10)return {};
            uint now=(uint)mTimingCurrentTime(&gba->timing)-2u;
            uint elapsed=(now&~((1u<<shift)-1u))-(uint)t.lastEvent;
            if(elapsed>=0x80000000u||elapsed>0x1000000u)return {};
            p.value=timer_counter_at(p.value,t.reload,(uint)t.lastEvent,now,shift);
        }
        p.kind=2;
    }
    if(byte)p.value&=255u;
    return p;
}
static uint memory_cycle_probe(mCore* core,bool thumb,uint op,uint pc,const Prediction& p,
    bool prefetchOnly=false,bool timingRead=false){
    if(!p.eligible&&!timingRead)return 0;
    auto* gba=static_cast<GBA*>(core->board);
    auto* cpu=static_cast<ARMCore*>(core->cpu);
    // Cartridge prefetch can absorb internal bus waits. Exclude all active
    // cartridge fetches with prefetch enabled, rather than assume its state.
    bool prefetch=gba->memory.prefetch&&(pc>>24)>=8u;
    if(prefetchOnly!=prefetch&&!timingRead)return 0;
    int fetchNonseq=thumb?cpu->memory.activeNonseqCycles16:cpu->memory.activeNonseqCycles32;
    if(fetchNonseq<0||fetchNonseq>32)return 0;
    uint count=0,address=0xffffffffu,load=0,width=0;
    if(!thumb&&arm_block_opcode(op)&&p.blockCount&&!(op&0x8000u)){
        count=p.blockCount;address=p.blockAddress;load=p.blockLoad?1u:0u;width=4;
    }else if(thumb&&block_opcode(op)){
        ExtendedState before{};before.padding=0;before.low.reserved=mapped_half_index(pc);
        for(uint r=0;r<15;++r)ext_write(before,r,(uint)cpu->gprs[r]);
        auto b=decode_block(before,op);
        if(!b.valid||(b.mask&0x8000u))return 0;
        count=b.count;address=b.startAddress;load=b.load;width=4;
    }else if(p.dataAddress!=0xffffffffu){
        address=p.dataAddress;
        if(thumb){
            if(literal_opcode(op)){width=4;load=1;}
            else if((op&0xf000u)==0x5000u){
                uint k=(op>>9)&7u;load=k>=3u;
                width=(k==0u||k==4u)?4u:(k==1u||k==5u||k==7u)?2u:1u;
            }else if(extended_memory_opcode(op)){
                load=(op>>11)&1u;
                width=(op&0xf000u)==0x9000u?4u:(op&0xf000u)==0x8000u?2u:(op&0x1000u)?1u:4u;
            }
        }else if(arm_transfer_opcode(op)){
            load=(op>>20)&1u;
            width=(op&0x0c000000u)==0x04000000u?((op&0x00400000u)?1u:4u):
                (((op>>5)&3u)==2u?1u:2u);
        }
    }
    if(!width)return 0;
    uint region=address>>24;
    if(region!=0u&&region!=2u&&region!=3u&&region!=5u&&region!=7u&&
        !(timingRead&&region==4u)&&
        !(region>=8u&&region<=12u))return 0;
    int nonseq=width==4u?gba->memory.waitstatesNonseq32[region]:gba->memory.waitstatesNonseq16[region];
    int seq=gba->memory.waitstatesSeq32[region];
    if(region==0u||region==3u||region==7u||region==4u||(region==5u&&width!=4u))nonseq=0;
    if(nonseq<0||nonseq>32||seq<0||seq>32)return 0;
    if(count){
        if(prefetch)return 0;
        if(region==0u||region==3u||region==7u)seq=0;
        return block_transfer_cycles((uint)fetchNonseq,(uint)seq,(uint)nonseq,count,load);
    }
    if(prefetch&&region<8u){
        int s=cpu->memory.activeSeqCycles16,n=cpu->memory.activeNonseqCycles16;
        if(s<0||s>32||n<0||n>32)return 0;
        // Native pipeline advances before invoking the memory callback.
        uint pipelinePc=(uint)cpu->gprs[15]+(thumb?2u:4u);
        uint cost=prefetch_single_cycles((uint)s,(uint)n,(uint)fetchNonseq,(uint)nonseq,load,
            pipelinePc,gba->memory.lastPrefetchedPc);
        return cost<=128u?cost:0u;
    }
    return single_transfer_cycles((uint)fetchNonseq,(uint)nonseq,load);
}
struct ControlWriteProbe {uint offset=0xffffffffu,value=0;};
static ControlWriteProbe control_write_probe(mCore* core,bool thumb,uint op,uint address){
    ControlWriteProbe p;
    if(!thumb||((op&0xf800u)!=0x8000u&&(op&0xfe00u)!=0x5200u))return p;
    if((address>>24)!=4u||(address&1u)!=0u)return p;
    uint off=address&0x00ffffffu;
    if(!((off>=0x100u&&off<=0x10eu)||off==0x200u||off==0x202u||off==0x208u))return p;
    auto* gba=static_cast<GBA*>(core->board);
    auto* cpu=static_cast<ARMCore*>(core->cpu);
    p.offset=off;p.value=(uint)cpu->gprs[op&7u]&65535u;
    if(off>=0x100u&&off<=0x10eu&&(off&2u)!=0u)p.value&=0xc7u;
    if(off==0x202u)p.value=gba->memory.io[off>>1]&~p.value;
    if(off==0x208u)p.value&=1u;
    return p;
}
static uint control_write_actual(mCore* core,uint off){
    auto* gba=static_cast<GBA*>(core->board);
    if(off>=0x100u&&off<=0x10cu&&(off&2u)==0u)return gba->timers[(off-0x100u)>>2].reload;
    return gba->memory.io[off>>1];
}
struct TraceCounts {
    uint64_t sampled=0,eligible=0,matched=0,mismatch=0,events=0,arm=0,thumb=0,undefinedCarry=0;
    uint64_t timingSamples[2]{},timingMatches[2]{};
    uint64_t cycleSamples=0,cycleMatches=0,memoryCycleSamples=0,memoryCycleMatches=0;
    uint64_t prefetchSamples=0,prefetchMatches=0,ioCycleSamples=0,ioCycleMatches=0;
    uint64_t controlWriteSamples=0,controlWriteMatches=0;
    uint64_t irqReturnSamples=0,irqReturnMatches=0,irqCycleSamples=0,irqCycleMatches=0;
};
static TraceCounts trace_window(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
    unsigned at,unsigned steps,std::map<std::string,std::array<uint64_t,3>>& groups,
    std::map<std::string,std::array<uint64_t,3>>& fetchRegions,
    std::map<std::string,std::array<uint64_t,3>>& dataRegions,
    std::map<uint,std::array<uint64_t,6>>& mmio,
    std::map<std::string,std::array<uint64_t,4>>& blockRegions,
    std::map<std::string,std::array<uint64_t,4>>& cycleGroups,
    std::map<uint,std::array<uint64_t,8>>& dmaControls,
    std::map<std::string,std::array<uint64_t,4>>& dmaRoutes){
    Instance inst(rom,-1,state);
    for(unsigned f=0;f<at;++f)inst.frame();
    auto* core=inst.core;auto* cpu=static_cast<ARMCore*>(core->cpu);
    TraceCounts out;
    for(unsigned i=0;i<steps;++i){
        // ARMRun processes events before executing an instruction. Do not
        // attribute a pre-event prefetch to the post-event native execution.
        if(cpu->halted||cpu->cycles>=cpu->nextEvent){
            ++out.events;core->step(core);continue;
        }
        bool thumb=cpu->executionMode==MODE_THUMB;
        uint pc=(uint)cpu->gprs[15]-(thumb?2u:4u);
        uint op=cpu->prefetch[0];
        ++out.sampled;if(thumb)++out.thumb;else ++out.arm;
        auto p=predict(core,rom,thumb,pc,op);
        auto& g=groups[p.group];++g[0];
        auto& fetch=fetchRegions[region_name(pc)];++fetch[0];
        if(p.blockCount){
            std::string key=std::string(region_name(p.blockAddress))+(p.blockLoad?"-load":"-store");
            auto& counts=blockRegions[key];++counts[0];
            counts[1]+=p.blockCount;
            if(!p.eligible)++counts[2];
            if(p.blockUnaligned)++counts[3];
        }
        std::array<uint64_t,3>* data=nullptr;
        if(p.dataAddress!=0xffffffffu){data=&dataRegions[region_name(p.dataAddress)];++(*data)[0];}
        if((p.dataAddress>>24)==4u){
            // Count decoded CPU single transfers only. No reads of MMIO to
            // classify it; no DMA, event callbacks or block-transfer traffic.
            bool load;uint width;
            if(thumb){
                if((op&0xf000u)==0x5000u){
                    uint kind=(op>>9)&7u;load=kind>=3u;
                    width=(kind==0u||kind==4u)?4u:(kind==1u||kind==5u||kind==7u)?2u:1u;
                }else{
                    load=(op&0x0800u)!=0u;
                    width=(op&0xf000u)==0x9000u?4u:(op&0xf000u)==0x8000u?2u:(op&0x1000u)?1u:4u;
                }
            }else{
                load=(op&0x00100000u)!=0u;
                width=(op&0x0c000000u)==0x04000000u?((op&0x00400000u)?1u:4u):
                    (((op>>5)&3u)==2u?1u:2u);
            }
            auto& counts=mmio[p.dataAddress&0x00ffffffu];
            ++counts[(load?0u:3u)+(width==1u?0u:width==2u?1u:2u)];
            // Aggregate requested DMA control writes, not actual transfers.
            uint off=p.dataAddress&0x00ffffffu;
            if(!load&&(width==2u||width==4u)){
                uint controlOff=width==4u?off+2u:off;
                if(controlOff>=0xbau&&controlOff<=0xdeu&&(controlOff-0xbau)%12u==0u){
                    uint value=thumb?(uint)cpu->gprs[op&7u]:(uint)cpu->gprs[(op>>12)&15u];
                    uint control=width==4u?value>>16:value&65535u;
                    auto& dc=dmaControls[(controlOff-0xbau)/12u];
                    ++dc[0];
                    if(control&0x8000u){
                        ++dc[1];++dc[2u+((control>>12)&3u)];
                        if(control&1024u)++dc[6];
                        if(control&0x4000u)++dc[7];
                        auto* gba=static_cast<GBA*>(core->board);
                        uint channel=(controlOff-0xbau)/12u;
                        const auto& cfg=gba->memory.dma[channel];
                        uint units=width==4u?(value&65535u):(uint)cfg.count;
                        if(!units)units=channel==3u?65536u:16384u;
                        uint start=(control>>12)&3u;
                        bool fifo=(channel==1u||channel==2u)&&(cfg.dest==0x040000a0u||cfg.dest==0x040000a4u);
                        std::string route=std::to_string(channel)+":"+region_name(cfg.source)+"->"+
                            (fifo?(cfg.dest==0x040000a0u?"FIFO-A":"FIFO-B"):region_name(cfg.dest))+
                            (start==0u?":immediate":start==3u?":special":start==1u?":vblank":":hblank");
                        // Special audio FIFO DMA services four words per request.
                        // The programmed count is not the service length.
                        if(fifo&&start==3u)units=4u;
                        auto& stat=dmaRoutes[route];++stat[0];stat[1]+=units;
                        stat[2]=std::max(stat[2],(uint64_t)units);
                        if(control&1024u)++stat[3];
                    }
                }
            }
        }
        auto timing=timing_probe(core,thumb,op,p.dataAddress);
        uint beforeCpsr=(uint)cpu->cpsr.packed,beforeCycles=(uint)cpu->cycles;
        uint cycleCost=0;
        if(p.eligible){
            // Separate cycle shadow: same-region register/control operations only.
            // Wait counts taken BEFORE native step; no native cycle delta as input.
            ExtendedState before{};
            before.padding=thumb?0u:1u;before.low.flags=beforeCpsr>>28;
            uint shape=register_cycle_shape(before,op);
            uint targetPc=mapped_half_address(p.s.low.reserved);
            if(shape!=0xffffffffu&&(pc>>24)==(targetPc>>24)){
                int seq=thumb?cpu->memory.activeSeqCycles16:cpu->memory.activeSeqCycles32;
                int targetSeq=p.s.padding==0?cpu->memory.activeSeqCycles16:cpu->memory.activeSeqCycles32;
                int targetNonseq=p.s.padding==0?cpu->memory.activeNonseqCycles16:cpu->memory.activeNonseqCycles32;
                if(seq>=0&&seq<=32&&targetSeq>=0&&targetSeq<=32&&targetNonseq>=0&&targetNonseq<=32)
                    cycleCost=register_cycle_cost(shape,(uint)seq,(uint)targetSeq,(uint)targetNonseq);
            }
        }
        uint memoryCost=cycleCost?0u:memory_cycle_probe(core,thumb,op,pc,p);
        uint prefetchCost=(cycleCost||memoryCost||!p.eligible)?0u:
            memory_cycle_probe(core,thumb,op,pc,p,true);
        uint ioCost=timing.kind?memory_cycle_probe(core,thumb,op,pc,p,false,true):0u;
        auto controlWrite=control_write_probe(core,thumb,op,p.dataAddress);
        ExtendedState irqPrediction{};IrqBank irqBank{};bool irqReturn=false;
        if(!thumb&&op==0xe25ef004u&&(beforeCpsr&31u)==18u){
            irqPrediction.padding=1;irqPrediction.low.flags=beforeCpsr>>28;
            irqPrediction.low.reserved=mapped_half_index(pc);
            for(uint r=0;r<15;++r)ext_write(irqPrediction,r,(uint)cpu->gprs[r]);
            irqBank.cpsr=beforeCpsr;irqBank.spsr=(uint)cpu->spsr.packed;
            irqBank.userSP=(uint)cpu->bankedRegisters[BANK_NONE][0];
            irqBank.userLR=(uint)cpu->bankedRegisters[BANK_NONE][1];
            irqReturn=irq_subs_return(irqPrediction,irqBank);
        }
        uint irqCycleCost=0;
        if(irqReturn){
            auto* gba=static_cast<GBA*>(core->board);
            uint region=mapped_half_address(irqPrediction.low.reserved)>>24;
            if(region==0u||region==2u||region==3u||(region>=8u&&region<=12u)){
                int currentSeq=cpu->memory.activeSeqCycles32;
                int targetSeq=irqPrediction.padding?gba->memory.waitstatesSeq32[region]:gba->memory.waitstatesSeq16[region];
                int targetNonseq=irqPrediction.padding?gba->memory.waitstatesNonseq32[region]:gba->memory.waitstatesNonseq16[region];
                if(currentSeq>=0&&currentSeq<=32&&targetSeq>=0&&targetSeq<=32&&targetNonseq>=0&&targetNonseq<=32)
                    irqCycleCost=register_cycle_cost(256u,(uint)currentSeq,(uint)targetSeq,(uint)targetNonseq);
            }
        }
        core->step(core);
        if(irqCycleCost){
            ++out.irqCycleSamples;
            if((uint)cpu->cycles-beforeCycles==irqCycleCost)++out.irqCycleMatches;
        }
        if(irqReturn){
            ++out.irqReturnSamples;
            bool same=(uint)cpu->cpsr.packed==irqBank.cpsr&&
                (uint)cpu->gprs[15]-(irqPrediction.padding?4u:2u)==mapped_half_address(irqPrediction.low.reserved)&&
                (uint)cpu->bankedRegisters[BANK_IRQ][0]==irqBank.irqSP&&
                (uint)cpu->bankedRegisters[BANK_IRQ][1]==irqBank.irqLR&&
                (uint)cpu->bankedSPSRs[BANK_IRQ]==irqBank.spsr;
            for(uint r=0;r<15;++r)if(ext_read(irqPrediction,r)!=(uint)cpu->gprs[r])same=false;
            if(same)++out.irqReturnMatches;
        }
        if(controlWrite.offset!=0xffffffffu){
            ++out.controlWriteSamples;
            if(control_write_actual(core,controlWrite.offset)==controlWrite.value)++out.controlWriteMatches;
        }
        if(prefetchCost){
            uint actual=(uint)cpu->cycles-beforeCycles;
            auto& cc=cycleGroups[std::string("prefetch-")+p.group];
            ++out.prefetchSamples;++cc[0];cc[2]+=prefetchCost;cc[3]+=actual;
            if(actual==prefetchCost){++out.prefetchMatches;++cc[1];}
        }
        if(ioCost){
            uint actual=(uint)cpu->cycles-beforeCycles;
            auto& cc=cycleGroups[timing.kind==1?"MMIO-VCOUNT":"MMIO-TM3CNT_L"];
            ++out.ioCycleSamples;++cc[0];cc[2]+=ioCost;cc[3]+=actual;
            if(actual==ioCost){++out.ioCycleMatches;++cc[1];}
        }
        if(memoryCost){
            uint actual=(uint)cpu->cycles-beforeCycles;
            auto& cc=cycleGroups[std::string("memory-")+p.group];
            ++out.memoryCycleSamples;++cc[0];cc[2]+=memoryCost;cc[3]+=actual;
            if(actual==memoryCost){++out.memoryCycleMatches;++cc[1];}
        }
        if(cycleCost){
            uint actual=(uint)cpu->cycles-beforeCycles;
            auto& cc=cycleGroups[p.group];
            ++out.cycleSamples;++cc[0];cc[2]+=cycleCost;cc[3]+=actual;
            if(actual==cycleCost){++out.cycleMatches;++cc[1];}
        }
        if(timing.kind){
            ++out.timingSamples[timing.kind-1u];
            if((uint)cpu->gprs[timing.rd]==timing.value)++out.timingMatches[timing.kind-1u];
        }
        if(p.eligible){
            ++out.eligible;++g[1];++fetch[1];if(data)++(*data)[1];
            bool actualThumb=cpu->executionMode==MODE_THUMB;
            uint actualPc=(uint)cpu->gprs[15]-(actualThumb?2u:4u);
            bool same=actualThumb==(p.s.padding==0u)&&
                actualPc==0x08000000u+2u*p.s.low.reserved&&
                ((((uint)cpu->cpsr.packed>>28)^p.s.low.flags)&p.flagMask)==0&&
                (((uint)cpu->cpsr.packed^beforeCpsr)&0x0fffffdfu)==0;
            for(uint r=0;r<15;++r)if((uint)cpu->gprs[r]!=ext_read(p.s,r))same=false;
            for(uint w=0;w<p.writes;++w)if(native_word(core,p.index[w])!=p.value[w])same=false;
            if(p.flagMask!=15u)++out.undefinedCarry;
            if(same){++out.matched;++g[2];++fetch[2];if(data)++(*data)[2];}else ++out.mismatch;
        }
        if((i&4095u)==0u)for(int ch=0;ch<2;++ch){
            auto* audio=core->getAudioChannel(core,ch);if(audio)blip_clear(audio);
        }
    }
    return out;
}
static bool profile_trace(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,bool self){
    std::map<std::string,std::array<uint64_t,3>> groups,fetchRegions,dataRegions;
    std::map<uint,std::array<uint64_t,6>> mmio;
    std::map<std::string,std::array<uint64_t,4>> blockRegions,cycleGroups;
    std::map<uint,std::array<uint64_t,8>> dmaControls;
    std::map<std::string,std::array<uint64_t,4>> dmaRoutes;
    TraceCounts total;
    const std::vector<unsigned> windows=self?std::vector<unsigned>{0,2}:std::vector<unsigned>{0,60,300,1200};
    unsigned steps=self?4096:250000;
    std::cout<<"B18 real ROM instruction trace: DMA routes and FIFO service lengths\n"
             <<"No GPU dispatch, full cycle parity, gameplay inputs or encounters measured. Only aggregate counts exported.\n";
    for(unsigned at:windows){
        auto r=trace_window(rom,state,at,steps,groups,fetchRegions,dataRegions,mmio,blockRegions,cycleGroups,dmaControls,dmaRoutes);
        total.cycleSamples+=r.cycleSamples;total.cycleMatches+=r.cycleMatches;
        total.memoryCycleSamples+=r.memoryCycleSamples;total.memoryCycleMatches+=r.memoryCycleMatches;
        total.prefetchSamples+=r.prefetchSamples;total.prefetchMatches+=r.prefetchMatches;
        total.ioCycleSamples+=r.ioCycleSamples;total.ioCycleMatches+=r.ioCycleMatches;
        total.controlWriteSamples+=r.controlWriteSamples;total.controlWriteMatches+=r.controlWriteMatches;
        total.irqReturnSamples+=r.irqReturnSamples;total.irqReturnMatches+=r.irqReturnMatches;
        total.irqCycleSamples+=r.irqCycleSamples;total.irqCycleMatches+=r.irqCycleMatches;
        total.sampled+=r.sampled;total.eligible+=r.eligible;total.matched+=r.matched;total.mismatch+=r.mismatch;
        total.events+=r.events;total.arm+=r.arm;total.thumb+=r.thumb;total.undefinedCarry+=r.undefinedCarry;
        for(unsigned k=0;k<2;++k){total.timingSamples[k]+=r.timingSamples[k];total.timingMatches[k]+=r.timingMatches[k];}
        std::cout<<"TRACE after_frames="<<at<<" sampled="<<r.sampled<<" event_steps_excluded="<<r.events
                 <<" ARM="<<r.arm<<" Thumb="<<r.thumb<<" eligible="<<r.eligible
                 <<" matched="<<r.matched<<" mismatches="<<r.mismatch<<std::endl;
    }
    for(const auto& row:groups)std::cout<<"GROUP "<<row.first<<" sampled="<<row.second[0]
        <<" eligible="<<row.second[1]<<" matched="<<row.second[2]
        <<" fallback="<<row.second[0]-row.second[1]<<" mismatches="<<row.second[1]-row.second[2]<<"\n";
    for(const auto& row:fetchRegions)std::cout<<"FETCH_REGION "<<row.first<<" sampled="<<row.second[0]
        <<" eligible="<<row.second[1]<<" matched="<<row.second[2]<<" fallback="<<row.second[0]-row.second[1]<<"\n";
    // Data regions cover mapped-code single transfers and literals only, not all bus traffic.
    for(const auto& row:dataRegions)std::cout<<"DATA_REGION "<<row.first<<" sampled="<<row.second[0]
        <<" eligible="<<row.second[1]<<" matched="<<row.second[2]<<" fallback="<<row.second[0]-row.second[1]<<"\n";
    for(const auto& row:mmio)std::cout<<"MMIO_REGISTER offset=0x"<<std::hex<<row.first<<std::dec
        <<" read8="<<row.second[0]<<" read16="<<row.second[1]<<" read32="<<row.second[2]
        <<" write8="<<row.second[3]<<" write16="<<row.second[4]<<" write32="<<row.second[5]<<"\n";
    for(const auto& row:dmaControls)std::cout<<"DMA_CONTROL channel="<<row.first
        <<" writes="<<row.second[0]<<" enable_writes="<<row.second[1]
        <<" immediate="<<row.second[2]<<" vblank="<<row.second[3]<<" hblank="<<row.second[4]
        <<" special="<<row.second[5]<<" word="<<row.second[6]<<" irq="<<row.second[7]<<"\n";
    for(const auto& row:dmaRoutes)std::cout<<"DMA_ROUTE "<<row.first<<" requests="<<row.second[0]
        <<" requested_units="<<row.second[1]<<" max_units="<<row.second[2]<<" word_requests="<<row.second[3]<<"\n";
    for(const auto& row:blockRegions)std::cout<<"BLOCK_REGION "<<row.first<<" instructions="<<row.second[0]
        <<" requested_words="<<row.second[1]<<" fallback="<<row.second[2]<<" unaligned_base="<<row.second[3]<<"\n";
    for(unsigned k=0;k<2;++k)std::cout<<"TIMING_SHADOW "<<(k==0?"VCOUNT":"TM3CNT_L")
        <<" samples="<<total.timingSamples[k]<<" matched="<<total.timingMatches[k]
        <<" mismatches="<<total.timingSamples[k]-total.timingMatches[k]
        <<" (native time snapshot; excluded from eligibility)\n";
    for(const auto& row:cycleGroups)std::cout<<"CYCLE_GROUP "<<row.first<<" samples="<<row.second[0]
        <<" matched="<<row.second[1]<<" predicted_cycles="<<row.second[2]<<" native_cycles="<<row.second[3]<<"\n";
    std::cout<<"CYCLE_SHADOW samples="<<total.cycleSamples<<" matched="<<total.cycleMatches
        <<" mismatches="<<total.cycleSamples-total.cycleMatches<<" (same-region subset; native pre-step wait counts)\n";
    std::cout<<"MEMORY_CYCLE_SHADOW samples="<<total.memoryCycleSamples<<" matched="<<total.memoryCycleMatches
        <<" mismatches="<<total.memoryCycleSamples-total.memoryCycleMatches
        <<" (fixed wait-count subset, active cartridge prefetch excluded)\n";
    std::cout<<"PREFETCH_CYCLE_SHADOW samples="<<total.prefetchSamples<<" matched="<<total.prefetchMatches
        <<" mismatches="<<total.prefetchSamples-total.prefetchMatches<<" (native pre-step prefetch snapshot)\n";
    std::cout<<"MMIO_CYCLE_SHADOW samples="<<total.ioCycleSamples<<" matched="<<total.ioCycleMatches
        <<" mismatches="<<total.ioCycleSamples-total.ioCycleMatches<<" (native timing-read bus snapshot)\n";
    std::cout<<"CONTROL_WRITE_SHADOW samples="<<total.controlWriteSamples<<" matched="<<total.controlWriteMatches
        <<" mismatches="<<total.controlWriteSamples-total.controlWriteMatches
        <<" (native register/reload metadata only; no event scheduling parity)\n";
    std::cout<<"IRQ_RETURN_SHADOW samples="<<total.irqReturnSamples<<" matched="<<total.irqReturnMatches
        <<" mismatches="<<total.irqReturnSamples-total.irqReturnMatches
        <<" (isolated SUBS PC,LR,#4 from IRQ to USER/SYSTEM; excluded from eligibility)\n";
    std::cout<<"IRQ_RETURN_CYCLE_SHADOW samples="<<total.irqCycleSamples<<" matched="<<total.irqCycleMatches
        <<" mismatches="<<total.irqCycleSamples-total.irqCycleMatches
        <<" (native pre-step wait counts; isolated return, not interrupt latency)\n";
    std::cout<<std::fixed<<std::setprecision(2)<<"SUMMARY sampled="<<total.sampled
        <<" ARM="<<total.arm<<" Thumb="<<total.thumb<<" eligible="<<total.eligible
        <<" matched="<<total.matched<<" mismatches="<<total.mismatch
        <<" fallback="<<total.sampled-total.eligible<<" event_steps_excluded="<<total.events
        <<" undefined_short_multiply_carry_masked="<<total.undefinedCarry
        <<" eligible_pct="<<(total.sampled?100.0*total.eligible/total.sampled:0.0)<<"\n";
    if(self)require(total.eligible>0&&total.mismatch==0,"fixture trace differential failed");
    std::cout<<(total.mismatch?"TRACE MISMATCH: investigate before offloading this workload.":
        "PASS: all eligible isolated instruction predictions matched.")<<"\n";
    return total.eligible>0&&total.mismatch==0;
}


// B23: consecutive checkpoints including ordinary mapped BIOS instructions.
// No event/MMIO/exception transition replay; native predictor selects eligibility.
static ExtendedState replay_state(mCore* core,uint count){
    auto* cpu=static_cast<ARMCore*>(core->cpu);
    bool thumb=cpu->executionMode==MODE_THUMB;
    ExtendedState s{};s.padding=thumb?0u:1u;
    s.low.reserved=mapped_half_index((uint)cpu->gprs[15]-(thumb?2u:4u));
    s.low.flags=(uint)cpu->cpsr.packed>>28;s.low.steps=count;
    for(uint r=0;r<15u;++r)ext_write(s,r,(uint)cpu->gprs[r]);
    return s;
}
static std::vector<uint> replay_ram(mCore* core){
    std::vector<uint> m(replay22::stride);
    for(uint i=0;i<replay22::stride;++i)m[i]=native_word(core,i);
    return m;
}
// Fixed wait eligibility; native cycle delta is measured only after stepping.
static bool replay26_eligible(mCore* core,ExtendedState before,const Prediction& p,uint op,uint words){
    auto* cpu=static_cast<ARMCore*>(core->cpu);auto* gba=static_cast<GBA*>(core->board);
    uint seq16=gba->memory.waitstatesSeq16[8],ns16=gba->memory.waitstatesNonseq16[8];
    uint enabled=gba->memory.prefetch?1u:0u,last=gba->memory.lastPrefetchedPc;
    if(!replay26_config(seq16,ns16,enabled))return false;
    uint region=mapped_half_address(before.low.reserved)>>24,shape=register_cycle_shape(before,op);
    if(region!=(mapped_half_address(p.s.low.reserved)>>24))return false;
    bool arm=before.padding==1u;
    if((uint)(arm?cpu->memory.activeSeqCycles32:cpu->memory.activeSeqCycles16)!=replay26_wait(region,arm,false,seq16,ns16)||
       (uint)(arm?cpu->memory.activeNonseqCycles32:cpu->memory.activeNonseqCycles16)!=replay26_wait(region,arm,true,seq16,ns16))return false;
    if(shape!=0xffffffffu){
        bool targetArm=p.s.padding==1u;
        return replay26_register_cost(before,p.s,op,seq16,ns16)!=0u&&
            (uint)(targetArm?cpu->memory.activeSeqCycles32:cpu->memory.activeSeqCycles16)==replay26_wait(region,targetArm,false,seq16,ns16)&&
            (uint)(targetArm?cpu->memory.activeNonseqCycles32:cpu->memory.activeNonseqCycles16)==replay26_wait(region,targetArm,true,seq16,ns16);
    }
    if(before.padding!=p.s.padding||p.s.low.reserved!=before.low.reserved+(arm?2u:1u))return false;
    uint cost=replay26_memory_cost(before,op,words,seq16,ns16,enabled,last);
    bool prefetch=enabled!=0u&&region>=8u;
    return cost!=0u&&memory_cycle_probe(core,!arm,op,mapped_half_address(before.low.reserved),p,prefetch)==cost;
}
static void capture_replay(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::filesystem::path& output,bool self){
    replay22::Packet packet;packet.rom=rom;
    std::map<std::string,uint64_t> reasons;uint64_t candidates=0,discarded=0,biosInstructions=0;uint longest=0,biosSegments=0,timedSegments=0,fenceSegments=0,handoffSegments=0;
    for(uint frame:{0u,60u,300u,1200u}){
        if(self&&frame!=0u)break;
        Instance inst(rom,-1,state);
        for(uint f=0;f<frame;++f)inst.frame();
        auto* core=inst.core;auto* cpu=static_cast<ARMCore*>(core->cpu);
        // Exact private native BIOS image, normally mGBA's built-in HLE.
        std::vector<uint8_t> bios(replay22::biosBytes);
        for(uint off=0;off<replay22::biosBytes;off+=4u)
            put32(bios,off,core->rawRead32(core,off,0));
        if(packet.bios.empty())packet.bios=std::move(bios);
        else require(packet.bios==bios,"native BIOS image differs between checkpoints");
        uint codeBytes=(uint)rom.size()|0x40000000u;
        for(uint kind:{0u,1u,2u})for(uint budget:{8u,32u,128u,256u}){
            bool timed=kind!=0u,fenced=kind==2u;
            uint captured=0;
            for(uint attempt=0;attempt<96u&&captured<(timed?1u:2u);++attempt){
                for(uint skip=0,n=7u+(attempt*13u+budget+frame)%37u;skip<n;++skip)core->step(core);
                ++candidates;replay22::Record r;r.frame=frame;r.budget=budget;
                uint completed=0,elapsed=0;bool fenceHit=false;
                for(;completed<budget;++completed){
                    if(cpu->halted||cpu->cycles>=cpu->nextEvent){++reasons["native-event"];break;}
                    auto before=replay_state(core,0);uint pc=mapped_half_address(before.low.reserved);
                    if(!mapped_code_target(pc,before.padding?4u:2u,codeBytes)){++reasons["unmapped-fetch"];break;}
                    uint op=cpu->prefetch[0],fetch=core->rawRead32(core,pc&~3u,0);
                    if(!before.padding)fetch=(fetch>>((pc&2u)*8u))&65535u;
                    if(op!=fetch){++reasons["prefetch-different"];break;}
                    auto p=predict(core,rom,before.padding==0u,pc,op);
                    if(!p.eligible||p.flagMask!=15u){++reasons[p.eligible?"undefined-flags":p.group];break;}
                    if(!mapped_code_target(mapped_half_address(p.s.low.reserved),p.s.padding?4u:2u,codeBytes)){++reasons["unmapped-target"];break;}
                    if(timed&&!replay26_eligible(core,before,p,op,(uint)rom.size()/2u)){++reasons[register_cycle_shape(before,op)==0xffffffffu?"timing-memory-or-waits":"timing-register-or-waits"];break;}
                    if(completed==0u){
                        r.initial=before;r.before=replay_ram(core);
                        if(timed){
                            auto* gba=static_cast<GBA*>(core->board);
                            r.seq16=gba->memory.waitstatesSeq16[8];r.ns16=gba->memory.waitstatesNonseq16[8];
                            r.prefetch=gba->memory.prefetch?1u:0u;r.initialLast=gba->memory.lastPrefetchedPc;
                            if(fenced)r.deadline=(uint)cpu->nextEvent-(uint)cpu->cycles;
                            r.handoffDeadline=(uint)cpu->nextEvent-(uint)cpu->cycles;
                            if(r.handoffDeadline>0u&&r.handoffDeadline<=1048576u){
                                require(core->stateSize(core)==replay22::stateBytes,"unexpected checkpoint state size");
                                r.checkpoint.resize(replay22::stateBytes);
                                require(core->saveState(core,r.checkpoint.data()),"handoff checkpoint save failed");
                            }else r.handoffDeadline=0u;
                        }
                    }
                    if(fenced){
                        uint remaining=(uint)cpu->nextEvent-(uint)cpu->cycles;
                        if(!r.deadline||r.deadline>1048576u||elapsed>=r.deadline||remaining!=r.deadline-elapsed){
                            ++reasons["fence-deadline-changed"];break;
                        }
                        uint shape=register_cycle_shape(before,op),cost=0u;
                        if(shape!=0xffffffffu)cost=replay26_register_cost(before,p.s,op,r.seq16,r.ns16);
                        else{
                            bool activePrefetch=r.prefetch!=0u&&(pc>>24)>=8u;
                            cost=memory_cycle_probe(core,before.padding==0u,op,pc,p,activePrefetch);
                        }
                        if(!cost){++reasons["fence-unsupported-cost"];break;}
                        if(cost>=remaining){fenceHit=true;break;}
                    }
                    uint cpsr=(uint)cpu->cpsr.packed,cycles=(uint)cpu->cycles;core->step(core);
                    if(timed){
                        uint delta=(uint)cpu->cycles-cycles;
                        require(delta>0u&&delta<=128u,"unexpected native timed replay cycle delta");
                        elapsed+=delta;
                        if(fenced&&(elapsed>=r.deadline||cpu->cycles>=cpu->nextEvent||
                            (uint)cpu->nextEvent-(uint)cpu->cycles!=r.deadline-elapsed)){
                            ++reasons["fence-native-boundary-changed"];break;
                        }
                    }
                    if(bios_code_region(pc))++r.biosSteps;
                    if(((cpsr^(uint)cpu->cpsr.packed)&0x0fffffdfu)!=0u){++reasons["native-mode-or-control-change"];break;}
                }
                longest=std::max(longest,completed);
                if((!fenced&&completed==budget)||(fenced&&fenceHit&&completed>0u)){
                    r.expected=replay_state(core,completed);
                    if(!mapped_code_target(mapped_half_address(r.expected.low.reserved),r.expected.padding?4u:2u,codeBytes)){
                        ++reasons["native-unmapped-endpoint"];++discarded;continue;
                    }
                    r.nativeCycles=timed?elapsed:0u;
                    if(timed){
                        auto* gba=static_cast<GBA*>(core->board);
                        require(r.seq16==(uint)gba->memory.waitstatesSeq16[8]&&r.ns16==(uint)gba->memory.waitstatesNonseq16[8]&&r.prefetch==(gba->memory.prefetch?1u:0u),"wait configuration changed inside timed replay");
                        r.expectedLast=gba->memory.lastPrefetchedPc;++timedSegments;if(fenced)++fenceSegments;
                    }
                    r.after=replay_ram(core);
                    // Only event-free, unchanged execution mode/region and RAM-only writes.
                    uint fetchRegion=mapped_half_address(r.initial.low.reserved)>>24;
                    bool handoff=r.handoffDeadline&&r.nativeCycles<r.handoffDeadline&&cpu->cycles<cpu->nextEvent&&
                        (uint)cpu->nextEvent-(uint)cpu->cycles==r.handoffDeadline-r.nativeCycles&&
                        r.initial.padding==r.expected.padding&&fetchRegion==(mapped_half_address(r.expected.low.reserved)>>24)&&
                        std::equal(r.before.begin()+73728u,r.before.end(),r.after.begin()+73728u);
                    if(handoff&&fetchRegion==2u)handoff=std::equal(r.before.begin(),r.before.begin()+65536u,r.after.begin());
                    if(handoff&&fetchRegion==3u)handoff=std::equal(r.before.begin()+65536u,r.before.begin()+73728u,r.after.begin()+65536u);
                    if(!handoff){r.handoffDeadline=0u;r.checkpoint.clear();}else ++handoffSegments;
                    if(r.biosSteps){++biosSegments;biosInstructions+=r.biosSteps;}
                    packet.records.push_back(std::move(r));++captured;
                }else {++discarded;if(fenced&&completed==budget)++reasons["fence-not-reached"];if(fenced&&fenceHit&&!completed)++reasons["fence-zero-step"];}
            }
            std::cout<<"CAPTURE frame="<<frame<<" budget="<<budget<<" timed="<<(timed?1:0)<<" fenced="<<(fenced?1:0)<<" segments="<<captured<<"\n";
        }
    }
    for(const auto& r:reasons)std::cout<<"CAPTURE_STOP "<<r.first<<" count="<<r.second<<"\n";
    std::cout<<"CAPTURE_SUMMARY candidates="<<candidates<<" discarded="<<discarded<<" selected="<<packet.records.size()<<" bios_segments="<<biosSegments<<" bios_instructions="<<biosInstructions<<" timed_segments="<<timedSegments<<" fence_segments="<<fenceSegments<<" handoff_candidates="<<handoffSegments<<" longest_candidate_steps="<<longest<<"\n";
    require(!packet.records.empty(),"no eligible consecutive replay segments found");
    if(self)require(timedSegments>0u,"fixture captured no timed segments");
    replay22::write(output,packet);
    std::cout<<"PASS: native checkpoints prepared in private temporary packet; never upload it.\n";
}


// B28: separate disposable instances, both restored from the SAME start
// checkpoint. One executes the prefix natively, the other receives actual
// GPU readback. No expected native endpoint state is copied into the latter.
static bool same_replay_state(const ExtendedState& a,const ExtendedState& b){
    if(a.padding!=b.padding||a.low.reserved!=b.low.reserved||a.low.steps!=b.low.steps||
       a.low.fault!=b.low.fault||a.low.flags!=b.low.flags)return false;
    for(uint r=0;r<15u;++r)if(ext_read(a,r)!=ext_read(b,r))return false;
    return true;
}
static std::vector<uint8_t> handoff_snapshot(mCore* c){
    std::vector<uint8_t> out(c->stateSize(c),0u);
    require(c->saveState(c,out.data()),"native handoff serialization failed");return out;
}
static uint handoff_fetch(mCore* c,uint address,bool thumb){
    uint w=c->rawRead32(c,address&~3u,0);
    return thumb?(w>>((address&2u)*8u))&65535u:w;
}
static int verify_handoff(const std::filesystem::path& input,const std::filesystem::path& output,bool self){
    auto native=replay22::read(input),actual=replay22::read(output);
    require(native.rom==actual.rom&&native.bios==actual.bios&&native.records.size()==actual.records.size(),"handoff packet identity mismatch");
    uint selected=0,skipped=0,matched=0,failed=0,eventResumes=0;uint64_t resumedSteps=0;
    for(size_t i=0;i<native.records.size();++i){
        const auto& r=native.records[i];const auto& g=actual.records[i];
        if(!r.handoffDeadline)continue;
        ++selected;
        require(g.checkpoint==r.checkpoint&&g.handoffDeadline==r.handoffDeadline&&g.deadline==r.deadline&&
            g.frame==r.frame&&g.budget==r.budget&&g.before==r.before&&same_replay_state(g.initial,r.initial)&&
            g.seq16==r.seq16&&g.ns16==r.ns16&&g.prefetch==r.prefetch&&g.initialLast==r.initialLast,
            "handoff initial metadata mismatch");
        require(same_replay_state(g.expected,r.expected)&&g.after==r.after&&g.nativeCycles==r.nativeCycles&&
            g.expectedLast==r.expectedLast,"unverified GPU endpoint rejected");
        Instance reference(native.rom,-1,r.checkpoint),hybrid(native.rom,-1,r.checkpoint);
        auto* a=reference.core;auto* b=hybrid.core;
        auto* ac=static_cast<ARMCore*>(a->cpu);auto* bc=static_cast<ARMCore*>(b->cpu);
        auto* ag=static_cast<GBA*>(a->board);auto* bg=static_cast<GBA*>(b->board);
        // Avoid dependence on native idle-loop detector history, which is
        // not represented by the replay state or native serialization.
        ag->idleOptimization=IDLE_LOOP_IGNORE;bg->idleOptimization=IDLE_LOOP_IGNORE;
        auto initialOK=[&](mCore* c,ARMCore* cpu,GBA* gba){
            return same_replay_state(replay_state(c,0),r.initial)&&replay_ram(c)==r.before&&
                !cpu->halted&&!gba->cpuBlocked&&cpu->cycles<cpu->nextEvent&&
                (uint)cpu->nextEvent-(uint)cpu->cycles==r.handoffDeadline&&
                gba->memory.lastPrefetchedPc==r.initialLast&&
                (uint)gba->memory.waitstatesSeq16[8]==r.seq16&&(uint)gba->memory.waitstatesNonseq16[8]==r.ns16&&
                (gba->memory.prefetch?1u:0u)==r.prefetch;
        };
        if(!initialOK(a,ac,ag)||!initialOK(b,bc,bg)||handoff_snapshot(a)!=handoff_snapshot(b)){
            ++skipped;std::cout<<"HANDOFF record="<<i<<" skipped=checkpoint-restore-different\n";continue;
        }
        int32_t startCycles=ac->cycles;
        for(uint n=0;n<g.expected.low.steps;++n){
            require(ac->cycles<ac->nextEvent&&!ac->halted&&!ag->cpuBlocked,"native handoff prefix crossed event");
            a->step(a);
        }
        if(!same_replay_state(replay_state(a,g.expected.low.steps),g.expected)||replay_ram(a)!=g.after||
            (uint)ac->cycles-(uint)startCycles!=g.nativeCycles||ag->memory.lastPrefetchedPc!=g.expectedLast||
            ac->cycles>=ac->nextEvent||(uint)ac->nextEvent-(uint)ac->cycles!=r.handoffDeadline-g.nativeCycles){
            ++failed;std::cout<<"HANDOFF record="<<i<<" mismatch=native-prefix\n";continue;
        }
        uint pc=mapped_half_address(g.expected.low.reserved),width=g.expected.padding?4u:2u;
        bool thumb=width==2u;
        if(!mapped_code_target(pc+width,width,(uint)native.rom.size()|0x40000000u)||
            (pc>>24)!=((pc+width)>>24)||ac->prefetch[0]!=handoff_fetch(a,pc,thumb)||
            ac->prefetch[1]!=handoff_fetch(a,pc+width,thumb)){
            ++skipped;std::cout<<"HANDOFF record="<<i<<" skipped=pipeline-not-reconstructible\n";continue;
        }
        require(g.initial.padding==g.expected.padding&&
            (mapped_half_address(g.initial.low.reserved)>>24)==(pc>>24)&&
            std::equal(g.before.begin()+73728u,g.before.end(),g.after.begin()+73728u),"unsupported handoff state");
        // Only changed work-RAM words; never cartridge save, MMIO or ROM.
        for(uint w=0;w<73728u;++w)if(g.before[w]!=g.after[w])b->rawWrite32(b,ram_address(w),0,g.after[w]);
        for(uint reg=0;reg<15u;++reg)bc->gprs[reg]=(int32_t)ext_read(g.expected,reg);
        bc->gprs[15]=(int32_t)(pc+width);
        bc->cpsr.packed=(bc->cpsr.packed&0x0fffffffu)|(g.expected.low.flags<<28);
        bc->prefetch[0]=handoff_fetch(b,pc,thumb);bc->prefetch[1]=handoff_fetch(b,pc+width,thumb);
        bc->cycles+=(int32_t)g.nativeCycles;
        bg->memory.lastPrefetchedPc=g.expectedLast;
        if(handoff_snapshot(a)!=handoff_snapshot(b)){
            ++failed;std::cout<<"HANDOFF record="<<i<<" mismatch=serialized-endpoint\n";continue;
        }
        bool ok=true,event=false;uint steps=0;
        // Same native engine resumes both; check serialized state after
        // every step, including a native event when its deadline is reached.
        for(;steps<64u;++steps){
            if(ac->cycles>=ac->nextEvent)event=true;
            a->step(a);b->step(b);
            if(handoff_snapshot(a)!=handoff_snapshot(b)){ok=false;break;}
        }
        if(!ok){++failed;std::cout<<"HANDOFF record="<<i<<" mismatch=native-resume step="<<steps<<"\n";continue;}
        ++matched;resumedSteps+=steps;if(event)++eventResumes;
        std::cout<<"HANDOFF record="<<i<<" prefix="<<g.expected.low.steps<<" resumed="<<steps
            <<" native_event="<<(event?1:0)<<" full_serialized_state=match\n";
    }
    std::cout<<"HANDOFF_SUMMARY selected="<<selected<<" matched="<<matched<<" skipped="<<skipped
        <<" failed="<<failed<<" native_resume_steps="<<resumedSteps<<" event_resumes="<<eventResumes
        <<" (disposable native cores; no live game state writes)\n";
    if(!matched)std::cout<<"INCONCLUSIVE: no compatible handoff checkpoint completed.\n";
    return failed||(!matched&&self)?2:0;
}


// B29: each lane is restored once. Every subsequent dispatch reads the
// ongoing hybrid core. Native reference validation follows actual dispatch.
struct ChainLane {
    uint frame=0,accepted=0;
    uint64_t gpuSteps=0,nativeSteps=0,events=0;
    std::unique_ptr<Instance> reference,hybrid;
};
static bool chain_pipeline(mCore* c,const ExtendedState& s,uint bytes){
    auto* cpu=static_cast<ARMCore*>(c->cpu);
    uint pc=mapped_half_address(s.low.reserved),width=s.padding?4u:2u;
    return mapped_code_target(pc,width,bytes|0x40000000u)&&
        mapped_code_target(pc+width,width,bytes|0x40000000u)&&
        (pc>>24)==((pc+width)>>24)&&
        cpu->prefetch[0]==handoff_fetch(c,pc,width==2u)&&
        cpu->prefetch[1]==handoff_fetch(c,pc+width,width==2u);
}
static bool chain_allowed(const Prediction& p,const ExtendedState& s){
    uint region=mapped_half_address(s.low.reserved)>>24;
    if(!p.eligible||p.flagMask!=15u||p.s.padding!=s.padding||
       (mapped_half_address(p.s.low.reserved)>>24)!=region)return false;
    for(uint i=0;i<p.writes;++i){
        uint w=p.index[i];
        if(w>=73728u||(region==2u&&w<65536u)||(region==3u&&w>=65536u))return false;
    }
    return true;
}
struct ChainSchedule { const char* name; uint small,large,gap; bool recoverPrefix,adaptive,nativeOnly; uint copies=1u; bool selectiveReadback=false; };
using ChainEndpoints=std::map<uint,std::vector<uint8_t>>;
static int verify_chain_schedule(const replay22::Packet& packet,const std::vector<uint>& code,HybridBackend& backend,bool self,bool cpuOnly,bool warp,
    const ChainSchedule& schedule,ChainEndpoints& endpoints,bool baseline){
    std::cout<<"SCHEDULE_BEGIN name="<<schedule.name<<" small_budget="<<schedule.small
        <<" large_budget="<<schedule.large<<" native_gap="<<schedule.gap<<" recover_prefix="<<schedule.recoverPrefix
        <<" adaptive="<<schedule.adaptive<<" native_only="<<schedule.nativeOnly<<" root_copies="<<schedule.copies<<" selective_readback="<<schedule.selectiveReadback<<std::endl;
    const uint bytes=(uint)packet.rom.size();
    constexpr size_t stride=74247u;
    constexpr uint64_t target=2048u; // same number of native-equivalent step calls per lane for all schedules
    uint rounds=0;
    std::vector<ChainLane> lanes;
    std::vector<const replay22::Record*> roots;
    for(const auto& r:packet.records){
        if(!r.handoffDeadline||lanes.size()>=4u||
            std::any_of(lanes.begin(),lanes.end(),[&](const ChainLane& l){return l.frame==r.frame;}))continue;
        ChainLane l;l.frame=r.frame;
        l.reference=std::make_unique<Instance>(packet.rom,-1,r.checkpoint);
        l.hybrid=std::make_unique<Instance>(packet.rom,-1,r.checkpoint);
        auto* a=l.reference->core;auto* b=l.hybrid->core;
        static_cast<GBA*>(a->board)->idleOptimization=IDLE_LOOP_IGNORE;
        static_cast<GBA*>(b->board)->idleOptimization=IDLE_LOOP_IGNORE;
        if(!same_replay_state(replay_state(b,0),r.initial)||replay_ram(b)!=r.before||
           handoff_snapshot(a)!=handoff_snapshot(b))continue;
        roots.push_back(&r);lanes.push_back(std::move(l));
    }
    for(uint copy=1u;copy<schedule.copies;++copy)for(const auto* r:roots){
        ChainLane l;l.frame=r->frame;
        l.reference=std::make_unique<Instance>(packet.rom,-1,r->checkpoint);
        l.hybrid=std::make_unique<Instance>(packet.rom,-1,r->checkpoint);
        auto* a=l.reference->core;auto* b=l.hybrid->core;
        static_cast<GBA*>(a->board)->idleOptimization=IDLE_LOOP_IGNORE;
        static_cast<GBA*>(b->board)->idleOptimization=IDLE_LOOP_IGNORE;
        require(same_replay_state(replay_state(b,0),r->initial)&&replay_ram(b)==r->before&&
            handoff_snapshot(a)==handoff_snapshot(b),"B36 replicated root mismatch");
        lanes.push_back(std::move(l));
    }
    require(lanes.size()==roots.size()*schedule.copies&&lanes.size()<=16u,"B36 lane count");
    if(lanes.empty()){
        std::cout<<"CHAIN_SUMMARY lanes=0 accepted=0 (inconclusive: no compatible roots)\n";
        return self?2:0;
    }
    if(!schedule.nativeOnly)backend.reset_schedule(schedule.selectiveReadback);
    uint adaptiveBudget=32u;
    std::map<uint,uint64_t> budgetCounts;
    uint64_t shortGaps=0,longGaps=0,normalGaps=0;
    std::vector<int> roundOutcome(lanes.size(),0);
    std::map<std::string,uint64_t> rejected;
    uint64_t attempts=0,accepted=0,dispatches=0;
    uint64_t unsupportedResults=0,prefixCandidates=0,prefixAccepted=0,prefixSteps=0;
    double dispatchSeconds=0,rawNativeSeconds=0;
    uint64_t peakBatch=0;
    auto wallStart=Clock::now();
    auto native_pair=[&](ChainLane& l,uint count){
        auto* a=l.reference->core;auto* b=l.hybrid->core;auto* ac=static_cast<ARMCore*>(a->cpu);
        for(uint n=0;n<count;++n){
            if(ac->cycles>=ac->nextEvent)++l.events;
            a->step(a);b->step(b);++l.nativeSteps;
            require(handoff_snapshot(a)==handoff_snapshot(b),"B29 native fallback/resume divergence");
        }
    };
    if(schedule.nativeOnly){
        // Uninstrumented single-core execution per lane; endpoint equality is checked
        // below against the fully verified baseline. No GPU or second core in timed loop.
        auto nativeStart=Clock::now();
        for(auto& l:lanes){
            auto* b=l.hybrid->core;
            for(uint64_t n=0;n<target;++n)b->step(b);
            l.nativeSteps=target;
        }
        rawNativeSeconds=std::chrono::duration<double>(Clock::now()-nativeStart).count();
        rounds=1u;
    }else while(std::any_of(lanes.begin(),lanes.end(),[&](const ChainLane& l){return l.gpuSteps+l.nativeSteps<target;})){
        const uint round=rounds++;
        require(rounds<=target,"B33 schedule failed to make progress");
        uint budget=schedule.adaptive?adaptiveBudget:(round%4u==3u?schedule.large:schedule.small);
        std::fill(roundOutcome.begin(),roundOutcome.end(),0);
        const auto acceptedBefore=accepted;
        uint64_t batchUsefulSteps=0;
        std::vector<ExtendedState> initial;
        std::vector<uint> ram;
        std::vector<size_t> indices;
        for(size_t i=0;i<lanes.size();++i){
            const auto done=lanes[i].gpuSteps+lanes[i].nativeSteps;
            require(done<=target,"B33 exceeded fixed workload");
            if(target-done<budget)continue; // Finish short tails natively; never overshoot.
            auto* b=lanes[i].hybrid->core;
            auto* bc=static_cast<ARMCore*>(b->cpu);auto* bg=static_cast<GBA*>(b->board);
            if(bc->halted||bg->cpuBlocked||bc->cycles>=bc->nextEvent){++rejected["native-event-or-halt"];continue;}
            auto s=replay_state(b,0);uint pc=mapped_half_address(s.low.reserved);
            if(!chain_pipeline(b,s,bytes)){++rejected["pipeline"];continue;}
            auto p=predict(b,packet.rom,s.padding==0u,pc,bc->prefetch[0]);
            if(!chain_allowed(p,s)||!replay26_eligible(b,s,p,bc->prefetch[0],bytes/2u)){++rejected["first-instruction"];continue;}
            uint deadline=(uint)bc->nextEvent-(uint)bc->cycles;
            if(!deadline||deadline>1048576u){++rejected["deadline"];continue;}
            auto m=replay_ram(b);initial.push_back(s);indices.push_back(i);
            ram.insert(ram.end(),m.begin(),m.end());
            ram.insert(ram.end(),{0u,(uint)bg->memory.waitstatesSeq16[8],(uint)bg->memory.waitstatesNonseq16[8],
                bg->memory.prefetch?1u:0u,bg->memory.lastPrefetchedPc,deadline,0u});
        }
        if(!initial.empty()){
            auto before=ram;auto t=Clock::now();
            auto actual=backend.execute(initial,code,budget,ram);
            ++budgetCounts[budget];
            dispatchSeconds+=std::chrono::duration<double>(Clock::now()-t).count();
            ++dispatches;attempts+=initial.size();peakBatch=std::max<uint64_t>(peakBatch,initial.size());
            require(actual.size()==initial.size()&&ram.size()==before.size(),"B29 backend dimensions");
            for(size_t k=0;k<initial.size();++k){
                roundOutcome[indices[k]]=-1;
                auto& l=lanes[indices[k]];auto* a=l.reference->core;auto* b=l.hybrid->core;
                auto* ac=static_cast<ARMCore*>(a->cpu);auto* bc=static_cast<ARMCore*>(b->cpu);
                auto* ag=static_cast<GBA*>(a->board);auto* bg=static_cast<GBA*>(b->board);
                auto g=actual[k];size_t base=k*stride;
                uint elapsed=ram[base+74240u],deadline=before[base+74245u],last=ram[base+74244u],stop=ram[base+74246u];
                if(g.low.fault)++unsupportedResults;
                // Only attempt recovery of a nonempty prefix stopped by the unsupported
                // operation sentinel. Never recover invalid target/other fault codes.
                const bool recovering=schedule.recoverPrefix&&g.low.fault==0xfffffffdu&&g.low.steps>0u;
                if(recovering)++prefixCandidates;
                if((g.low.fault&&!recovering)||!g.low.steps){++rejected[g.low.fault?"gpu-unsupported":"gpu-zero-progress"];continue;}
                const bool metadata=g.low.steps<=budget&&stop<=1u&&
                    (recovering?(g.low.steps<budget&&stop==0u):(g.low.steps==budget||stop==1u))&&
                    elapsed>0u&&elapsed<deadline&&ram[base+74245u]==deadline&&
                    std::equal(ram.begin()+base+74241u,ram.begin()+base+74244u,before.begin()+base+74241u);
                if(recovering&&!metadata){++rejected["recovery-metadata"];continue;}
                require(metadata,"B29 invalid GPU result metadata");
                // Clear only the local candidate's diagnostic flag, not GPU memory.
                // Its entire prefix must independently match the native reference.
                if(recovering)g.low.fault=0u;
                uint region=mapped_half_address(initial[k].low.reserved)>>24;
                if(g.padding!=initial[k].padding||(mapped_half_address(g.low.reserved)>>24)!=region||
                   !std::equal(ram.begin()+base+73728u,ram.begin()+base+74240u,before.begin()+base+73728u)||
                   (region==2u&&!std::equal(ram.begin()+base,ram.begin()+base+65536u,before.begin()+base))||
                   (region==3u&&!std::equal(ram.begin()+base+65536u,ram.begin()+base+73728u,before.begin()+base+65536u))){
                    ++rejected["gpu-unsafe-endpoint"];continue;
                }
                uint advanced=0;bool safe=true;int32_t startCycles=ac->cycles;
                uint control=(uint)ac->cpsr.packed&0x0fffffffu;
                // Validate actual GPU prefix independently, after execution.
                for(;advanced<g.low.steps;){
                    auto s=replay_state(a,0);uint pc=mapped_half_address(s.low.reserved);
                    if(ac->halted||ag->cpuBlocked||ac->cycles>=ac->nextEvent||!chain_pipeline(a,s,bytes)){safe=false;break;}
                    auto p=predict(a,packet.rom,s.padding==0u,pc,ac->prefetch[0]);
                    if(!chain_allowed(p,s)||!replay26_eligible(a,s,p,ac->prefetch[0],bytes/2u)){safe=false;break;}
                    uint remaining=(uint)ac->nextEvent-(uint)ac->cycles;
                    uint cost=register_cycle_shape(s,ac->prefetch[0])!=0xffffffffu?
                        replay26_register_cost(s,p.s,ac->prefetch[0],before[base+74241u],before[base+74242u]):
                        memory_cycle_probe(a,s.padding==0u,ac->prefetch[0],pc,p,before[base+74243u]!=0u&&(pc>>24)>=8u);
                    if(!cost||cost>=remaining){safe=false;break;}
                    a->step(a);++advanced;
                    uint spent=(uint)ac->cycles-(uint)startCycles;
                    if(ac->halted||ag->cpuBlocked||ac->cycles>=ac->nextEvent||
                       ((uint)ac->cpsr.packed&0x0fffffffu)!=control||spent>=deadline||
                       (uint)ac->nextEvent-(uint)ac->cycles!=deadline-spent){safe=false;break;}
                }
                if(!safe){
                    // Catch up only with native execution; never apply a rejected slice.
                    for(uint n=0;n<advanced;++n){b->step(b);++l.nativeSteps;}
                    require(handoff_snapshot(a)==handoff_snapshot(b),"B29 rejected-prefix fallback divergence");
                    ++rejected["native-unsupported-prefix"];continue;
                }
                auto m=replay_ram(a);
                const bool prefixMatches=same_replay_state(replay_state(a,advanced),g)&&
                    std::equal(m.begin(),m.end(),ram.begin()+base)&&
                    (uint)ac->cycles-(uint)startCycles==elapsed&&ag->memory.lastPrefetchedPc==last;
                if(recovering&&!prefixMatches){
                    // The terminal fault may have altered output; discard the entire
                    // candidate, catch up from the original native core, and verify.
                    for(uint n=0;n<advanced;++n){b->step(b);++l.nativeSteps;}
                    require(handoff_snapshot(a)==handoff_snapshot(b),"B34 rejected recovery native catchup divergence");
                    ++rejected["recovery-state-mismatch"];continue;
                }
                require(prefixMatches,"B29 eligible GPU prefix mismatch");
                if(!chain_pipeline(a,g,bytes)){
                    for(uint n=0;n<advanced;++n){b->step(b);++l.nativeSteps;}
                    require(handoff_snapshot(a)==handoff_snapshot(b),"B29 endpoint-pipeline fallback divergence");
                    ++rejected["endpoint-pipeline"];continue;
                }
                for(uint w=0;w<73728u;++w)if(before[base+w]!=ram[base+w])b->rawWrite32(b,ram_address(w),0,ram[base+w]);
                for(uint reg=0;reg<15u;++reg)bc->gprs[reg]=(int32_t)ext_read(g,reg);
                uint pc=mapped_half_address(g.low.reserved),width=g.padding?4u:2u;
                bc->gprs[15]=(int32_t)(pc+width);
                bc->cpsr.packed=(bc->cpsr.packed&0x0fffffffu)|(g.low.flags<<28);
                bc->prefetch[0]=handoff_fetch(b,pc,width==2u);bc->prefetch[1]=handoff_fetch(b,pc+width,width==2u);
                bc->cycles+=(int32_t)elapsed;bg->memory.lastPrefetchedPc=last;
                require(handoff_snapshot(a)==handoff_snapshot(b),"B29 injected serialized endpoint mismatch");
                ++accepted;++l.accepted;l.gpuSteps+=g.low.steps;
                roundOutcome[indices[k]]=1;batchUsefulSteps+=g.low.steps;
                if(recovering){++prefixAccepted;prefixSteps+=g.low.steps;}
            }
        }
        if(schedule.adaptive&&!initial.empty()){
            const auto successes=accepted-acceptedBefore,n=uint64_t(initial.size());
            // Increase only when the last batch returned substantial verified work.
            // Short/faulted/unsafe results back off; never use unverified progress.
            if(successes*4u>=n*3u&&batchUsefulSteps*2u>=n*budget)
                adaptiveBudget=std::min(128u,budget*2u);
            else if(successes*2u<n||batchUsefulSteps*4u<n*budget)
                adaptiveBudget=std::max(8u,budget/2u);
        }
        for(size_t i=0;i<lanes.size();++i){
            auto& l=lanes[i];const auto done=l.gpuSteps+l.nativeSteps;
            require(done<=target,"B33 exceeded fixed workload after dispatch");
            if(done==target)continue;
            uint gap=schedule.gap;
            if(schedule.adaptive){
                if(roundOutcome[i]>0){gap=8u;++shortGaps;}
                else if(roundOutcome[i]<0){gap=32u;++longGaps;}
                else ++normalGaps;
            }
            native_pair(l,(uint)std::min<uint64_t>(gap,target-done));
        }
        if((round+1u)%8u==0u)std::cout<<"CHAIN_PROGRESS round="<<round+1u<<" accepted="<<accepted<<" dispatches="<<dispatches<<std::endl;
    }
    uint repeated=0;uint64_t gpuSteps=0,nativeSteps=0,events=0;
    for(const auto& l:lanes){
        if(l.accepted>=2u)++repeated;
        gpuSteps+=l.gpuSteps;nativeSteps+=l.nativeSteps;events+=l.events;
        require(l.gpuSteps+l.nativeSteps==target,"B33 fixed workload incomplete");
        auto endpoint=handoff_snapshot(l.hybrid->core);
        if(baseline)endpoints.emplace(l.frame,std::move(endpoint));
        else require(endpoints.count(l.frame)&&endpoints.at(l.frame)==endpoint,"B33 cross-schedule serialized endpoint mismatch");
        std::cout<<"CHAIN_LANE frame="<<l.frame<<" handoffs="<<l.accepted<<" offloaded_steps="<<l.gpuSteps<<" native_steps="<<l.nativeSteps<<" native_event_steps="<<l.events<<"\n";
    }
    for(const auto& r:rejected)std::cout<<"CHAIN_FALLBACK "<<r.first<<" count="<<r.second<<"\n";
    double wall=std::chrono::duration<double>(Clock::now()-wallStart).count();
    require(endpoints.size()==roots.size(),"B36 root set mismatch");
    std::cout<<"CHAIN_SUMMARY schedule="<<schedule.name<<" backend="<<(schedule.nativeOnly?"native-only":cpuOnly?"CPU":warp?"WARP":"hardware-GPU")
        <<" lanes="<<lanes.size()<<" rounds="<<rounds<<" attempted="<<attempts<<" accepted="<<accepted<<" repeated_lanes="<<repeated
        <<" offloaded_steps="<<gpuSteps<<" native_steps="<<nativeSteps<<" native_event_steps="<<events<<" dispatches="<<dispatches
        <<" dispatch_seconds="<<dispatchSeconds<<" verification_wall_seconds="<<wall<<" offload_pct="<<100.0*gpuSteps/std::max<uint64_t>(1u,gpuSteps+nativeSteps)
        <<" (fixed native-equivalent steps; validation overhead included; not frame or hunt throughput)\n";
    if(!cpuOnly&&!schedule.nativeOnly){
        auto stats=backend.stats();
        require(stats.codeUploads==1u&&stats.dispatches==dispatches&&stats.bufferSets<=lanes.size()&&
            stats.bufferSets<=dispatches,"B30 persistent transfer accounting");
        if(warp)require(stats.parityChecks==dispatches,"B31 full cached/uncached dispatch parity missing");
        require(stats.fullRamUploads+stats.partialRamUploads==dispatches&&stats.ramUploadBytes<=stats.ramBaselineBytes&&stats.emptyRamUploads<=stats.partialRamUploads,"B31 RAM transfer accounting");
        std::cout<<"TRANSFER_SUMMARY shared_code_uploads="<<stats.codeUploads<<" code_bytes="<<stats.codeBytes
            <<" buffer_sets="<<stats.bufferSets<<" dispatches="<<stats.dispatches
            <<" state_ram_upload_bytes="<<stats.uploadBytes<<" state_ram_readback_bytes="<<stats.readbackBytes
            <<" avoided_code_upload_bytes="<<stats.codeBytes*(dispatches?dispatches-1u:0u)
            <<" parity_checks="<<stats.parityChecks
            <<" (one shared immutable upload for suite; per-schedule cold RAM caches; logical bytes)\n";
        require(stats.deltaAudits==stats.deltaReadbacks&&
            (schedule.selectiveReadback?stats.deltaReadbacks+stats.deltaOverflows==dispatches:stats.deltaReadbacks+stats.deltaOverflows==0u),
            "B37 readback audit accounting");
        if(!schedule.selectiveReadback)require(stats.readbackBytes==stats.readbackBaselineBytes,"B37 full readback accounting");
        std::cout<<"READBACK_SUMMARY schedule="<<schedule.name
            <<" baseline_bytes="<<stats.readbackBaselineBytes<<" primary_bytes="<<stats.readbackBytes
            <<" audit_bytes="<<stats.auditReadbackBytes<<" compact_dispatches="<<stats.deltaReadbacks
            <<" overflow_dispatches="<<stats.deltaOverflows<<" changed_words="<<stats.deltaWords
            <<" full_audits="<<stats.deltaAudits<<" primary_seconds="<<stats.primaryReadbackPathSeconds
            <<" audit_seconds="<<stats.readbackAuditSeconds
            <<" (primary includes uploads/dispatch/readback; audit separately timed and mandatory)\n";
        std::cout<<"RAM_DELTA_SUMMARY baseline_bytes="<<stats.ramBaselineBytes<<" uploaded_bytes="<<stats.ramUploadBytes
            <<" avoided_bytes="<<(stats.ramBaselineBytes-stats.ramUploadBytes)<<" full_uploads="<<stats.fullRamUploads
            <<" partial_uploads="<<stats.partialRamUploads<<" empty_uploads="<<stats.emptyRamUploads
            <<" update_ranges="<<stats.ramUpdateRanges<<" (logical upload bytes; full readback retained)\n";
    }
    require(prefixAccepted<=prefixCandidates&&prefixCandidates<=unsupportedResults&&
        prefixAccepted<=accepted&&prefixSteps<=gpuSteps,"B34 recovery accounting");
    require(schedule.recoverPrefix||prefixCandidates==0u,"B34 recovery disabled");
    std::cout<<"PREFIX_RECOVERY_SUMMARY schedule="<<schedule.name<<" enabled="<<schedule.recoverPrefix
        <<" unsupported_results="<<unsupportedResults<<" candidates="<<prefixCandidates
        <<" accepted="<<prefixAccepted<<" rejected="<<(prefixCandidates-prefixAccepted)
        <<" recovered_steps="<<prefixSteps<<" (full native state validation before handoff)\n";
    if(schedule.adaptive){
        for(const auto& kv:budgetCounts)std::cout<<"ADAPTIVE_BUDGET budget="<<kv.first<<" dispatches="<<kv.second<<"\n";
        std::cout<<"ADAPTIVE_SUMMARY short_gaps="<<shortGaps<<" normal_gaps="<<normalGaps<<" long_gaps="<<longGaps<<"\n";
    }
    std::cout<<"SCALING_SUMMARY schedule="<<schedule.name<<" lanes="<<lanes.size()
        <<" unique_roots="<<roots.size()<<" peak_batch="<<peakBatch
        <<" avg_batch="<<(dispatches?double(attempts)/dispatches:0.0)
        <<" useful_steps_per_dispatch="<<(dispatches?double(gpuSteps)/dispatches:0.0)
        <<" useful_steps_per_dispatch_second="<<(dispatchSeconds>0?gpuSteps/dispatchSeconds:0.0)
        <<" raw_native_seconds="<<rawNativeSeconds
        <<" (replicated roots are load tests, not independent hunts)\n";
    std::cout<<"SCHEDULE_SUMMARY name="<<schedule.name<<" fixed_steps="<<gpuSteps+nativeSteps
        <<" offloaded_steps="<<gpuSteps<<" accepted="<<accepted<<" attempts="<<attempts
        <<" dispatches="<<dispatches<<" dispatch_seconds="<<dispatchSeconds
        <<" verification_seconds="<<wall<<" endpoint_lanes="<<lanes.size()
        <<" cross_schedule_match="<<(baseline?"baseline":"yes")
        <<(schedule.nativeOnly?" (raw native steps; endpoint parity only)\n":" (diagnostic only; full native validation)\n");
    if(schedule.nativeOnly){std::cout<<"PASS: native-only endpoint matched all verified hybrid schedules."<<std::endl;return 0;}
    if(!repeated){std::cout<<"INCONCLUSIVE: no lane completed repeated backend handoffs in this schedule.\n";if(self&&baseline)return 2;}
    else std::cout<<"PASS: repeated hybrid state handoffs with continuous native continuation matched; no checkpoint reloads between rounds.\n";
    return 0;
}
// B38: compare equal bounded ROM work with independent native-captured
// endpoints. All three paths retain the same event fences; no live writes.
static void resident_probe(const replay22::Packet& packet,const std::vector<uint>& code,HybridBackend& backend,
    bool cpuOnly,bool warp){
    constexpr size_t stride=74247u;
    uint groups=0;uint64_t checks=0;
    for(uint budget:{128u,256u}){
        std::vector<const replay22::Record*> roots;
        for(const auto& r:packet.records)
            if(r.budget==budget&&r.nativeCycles&&roots.size()<4u)roots.push_back(&r);
        if(roots.empty())continue;
        for(uint copies:{1u,4u}){
            if(copies>1u&&(cpuOnly||warp))continue;
            std::vector<ExtendedState> in,expected;
            std::vector<uint> inputRam,expectedRam;
            uint64_t steps=0,fenced=0;
            for(uint copy=0;copy<copies;++copy)for(const auto* r:roots){
                in.push_back(r->initial);expected.push_back(r->expected);
                inputRam.insert(inputRam.end(),r->before.begin(),r->before.end());
                expectedRam.insert(expectedRam.end(),r->after.begin(),r->after.end());
                inputRam.insert(inputRam.end(),{0u,r->seq16,r->ns16,r->prefetch,r->initialLast,r->deadline,0u});
                expectedRam.insert(expectedRam.end(),{r->nativeCycles,r->seq16,r->ns16,r->prefetch,r->expectedLast,r->deadline,r->deadline?1u:0u});
                steps+=r->expected.low.steps;if(r->deadline)++fenced;
            }
            require(inputRam.size()==in.size()*stride&&expectedRam.size()==inputRam.size(),"B38 probe dimensions");
            constexpr uint chunk=8u, trials=3u;
            const uint chunks=budget/chunk;
            struct ProbeResult { std::vector<double> times; uint64_t bytes=0,calls=0; };
            std::array<ProbeResult,3> results;
            // Independent cold cache on each strategy/trial. Rotate order to
            // reduce systematic timing bias. Copy input before starting timer.
            for(uint trial=0;trial<trials;++trial)for(uint j=0;j<3u;++j){
                const uint mode=(j+trial)%3u;
                backend.reset_schedule(false);
                auto ram=inputRam;auto out=in;auto start=Clock::now();
                if(mode==0u)out=backend.execute_resident(in,code,budget,1u,ram);
                else if(mode==1u){
                    for(uint i=0;i<chunks;++i)out=backend.execute_resident(out,code,chunk,1u,ram);
                }else out=backend.execute_resident(in,code,chunk,chunks,ram);
                double elapsed=std::chrono::duration<double>(Clock::now()-start).count();
                require(out.size()==expected.size()&&ram==expectedRam,"B38 resident RAM/timing endpoint mismatch");
                for(size_t i=0;i<out.size();++i)
                    require(same_replay_state(out[i],expected[i]),"B38 resident register/fault endpoint mismatch");
                checks+=out.size();
                auto stats=backend.stats();
                const uint64_t calls=mode==1u?chunks:1u;
                const uint64_t bytes=(in.size()*sizeof(ExtendedState)+inputRam.size()*sizeof(uint))*calls;
                if(!cpuOnly)require(stats.dispatches==calls&&stats.readbackBytes==bytes,"B38 host readback accounting");
                auto& result=results[mode];result.times.push_back(elapsed);
                result.bytes=cpuOnly?0u:bytes;result.calls=cpuOnly?0u:calls;
            }
            const char* names[]={"single","synchronized","resident"};
            for(uint mode=0;mode<3u;++mode){
                auto& r=results[mode];std::sort(r.times.begin(),r.times.end());
                std::cout<<"RESIDENT_PROBE mode="<<names[mode]<<" backend="<<(cpuOnly?"CPU":warp?"WARP":"hardware-GPU")
                    <<" lanes="<<in.size()<<" unique_roots="<<roots.size()<<" budget="<<budget
                    <<" chunk_budget="<<(mode==0u?budget:chunk)<<" chunks="<<(mode==0u?1u:chunks)
                    <<" completed_steps="<<steps<<" fenced_lanes="<<fenced
                    <<" host_readback_batches="<<r.calls<<" readback_bytes="<<r.bytes
                    <<" median_seconds="<<r.times[1]<<" min_seconds="<<r.times.front()
                    <<" max_seconds="<<r.times.back()<<" trials="<<trials
                    <<" endpoint_match=yes (bounded event-free ROM replay; includes cold mutable allocation)\n";
            }
            ++groups;
        }
    }
    std::cout<<"RESIDENT_PROBE_SUMMARY groups="<<groups<<" endpoint_checks="<<checks
        <<" status="<<(groups?"PASS":"INCONCLUSIVE")<<" (no frame or encounter acceleration claim)"<<std::endl;
}
static int verify_chain(const std::filesystem::path& input,const std::filesystem::path& shader,bool self,bool cpuOnly,bool warp){
    std::vector<ChainSchedule> schedules={{"baseline",8u,32u,64u,false,false,false},
        {"long_recover",32u,128u,16u,true,false,false},
        {"adaptive_recover",8u,128u,16u,true,true,false},
        {"native_only",0u,0u,0u,false,false,true}};
    if(!cpuOnly)schedules.push_back({"adaptive_delta",8u,128u,16u,true,true,false,1u,true});
    if(!cpuOnly&&!warp){
        schedules.push_back({"wide_adaptive",8u,128u,16u,true,true,false,4u});
        schedules.push_back({"wide_delta",8u,128u,16u,true,true,false,4u,true});
        schedules.push_back({"wide_native",0u,0u,0u,false,false,true,4u});
    }
    auto packet=replay22::read(input);
    std::vector<uint> code;code.reserve((packet.rom.size()+packet.bios.size())/2u);
    for(const auto* v:{&packet.rom,&packet.bios})
        for(size_t i=0;i<v->size();i+=2u)code.push_back(uint((*v)[i])|(uint((*v)[i+1u])<<8));
    auto start=Clock::now();
    auto backend=make_hybrid_backend(shader,cpuOnly,warp,-1);
    backend->prepare(code);
    std::cout<<"CHAIN_INIT stage=program_ready shared_setup_seconds="
        <<std::chrono::duration<double>(Clock::now()-start).count()<<std::endl;
    ChainEndpoints endpoints;
    for(size_t i=0;i<schedules.size();++i){
        const int result=verify_chain_schedule(packet,code,*backend,self,cpuOnly,warp,schedules[i],endpoints,i==0u);
        if(result||endpoints.empty())return result;
    }
    std::cout<<"SCHEDULE_PARITY schedules="<<schedules.size()<<" matched_lanes="<<endpoints.size()
        <<" fixed_steps_per_lane=2048 (all serialized final states equal)\n";
    resident_probe(packet,code,*backend,cpuOnly,warp);
    return 0;
}

struct Sample { double wall=0,minFps=0,maxFps=0; };
static Sample run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,unsigned workers,unsigned frames,unsigned warmup,int mode,bool self){
    std::vector<std::unique_ptr<Instance>> instances;
    for(unsigned i=0;i<workers;++i)instances.emplace_back(std::make_unique<Instance>(rom,mode,state));
    std::mutex m;std::condition_variable cv;
    unsigned ready=0;bool start=false,cancel=false;
    std::vector<std::thread> threads;
    std::vector<double> elapsed(workers);
    std::vector<uint32_t> advanced(workers),marker(workers);
    Clock::time_point started;
    try{
        for(unsigned i=0;i<workers;++i)threads.emplace_back([&,i]{
            auto& inst=*instances[i];
            for(unsigned k=0;k<warmup;++k)inst.frame();
            uint32_t first=inst.core->frameCounter(inst.core);
            {
                std::unique_lock<std::mutex> lock(m);++ready;cv.notify_all();
                cv.wait(lock,[&]{return start;});
                if(cancel)return;
            }
            auto t=Clock::now();
            for(unsigned k=0;k<frames;++k)inst.frame();
            elapsed[i]=std::chrono::duration<double>(Clock::now()-t).count();
            advanced[i]=inst.core->frameCounter(inst.core)-first;
            if(self)marker[i]=inst.core->rawRead32(inst.core,0x02000000,0);
        });
        {
            std::unique_lock<std::mutex> lock(m);cv.wait(lock,[&]{return ready==workers;});
            started=Clock::now();start=true;
        }
        cv.notify_all();
    } catch(...){
        {std::lock_guard<std::mutex> lock(m);cancel=true;start=true;}
        cv.notify_all();for(auto& t:threads)if(t.joinable())t.join();throw;
    }
    for(auto& t:threads)t.join();
    Sample sample;
    sample.wall=std::chrono::duration<double>(Clock::now()-started).count();
    sample.minFps=1e99;
    for(unsigned i=0;i<workers;++i){
        require(advanced[i]==frames&&elapsed[i]>0,"native frame count mismatch");
        if(self)require(marker[i]!=0,"homebrew ROM did not execute its RAM-writing loop");
        double fps=frames/elapsed[i];
        sample.minFps=std::min(sample.minFps,fps);sample.maxFps=std::max(sample.maxFps,fps);
    }
    return sample;
}
static unsigned number(const std::string& s,unsigned lo,unsigned hi){
    size_t used=0;auto n=std::stoul(s,&used);
    require(used==s.size()&&n>=lo&&n<=hi,"numeric argument outside bounds");
    return (unsigned)n;
}
int main(int argc,char** argv) try{
    bool starterLimitsCheck=false,wildLimitsCheck=false,self=false,traceOnly=false,hybridChain=false,chainCpu=false,chainWarp=false,starterProbe=false,wildProbe=false,staticProbe=false,fishProbe=false;unsigned fishRod=0,fishAttempts=0,staticSpecies=0,staticHorizon=32768,wildAxis=0;wild49::SearchOptions wildOptions;std::filesystem::path path,statePath,replayOutput,handoffInput,handoffResult,biosPath,targetOutput;
    unsigned frames=12000,warmup=600,trials=3,maxWorkers=24;
    std::string video="all";
    starter42::HuntProfile huntProfile;bool customProfile=false;
    for(int i=1;i<argc;++i){
        std::string a=argv[i];
        if(a=="--bios-identity"){
            mLogger logger{};logger.log=quiet;mLogSetDefaultLogger(&logger);
            { Instance inst(fixture(),-1,{}, {},true);
              std::vector<uint8_t> state(inst.core->stateSize(inst.core));
              require(inst.core->saveState(inst.core,state.data()),"fixture state failed");
              require(state.size()==0x61000u,"fixture raw state length changed");
              auto word=[&](size_t k){return uint32_t(state[k])|(uint32_t(state[k+1])<<8)|(uint32_t(state[k+2])<<16)|(uint32_t(state[k+3])<<24);};
              std::cout<<std::hex<<std::setfill('0')<<"BIOS_IDENTITY version="<<std::setw(8)<<word(0)<<" bios="<<std::setw(8)<<word(4)<<std::endl;
              require(word(0)==0x01000007u,"unexpected raw state version");
            }
            mLogSetDefaultLogger(nullptr);return 0;
        }
        if(a=="--wild-self-test"){wild49::competitive_window_test();wild49::calibration_policy_test();wild49::exclusion_policy_test();return wild49::self_test();}
        if(a=="--wild-limits-check"){wildLimitsCheck=true;continue;}
        if(a=="--starter-limits-check"){starterLimitsCheck=true;continue;}
        if(a=="--wild-probe"){wildProbe=true;continue;}
        if(a=="--wild-direct"){wildOptions.directRng=true;continue;}
        if(a=="--wild-pool-benchmark"){wildProbe=true;wildOptions.benchmarkOnly=true;continue;}
        if(a=="--wild-balanced"){wildOptions.balanced=true;continue;}
        if(a=="--static-probe"){staticProbe=true;continue;}
        if(a=="--fish-self-test")return fish57::self_test();
        if(a=="--fish-probe"){fishProbe=true;continue;}
        if(a=="--starter-self-test")return starter42::self_test();
        if(a=="--starter-probe"){starterProbe=true;continue;}
        if(a=="--starter-direct"){huntProfile.direct=true;customProfile=true;continue;}
        if(a=="--self-test"){self=true;continue;}
        if(a=="--trace"){traceOnly=true;continue;}
        if(a=="--hybrid-chain"){hybridChain=true;continue;}
        if(a=="--chain-cpu"){chainCpu=true;continue;}
        if(a=="--chain-warp"){chainWarp=true;continue;}
        if(a=="--help"){
            std::cout<<"Usage: pugn_frame_bench --rom PATH [--state RAW_STATE] [--frames 120..60000] [--max-workers 1..32] [--trials 1..5] [--video all|full|skip|headless] [--trace]\n";
            return 0;
        }
        require(i+1<argc,"missing argument value");
        std::string val=argv[++i];
        if(a=="--rom")path=std::filesystem::path(val);
        else if(a=="--state")statePath=std::filesystem::path(val);
        else if(a=="--bios")biosPath=std::filesystem::path(val);
        else if(a=="--target-output-dir")targetOutput=std::filesystem::path(val);
        else if(a=="--wild-axis")wildAxis=number(val,0,1);
        else if(a=="--wild-workers")wildOptions.workers=number(val,0,24);
        else if(a=="--wild-exclude-pids"){
            require(wildOptions.excludedPids.empty()&&!val.empty()&&val.back()!=',',"invalid PID exclusion list");
            std::istringstream in(val);std::string part;
            while(std::getline(in,part,',')){
                require(wildOptions.excludedPids.size()<426u&&!part.empty()&&part.find_first_not_of("0123456789")==std::string::npos,"invalid PID exclusion list");
                wildOptions.excludedPids.push_back(number(part,0u,0xffffffffu));
            }
        }
        else if(a=="--fish-rod")fishRod=number(val,0,2);
        else if(a=="--fish-attempts")fishAttempts=number(val,0,2048);
        else if(a=="--static-species")staticSpecies=number(val,1,411);
        else if(a=="--static-horizon")staticHorizon=number(val,257,65536);
        else if(a=="--wild-horizon")wildOptions.horizon=number(val,1024,wild49::maxWildHorizon);
        else if(a=="--wild-shiny-only")wildOptions.shinyOnly=number(val,0,1)!=0;
        else if(a=="--target-shiny-only"){huntProfile.shinyOnly=number(val,0,1)!=0;customProfile=true;}
        else if(a=="--wild-attempts")wildOptions.attemptLimit=number(val,2,wild49::maxWildAttempts);
        else if(a=="--wild-replay-delay")wildOptions.replayDelay=number(val,0,wild49::maxWildHorizon);
        else if(a=="--wild-start-delay")wildOptions.startDelay=number(val,0,wild49::maxWildHorizon);
        else if(a=="--wild-species")wildOptions.species=number(val,0,411);
        else if(a=="--wild-nature")wildOptions.profile.nature=number(val,0,25);
        else if(a=="--wild-min-total")wildOptions.minimumTotal=number(val,0,186);
        else if(a=="--wild-gender")wildOptions.gender=number(val,0,3);
        else if(a=="--wild-gender-ratio")wildOptions.genderRatio=number(val,0,255);
        else if(a=="--wild-ability-slot")wildOptions.abilitySlot=number(val,0,2);
        else if(a=="--target-min-total"){huntProfile.minimumTotal=number(val,0,186);customProfile=true;}
        else if(a=="--wild-min-ivs"||a=="--wild-max-ivs"){
            auto& arr=a=="--wild-min-ivs"?wildOptions.profile.minimum:wildOptions.profile.maximum;
            std::istringstream in(val);std::string part;
            for(auto& v:arr){require(bool(std::getline(in,part,',')),"supply six comma-separated wild IVs");v=number(part,0,31);}
            require(in.eof()&&!val.empty()&&val.back()!=',',"supply exactly six wild IVs");
        }
        else if(a=="--target-nature"){huntProfile.nature=number(val,0,25);customProfile=true;}
        else if(a=="--target-species"){huntProfile.species=number(val,0,7);require(starter42::valid_starter_target(huntProfile.species),"Invalid starter species");customProfile=true;}
        else if(a=="--target-horizon"){huntProfile.horizon=number(val,257,starter42::maxStarterHorizon);customProfile=true;}
        else if(a=="--target-min-ivs"||a=="--target-max-ivs"){
            auto& arr=a=="--target-min-ivs"?huntProfile.minimum:huntProfile.maximum;
            std::istringstream in(val);std::string part;
            for(auto& v:arr){require(bool(std::getline(in,part,',')),"supply six comma-separated IVs");v=number(part,0,31);}
            require(in.eof()&&!val.empty()&&val.back()!=',',"supply exactly six IVs");customProfile=true;
        }
        else if(a=="--capture-replay")replayOutput=std::filesystem::path(val);
        else if(a=="--verify-handoff")handoffInput=std::filesystem::path(val);
        else if(a=="--handoff-result")handoffResult=std::filesystem::path(val);
        else if(a=="--video"){require(val=="all"||val=="full"||val=="skip"||val=="headless","invalid video mode");video=val;}
        else if(a=="--frames")frames=number(val,120,60000);
        else if(a=="--max-workers")maxWorkers=number(val,1,32);
        else if(a=="--trials")trials=number(val,1,5);
        else throw std::runtime_error("unknown argument: "+a);
    }
    if(starterLimitsCheck){
        require(huntProfile.horizon>=257u&&huntProfile.horizon<=starter42::maxStarterHorizon,"starter horizon out of range");
        std::cout<<"STARTER_LIMITS_CHECK horizon="<<huntProfile.horizon<<" status=PASS"<<std::endl;
        return 0;
    }
    if(wildLimitsCheck){
        wild49::check_limits(wildOptions);
        std::cout<<"WILD_LIMITS_CHECK attempts="<<wildOptions.attemptLimit<<" horizon="<<wildOptions.horizon<<" shiny_required="<<wildOptions.shinyOnly<<" status=PASS"<<std::endl;
        return 0;
    }
    require(targetOutput.empty()||((starterProbe||wildProbe)&&!wildOptions.benchmarkOnly),"target export requires starter or wild hunt, not benchmark");
    if(!targetOutput.empty())require(!std::filesystem::exists(targetOutput),"target export directory already exists; choose a new directory");
    wildOptions.outputDir=targetOutput;
    require(!wildOptions.directRng||(wildProbe&&wildOptions.shinyOnly&&!targetOutput.empty()&&!wildOptions.benchmarkOnly&&wildOptions.replayDelay==0xffffffffu),"direct wild requires shiny wild and fresh target output");
    require(wildOptions.excludedPids.empty()||(wildProbe&&wildOptions.directRng),"PID exclusions require direct wild search");
    require(!customProfile||starterProbe,"target options require --starter-probe");
    require(!huntProfile.direct||(starterProbe&&huntProfile.shinyOnly&&!targetOutput.empty()),"direct mode requires shiny starter and output directory");
    for(unsigned i=0;i<6u;++i)require(huntProfile.minimum[i]<=huntProfile.maximum[i],"IV minimum exceeds maximum");
    require(!wildProbe||(!starterProbe&&!self&&!traceOnly&&replayOutput.empty()&&handoffInput.empty()),"choose standalone wild probe");
    require(!staticProbe||(!wildProbe&&!starterProbe&&!self&&!traceOnly&&replayOutput.empty()&&handoffInput.empty()),"choose standalone static probe");
    require(!fishProbe||(!staticProbe&&!wildProbe&&!starterProbe&&!self&&!traceOnly&&replayOutput.empty()&&handoffInput.empty()),"choose standalone fishing probe");
    require(biosPath.empty()||((starterProbe||wildProbe||staticProbe||fishProbe)&&handoffInput.empty()),"--bios is currently for standalone encounter probes only");
    if(!handoffInput.empty()){
        require(!handoffResult.empty()&&path.empty()&&statePath.empty()&&replayOutput.empty()&&!traceOnly,"invalid handoff arguments");
        mLogger logger{};logger.log=quiet;mLogSetDefaultLogger(&logger);
        int result=verify_handoff(handoffInput,handoffResult,self);
        if(!result&&hybridChain)result=verify_chain(handoffInput,std::filesystem::absolute(argv[0]).parent_path()/"thumb_compute.hlsl",self,chainCpu,chainWarp);
        mLogSetDefaultLogger(nullptr);return result;
    }
    require(self!=(!path.empty()),"specify either --rom PATH or --self-test");
    require(!self||statePath.empty(),"self test uses its own state");
    if(self){frames=8;warmup=2;trials=1;maxWorkers=2;video="all";}
    std::vector<uint8_t> rom;
    if(self)rom=fixture();
    else {
        auto size=std::filesystem::file_size(path);
        require(size>=192&&size<=32u*1024u*1024u,"ROM size must be 192 bytes to 32 MiB");
        std::ifstream file(path,std::ios::binary);
        require(bool(file),"cannot open local ROM read-only");
        rom.resize((size_t)size);
        require(bool(file.read(reinterpret_cast<char*>(rom.data()),rom.size())),"ROM read failed");
    }
    mLogger logger{};logger.log=quiet;mLogSetDefaultLogger(&logger);
    std::vector<uint8_t> state,bios;
    if(!biosPath.empty()){
        require(std::filesystem::file_size(biosPath)==16384u,"GBA BIOS must be exactly 16384 bytes");
        std::ifstream f(biosPath,std::ios::binary);require(bool(f),"cannot open BIOS read-only");
        bios.resize(16384u);require(bool(f.read(reinterpret_cast<char*>(bios.data()),bios.size())),"BIOS read failed");
    }
    if(!statePath.empty()){
        auto size=std::filesystem::file_size(statePath);
        require(size==0x61000u,"select an uncompressed native mGBA raw GBA state (397312 bytes), not a battery save or PNG state");
        std::ifstream f(statePath,std::ios::binary);
        require(bool(f),"cannot open state read-only");
        state.resize((size_t)size);
        require(bool(f.read(reinterpret_cast<char*>(state.data()),state.size())),"state read failed");
        // Fail once before creating many workers.
        Instance validated(rom,-1,state,bios,starterProbe||wildProbe||staticProbe||fishProbe);
    }
    if(fishProbe){int result=fish57::probe(rom,state,bios,fishRod,fishAttempts);mLogSetDefaultLogger(nullptr);return result;}
    if(staticProbe){int result=static56::probe(rom,state,bios,staticSpecies,staticHorizon);mLogSetDefaultLogger(nullptr);return result;}
    if(wildProbe){int result=wild49::probe(rom,state,bios,wildAxis,wildOptions);mLogSetDefaultLogger(nullptr);return result;}
    if(starterProbe){
        require(!self&&!traceOnly&&replayOutput.empty(),"choose standalone starter probe");
        int result=starter42::probe(rom,state,bios,huntProfile,targetOutput);mLogSetDefaultLogger(nullptr);return result;
    }
    if(!replayOutput.empty()){
        require(!traceOnly,"choose trace or replay capture");
        if(std::filesystem::exists(replayOutput)){
            require(path.empty()||!std::filesystem::equivalent(replayOutput,path),"replay output equals ROM");
            require(statePath.empty()||!std::filesystem::equivalent(replayOutput,statePath),"replay output equals state");
        }
        capture_replay(rom,state,replayOutput,self);mLogSetDefaultLogger(nullptr);return 0;
    }
    if(self){
        Instance original(rom,-1);
        for(int i=0;i<4;++i)original.frame();
        uint32_t marker=original.core->rawRead32(original.core,0x02000000,0);
        require(marker!=0,"fixture state marker missing");
        state.resize(original.core->stateSize(original.core));
        require(original.core->saveState(original.core,state.data()),"fixture state save failed");
        Instance restored(rom,-1,state);
        require(restored.core->rawRead32(restored.core,0x02000000,0)==marker,"fixture state RAM restore mismatch");
        auto bad=state;bad[8]^=1;
        bool rejected=false;
        try{Instance wrong(rom,-1,bad);}catch(const std::exception&){rejected=true;}
        require(rejected,"mismatched ROM CRC was not rejected");
        std::cout<<"PASS: raw state roundtrip and ROM CRC rejection\n";
    }
    if(self)profile_trace(rom,state,true);
    if(traceOnly){
        bool ok=profile_trace(rom,state,self);
        mLogSetDefaultLogger(nullptr);
        return ok?0:2;
    }
    unsigned logical=std::max(1u,std::thread::hardware_concurrency());
    if(!self)maxWorkers=std::min(maxWorkers,logical);
    std::vector<unsigned> counts;
    for(unsigned i:{1u,2u,4u,8u,12u,16u,20u,24u,28u,32u})
        if(i<=maxWorkers)counts.push_back(i);
    if(counts.back()!=maxWorkers)counts.push_back(maxWorkers);
    std::cout<<"PugN 3.0 B2 sustained native mGBA 0.10.5 frame baseline\n"
             <<"CPU logical threads: "<<logical<<"; ROM size: "<<rom.size()<<" bytes\n"
             <<"Scope: real emulated frames from "<<(state.empty()?"fresh boot":"private raw-state snapshot")
             <<", no input, no save writes, no GPU emulation or hunt speed.\n"
             <<"Private in-memory ROM per core; skip BIOS, mute/audio drain, idle optimization detect.\n"
             <<"Frames per worker: "<<frames<<"; warmup: "<<warmup<<"; trials: "<<trials<<"\n"
             <<"Timing excludes ROM load, reset and warmup; includes synchronized dispatch/join.\n";
    for(int mode:{0,7,-1}){
        if(video!="all"&&((mode==0&&video!="full")||(mode==7&&video!="skip")||(mode==-1&&video!="headless")))continue;
        const char* label=mode==0?"software-rendered":mode==7?"frameskip-7":"headless";
        double base=0;
        for(unsigned n:counts){
            std::vector<Sample> samples;
            std::cout<<"Testing "<<label<<", "<<n<<" worker(s)..."<<std::endl;
            for(unsigned t=0;t<trials;++t)samples.push_back(run(rom,state,n,frames,warmup,mode,self));
            std::sort(samples.begin(),samples.end(),[](const Sample& a,const Sample& b){return a.wall<b.wall;});
            auto s=samples[samples.size()/2];
            double aggregate=double(n)*frames/s.wall;
            if(n==1)base=aggregate;
            std::cout<<std::fixed<<std::setprecision(2)
                <<"RESULT "<<label<<" workers="<<n<<" total_fps="<<aggregate
                <<" fps_per_worker="<<aggregate/n<<" scaling="<<aggregate/base
                <<"x min_worker_fps="<<s.minFps<<" max_worker_fps="<<s.maxFps
                <<" wall_s="<<s.wall<<" verified_frames="<<n*frames
                <<" trial_min_fps="<<double(n)*frames/samples.back().wall
                <<" trial_max_fps="<<double(n)*frames/samples.front().wall<<std::endl;
        }
    }
    std::cout<<"PASS: all native frame counts matched"<<(self?"; original RAM-writing ROM executed":"")<<". No encounters measured.\n";
    mLogSetDefaultLogger(nullptr);
    return 0;
} catch(const std::exception& e){std::cerr<<"FAILED: "<<e.what()<<"\n";return 1;}
