// B39: bounded Gen III LCRNG / shiny PID predicate throughput experiment.
// Not an encounter generator: overlapping two-output windows, no ROM or save.
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <exception>
#include <fstream>
#include <sstream>
#include <array>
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
// B41 Method 1: two consecutive PID draws, then two IV draws.
struct Candidate {U offset,pid,ivs;};
static U iv_sum(U ivs){U sum=0;for(U i=0;i<6;++i)sum+=(ivs>>(5u*i))&31u;return sum;}
static Candidate method1(U seed,U offset){
    U s=jump(seed,offset);
    U lo=next(s);U hi=next(lo);U iv1=next(hi);U iv2=next(iv1);
    return {offset,(lo>>16u)|(hi&0xffff0000u),((iv1>>16u)&32767u)|(((iv2>>16u)&32767u)<<15u)};
}
static bool filter_candidate(const Candidate& v,U tx,U nature,U minimum){
    return (((v.pid&65535u)^(v.pid>>16u)^tx)<8u)&&
        (nature==25u||v.pid%25u==nature)&&iv_sum(v.ivs)>=minimum;
}
static void append(std::vector<U>& out,const Candidate& v){out.push_back(v.offset);out.push_back(v.pid);out.push_back(v.ivs);}
// Independent streaming four-output oracle: no skip-ahead or sparse shiny prefilter.
static std::vector<U> method1_reference(U seed,U count,U tx,U nature,U minimum){
    auto step64=[](U x){return U(uint64_t(x)*1103515245ull+24691ull);};
    U a=step64(seed),b=step64(a),d=step64(b),e=step64(d);
    std::vector<U> out;
    for(U i=0;i<count;++i){
        U pid=(a>>16u)|(b&0xffff0000u);
        U ivs=((d>>16u)&0x7fffu)|(((e>>16u)&0x7fffu)<<15u);
        U sum=0;for(U j=0;j<6u;++j)sum+=(ivs>>(j*5u))&31u;
        if(((a>>16u)^(b>>16u)^tx)<8u&&(nature==25u||pid%25u==nature)&&sum>=minimum)
            append(out,{i,pid,ivs});
        a=b;b=d;d=e;e=step64(e);
    }
    return out;
}
static std::vector<U> enrich(const std::vector<U>& offsets,U seed,U tx,U nature,U minimum){
    std::vector<U> out;
    for(U i:offsets){auto v=method1(seed,i);if(filter_candidate(v,tx,nature,minimum))append(out,v);}
    return out;
}
static void method1_selfcheck(){
    // Known first four outputs from seed zero: 0000 E97E 5271 31B0.
    auto v=method1(0u,0u);
    require(v.pid==0xe97e0000u&&v.ivs==(0x5271u|(0x31b0u<<15u)),"Method 1 fixed vector");
    require(iv_sum(0x3fffffffu)==186u&&iv_sum(0u)==0u,"IV packing boundary");
    require(filter_candidate(v,0xe97eu,25u,0u)&&!filter_candidate(v,0xe976u,25u,0u),"Method 1 shiny boundary");
    for(U seed:{0u,0x12345678u,0xffffffffu})for(U n:{1u,129u,65537u})
        for(U nature:{25u,13u})require(enrich(serial(seed,n,0u),seed,0u,nature,90u)==method1_reference(seed,n,0u,nature,90u),"Method 1 CPU model parity");
}
// B72 experimental wild H1/H2/H4 candidate offset oracle. This is a
// mathematical prefilter only; species, ability and native reachability are absent.
static std::vector<U> wild_reference(U seed,U count,U tx,U nature,U minimum,bool shinyOnly){
    std::vector<U> out;
    for(U i=0;i<count;++i){
        U a=next(seed),b=next(a),c=next(b),d=next(c),e=next(d);
        U pid=(a>>16u)|(b&0xffff0000u);
        U v=(c>>16u)&32767u,w=(d>>16u)&32767u,x=(e>>16u)&32767u;
        if((!shinyOnly||shiny(a,b,tx))&&(nature==25u||pid%25u==nature)
            &&(iv_sum(v|(w<<15u))>=minimum||iv_sum(w|(x<<15u))>=minimum||iv_sum(v|(x<<15u))>=minimum))out.push_back(i);
        seed=a;
    }
    return out;
}
static std::vector<U> wild_sparse(U seed,U count,U tx,U nature,U minimum){
    std::vector<U> out;
    for(U i:serial(seed,count,tx)){
        U a=next(jump(seed,i)),b=next(a),c=next(b),d=next(c),e=next(d);
        U pid=(a>>16u)|(b&0xffff0000u);
        if(nature!=25u&&pid%25u!=nature)continue;
        for(U packed:{((c>>16u)&32767u)|(((d>>16u)&32767u)<<15u),
            ((d>>16u)&32767u)|(((e>>16u)&32767u)<<15u),
            ((c>>16u)&32767u)|(((e>>16u)&32767u)<<15u)})
            if(iv_sum(packed)>=minimum){out.push_back(i);break;}
    }
    return out;
}
// Optional local evidence file: exact pre-PID seed, observed PID, packed 30-bit IVs.
// Inputs must be real observations supplied by caller, not generated by this probe.
static int check_observations(const std::string& path){
    std::ifstream f(path);require(bool(f),"Cannot open observation file");
    std::string line;uint64_t total=0,matched=0;
    while(std::getline(f,line)){
        if(line.empty()||line[0]=='#')continue;
        std::istringstream in(line);std::string a,b,c,extra;
        require(bool(in>>a>>b>>c)&&!(in>>extra),"Expected seed PID packedIVs (hex) per line");
        auto parse=[](const std::string& x){size_t used=0;auto v=std::stoull(x,&used,16);require(used==x.size()&&v<=0xffffffffull,"Invalid hex observation");return U(v);};
        U seed=parse(a),pid=parse(b),ivs=parse(c);require(ivs<=0x3fffffffu,"Invalid packed IV");
        auto v=method1(seed,0);++total;if(v.pid==pid&&v.ivs==ivs)++matched;
    }
    std::cout<<"OBSERVATION_SUMMARY records="<<total<<" matched="<<matched<<" status="<<(total&&matched==total?"PASS":"FAIL")
        <<" (caller-supplied observations; provenance not independently verified)\n";
    return total&&matched==total?0:2;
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
cbuffer Params:register(b0){uint seed;uint count;uint tx;uint capacity; uint blockSize; uint mode; uint nature; uint minimum;};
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
        if(mode==3u||((first>>16u)^(second>>16u)^tx)<8u){
            uint pid=0u,ivs=0u;bool accept=true;
            if(mode==1u){
                pid=(first>>16u)|(second&0xffff0000u);
                uint a=step_rng(second),b=step_rng(a);
                ivs=((a>>16u)&32767u)|(((b>>16u)&32767u)<<15u);
                uint sum=0u;[unroll] for(uint k=0u;k<6u;++k)sum+=(ivs>>(5u*k))&31u;
                accept=(nature==25u||pid%25u==nature)&&sum>=minimum;
            }
            if(mode>=2u){
                pid=(first>>16u)|(second&0xffff0000u);
                uint a=(step_rng(second)>>16u)&32767u;
                uint r=step_rng(step_rng(second));
                uint b=(r>>16u)&32767u,c=(step_rng(r)>>16u)&32767u;
                uint sa=(a&31u)+((a>>5u)&31u)+(a>>10u);
                uint sb=(b&31u)+((b>>5u)&31u)+(b>>10u);
                uint sc=(c&31u)+((c>>5u)&31u)+(c>>10u);
                accept=(nature==25u||pid%25u==nature)&&max(sa+sb,max(sb+sc,sa+sc))>=minimum;
            }
            if(accept){
                uint slot;InterlockedAdd(hits[0],1u,slot);
                if(slot<capacity){
                    if(mode==1u){hits[1u+3u*slot]=i;hits[2u+3u*slot]=pid;hits[3u+3u*slot]=ivs;}
                    else hits[slot+1u]=i;
                }
            }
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
        D3D11_BUFFER_DESC d{};d.ByteWidth=(capacity*3u+1u)*4u;d.Usage=D3D11_USAGE_DEFAULT;
        d.BindFlags=D3D11_BIND_UNORDERED_ACCESS;d.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;d.StructureByteStride=4;
        check(dev->CreateBuffer(&d,nullptr,&output),"Create RNG output");
        D3D11_UNORDERED_ACCESS_VIEW_DESC u{};u.Format=DXGI_FORMAT_UNKNOWN;u.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;u.Buffer.NumElements=capacity*3u+1u;
        check(dev->CreateUnorderedAccessView(output.Get(),&u,&view),"Create RNG UAV");
        d.Usage=D3D11_USAGE_STAGING;d.BindFlags=0;d.MiscFlags=0;d.StructureByteStride=0;d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        check(dev->CreateBuffer(&d,nullptr,&staging),"Create RNG staging");
    }
    std::vector<U> run(U seed,U count,U tx,U blockSize,U mode=0u,U nature=25u,U minimum=0u){
        require(blockSize>=32u&&blockSize<=256u,"bad GPU block size");
        U values[]={seed,count,tx,capacity,blockSize,mode,nature,minimum};const UINT zero[4]={};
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
        if(n<=capacity){try{out.assign(p+1,p+1+n*(mode==1u?3u:1u));}catch(...){ctx->Unmap(staging.Get(),0);throw;}}
        ctx->Unmap(staging.Get(),0);require(n<=capacity,"RNG output overflow; no truncated results accepted");
        check(dev->GetDeviceRemovedReason(),"RNG device removed");
        if(mode!=1u)std::sort(out.begin(),out.end());
        else{
            std::vector<std::array<U,3>> records;
            for(size_t i=0;i<out.size();i+=3u)records.push_back({out[i],out[i+1u],out[i+2u]});
            std::sort(records.begin(),records.end());out.clear();
            for(const auto& r:records)out.insert(out.end(),r.begin(),r.end());
        }
        return out;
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
    bool cpu=false,warp=false,self=false,method=false,wild=false;std::string observations;
    for(int i=1;i<argc;++i){std::string a=argv[i];if(a=="--cpu-only")cpu=true;else if(a=="--warp")warp=true;else if(a=="--self-test")self=true;else if(a=="--method1")method=true;else if(a=="--wild-profile")wild=true;else if(a=="--observations"){require(++i<argc,"Missing observation path");observations=argv[i];}else throw std::runtime_error("unknown option");}
    require(!(cpu&&warp),"choose one backend");selfcheck();method1_selfcheck();
    if(!observations.empty())return check_observations(observations);
    U workers=std::min(32u,std::max(1u,std::thread::hardware_concurrency()));
    CpuPool pool(workers);
    std::cout<<"RNG_PROBE B42 "<<(method?"Method 1 candidate generation":"persistent CPU workers and GPU block sweep")<<"; NOT encounters or game integration\n";
#ifdef _WIN32
    std::unique_ptr<Gpu> gpu;
    if(!cpu){auto start=Clock::now();gpu=std::make_unique<Gpu>(warp);std::cout<<"RNG_SETUP seconds="<<std::chrono::duration<double>(Clock::now()-start).count()<<std::endl;}
#else
    require(cpu,"GPU benchmark requires Windows");
#endif
    const std::vector<U> counts=self?std::vector<U>{1u,65537u}:std::vector<U>{65537u,1048576u,16777216u};
    uint64_t cases=0;
    if(wild){
        for(U n:counts){
#ifdef _WIN32
            if(gpu)gpu->prepare(n);
#endif
            for(U seed:{0u,0x12345678u,0xffffffffu})for(U mode:{2u,3u}){
                U tx=seed==0u?0u:0x1234u,nature=mode==2u?25u:13u,minimum=mode==2u?90u:160u;
                const auto expected=wild_reference(seed,n,tx,nature,minimum,mode==2u);
                auto baseline=[&]{return mode==2u?wild_sparse(seed,n,tx,nature,minimum):wild_reference(seed,n,tx,nature,minimum,false);};
                double cpuSeconds=measure(baseline,expected);
                std::cout<<"WILD_RNG_BENCH mode="<<(mode==2u?"shiny":"competitive")<<" windows="<<n<<" matches="<<expected.size()<<" cpu_seconds="<<cpuSeconds;
#ifdef _WIN32
                if(gpu){
                    require(gpu->run(seed,n,tx,64u,mode,nature,minimum)==expected,"wild GPU warmup parity");
                    double gpuSeconds=measure([&]{return gpu->run(seed,n,tx,64u,mode,nature,minimum);},expected);
                    std::cout<<" gpu_seconds="<<gpuSeconds<<" gpu_vs_cpu="<<cpuSeconds/gpuSeconds;
                }
#endif
                std::cout<<" exact_offsets=match"<<std::endl;++cases;
            }
        }
        std::cout<<"WILD_RNG_SUMMARY cases="<<cases<<" status=PASS (H1/H2/H4 offsets only; no live integration)"<<std::endl;
        return 0;
    }
    if(method){
        for(U n:counts){
#ifdef _WIN32
            if(gpu)gpu->prepare(n);
#endif
            for(U seed:{0u,0x12345678u,0xffffffffu})for(U profile:{0u,1u}){
                U tx=seed==0u?0u:0x1234u,nature=profile?13u:25u,minimum=profile?100u:0u;
                const auto expected=method1_reference(seed,n,tx,nature,minimum);
                auto scalar=[&]{return enrich(interleaved(seed,n,tx),seed,tx,nature,minimum);};
                auto threaded=[&]{return enrich(pool.run(seed,n,tx,workers),seed,tx,nature,minimum);};
                require(scalar()==expected&&threaded()==expected,"Method 1 CPU warmup");
                std::vector<double> a,b,g;
                U trials=self?1u:9u;
                U block=n>=16777216u?128u:64u;
#ifdef _WIN32
                if(gpu)require(gpu->run(seed,n,tx,block,1u,nature,minimum)==expected,"Method 1 GPU warmup");
#endif
                for(U i=0;i<trials;++i)for(U j=0;j<3u;++j){
                    switch((i+j)%3u){
                        case 0:a.push_back(measure(scalar,expected));break;
                        case 1:b.push_back(measure(threaded,expected));break;
                        case 2:
#ifdef _WIN32
                            if(gpu)g.push_back(measure([&]{return gpu->run(seed,n,tx,block,1u,nature,minimum);},expected));
#endif
                            break;
                    }
                }
                double best=std::min(median(a),median(b));
                std::cout<<"METHOD1_RESULT windows="<<n<<" seed="<<seed<<" trainer_xor="<<tx
                    <<" nature="<<nature<<" min_iv_sum="<<minimum<<" matches="<<expected.size()/3u
                    <<" cpu_seconds="<<best<<" cpu_backend="<<(median(a)<median(b)?"interleaved8":"pool");
                if(!g.empty())std::cout<<" gpu_seconds="<<median(g)<<" gpu_min="<<*std::min_element(g.begin(),g.end())
                    <<" gpu_max="<<*std::max_element(g.begin(),g.end())<<" gpu_vs_best_cpu="<<best/median(g)<<" block="<<block;
                std::cout<<" trials="<<trials<<" exact_offset_pid_iv=match"<<std::endl;++cases;
            }
        }
        std::cout<<"METHOD1_SUMMARY cases="<<cases<<" status=PASS (generation model only; no actual encounter reachability)\n";return 0;
    }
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
