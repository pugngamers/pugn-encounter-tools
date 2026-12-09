#include "pokefinder_bridge.hpp"
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <vector>
using U=std::uint32_t;
static U next(U x){return x*0x41c64e6du+0x6073u;}
static U prev(U x){return (x-0x6073u)*0xeeb9eb65u;}
static U iv(U seed){U a=next(next(next(seed))),b=next(a);return ((a>>16)&32767u)|(((b>>16)&32767u)<<15);}
static std::vector<U> brute(U packed){
    std::vector<U> r;for(U top=0;top<2;++top)for(U lo=0;lo<65536;++lo){
        U s=(((packed&32767u)|(top<<15))<<16)|lo;
        if(((next(s)>>16)&32767u)==(packed>>15))r.push_back(prev(prev(prev(s))));
    }
    std::sort(r.begin(),r.end());return r;
}
int main(){
    U seed=0x12345678u;
    for(unsigned i=0;i<256;++i){
        seed=next(seed);U packed=iv(seed);
        auto got=pfbridge::origins(packed);
        if(got!=brute(packed)||!std::binary_search(got.begin(),got.end(),seed)){std::cerr<<"reverse IV parity failed\n";return 1;}
        for(U d:{0u,1u,257u,666999374u,0xffffffffu}){
            U target=pfbridge::advance(seed,d);
            if(pfbridge::distance(seed,target)!=d){std::cerr<<"distance parity failed\n";return 2;}
        }
        if(pfbridge::advance(seed,1)!=next(seed)){return 3;}
    }
    for(U packed:{0u,0x3fffffffu,0x12345678u})if(pfbridge::origins(packed)!=brute(packed))return 4;
    std::cout<<"POKEFINDER_PARITY status=PASS spreads=259 (synthetic)\n";
}
