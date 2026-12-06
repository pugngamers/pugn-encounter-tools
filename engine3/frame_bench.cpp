// Standalone native mGBA frame baseline. No profile, save, config or ROM writes.
#include <mgba/core/core.h>
#include <mgba/core/blip_buf.h>
#include <mgba/core/log.h>
#include <mgba-util/vfs.h>
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

using Clock=std::chrono::steady_clock;
static void require(bool ok,const char* what){if(!ok)throw std::runtime_error(what);}
static void quiet(mLogger*,int,mLogLevel,const char*,va_list){}
static void put32(std::vector<uint8_t>& r,size_t offset,uint32_t v){
    for(unsigned i=0;i<4;++i)r.at(offset+i)=uint8_t(v>>(8*i));
}
static std::vector<uint8_t> fixture(){
    // Original tiny ARM loop, no commercial ROM or BIOS bytes.
    // 512 KiB avoids multiboot interpretation. Header branch -> 0xc0.
    std::vector<uint8_t> r(512*1024);
    put32(r,0,0xea00002eu);r[0xb2]=0x96;
    const char title[]="PUGNTEST";
    std::copy(title,title+8,r.begin()+0xa0);
    const char game[]="PUGN";
    std::copy(game,game+4,r.begin()+0xac);
    put32(r,0xc0,0xe3a01402u); // MOV r1,0x02000000
    put32(r,0xc4,0xe3a00000u); // MOV r0,0
    put32(r,0xc8,0xe2800001u); // ADD r0,r0,1
    put32(r,0xcc,0xe5810000u); // STR r0,[r1]
    put32(r,0xd0,0xeafffffcu); // B 0xc8
    unsigned sum=0;
    for(size_t i=0xa0;i<=0xbc;++i)sum+=r[i];
    r[0xbd]=uint8_t(0u-sum-0x19u);
    return r;
}
struct Instance {
    mCore* core=nullptr;
    bool configured=false;
    std::vector<color_t> pixels;
    Instance(const std::vector<uint8_t>& rom,int mode){
        core=mCoreCreate(mPLATFORM_GBA);
        require(core!=nullptr,"mGBA core creation failed");
        if(!core->init(core)){std::free(core);core=nullptr;throw std::runtime_error("mGBA init failed");}
        try{
            // Private memory-backed VFile, no file paths available to the core.
            VFile* vf=VFileMemChunk(rom.data(),rom.size());
            require(vf!=nullptr,"private ROM allocation failed");
            if(!core->isROM(vf)){vf->close(vf);throw std::runtime_error("not a recognized GBA ROM");}
            if(!core->loadROM(core,vf)){vf->close(vf);throw std::runtime_error("ROM load failed");}
            mCoreInitConfig(core,"pugn-frame-baseline");
            configured=true;
            auto* cfg=&core->config;
            mCoreConfigSetOverrideIntValue(cfg,"frameskip",mode==7?7:0);
            mCoreConfigSetOverrideIntValue(cfg,"skipBios",1);
            mCoreConfigSetOverrideIntValue(cfg,"audioSync",0);
            mCoreConfigSetOverrideIntValue(cfg,"videoSync",0);
            mCoreConfigSetOverrideIntValue(cfg,"threadedVideo",0);
            mCoreConfigSetOverrideIntValue(cfg,"mute",1);
            mCoreConfigSetOverrideValue(cfg,"idleOptimization","detect");
            // Do NOT call mCoreLoadConfig (reads installed config from disk).
            mCoreConfigMap(cfg,&core->opts);
            core->loadConfig(core,cfg);
            unsigned w=0,h=0;core->desiredVideoDimensions(core,&w,&h);
            require(w==240&&h==160,"unexpected GBA dimensions");
            if(mode!=-1){
                pixels.resize(size_t(w)*h);
                core->setVideoBuffer(core,pixels.data(),w);
            }
            core->reset(core);
            core->setKeys(core,0);
        } catch(...){close();throw;}
    }
    ~Instance(){close();}
    Instance(const Instance&)=delete;
    Instance& operator=(const Instance&)=delete;
    void close(){
        if(!core)return;
        if(configured)mCoreConfigDeinit(&core->config);
        core->deinit(core);core=nullptr;
    }
    void frame(){
        core->runFrame(core);
        for(int ch=0;ch<2;++ch){
            auto* audio=core->getAudioChannel(core,ch);
            if(audio)blip_clear(audio);
        }
    }
};
struct Sample { double wall=0,minFps=0,maxFps=0; };
static Sample run(const std::vector<uint8_t>& rom,unsigned workers,unsigned frames,unsigned warmup,int mode,bool self){
    std::vector<std::unique_ptr<Instance>> instances;
    for(unsigned i=0;i<workers;++i)instances.emplace_back(std::make_unique<Instance>(rom,mode));
    std::mutex m;std::condition_variable cv;
    unsigned ready=0;bool start=false,cancel=false;
    std::vector<std::thread> threads;
    std::vector<double> elapsed(workers);
    std::vector<uint32_t> advanced(workers),marker(workers);
    Clock::time_point started;
    try{
        for(unsigned i=0;i<workers;++i)threads.emplace_back([&,i]{
            auto& inst=*instances[i];
            for(unsigned k=0;k<warmup;++k)inst.frame();
            uint32_t first=inst.core->frameCounter(inst.core);
            {
                std::unique_lock<std::mutex> lock(m);++ready;cv.notify_all();
                cv.wait(lock,[&]{return start;});
                if(cancel)return;
            }
            auto t=Clock::now();
            for(unsigned k=0;k<frames;++k)inst.frame();
            elapsed[i]=std::chrono::duration<double>(Clock::now()-t).count();
            advanced[i]=inst.core->frameCounter(inst.core)-first;
            if(self)marker[i]=inst.core->rawRead32(inst.core,0x02000000,0);
        });
        {
            std::unique_lock<std::mutex> lock(m);cv.wait(lock,[&]{return ready==workers;});
            started=Clock::now();start=true;
        }
        cv.notify_all();
    } catch(...){
        {std::lock_guard<std::mutex> lock(m);cancel=true;start=true;}
        cv.notify_all();for(auto& t:threads)if(t.joinable())t.join();throw;
    }
    for(auto& t:threads)t.join();
    Sample sample;
    sample.wall=std::chrono::duration<double>(Clock::now()-started).count();
    sample.minFps=1e99;
    for(unsigned i=0;i<workers;++i){
        require(advanced[i]==frames&&elapsed[i]>0,"native frame count mismatch");
        if(self)require(marker[i]!=0,"homebrew ROM did not execute its RAM-writing loop");
        double fps=frames/elapsed[i];
        sample.minFps=std::min(sample.minFps,fps);sample.maxFps=std::max(sample.maxFps,fps);
    }
    return sample;
}
static unsigned number(const std::string& s,unsigned lo,unsigned hi){
    size_t used=0;auto n=std::stoul(s,&used);
    require(used==s.size()&&n>=lo&&n<=hi,"numeric argument outside bounds");
    return (unsigned)n;
}
int main(int argc,char** argv) try{
    bool self=false;std::filesystem::path path;
    unsigned frames=600,warmup=120,trials=3,maxWorkers=8;
    for(int i=1;i<argc;++i){
        std::string a=argv[i];
        if(a=="--self-test"){self=true;continue;}
        if(a=="--help"){
            std::cout<<"Usage: pugn_frame_bench --rom PATH [--frames 120..12000] [--max-workers 1..16] [--trials 1..5]\n";
            return 0;
        }
        require(i+1<argc,"missing argument value");
        std::string val=argv[++i];
        if(a=="--rom")path=std::filesystem::path(val);
        else if(a=="--frames")frames=number(val,120,12000);
        else if(a=="--max-workers")maxWorkers=number(val,1,16);
        else if(a=="--trials")trials=number(val,1,5);
        else throw std::runtime_error("unknown argument: "+a);
    }
    require(self!=(!path.empty()),"specify either --rom PATH or --self-test");
    if(self){frames=8;warmup=2;trials=1;maxWorkers=2;}
    std::vector<uint8_t> rom;
    if(self)rom=fixture();
    else {
        auto size=std::filesystem::file_size(path);
        require(size>=192&&size<=32u*1024u*1024u,"ROM size must be 192 bytes to 32 MiB");
        std::ifstream file(path,std::ios::binary);
        require(bool(file),"cannot open local ROM read-only");
        rom.resize((size_t)size);
        require(bool(file.read(reinterpret_cast<char*>(rom.data()),rom.size())),"ROM read failed");
    }
    mLogger logger{};logger.log=quiet;mLogSetDefaultLogger(&logger);
    unsigned logical=std::max(1u,std::thread::hardware_concurrency());
    if(!self)maxWorkers=std::min(maxWorkers,logical);
    std::vector<unsigned> counts;
    for(unsigned i=1;i<=maxWorkers;i*=2)counts.push_back(i);
    if(counts.back()!=maxWorkers)counts.push_back(maxWorkers);
    std::cout<<"PugN 3.0 B1 native mGBA 0.10.5 frame baseline\n"
             <<"CPU logical threads: "<<logical<<"; ROM size: "<<rom.size()<<" bytes\n"
             <<"Scope: real emulated frames from fresh boot, no input, no saves, no GPU emulation or hunt speed.\n"
             <<"Private in-memory ROM per core; skip BIOS, mute/audio drain, idle optimization detect.\n"
             <<"Frames per worker: "<<frames<<"; warmup: "<<warmup<<"; trials: "<<trials<<"\n"
             <<"Timing excludes ROM load, reset and warmup; includes synchronized dispatch/join.\n";
    for(int mode:{0,7,-1}){
        const char* label=mode==0?"software-rendered":mode==7?"frameskip-7":"headless";
        double base=0;
        for(unsigned n:counts){
            std::vector<Sample> samples;
            std::cout<<"Testing "<<label<<", "<<n<<" worker(s)..."<<std::endl;
            for(unsigned t=0;t<trials;++t)samples.push_back(run(rom,n,frames,warmup,mode,self));
            std::sort(samples.begin(),samples.end(),[](const Sample& a,const Sample& b){return a.wall<b.wall;});
            auto s=samples[samples.size()/2];
            double aggregate=double(n)*frames/s.wall;
            if(n==1)base=aggregate;
            std::cout<<std::fixed<<std::setprecision(2)
                <<"RESULT "<<label<<" workers="<<n<<" total_fps="<<aggregate
                <<" fps_per_worker="<<aggregate/n<<" scaling="<<aggregate/base
                <<"x min_worker_fps="<<s.minFps<<" max_worker_fps="<<s.maxFps
                <<" wall_s="<<s.wall<<" verified_frames="<<n*frames<<std::endl;
        }
    }
    std::cout<<"PASS: all native frame counts matched"<<(self?"; original RAM-writing ROM executed":"")<<". No encounters measured.\n";
    mLogSetDefaultLogger(nullptr);
    return 0;
} catch(const std::exception& e){std::cerr<<"FAILED: "<<e.what()<<"\n";return 1;}
