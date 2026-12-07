#pragma once
#include "thumb_cpu.hpp"
#include <filesystem>
#include <memory>
#include <vector>
struct HybridTransferStats {
    uint64_t codeUploads=0,codeBytes=0,bufferSets=0,dispatches=0,uploadBytes=0,readbackBytes=0,parityChecks=0;
    uint64_t ramBaselineBytes=0,ramUploadBytes=0,fullRamUploads=0,partialRamUploads=0,emptyRamUploads=0,ramUpdateRanges=0;
};
class HybridBackend {
public:
    virtual ~HybridBackend()=default;
    virtual void prepare(const std::vector<uint>& code)=0;
    virtual HybridTransferStats stats() const=0;
    virtual std::vector<ExtendedState> execute(const std::vector<ExtendedState>& in,
        const std::vector<uint>& code,uint budget,std::vector<uint>& ram)=0;
};
std::unique_ptr<HybridBackend> make_hybrid_backend(const std::filesystem::path& shader,bool cpuOnly,bool warp,int adapter);
