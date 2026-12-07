#pragma once
#include "thumb_cpu.hpp"
#include <filesystem>
#include <memory>
#include <vector>
class HybridBackend {
public:
    virtual ~HybridBackend()=default;
    virtual std::vector<ExtendedState> execute(const std::vector<ExtendedState>& in,
        const std::vector<uint>& code,uint budget,std::vector<uint>& ram)=0;
};
std::unique_ptr<HybridBackend> make_hybrid_backend(const std::filesystem::path& shader,bool cpuOnly,bool warp,int adapter);
