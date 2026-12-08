// B39: bounded Gen III LCRNG / shiny PID predicate throughput experiment.
// Not an encounter generator: overlapping two-output windows, no ROM or save.
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <exception>
#include <cstdint>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
#endif
using U=uint32_t;
using Clock=std::chrono::steady_clock;
static constexpr U A=0x41c64e6du,C=0x6073u,Block=256u;
static void require(bool ok,const char* message){if(!ok)throw std::runtime_error(message);}
static U next(U x){return x*A+C;}
static U jump(U x,U n){
    U a=A,c=C;
    while(n){if(n&1u)x=a*x+c;c=c*(a+1u);a=a*a;n>>=1u;}
    return x;
}
static bool shiny(U first,U second,U trainerXor){
    return ((first>>16u)^(second>>16u)^trainerXor)<8u;
}
static std::vector<U> serial(U seed,U count,U tx){
    std::vector<U> hits;U first=next(seed);
    for(U i=0;i<count;++i){U second=next(first);if(shiny(first,second,tx))hits.push_back(i);first=second;}
    return hits;
}
// Persistent workers: thread startup is not charged to every search.
class CpuPool {
    U workers,seed=0,count=0,tx=0,active=0,finished=0;
    uint64_t epoch=0;
    bool stop=false;
    std::mutex mutex;
    std::condition_variable work,done;
    std::vector<std::thread> threads;
    std::vector<std::vector<U>> pieces;
    std::vector<std::exception_ptr> errors;
    void worker(U w){
        uint64_t seen=0;
        std::unique_lock<std::mutex> lock(mutex);
        for(;;){
            work.wait(lock,[&]{return stop||epoch!=seen;});
            if(stop)return;
            seen=epoch;
            if(w>=active)continue;
            U s=seed,n=count,t=tx,k=active;
            lock.unlock();
            try{
                auto& hits=pieces[w];hits.clear();
                U begin=U(uint64_t(n)*w/k),end=U(uint64_t(n)*(w+1u)/k);
                U first=next(jump(s,begin));
                for(U i=begin;i<end;++i){U second=next(first);if(shiny(first,second,t))hits.push_back(i);first=second;}
            }catch(...){errors[w]=std::current_exception();}
            lock.lock();if(++finished==active)done.notify_one();
        }
    }
    void shutdown(){
        {std::lock_guard<std::mutex> lock(mutex);stop=true;}
        work.notify_all();for(auto& t:threads)t.join();
    }
public:
    explicit CpuPool(U n):workers(n),pieces(n),errors(n){
        try{for(U w=0;w<n;++w)threads.emplace_back([this,w]{worker(w);});}
        catch(...){shutdown();throw;}
    }
    ~CpuPool(){shutdown();}
    std::vector<U> run(U s,U n,U t,U k){
        std::unique_lock<std::mutex> lock(mutex);
        seed=s;count=n;tx=t;active=std::max(1u,std::min({workers,n,k}));finished=0;
        std::fill(errors.begin(),errors.end(),std::exception_ptr{});
        ++epoch;work.notify_all();done.wait(lock,[&]{return finished==active;});
        std::vector<U> hits;
        for(U w=0;w<active;++w){if(errors[w])std::rethrow_exception(errors[w]);hits.insert(hits.end(),pieces[w].begin(),pieces[w].end());}
        return hits;
    }
};
// Independent scalar chains expose CPU instruction-level parallelism.
// Preserve sorted offsets and verify against the original sequential stream.
static std::vector<U> interleaved(U seed,U count,U tx){
    constexpr U lanes=8u;
    U first[lanes],begin[lanes],end[lanes];
    std::vector<U> pieces[lanes],out;
    for(U w=0;w<lanes;++w){begin[w]=U(uint64_t(count)*w/lanes);end[w]=U(uint64_t(count)*(w+1u)/lanes);first[w]=next(jump(seed,begin[w]));}
    U common=count/lanes;
    for(U i=0;i<common;++i)for(U w=0;w<lanes;++w){
        U second=next(first[w]);if(shiny(first[w],second,tx))pieces[w].push_back(begin[w]+i);first[w]=second;
    }
    for(U w=0;w<lanes;++w){
        for(U i=begin[w]+common;i<end[w];++i){U second=next(first[w]);if(shiny(first[w],second,tx))pieces[w].push_back(i);first[w]=second;}
        out.insert(out.end(),pieces[w].begin(),pieces[w].end());
    }
    return out;
}
static void selfcheck(){
    require(next(0u)==0x6073u&&next(0x6073u)==0xe97e7b6au,"known LCRNG vector");
    require(shiny(0u,7u<<16u,0u)&&!shiny(0u,8u<<16u,0u),"shiny boundary");
    require(shiny(0xabcd0000u,0x12340000u,0xabcd^0x1234),"trainer XOR vector");
    for(U seed:{0u,1u,0xffffffffu,0x12345678u}){
        U ref=seed;
        for(U i=0;i<=65537u;++i){
            if(i%127u==0u||i==65537u)require(jump(seed,i)==ref,"jump/step parity");
            ref=U(uint64_t(ref)*0x41c64e6dull+0x6073ull);
        }
        require(jump(jump(seed,0xffffffffu),1u)==seed,"full-period jump");
    }
}
#ifdef _WIN32
static void check(HRESULT hr,const char* message){if(FAILED(hr))throw std::runtime_error(std::string(message)+" HRESULT "+std::to_string((unsigned long)hr));}
static const char shaderSource[]=R"hlsl(
cbuffer Params:register(b0){uint seed;uint count;uint tx;uint capacity; uint blockSize; uint pad0; uint pad1; uint pad2;};
RWStructuredBuffer<uint> hits:register(u0);
uint step_rng(uint x){return x*0x41c64e6du+0x6073u;}
uint jump_rng(uint x,uint n){
    uint a=0x41c64e6du,c=0x6073u;
    [loop] while(n!=0u){if((n&1u)!=0u)x=a*x+c;c=c*(a+1u);a=a*a;n>>=1u;}
    return x;
}
[numthreads(128,1,1)]
void main(uint3 id:SV_DispatchThreadID){
    uint start=id.x*blockSize;
    if(start>=count)return;
    uint first=step_rng(jump_rng(seed,start));
    uint end=min(start+blockSize,count);
    [loop] for(uint i=start;i<end;++i){
        uint second=step_rng(first);
        if(((first>>16u)^(second>>16u)^tx)<8u){
            uint slot;InterlockedAdd(hits[0],1u,slot);
            if(slot<capacity)hits[slot+1u]=i;
        }
        first=second;
    }
}
)hlsl";
class Gpu{
    ComPtr<ID3D11Device> dev;ComPtr<ID3D11DeviceContext> ctx;ComPtr<ID3D11ComputeShader> shader;
    ComPtr<ID3D11Buffer> output,staging,params;ComPtr<ID3D11UnorderedAccessView> view;
    U capacity=0;
public:
    explicit Gpu(bool warp){
        ComPtr<IDXGIAdapter1> chosen;
        if(!warp){
            ComPtr<IDXGIFactory1> factory;check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"Create factory");
            SIZE_T best=0;
            for(UINT i=0;;++i){
                ComPtr<IDXGIAdapter1> a;HRESULT hr=factory->EnumAdapters1(i,&a);
                if(hr==DXGI_ERROR_NOT_FOUND)break;check(hr,"Enum adapters");
                DXGI_ADAPTER_DESC1 d{};check(a->GetDesc1(&d),"Adapter desc");
                if(!(d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)&&(!chosen||d.DedicatedVideoMemory>best)){chosen=a;best=d.DedicatedVideoMemory;}
            }
            require(bool(chosen),"No hardware adapter");
            DXGI_ADAPTER_DESC1 d{};check(chosen->GetDesc1(&d),"Selected adapter");
            std::wcout<<L"RNG_ADAPTER "<<d.Description<<std::endl;
        }
        D3D_FEATURE_LEVEL level{},want[]={D3D_FEATURE_LEVEL_11_0};
        check(D3D11CreateDevice(chosen.Get(),warp?D3D_DRIVER_TYPE_WARP:D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,want,1,D3D11_SDK_VERSION,&dev,&level,&ctx),"Create RNG device");
        ComPtr<ID3DBlob> code,errors;
        auto hr=D3DCompile(shaderSource,sizeof(shaderSource)-1,"rng_probe",nullptr,nullptr,"main","cs_5_0",
            D3DCOMPILE_ENABLE_STRICTNESS|D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer())<<"\n";
        check(hr,"Compile RNG shader");
        check(dev->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),"Create RNG shader");
        D3D11_BUFFER_DESC d{};d.ByteWidth=32;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        check(dev->CreateBuffer(&d,nullptr,&params),"Create RNG constants");
    }
    void prepare(U count){
        capacity=std::max(1024u,count/256u);
        output.Reset();staging.Reset();view.Reset();
        D3D11_BUFFER_DESC d{};d.ByteWidth=(capacity+1u)*4u;d.Usage=D3D11_USAGE_DEFAULT;
        d.BindFlags=D3D11_BIND_UNORDERED_ACCESS;d.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;d.StructureByteStride=4;
        check(dev->CreateBuffer(&d,nullptr,&output),"Create RNG output");
        D3D11_UNORDERED_ACCESS_VIEW_DESC u{};u.Format=DXGI_FORMAT_UNKNOWN;u.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;u.Buffer.NumElements=capacity+1u;
        check(dev->CreateUnorderedAccessView(output.Get(),&u,&view),"Create RNG UAV");
        d.Usage=D3D11_USAGE_STAGING;d.BindFlags=0;d.MiscFlags=0;d.StructureByteStride=0;d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        check(dev->CreateBuffer(&d,nullptr,&staging),"Create RNG staging");
    }
    std::vector<U> run(U seed,U count,U tx,U blockSize){
        require(blockSize>=32u&&blockSize<=256u,"bad GPU block size");
        U values[]={seed,count,tx,capacity,blockSize,0u,0u,0u};const UINT zero[4]={};
        ctx->UpdateSubresource(params.Get(),0,nullptr,values,0,0);
        ctx->ClearUnorderedAccessViewUint(view.Get(),zero);
        ID3D11Buffer* cb[]={params.Get()};ID3D11UnorderedAccessView* uv[]={view.Get()};
        ctx->CSSetShader(shader.Get(),nullptr,0);ctx->CSSetConstantBuffers(0,1,cb);ctx->CSSetUnorderedAccessViews(0,1,uv,nullptr);
        U groupSize=128u*blockSize;
        ctx->Dispatch((count+groupSize-1u)/groupSize,1,1);
        ID3D11UnorderedAccessView* empty[]={nullptr};ctx->CSSetUnorderedAccessViews(0,1,empty,nullptr);
        ctx->CSSetShader(nullptr,nullptr,0);ctx->CopyResource(staging.Get(),output.Get());
        D3D11_MAPPED_SUBRESOURCE m{};check(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&m),"Read RNG results");
        const U* p=static_cast<const U*>(m.pData);U n=p[0];std::vector<U> out;
        if(n<=capacity){try{out.assign(p+1,p+1+n);}catch(...){ctx->Unmap(staging.Get(),0);throw;}}
        ctx->Unmap(staging.Get(),0);require(n<=capacity,"RNG output overflow; no truncated results accepted");
        check(dev->GetDeviceRemovedReason(),"RNG device removed");
        std::sort(out.begin(),out.end());return out;
    }
};
#endif
template<class F>static double measure(F f,const std::vector<U>& expected){
    auto start=Clock::now();auto got=f();
    double elapsed=std::chrono::duration<double>(Clock::now()-start).count();
    require(got==expected,"RNG exact candidate set mismatch");return elapsed;
}
static double median(std::vector<double> v){std::sort(v.begin(),v.end());return v[v.size()/2];}
int main(int argc,char** argv)try{
    bool cpu=false,warp=false,self=false;
    for(int i=1;i<argc;++i){std::string a=argv[i];if(a=="--cpu-only")cpu=true;else if(a=="--warp")warp=true;else if(a=="--self-test")self=true;else throw std::runtime_error("unknown option");}
    require(!(cpu&&warp),"choose one backend");selfcheck();
    U workers=std::min(32u,std::max(1u,std::thread::hardware_concurrency()));
    CpuPool pool(workers);
    std::cout<<"RNG_PROBE B40 persistent CPU workers and GPU block sweep; NOT encounters or game integration\n";
#ifdef _WIN32
    std::unique_ptr<Gpu> gpu;
    if(!cpu){auto start=Clock::now();gpu=std::make_unique<Gpu>(warp);std::cout<<"RNG_SETUP seconds="<<std::chrono::duration<double>(Clock::now()-start).count()<<std::endl;}
#else
    require(cpu,"GPU benchmark requires Windows");
#endif
    const std::vector<U> counts=self?std::vector<U>{1u,65537u}:std::vector<U>{65537u,1048576u,16777216u};
    uint64_t cases=0;
    for(U n:counts){
#ifdef _WIN32
        if(gpu)gpu->prepare(n);
#endif
        for(U seed:{0u,0x12345678u,0xffffffffu}){
            U tx=seed==0u?0u:0x1234u;
            const auto expected=serial(seed,n,tx); // outside timing; full sorted offsets
            struct Method {std::string name;U param;std::vector<double> times;bool gpu;};
            std::vector<Method> methods={{"serial",0u,{},false},{"interleaved8",0u,{},false}};
            std::vector<U> threadCounts={std::min(4u,workers),std::min(8u,workers),workers};
            std::sort(threadCounts.begin(),threadCounts.end());threadCounts.erase(std::unique(threadCounts.begin(),threadCounts.end()),threadCounts.end());
            for(U k:threadCounts)methods.push_back({"pool",k,{},false});
#ifdef _WIN32
            if(gpu)for(U k:{32u,64u,128u,256u})methods.push_back({"gpu",k,{},true});
#endif
            auto execute=[&](const Method& m){
                if(m.name=="serial")return serial(seed,n,tx);
                if(m.name=="interleaved8")return interleaved(seed,n,tx);
                if(m.name=="pool")return pool.run(seed,n,tx,m.param);
#ifdef _WIN32
                if(m.gpu)return gpu->run(seed,n,tx,m.param);
#endif
                throw std::runtime_error("unknown method");
            };
            // Warm each method once, then rotate across all paths. Every timed
            // output is checked exactly, including the smallest/tail workloads.
            for(const auto& m:methods)require(execute(m)==expected,"RNG warmup parity");
            U trials=self?1u:9u;
            for(U i=0;i<trials;++i)for(size_t j=0;j<methods.size();++j){
                auto& m=methods[(j+i)%methods.size()];
                m.times.push_back(measure([&]{return execute(m);},expected));
            }
            double bestCpu=std::numeric_limits<double>::infinity(),bestGpu=bestCpu;
            std::string cpuName,gpuName;
            for(auto& m:methods){
                std::sort(m.times.begin(),m.times.end());double t=median(m.times);
                auto label=m.name+(m.param?std::to_string(m.param):"");
                if(m.gpu){if(t<bestGpu){bestGpu=t;gpuName=label;}}
                else if(t<bestCpu){bestCpu=t;cpuName=label;}
                std::cout<<"RNG_TRIAL candidates="<<n<<" seed="<<seed<<" method="<<label
                    <<" median_seconds="<<t<<" min_seconds="<<m.times.front()<<" max_seconds="<<m.times.back()
                    <<" candidates_per_second="<<n/t<<" trials="<<trials<<" exact_offsets=match"<<std::endl;
            }
            std::cout<<"RNG_RESULT candidates="<<n<<" seed="<<seed<<" trainer_xor="<<tx<<" matches="<<expected.size()
                <<" best_cpu="<<cpuName<<" best_cpu_seconds="<<bestCpu<<" best_cpu_candidates_per_second="<<n/bestCpu;
            if(!gpuName.empty())std::cout<<" best_gpu="<<gpuName<<" best_gpu_seconds="<<bestGpu
                <<" best_gpu_candidates_per_second="<<n/bestGpu<<" gpu_vs_best_cpu="<<bestCpu/bestGpu;
            std::cout<<" trials="<<trials<<" exact_offsets=match"<<std::endl;++cases;
        }
    }
    std::cout<<"RNG_PROBE_SUMMARY cases="<<cases<<" status=PASS (candidate windows only; no actual encounters)\n";
    return 0;
}catch(const std::exception& e){std::cerr<<"FAIL: "<<e.what()<<"\n";return 2;}
