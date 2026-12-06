#pragma once
#include "thumb_cpu.hpp"
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>
namespace replay22 {
constexpr uint stride=74240u,maxRecords=64u,maxRom=32u*1024u*1024u,biosBytes=16384u,magic=0x38325250u,stateBytes=0x61000u;
struct Record {uint frame=0,budget=0,biosSteps=0,nativeCycles=0,seq16=2,ns16=4,prefetch=0,initialLast=0,expectedLast=0,deadline=0,handoffDeadline=0;ExtendedState initial{},expected{};std::vector<uint> before,after;std::vector<uint8_t> checkpoint;};
struct Packet {std::vector<uint8_t> rom,bios;std::vector<Record> records;};
inline void check(bool b,const char* what){if(!b)throw std::runtime_error(what);}
inline bool valid_budget(uint n){return n==8u||n==32u||n==128u||n==256u;}
inline void put(std::ostream& f,const void* p,size_t n){check(bool(f.write(static_cast<const char*>(p),n)),"replay write failed");}
inline void get(std::istream& f,void* p,size_t n){check(bool(f.read(static_cast<char*>(p),n)),"truncated replay packet");}
inline void write(const std::filesystem::path& path,const Packet& p){
    check(p.rom.size()>=192u&&p.rom.size()<=maxRom&&p.rom.size()%4u==0u&&p.bios.size()==biosBytes&&!p.records.empty()&&p.records.size()<=maxRecords,"invalid replay dimensions");
    std::ofstream f(path,std::ios::binary|std::ios::trunc);check(bool(f),"cannot write local replay packet");
    uint h[]={magic,(uint)p.rom.size(),(uint)p.records.size()};put(f,h,sizeof(h));put(f,p.rom.data(),p.rom.size());put(f,p.bios.data(),p.bios.size());
    const std::vector<uint8_t> emptyState(stateBytes,0u);
    for(const auto& r:p.records){
        check(valid_budget(r.budget)&&r.biosSteps<=r.budget&&r.nativeCycles<=128u*r.budget&&r.before.size()==stride&&r.after.size()==stride,"invalid replay record");
        uint m[]={r.frame,r.budget,r.biosSteps,r.nativeCycles,r.seq16,r.ns16,r.prefetch,r.initialLast,r.expectedLast,r.deadline,r.handoffDeadline};put(f,m,sizeof(m));put(f,&r.initial,sizeof(r.initial));put(f,&r.expected,sizeof(r.expected));
        put(f,r.before.data(),stride*sizeof(uint));put(f,r.after.data(),stride*sizeof(uint));
        check(!r.handoffDeadline||(r.nativeCycles>0u&&r.nativeCycles<r.handoffDeadline&&r.checkpoint.size()==stateBytes),"invalid handoff checkpoint");
        put(f,r.handoffDeadline?r.checkpoint.data():emptyState.data(),stateBytes);
    }
    f.flush();check(bool(f),"replay flush failed");
}
inline Packet read(const std::filesystem::path& path){
    std::ifstream f(path,std::ios::binary);check(bool(f),"cannot open local replay packet");
    uint h[3]{};get(f,h,sizeof(h));
    check(h[0]==magic&&h[1]>=192u&&h[1]<=maxRom&&h[1]%4u==0u&&h[2]>0u&&h[2]<=maxRecords,"invalid replay header");
    auto size=uint64_t(sizeof(h))+h[1]+biosBytes+uint64_t(h[2])*(44u+2u*sizeof(ExtendedState)+2u*stride*sizeof(uint)+stateBytes);
    check(std::filesystem::file_size(path)==size,"replay size mismatch");
    Packet p;p.rom.resize(h[1]);get(f,p.rom.data(),p.rom.size());p.bios.resize(biosBytes);get(f,p.bios.data(),p.bios.size());p.records.resize(h[2]);
    for(auto& r:p.records){
        uint m[11];get(f,m,sizeof(m));r.frame=m[0];r.budget=m[1];r.biosSteps=m[2];r.nativeCycles=m[3];
        r.seq16=m[4];r.ns16=m[5];r.prefetch=m[6];r.initialLast=m[7];r.expectedLast=m[8];r.deadline=m[9];r.handoffDeadline=m[10];
        check(!r.handoffDeadline||(r.handoffDeadline<=1048576u&&r.nativeCycles>0u&&r.nativeCycles<r.handoffDeadline),"invalid handoff deadline");
        check(replay26_config(r.seq16,r.ns16,r.prefetch),"invalid replay wait configuration");check(valid_budget(r.budget)&&r.biosSteps<=r.budget&&r.nativeCycles<=128u*r.budget,"invalid budget");
        get(f,&r.initial,sizeof(r.initial));get(f,&r.expected,sizeof(r.expected));
        check(r.initial.low.steps==0u&&r.initial.low.fault==0u&&r.initial.padding<=1u&&r.expected.low.steps>0u&&(r.deadline?(r.deadline<=1048576u&&r.nativeCycles>0u&&r.nativeCycles<r.deadline&&r.expected.low.steps<r.budget):r.expected.low.steps==r.budget)&&r.biosSteps<=r.expected.low.steps&&r.expected.low.fault==0u&&r.expected.padding<=1u,"invalid replay state");
        check(mapped_code_target(mapped_half_address(r.initial.low.reserved),r.initial.padding?4u:2u,h[1]|0x40000000u)&&mapped_code_target(mapped_half_address(r.expected.low.reserved),r.expected.padding?4u:2u,h[1]|0x40000000u),"invalid replay PC");
        r.before.resize(stride);r.after.resize(stride);get(f,r.before.data(),stride*sizeof(uint));get(f,r.after.data(),stride*sizeof(uint));
        r.checkpoint.resize(stateBytes);get(f,r.checkpoint.data(),stateBytes);
        if(!r.handoffDeadline)r.checkpoint.clear();
    }
    return p;
}
}
