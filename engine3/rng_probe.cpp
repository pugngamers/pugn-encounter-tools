// B39: bounded Gen III LCRNG / shiny PID predicate throughput experiment.
// Not an encounter generator: overlapping two-output windows, no ROM or save.
#include <algorithm>
#include <chrono>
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
static std::vector<U> parallel(U seed,U count,U tx,U workers){
    workers=std::max(1u,std::min(workers,count));
    std::vector<std::vector<U>> pieces(workers);
    std::vector<std::thread> threads;
    try{
        for(U w=0;w<workers;++w)threads.emplace_back([&,w]{
            U start=U(uint64_t(count)*w/workers),end=U(uint64_t(count)*(w+1u)/workers);
            U first=next(jump(seed,start));auto& hits=pieces[w];
            for(U i=start;i<end;++i){U second=next(first);if(shiny(first,second,tx))hits.push_back(i);first=second;}
        });
    }catch(...){for(auto& t:threads)t.join();throw;}
    for(auto& t:threads)t.join();
    std::vector<U> hits;
    for(auto& p:pieces)hits.insert(hits.end(),p.begin(),p.end());
    return hits;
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
cbuffer Params:register(b0){uint seed;uint count;uint tx;uint capacity;};
RWStructuredBuffer<uint> hits:register(u0);
uint step_rng(uint x){return x*0x41c64e6du+0x6073u;}
uint jump_rng(uint x,uint n){
    uint a=0x41c64e6du,c=0x6073u;
    [loop] while(n!=0u){if((n&1u)!=0u)x=a*x+c;c=c*(a+1u);a=a*a;n>>=1u;}
    return x;
}
[numthreads(128,1,1)]
void main(uint3 id:SV_DispatchThreadID){
    uint start=id.x*256u;
    if(start>=count)return;
    uint first=step_rng(jump_rng(seed,start));
    uint end=min(start+256u,count);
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
        D3D11_BUFFER_DESC d{};d.ByteWidth=16;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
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
    std::vector<U> run(U seed,U count,U tx){
        U values[]={seed,count,tx,capacity};const UINT zero[4]={};
        ctx->UpdateSubresource(params.Get(),0,nullptr,values,0,0);
        ctx->ClearUnorderedAccessViewUint(view.Get(),zero);
        ID3D11Buffer* cb[]={params.Get()};ID3D11UnorderedAccessView* uv[]={view.Get()};
        ctx->CSSetShader(shader.Get(),nullptr,0);ctx->CSSetConstantBuffers(0,1,cb);ctx->CSSetUnorderedAccessViews(0,1,uv,nullptr);
        ctx->Dispatch((count+32767u)/32768u,1,1);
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
    std::cout<<"RNG_PROBE B39 overlapping two-output LCRNG windows; NOT encounters or game integration\n";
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
            std::vector<double> a,b,g;
            const U trials=self?1u:5u;
            for(U i=0;i<trials;++i){
                // Rotate order; timing includes candidate materialization and GPU readback/sort.
                for(U j=0;j<3u;++j)switch((i+j)%3u){
                    case 0:a.push_back(measure([&]{return serial(seed,n,tx);},expected));break;
                    case 1:b.push_back(measure([&]{return parallel(seed,n,tx,workers);},expected));break;
                    case 2:
#ifdef _WIN32
                        if(gpu)g.push_back(measure([&]{return gpu->run(seed,n,tx);},expected));
#endif
                        break;
                }
            }
            double st=median(a),pt=median(b);
            std::cout<<"RNG_RESULT candidates="<<n<<" seed="<<seed<<" trainer_xor="<<tx<<" matches="<<expected.size()
                <<" threads="<<workers<<" serial_seconds="<<st<<" parallel_seconds="<<pt
                <<" serial_candidates_per_second="<<n/st<<" parallel_candidates_per_second="<<n/pt;
            if(!g.empty()){double gt=median(g);std::cout<<" gpu_seconds="<<gt<<" gpu_candidates_per_second="<<n/gt<<" gpu_vs_parallel="<<pt/gt<<" gpu_vs_best_cpu="<<std::min(st,pt)/gt;}
            std::cout<<" trials="<<trials<<" exact_offsets=match"<<std::endl;++cases;
        }
    }
    std::cout<<"RNG_PROBE_SUMMARY cases="<<cases<<" status=PASS (candidate windows only; no actual encounters)\n";
    return 0;
}catch(const std::exception& e){std::cerr<<"FAIL: "<<e.what()<<"\n";return 2;}
