#include "thumb_cpu.hpp"
#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
#endif

using Clock=std::chrono::steady_clock;
static double seconds(Clock::time_point start) {
    return std::chrono::duration<double>(Clock::now()-start).count();
}
static void require(bool b,const char* message) { if(!b) throw std::runtime_error(message); }
static void vectors() {
    State s{}; s.r[0]=0x7fffffff; step(s,0x3001);
    require(s.r[0]==0x80000000u && s.flags==9,"ADD signed overflow");
    s={}; s.r[0]=0xffffffff; step(s,0x3001);
    require(s.r[0]==0 && s.flags==6,"ADD carry");
    s={}; step(s,0x3801); require(s.r[0]==0xffffffffu && s.flags==8,"SUB borrow");
    s={}; s.r[0]=0x80000000u; step(s,0x3801);
    require(s.r[0]==0x7fffffffu && s.flags==3,"SUB signed overflow");
    s={}; s.r[1]=0x80000000u; s.flags=1; step(s,0x0808);
    require(s.r[0]==0 && s.flags==7,"LSR zero means 32");
    s={}; s.r[1]=0x80000000u; s.flags=1; step(s,0x1008);
    require(s.r[0]==0xffffffffu && s.flags==11,"ASR zero means 32");
    s={}; s.r[1]=0; s.flags=3; step(s,0x0008);
    require(s.r[0]==0 && s.flags==7,"LSL zero preserves carry");
    s={}; s.r[0]=7; step(s,0x2807); require(s.r[0]==7 && s.flags==6,"CMP no write");
    auto before=s; step(s,0xe000); require(s.fault==0xe001 && s.steps==before.steps,"unsupported stops");
    auto stopped=s; step(s,0x2000); require(identical(s,stopped),"fault is sticky");
}
static std::vector<State> cpu_run(const std::vector<State>& in,const std::vector<uint>& program,unsigned workers) {
    auto out=in;
    workers=std::max(1u,std::min(workers,(unsigned)in.size()));
    auto work=[&](size_t first,size_t last) {
        for(size_t i=first;i<last;++i)
            for(uint op:program) { step(out[i],op); if(out[i].fault)break; }
    };
    if(workers==1)work(0,in.size());
    else {
        std::vector<std::thread> threads;
        for(unsigned i=0;i<workers;++i)threads.emplace_back(work,in.size()*i/workers,in.size()*(i+1)/workers);
        for(auto& t:threads)t.join();
    }
    return out;
}
static void compare(const std::vector<State>& a,const std::vector<State>& b) {
    require(a.size()==b.size(),"result length mismatch");
    for(size_t i=0;i<a.size();++i)
        if(!identical(a[i],b[i]))throw std::runtime_error("state mismatch at lane "+std::to_string(i));
}
static void report(const char* label,double elapsed,size_t lanes,size_t ops) {
    std::cout<<label<<": "<<elapsed<<" s, "<<(double(lanes)*ops/std::max(elapsed,1e-9))/1e6
             <<" million synthetic Thumb instructions/s\n";
}
#ifdef _WIN32
static void check(HRESULT hr,const char* message) {
    if(FAILED(hr))throw std::runtime_error(std::string(message)+" HRESULT "+std::to_string((unsigned long)hr));
}
class DirectCompute {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<ID3D11ComputeShader> shader;
public:
    explicit DirectCompute(const std::filesystem::path& source,bool warp,int adapterIndex) {
        ComPtr<IDXGIAdapter1> adapter;
        if(!warp) {
            ComPtr<IDXGIFactory1> factory;
            check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"DXGI factory");
            SIZE_T best=0;
            for(UINT i=0;;++i) {
                ComPtr<IDXGIAdapter1> candidate;
                HRESULT hr=factory->EnumAdapters1(i,&candidate);
                if(hr==DXGI_ERROR_NOT_FOUND)break;
                check(hr,"Enumerate adapter");
                DXGI_ADAPTER_DESC1 d{}; check(candidate->GetDesc1(&d),"Adapter description");
                if(d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)continue;
                std::wcout<<L"Adapter "<<i<<L": "<<d.Description<<L" ("<<(d.DedicatedVideoMemory/(1024*1024))<<L" MiB dedicated)\n";
                if(adapterIndex>=0 ? (int)i==adapterIndex : (!adapter || d.DedicatedVideoMemory>best)) {
                    adapter=candidate;best=d.DedicatedVideoMemory;
                }
            }
            require(bool(adapter),"No requested hardware D3D11 adapter");
            DXGI_ADAPTER_DESC1 d{}; check(adapter->GetDesc1(&d),"Selected adapter description");
            std::wcout<<L"Selected hardware adapter: "<<d.Description<<L"\n";
        } else std::cout<<"WARP software validation only (NOT GPU performance)\n";
        D3D_FEATURE_LEVEL requested=D3D_FEATURE_LEVEL_11_0,actual{};
        check(D3D11CreateDevice(adapter.Get(),warp?D3D_DRIVER_TYPE_WARP:D3D_DRIVER_TYPE_UNKNOWN,
              nullptr,0,&requested,1,D3D11_SDK_VERSION,&device,&actual,&context),"Create compute device");
        ComPtr<ID3DBlob> code,errors;
        auto hr=D3DCompileFromFile(source.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
                 "main","cs_5_0",D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile compute shader");
        check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),"Create compute shader");
    }
    std::vector<State> run(const std::vector<State>& in,const std::vector<uint>& program) {
        auto buffer=[&](UINT bytes,UINT stride,UINT bind,const void* data) {
            D3D11_BUFFER_DESC d{};d.ByteWidth=bytes;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=bind;
            d.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;d.StructureByteStride=stride;
            D3D11_SUBRESOURCE_DATA initial{};initial.pSysMem=data;
            ComPtr<ID3D11Buffer> b;
            check(device->CreateBuffer(&d,data?&initial:nullptr,&b),"Create structured buffer");return b;
        };
        auto src=buffer((UINT)(in.size()*sizeof(State)),sizeof(State),D3D11_BIND_SHADER_RESOURCE,in.data());
        auto code=buffer((UINT)(program.size()*sizeof(uint)),sizeof(uint),D3D11_BIND_SHADER_RESOURCE,program.data());
        auto dst=buffer((UINT)(in.size()*sizeof(State)),sizeof(State),D3D11_BIND_UNORDERED_ACCESS,nullptr);
        auto srv=[&](ID3D11Buffer* b,UINT count) {
            D3D11_SHADER_RESOURCE_VIEW_DESC d{};d.Format=DXGI_FORMAT_UNKNOWN;
            d.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;d.Buffer.NumElements=count;
            ComPtr<ID3D11ShaderResourceView> v;check(device->CreateShaderResourceView(b,&d,&v),"Create SRV");return v;
        };
        auto inView=srv(src.Get(),(UINT)in.size());auto codeView=srv(code.Get(),(UINT)program.size());
        D3D11_UNORDERED_ACCESS_VIEW_DESC ud{};ud.Format=DXGI_FORMAT_UNKNOWN;ud.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;
        ud.Buffer.NumElements=(UINT)in.size();
        ComPtr<ID3D11UnorderedAccessView> outView;
        check(device->CreateUnorderedAccessView(dst.Get(),&ud,&outView),"Create UAV");
        uint params[4]={(uint)in.size(),(uint)program.size(),0,0};
        D3D11_BUFFER_DESC cd{};cd.ByteWidth=sizeof(params);cd.Usage=D3D11_USAGE_DEFAULT;cd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        D3D11_SUBRESOURCE_DATA pd{};pd.pSysMem=params;
        ComPtr<ID3D11Buffer> constants;check(device->CreateBuffer(&cd,&pd,&constants),"Create parameters");
        ID3D11ShaderResourceView* views[]={inView.Get(),codeView.Get()};
        ID3D11UnorderedAccessView* outputs[]={outView.Get()};
        ID3D11Buffer* cb[]={constants.Get()};
        context->CSSetShader(shader.Get(),nullptr,0);
        context->CSSetShaderResources(0,2,views);
        context->CSSetUnorderedAccessViews(0,1,outputs,nullptr);
        context->CSSetConstantBuffers(0,1,cb);
        context->Dispatch(((UINT)in.size()+127)/128,1,1);
        ID3D11ShaderResourceView* emptyViews[2]={};ID3D11UnorderedAccessView* emptyOut[1]={};
        context->CSSetShaderResources(0,2,emptyViews);context->CSSetUnorderedAccessViews(0,1,emptyOut,nullptr);
        context->CSSetShader(nullptr,nullptr,0);
        D3D11_BUFFER_DESC sd{};sd.ByteWidth=(UINT)(in.size()*sizeof(State));sd.Usage=D3D11_USAGE_STAGING;
        sd.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Buffer> staging;check(device->CreateBuffer(&sd,nullptr,&staging),"Create readback buffer");
        context->CopyResource(staging.Get(),dst.Get());
        std::vector<State> result(in.size());
        D3D11_MAPPED_SUBRESOURCE mapped{};check(context->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"GPU readback");
        std::memcpy(result.data(),mapped.pData,result.size()*sizeof(State));context->Unmap(staging.Get(),0);
        check(device->GetDeviceRemovedReason(),"Compute device removed");return result;
    }
};
#endif
int main(int argc,char** argv) try {
    size_t lanes=65536,length=512;bool cpuOnly=false,warp=false;int adapter=-1;
    std::filesystem::path shader=std::filesystem::absolute(argv[0]).parent_path()/"thumb_compute.hlsl";
    for(int i=1;i<argc;++i) {
        std::string arg=argv[i];
        auto value=[&]() { if(++i>=argc)throw std::runtime_error("Missing value for "+arg);return std::string(argv[i]); };
        if(arg=="--cpu-only")cpuOnly=true;
        else if(arg=="--warp")warp=true;
        else if(arg=="--lanes")lanes=std::stoull(value());
        else if(arg=="--steps")length=std::stoull(value());
        else if(arg=="--adapter")adapter=std::stoi(value());
        else if(arg=="--shader")shader=value();
        else throw std::runtime_error("Unknown argument: "+arg);
    }
    require(lanes>=1 && lanes<=262144 && length>=1 && length<=2048 && lanes*length<=134217728,"Benchmark work limit exceeded");
    require(!(warp&&cpuOnly),"Choose one backend");
    vectors();
    std::mt19937 rng(0x50334742);
    std::vector<State> input(lanes);
    for(auto& s:input) { for(auto& r:s.r)r=rng();s.flags=rng()&15; }
    std::vector<uint> encodings;
    for(uint op=0;op<65536;++op)if(supported(op))encodings.push_back(op);
    std::vector<uint> program(length);
    for(auto& op:program)op=encodings[rng()%encodings.size()];
    auto start=Clock::now();auto reference=cpu_run(input,program,1);report("Native CPU (one thread)",seconds(start),lanes,length);
    unsigned threads=std::min(64u,std::max(1u,std::thread::hardware_concurrency()));
    start=Clock::now();auto parallel=cpu_run(input,program,threads);
    double parallelSeconds=seconds(start);report("Native CPU (parallel)",parallelSeconds,lanes,length);compare(reference,parallel);
    for(const auto& s:reference)require(s.fault==0&&s.steps==length,"incomplete CPU result");
    std::cout<<"CPU verification: "<<lanes<<" identical independent states\n";
    if(!cpuOnly) {
#ifdef _WIN32
        DirectCompute gpu(shader,warp,adapter);
        // Exercise every supported encoding in isolated blocks, including flag edges.
        std::vector<State> probeStates(257);
        for(auto& s:probeStates){ for(auto& r:s.r)r=rng();s.flags=rng()&15; }
        std::vector<uint> faults={0x2001,0xe000,0x2000};
        compare(cpu_run(probeStates,faults,1),gpu.run(probeStates,faults));
        for(size_t offset=0;offset<encodings.size();offset+=512) {
            std::vector<uint> ops(encodings.begin()+offset,encodings.begin()+std::min(encodings.size(),offset+512));
            compare(cpu_run(probeStates,ops,1),gpu.run(probeStates,ops));
        }
        // Warmup and shader compilation excluded, but buffer allocation, upload,
        // dispatch and readback included in reported end-to-end duration.
        double best=1e99;
        for(int trial=0;trial<3;++trial) {
            start=Clock::now();auto actual=gpu.run(input,program);double elapsed=seconds(start);
            compare(reference,actual);best=std::min(best,elapsed);
        }
        report(warp?"WARP software (best of 3)":"Hardware GPU (best of 3)",best,lanes,length);
        std::cout<<"Compute verification: every register, flag, step count and fault matched.\n";
        if(!warp)std::cout<<"Synthetic CPU-parallel/GPU ratio: "<<parallelSeconds/best<<"x (not game or hunt speed)\n";
#else
        throw std::runtime_error("DirectCompute requires Windows; rerun with --cpu-only");
#endif
    }
    std::cout<<"PASS: isolated Thumb ALU prototype; no GBA frames or encounters executed.\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<"FAILED: "<<e.what()<<"\n";return 1; }
