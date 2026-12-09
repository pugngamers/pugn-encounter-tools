// PugN adapter for unmodified PokéFinder GPL-3.0-or-later RNG sources.
#include "pokefinder_bridge.hpp"
#include <Core/Enum/Method.hpp>
#include <Core/RNG/LCRNG.hpp>
#include <Core/RNG/LCRNGReverse.hpp>
#include <algorithm>
namespace pfbridge {
std::vector<std::uint32_t> origins(std::uint32_t iv) {
    const auto v=[iv](unsigned shift){return static_cast<u8>((iv>>shift)&31u);};
    auto states=LCRNGReverse::recoverPokeRNGIV(v(0),v(5),v(10),v(20),v(25),v(15),Method::Method1);
    std::vector<std::uint32_t> out;
    for(auto state:states){PokeRNGR rng(state);out.push_back(rng.jump(3));}
    std::sort(out.begin(),out.end());out.erase(std::unique(out.begin(),out.end()),out.end());
    return out;
}
std::uint32_t advance(std::uint32_t seed,std::uint32_t count){PokeRNG rng(seed);return rng.jump(count);}
std::uint32_t distance(std::uint32_t start,std::uint32_t target){return PokeRNG::distance(start,target);}
}
