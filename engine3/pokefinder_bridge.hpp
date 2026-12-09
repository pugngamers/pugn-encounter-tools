#pragma once
#include <cstdint>
#include <vector>
// Recover Method 1 origins immediately before the first PID RNG call.
namespace pfbridge {
std::vector<std::uint32_t> origins(std::uint32_t packedIV);
std::uint32_t advance(std::uint32_t seed,std::uint32_t count);
std::uint32_t distance(std::uint32_t start,std::uint32_t target);
}
