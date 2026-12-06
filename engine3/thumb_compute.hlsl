#define FN
#define INOUT inout
#define REF
#include "thumb_kernel.inc"
StructuredBuffer<State> initial : register(t0);
StructuredBuffer<uint> program : register(t1);
RWStructuredBuffer<State> outputStates : register(u0);
cbuffer Params : register(b0) { uint lanes; uint length; uint unused0; uint unused1; };
[numthreads(128,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (id.x >= lanes) return;
    State s = initial[id.x];
    // Runtime loop; the shared register accessors use constant indices.
    [loop] for (uint i=0; i<length; ++i) {
        step(s,program[i]);
        if (s.fault!=0u) break;
    }
    outputStates[id.x] = s;
}
