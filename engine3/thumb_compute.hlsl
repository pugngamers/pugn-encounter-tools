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
        if(extended_memory_opcode(op)) {
            MemoryAccess a=decode_extended_memory(s,op);
            if(a.valid==0u){s.low.fault=0xfffffffdu;break;}
            uint index=id.x*73728u+a.wordIndex;
            uint value=apply_workram(s.low,a,scratchRam[index]);
            if(a.load==0u)scratchRam[index]=value;
        } else extended_step(s,op,length);
    }
    extendedOutput[id.x]=s;
}
