#pragma once
#include "thumb_cpu.hpp"
#include <filesystem>
#include <memory>
#include <vector>
#include <array>
struct ChainUploadTrial {
    uint64_t dispatches=0,warmDispatches=0,ramBytes=0,fullUploads=0,partialUploads=0,ranges=0;
    double seconds=0,warmSeconds=0;
};
struct HybridTransferStats {
    uint64_t codeUploads=0,codeBytes=0,bufferSets=0,dispatches=0,uploadBytes=0,readbackBytes=0,parityChecks=0;
    uint64_t ramBaselineBytes=0,ramUploadBytes=0,fullRamUploads=0,partialRamUploads=0,emptyRamUploads=0,ramUpdateRanges=0;
    std::array<ChainUploadTrial,3> uploadTrials{};
    uint64_t uploadTrialParity=0;
    uint64_t readbackBaselineBytes=0,auditReadbackBytes=0,deltaReadbacks=0,deltaOverflows=0,deltaWords=0,deltaAudits=0;
    double primaryReadbackPathSeconds=0,readbackAuditSeconds=0;
};
class HybridBackend {
public:
    virtual ~HybridBackend()=default;
    virtual void prepare(const std::vector<uint>& code)=0;
    virtual HybridTransferStats stats() const=0;
    virtual void reset_schedule(bool selectiveReadback=false)=0;
    // B38 diagnostic: consecutive bounded chunks with no intermediate host readback.
    virtual std::vector<ExtendedState> execute_resident(const std::vector<ExtendedState>& in,
        const std::vector<uint>& code,uint chunkBudget,uint chunks,std::vector<uint>& ram)=0;
    virtual std::vector<ExtendedState> execute(const std::vector<ExtendedState>& in,
        const std::vector<uint>& code,uint budget,std::vector<uint>& ram)=0;
};
std::unique_ptr<HybridBackend> make_hybrid_backend(const std::filesystem::path& shader,bool cpuOnly,bool warp,int adapter);
