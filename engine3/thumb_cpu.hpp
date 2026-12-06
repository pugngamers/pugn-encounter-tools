#pragma once
#include <cstdint>
#include <cstring>
using uint = std::uint32_t;
#define FN inline
#define INOUT
#define REF &
#include "thumb_kernel.inc"
#undef FN
#undef INOUT
#undef REF
static_assert(sizeof(State)==48,"CPU/GPU state ABI");
static_assert(sizeof(ExtendedState)==80,"extended CPU/GPU state ABI");
inline bool identical(const State& a,const State& b) {
    return std::memcmp(&a,&b,sizeof(State))==0;
}

inline bool identical(const ExtendedState& a,const ExtendedState& b) {
    return std::memcmp(&a,&b,sizeof(ExtendedState))==0;
}
