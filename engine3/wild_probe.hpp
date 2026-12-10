// Native wild encounter observation: English FireRed and LeafGreen v1.1.
// Shared addresses checked against both revision-1 symbol maps; no RNG or game memory writes.
namespace wild49 {
using starter42::U;using starter42::Mon;using starter42::Pair;
constexpr U maxWildAttempts=4194304u,maxWildHorizon=67108864u;
static_assert(uint64_t(maxWildHorizon)+2400u<0xffffffffu&&uint64_t(maxWildHorizon)*2u+2u<0xffffffffu,"wild search frame and job counters must fit");
constexpr U enemyAddr=0x0202402cu,mainAddr=0x030030f0u,encAddr=0x020386d0u,flagsAddr=0x02022b4cu;
static Mon enemy(mCore* c){
    std::array<U,25> raw{};
    for(U i=0;i<25u;++i)raw[i]=c->rawRead32(c,enemyAddr+4u*i,0);
    return starter42::decode(raw);
}
static bool battle(mCore* c){return (c->rawRead8(c,mainAddr+0x439u,0)&2u)!=0u;}
static bool field(mCore* c){
    U cb=c->rawRead32(c,mainAddr+4u,0)&~1u;
    return cb==0x080565c8u;
}
static U enc_next(U s){return s*1103515245u+12345u;}
static bool enc_distance(U a,U b,U& count){
    for(U i=0;i<=4096u;++i){if(a==b){count=i;return true;}a=enc_next(a);}return false;
}
// Candidate consecutive PID draws, optional gap before or between IV draws.
// Both PID word orders tested rather than assuming compiler evaluation order.
static Pair candidate(U seed,U method,bool reverse){
    U a=starter42::next(seed),b=starter42::next(a);
    U v=starter42::next(b);if(method==2u)v=starter42::next(v);
    U w=starter42::next(v);if(method==4u)w=starter42::next(w);
    U pid=reverse?((a&0xffff0000u)|(b>>16u)):((a>>16u)|(b&0xffff0000u));
    return {pid,((v>>16u)&32767u)|(((w>>16u)&32767u)<<15u)};
}
struct Hit {U count=0,offset=0;};
using Hits=std::array<Hit,6>;
static Hits locate_wild_candidates(U seed,U draws,const Mon& m){
    Hits result{};constexpr U methods[]={1u,2u,4u};
    for(U i=0;i<draws;++i){
        for(U k=0;k<6u;++k){
            U method=methods[k/2u],need=method==1u?4u:5u;
            if(draws-i>=need&&starter42::match(candidate(seed,method,k%2u!=0u),m)){
                ++result[k].count;result[k].offset=i;
            }
        }
        seed=starter42::next(seed);
    }
    return result;
}
static bool equal_hits(const Hits& a,const Hits& b){
    for(U i=0;i<a.size();++i)if(a[i].count!=b[i].count||a[i].offset!=b[i].offset)return false;
    return true;
}
// Model the nature rejection loop before PID selection. A bounded optional
// extra RNG call anywhere in that loop accounts for possible interrupts.
// H1/H2/H4 IV layouts are considered after the accepted PID.
struct Forecast {std::vector<Pair> all,baseline;};
static void add_forecast(std::vector<Pair>& out,U pid,U afterPid){
    U a=starter42::next(afterPid),b=starter42::next(a),d=starter42::next(b);
    out.push_back({pid,((a>>16u)&32767u)|(((b>>16u)&32767u)<<15u)});
    out.push_back({pid,((b>>16u)&32767u)|(((d>>16u)&32767u)<<15u)});
    out.push_back({pid,((a>>16u)&32767u)|(((d>>16u)&32767u)<<15u)});
}
static void unique_pairs(std::vector<Pair>& out){
    std::sort(out.begin(),out.end(),[](Pair a,Pair b){return a.pid<b.pid||(a.pid==b.pid&&a.ivs<b.ivs);});
    out.erase(std::unique(out.begin(),out.end(),[](Pair a,Pair b){return a.pid==b.pid&&a.ivs==b.ivs;}),out.end());
}
static Forecast forecast_nature(U seed,U nature){
    Forecast f;
    // Sentinel 512 means no extra call before the first accepted PID.
    for(U gap=0;gap<=512u;++gap){
        U state=seed,draws=0;
        auto draw=[&](){if(draws==gap)state=starter42::next(state);++draws;state=starter42::next(state);return state>>16u;};
        for(U attempt=0;attempt<256u;++attempt){
            U lo=draw(),hi=draw(),pid=lo|(hi<<16u);
            if(pid%25u!=nature)continue;
            add_forecast(f.all,pid,state);
            if(gap==512u)add_forecast(f.baseline,pid,state);
            break;
        }
    }
    unique_pairs(f.all);unique_pairs(f.baseline);return f;
}
static bool includes_mon(const std::vector<Pair>& v,const Mon& m){
    return std::any_of(v.begin(),v.end(),[&](Pair p){return starter42::match(p,m);});
}
static bool target_fits(Pair p,const starter42::HuntProfile& profile,U minimumTotal){
    // B70: reject on the first failing IV instead of calculating a full
    // deficit and then calculating the total a second time.
    if(!starter42::nature_ok(p,profile))return false;
    U total=0;
    for(U i=0;i<6u;++i){
        U v=starter42::display_iv(p.ivs,i);
        if(v<profile.minimum[i]||v>profile.maximum[i])return false;
        total+=v;
    }
    return total>=profile.minimumTotal&&total>=minimumTotal;
}
static int self_test(){
    auto p=candidate(0u,1u,false),q=starter42::predict(0u);
    require(p.pid==q.pid&&p.ivs==q.ivs,"wild Method1 parity");
    for(U method:{1u,2u,4u})for(bool rev:{false,true}){
        U seed=starter42::jump(0x12345678u,17u);
        auto v=candidate(seed,method,rev);
        Mon m;m.valid=true;m.pid=v.pid;m.ivs=v.ivs;
        auto hits=locate_wild_candidates(0x12345678u,22u,m);
        U k=(method==1u?0u:method==2u?2u:4u)+(rev?1u:0u);
        require(hits[k].count==1u&&hits[k].offset==17u,"wild candidate scan");
    }
    U count=0;require(enc_distance(0u,enc_next(enc_next(0u)),count)&&count==2u,"encounter RNG vector");
    for(U nature=0;nature<25u;++nature){
        U seed=0x12345678u;
        for(U i=0;i<256u;++i){
            auto v=starter42::predict(seed);
            if(v.pid%25u==nature){
                auto f=forecast_nature(0x12345678u,nature);
                Mon m;m.valid=true;m.pid=v.pid;m.ivs=v.ivs;
                require(includes_mon(f.baseline,m)&&includes_mon(f.all,m),"nature loop forecast vector");
                break;
            }
            seed=starter42::next(starter42::next(seed));
        }
    }
    starter42::HuntProfile filter;filter.minimum={28u,27u,19u,13u,17u,24u};filter.maximum=filter.minimum;filter.nature=22u;
    Pair exact{22u,28u|(27u<<5u)|(19u<<10u)|(24u<<15u)|(13u<<20u)|(17u<<25u)};
    require(target_fits(exact,filter,128u)&&!target_fits(exact,filter,129u),"wild total IV threshold");
    require(!target_fits({23u,exact.ivs},filter,0u)&&!target_fits({22u,exact.ivs^1u},filter,0u),"wild nature and exact IV rejection");
    // Compare the new fast predicate with the unmodified B69 oracle.
    for(U n:{0u,10u,24u,25u})for(U min:{0u,15u,25u,31u})for(U max:{min,31u}){
        starter42::HuntProfile profile;profile.nature=n;
        profile.minimum.fill(min);profile.maximum.fill(max);
        profile.minimumTotal=min*6u;
        U seed=0x12345678u;
        for(U i=0;i<4096u;++i){
            for(U method:{1u,2u,4u}){
                auto v=candidate(seed,method,false);
                for(U total:{0u,130u,186u})
                    require(target_fits(v,profile,total)==(starter42::fits(v,profile)&&starter42::iv_total(v.ivs)>=total),"fast profile predicate parity");
            }
            seed=starter42::next(seed);
        }
    }
    std::cout<<"WILD_FAST_FILTER_TEST status=PASS"<<std::endl;
    std::cout<<"WILD_SELF_TEST method_shapes=6 nature_models=25 competitive_filter=PASS status=PASS (synthetic only)"<<std::endl;return 0;
}
struct Trial{
    U frames=0,mainDraws=0,encDraws=0,mainStart=0,mainEnd=0,encStart=0,encEnd=0,flags=0;
    U encChanges=0,fieldFrames=0,firstValid=0;bool mainOk=true,encOk=true,observed=false,nonstandard=false;
    Mon mon{};Hits hits{};
};
static Trial run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios,U delay,U axis,U cadence,int mode,bool screen=false,Instance* reusable=nullptr,std::vector<uint8_t>* actionState=nullptr,std::vector<uint8_t>* resultState=nullptr){
    std::unique_ptr<Instance> owned;
    if(!reusable){owned=std::make_unique<Instance>(rom,mode,state,bios,true);reusable=owned.get();}
    else{
        auto* rc=reusable->core;require(state.size()==rc->stateSize(rc)&&rc->loadState(rc,state.data()),"private screening state restore failed");
        rc->setKeys(rc,0);for(int ch=0;ch<2;++ch){auto* a=rc->getAudioChannel(rc,ch);if(a)blip_clear(a);}
    }
    Instance& inst=*reusable;auto* c=inst.core;
    require(!battle(c)&&field(c),"wild checkpoint must be in normal overworld, not menu or battle");
    require(c->rawRead8(c,starter42::countAddr,0)>=1u&&c->rawRead8(c,starter42::countAddr,0)<=6u&&starter42::party(c).valid,"wild checkpoint needs a valid player party");
    const Mon stale=enemy(c);
    Trial t;t.mainStart=c->rawRead32(c,starter42::rngAddr,0);t.encStart=c->rawRead32(c,encAddr,0);
    t.mainEnd=t.mainStart;t.encEnd=t.encStart;
    auto frame=[&](U keys){
        c->setKeys(c,keys);inst.frame();++t.frames;
        U a=c->rawRead32(c,starter42::rngAddr,0),b=c->rawRead32(c,encAddr,0),d=0;
        if(t.mainOk&&starter42::distance(t.mainEnd,a,d)&&d<=0xffffffffu-t.mainDraws)t.mainDraws+=d;else t.mainOk=false;
        if(t.encOk&&enc_distance(t.encEnd,b,d)&&d<=0xffffffffu-t.encDraws)t.encDraws+=d;else t.encOk=false;
        if(b!=t.encEnd)++t.encChanges;
        t.mainEnd=a;t.encEnd=b;if(field(c))++t.fieldFrames;
    };
    Mon pending{},early{};
    for(U i=0;i<delay+2400u;++i){
        if(actionState&&i==delay){actionState->resize(c->stateSize(c));require(c->saveState(c,actionState->data()),"original replay action snapshot failed");}
        U key=0;
        if(i>=delay&&!battle(c)){
            U phase=((i-delay)/cadence)%2u;
            key=axis==0u?(phase?32u:16u):(phase?64u:128u);
        }
        frame(key);
        if(!t.mainOk||!t.encOk)return t;
        if(delay>=1048576u&&i<delay&&(i%262144u)==0u)
            std::cout<<"WILD_LONG_REPLAY_PROGRESS frame="<<i<<" target_delay="<<delay<<std::endl;
        Mon m=enemy(c);
        if(!t.firstValid&&m.valid&&!starter42::same(m,stale))t.firstValid=t.frames;
        // Screening is never used as final battle verification. Only stop on
        // a changed checksum-valid slot stable across consecutive frames.
        if(screen&&m.valid&&!starter42::same(m,stale)){
            if(starter42::same(m,early)){
                t.observed=true;t.mon=m;t.flags=c->rawRead32(c,flagsAddr,0);
                if(t.mainOk)t.hits=locate_wild_candidates(t.mainStart,t.mainDraws,m);
                return t;
            }
            early=m;
        }else early=Mon{};
        if(battle(c)){
            t.flags=c->rawRead32(c,flagsAddr,0);
            if(t.flags!=0u){t.nonstandard=true;return t;}
            if(m.valid&&!starter42::same(m,stale)){
                if(starter42::same(m,pending)){
                    t.observed=true;t.mon=m;
                    if(t.mainOk)t.hits=locate_wild_candidates(t.mainStart,t.mainDraws,m);
                    if(resultState){resultState->resize(c->stateSize(c));require(c->saveState(c,resultState->data()),"wild result snapshot failed");}
                    return t;
                }
                pending=m;
            }else pending=Mon{};
        }
    }
    return t;
}
static bool replay(const Trial& a,const Trial& b){
    return a.observed&&b.observed&&starter42::same(a.mon,b.mon)&&a.frames==b.frames
        &&a.mainStart==b.mainStart&&a.mainEnd==b.mainEnd&&a.encStart==b.encStart&&a.encEnd==b.encEnd
        &&a.mainDraws==b.mainDraws&&a.encDraws==b.encDraws&&a.mainOk==b.mainOk&&a.encOk==b.encOk
        &&a.flags==b.flags&&a.encChanges==b.encChanges&&equal_hits(a.hits,b.hits);
}
struct InstructionForecast {
    bool entry=false,args=false,returned=false,identity=false,nativeMatch=false,baselineMatch=false,expandedMatch=false;
    U species=0,level=0,nature=0,baselineCount=0,expandedCount=0,steps=0,entryFrame=0;
    U prefixFrame=0,finalFrame=0,entryDrawOffset=0,returnDraws=0;
    bool entryRngKnown=false,returnRngKnown=false,baselinePid=false,expandedPid=false;
    bool aligned=false;U eventCalls=0,boundaryChecks=0,boundaryMismatches=0,firstMismatchFrame=0,entryPcSeen=0,wrongPointer=0;
};
// Replay only the prefix around the generation routine; use the earlier
// discovery run's first-valid frame solely to locate the instruction window.
// No previously observed PID/IV/nature is used to construct predictions.
static InstructionForecast trace_forecast(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U delay,U axis,U cadence,const Trial& reference,U lead=6u,bool aligned=false,std::vector<uint8_t>* entryState=nullptr){
    InstructionForecast out;out.aligned=aligned;
    if(!reference.firstValid)return out;
    Instance inst(rom,0,state,bios,true);auto* c=inst.core;
    auto* cpu=static_cast<ARMCore*>(c->cpu);
    U prefix=reference.firstValid>lead?reference.firstValid-lead:0u;out.prefixFrame=prefix;
    auto keys=[&](U frame){
        if(frame<delay||battle(c))return 0u;
        U phase=((frame-delay)/cadence)%2u;
        return axis==0u?(phase?32u:16u):(phase?64u:128u);
    };
    for(U i=0;i<prefix;++i){c->setKeys(c,keys(i));inst.frame();}
    // An independent native-frame oracle follows the identical inputs.
    // It is consulted only after the traced frame has executed, never to build the forecast.
    std::unique_ptr<Instance> oracle;
    if(aligned){
        oracle=std::make_unique<Instance>(rom,0,state,bios,true);
        for(U i=0;i<prefix;++i){
            U key=0;if(i>=delay&&!battle(oracle->core)){
                U phase=((i-delay)/cadence)%2u;key=axis==0u?(phase?32u:16u):(phase?64u:128u);
            }
            oracle->core->setKeys(oracle->core,key);oracle->frame();
        }
    }
    const U startCounter=c->frameCounter(c);
    U previousFrame=prefix,returnPc=0,entrySeed=0;
    Forecast f;
    U previousKeys=keys(prefix);c->setKeys(c,previousKeys);
    for(U i=0;i<12000000u;++i){
        out.steps=i+1u;
        U frame=prefix+(c->frameCounter(c)-startCounter);
        out.finalFrame=frame;
        if(frame>reference.firstValid+8u)break;
        if(frame!=previousFrame){
            if(aligned){
                auto* oc=oracle->core;oc->setKeys(oc,previousKeys);oracle->frame();
                auto* oCpu=static_cast<ARMCore*>(oc->cpu);
                bool parity=frame==previousFrame+1u&&oc->frameCounter(oc)==c->frameCounter(c)
                    &&oc->rawRead32(oc,starter42::rngAddr,0)==c->rawRead32(c,starter42::rngAddr,0)
                    &&oc->rawRead32(oc,encAddr,0)==c->rawRead32(c,encAddr,0)
                    &&oCpu->gprs[15]==cpu->gprs[15]&&oCpu->executionMode==cpu->executionMode;
                for(U k=0;k<25u&&parity;++k)parity=oc->rawRead32(oc,enemyAddr+4u*k,0)==c->rawRead32(c,enemyAddr+4u*k,0);
                ++out.boundaryChecks;
                if(!parity){++out.boundaryMismatches;if(out.boundaryMismatches==1u)out.firstMismatchFrame=frame;break;}
            }
            previousKeys=keys(frame);c->setKeys(c,previousKeys);previousFrame=frame;
            for(int ch=0;ch<2;++ch){auto* audio=c->getAudioChannel(c,ch);if(audio)blip_clear(audio);}
        }
        // ARMRun processes due events AND executes an instruction in one call;
        // ARMRunLoop can return immediately after an event changes frameCounter.
        // Process events separately to preserve the native input boundary and
        // make the first instruction after an event observable.
        if(aligned&&cpu->cycles>=cpu->nextEvent){++out.eventCalls;cpu->irqh.processEvents(cpu);continue;}
        if(!cpu->halted&&cpu->cycles<cpu->nextEvent&&cpu->executionMode==MODE_THUMB){
            U pc=U(cpu->gprs[15])-2u;
            // FRLG v1.1 function entry, thumb AAPCS stack argument #5.
            if(pc==0x0803ddacu){++out.entryPcSeen;if(U(cpu->gprs[0])!=enemyAddr)++out.wrongPointer;}
            if(!out.entry&&pc==0x0803ddacu&&U(cpu->gprs[0])==enemyAddr){
                out.entry=true;out.entryFrame=frame;
                out.species=U(cpu->gprs[1])&65535u;out.level=U(cpu->gprs[2])&255u;
                U sp=U(cpu->gprs[13]);returnPc=U(cpu->gprs[14])&~1u;
                if(sp>=0x03000000u&&sp<=0x03007ffcu){
                    out.nature=c->rawRead8(c,sp,0);
                    out.args=out.species>0u&&out.species<=411u&&out.level>0u&&out.level<=100u
                        &&out.nature<25u&&(U(cpu->gprs[3])&255u)>=32u;
                }
                if(!out.args)break;
                if(entryState){
                    entryState->resize(c->stateSize(c));
                    require(c->saveState(c,entryState->data()),"wild entry snapshot failed");
                }
                // Freeze forecasts now, before the native nature/PID loop executes.
                entrySeed=c->rawRead32(c,starter42::rngAddr,0);
                out.entryDrawOffset=starter42::cycle_distance(reference.mainStart,entrySeed);
                out.entryRngKnown=out.entryDrawOffset<=reference.mainDraws;
                f=forecast_nature(entrySeed,out.nature);
                out.baselineCount=U(f.baseline.size());out.expandedCount=U(f.all.size());
            }else if(out.entry&&pc==returnPc){
                out.returned=true;Mon m=enemy(c);
                out.nativeMatch=starter42::same(m,reference.mon);
                out.identity=m.valid&&m.species==out.species&&m.level==out.level&&m.pid%25u==out.nature;
                out.baselineMatch=out.identity&&includes_mon(f.baseline,m);
                out.expandedMatch=out.identity&&includes_mon(f.all,m);
                out.baselinePid=m.valid&&std::any_of(f.baseline.begin(),f.baseline.end(),[&](Pair p){return p.pid==m.pid;});
                out.expandedPid=m.valid&&std::any_of(f.all.begin(),f.all.end(),[&](Pair p){return p.pid==m.pid;});
                out.returnDraws=starter42::cycle_distance(entrySeed,c->rawRead32(c,starter42::rngAddr,0));
                out.returnRngKnown=out.entryRngKnown&&out.returnDraws<=reference.mainDraws-out.entryDrawOffset;
                break;
            }
        }
        c->step(c);
    }
    return out;
}
// B51: prefilter on shiny-capable main-RNG windows before walking.
struct SearchOptions{
    U horizon=32768u,attemptLimit=2048u,replayDelay=0xffffffffu,species=0u,startDelay=0u,minimumTotal=0u,workers=0u,gender=0u,genderRatio=255u,abilitySlot=2u;
    bool benchmarkOnly=false,balanced=false,shinyOnly=true,directRng=false;
    std::filesystem::path outputDir;
    std::vector<U> excludedPids;
    starter42::HuntProfile profile;
    SearchOptions(){profile.minimum.fill(0u);profile.maximum.fill(31u);profile.nature=25u;}
};
static bool excluded_pid(const SearchOptions& opt,U pid){return std::find(opt.excludedPids.begin(),opt.excludedPids.end(),pid)!=opt.excludedPids.end();}
static void exclusion_policy_test(){
    SearchOptions opt;opt.excludedPids={0u,0x12345678u,0xffffffffu};
    require(excluded_pid(opt,0u)&&excluded_pid(opt,0x12345678u)&&excluded_pid(opt,0xffffffffu)&&!excluded_pid(opt,0x12345679u),"direct PID exclusion policy");
    std::cout<<"WILD_PID_EXCLUSION_TEST status=PASS"<<std::endl;
}
static void check_limits(const SearchOptions& opt){
    require(opt.excludedPids.size()<=426u,"too many excluded PIDs");
    require(opt.horizon>=1024u&&opt.horizon<=maxWildHorizon,"wild horizon outside bounds");
    require(opt.attemptLimit>=2u&&opt.attemptLimit<=maxWildAttempts,"wild attempts outside bounds");
    require(opt.startDelay<=opt.horizon,"resume delay exceeds horizon");
    require(opt.replayDelay==0xffffffffu||opt.replayDelay<=opt.horizon,"direct replay delay exceeds horizon");
}
static U gender_of(U pid,U ratio){return ratio==255u?3u:ratio==254u?2u:ratio==0u?1u:((pid&255u)<ratio?2u:1u);}
static bool gender_fits(Pair p,const SearchOptions& opt){return !opt.gender||gender_of(p.pid,opt.genderRatio)==opt.gender;}
static bool actual_fits(const Mon& m,const SearchOptions& opt){return (!opt.shinyOnly||starter42::is_shiny(m.pid,m.ot))&&target_fits({m.pid,m.ivs},opt.profile,opt.minimumTotal)&&gender_fits({m.pid,m.ivs},opt)&&(opt.abilitySlot==2u||m.abilitySlot==opt.abilitySlot);}
struct IdlePrefix{U frames=0,draws=0,encDraws=0,encChanges=0,mainStart=0,encStart=0;};
static void export_wild_record(const std::filesystem::path& output,mCore* c){
    std::ofstream pk(output/"verified-wild.pk3",std::ios::binary|std::ios::out);
    for(U i=0;i<100u;++i)pk.put(char(uint8_t(c->rawRead8(c,enemyAddr+i,0))));
    pk.close();require(bool(pk),"wild PK3 diagnostic export failed");
}
static bool prefix_replay(const Trial& branch,const Trial& full,const IdlePrefix& idle){
    if(!branch.observed||!full.observed||!starter42::same(branch.mon,full.mon)||
        !branch.mainOk||!branch.encOk||!full.mainOk||!full.encOk||
        full.mainStart!=idle.mainStart||full.encStart!=idle.encStart||
        full.mainEnd!=branch.mainEnd||full.encEnd!=branch.encEnd||
        full.frames!=uint64_t(idle.frames)+branch.frames||full.mainDraws!=uint64_t(idle.draws)+branch.mainDraws||
        full.encDraws!=uint64_t(idle.encDraws)+branch.encDraws||full.encChanges!=uint64_t(idle.encChanges)+branch.encChanges||
        full.firstValid!=idle.frames+branch.firstValid||full.flags!=branch.flags)return false;
    // Compare unique PID/IV correlations with offsets adjusted to original start.
    for(U k=0;k<6u;++k){
        if(branch.hits[k].count!=full.hits[k].count)return false;
        if(branch.hits[k].count&&full.hits[k].offset!=uint64_t(idle.draws)+branch.hits[k].offset)return false;
    }
    return true;
}
static bool screen_parity(const Trial& early,const Trial& full){
    if(!early.observed||!full.observed||!starter42::same(early.mon,full.mon)
        ||!early.mainOk||!early.encOk||!full.mainOk||!full.encOk
        ||early.mainStart!=full.mainStart||early.encStart!=full.encStart
        ||early.firstValid!=full.firstValid||early.frames>full.frames
        ||early.mainDraws>full.mainDraws||early.encDraws>full.encDraws
        ||!equal_hits(early.hits,full.hits))return false;
    return true;
}
static std::vector<U> shiny_offsets(U origin,U ot){
    std::vector<U> offsets;offsets.reserve(530000u);
    U tx=(ot&65535u)^(ot>>16u);
    auto visit=[&](U first){
        U pre=starter42::previous(first);
        require(starter42::is_shiny(starter42::predict(pre).pid,ot),"wild shiny prefix false positive");
        offsets.push_back(starter42::cycle_distance(origin,pre));
    };
    for(U lo=0;lo<65536u;++lo)starter42::enumerate_low(lo,tx,visit);
    std::sort(offsets.begin(),offsets.end());
    require(std::adjacent_find(offsets.begin(),offsets.end())==offsets.end(),"wild shiny offset duplicate");
    return offsets;
}
// B72: shared PID/IV generation for the three supported wild methods.
static bool any_profile(U seed,const SearchOptions& opt){
    U a=starter42::next(seed),b=starter42::next(a);
    U pid=(a>>16u)|(b&0xffff0000u);
    if(!starter42::nature_ok({pid,0u},opt.profile)||!gender_fits({pid,0u},opt))return false;
    U v=starter42::next(b),w=starter42::next(v),x=starter42::next(w);
    U lo=(v>>16u)&32767u,mid=(w>>16u)&32767u,hi=(x>>16u)&32767u;
    for(U packed:{lo|(mid<<15u),mid|(hi<<15u),lo|(hi<<15u)})
        if(target_fits({pid,packed},opt.profile,opt.minimumTotal))return true;
    return false;
}
// B69: bounded streaming window for non-shiny-only profiles.
struct CompetitiveWindow{
    U origin;
    uint64_t cursor=0;
    U seed;
    U previousStart=0,previousWidth=0;
    bool initialized=false;
    std::vector<U> offsets;
    explicit CompetitiveWindow(U root):origin(root),seed(root){offsets.reserve(513);}
    void update(U start,U width,const SearchOptions& opt){
        require(uint64_t(start)+width<=0xffffffffull,"competitive window exceeds RNG cycle");
        if(initialized&&start==previousStart&&width==previousWidth)return;
        require(!initialized||start>=previousStart,"competitive window must advance monotonically");
        require(!initialized||uint64_t(start)+width>=uint64_t(previousStart)+previousWidth,"competitive window end must advance monotonically");
        initialized=true;previousStart=start;previousWidth=width;
        offsets.erase(offsets.begin(),std::lower_bound(offsets.begin(),offsets.end(),start));
        if(cursor<start){cursor=start;seed=starter42::jump(origin,start);}
        while(cursor<=uint64_t(start)+width){
            if(any_profile(seed,opt))offsets.push_back(U(cursor));
            ++cursor;seed=starter42::next(seed);
        }
    }
};
static void competitive_window_test(){
    SearchOptions opt;opt.shinyOnly=false;
    for(U nature:{25u,10u}){
        opt.profile.nature=nature;
        opt.minimumTotal=nature==25u?0u:130u;
        CompetitiveWindow stream(0x12345678u);
        for(U start:{0u,0u,1u,17u,512u,513u,513u,1000000u,0xfffffdffu}){
            stream.update(start,512u,opt);
            std::vector<U> expected;
            for(U k=0;k<=512u;++k){
                U seed=starter42::jump(stream.origin,start+k);
                bool any=false;
                for(U method:{1u,2u,4u}){auto p=candidate(seed,method,false);if(target_fits(p,opt.profile,opt.minimumTotal)&&gender_fits(p,opt))any=true;}
                if(any)expected.push_back(start+k);
            }
            require(stream.offsets==expected,"competitive rolling window parity");
        }
    }
    // Independent old-method parity under varied IV limits and gender filters.
    for(U nature:{0u,13u,25u})for(U min:{0u,20u,31u})for(U gender:{0u,1u,2u}){
        opt.profile.nature=nature;opt.profile.minimum.fill(min);opt.profile.maximum.fill(31u);
        opt.profile.maximum[1]=min;opt.minimumTotal=min*6u;opt.gender=gender;opt.genderRatio=127u;
        U seed=0x12345678u;
        for(U i=0;i<4096u;++i){
            bool expected=false;
            for(U method:{1u,2u,4u}){auto p=candidate(seed,method,false);if(target_fits(p,opt.profile,opt.minimumTotal)&&gender_fits(p,opt))expected=true;}
            require(any_profile(seed,opt)==expected,"shared wild candidate parity");
            seed=starter42::next(seed);
        }
    }
    std::cout<<"COMPETITIVE_WINDOW_TEST status=PASS"<<std::endl;
}
struct WindowPick{U offset=0;Pair value{};};
static bool matches_window(const std::vector<WindowPick>& candidates,const Trial& t){
    if(!t.observed||!t.mainOk)return false;
    for(U k:{0u,2u,4u})if(t.hits[k].count==1u)
        for(const auto& p:candidates)
            if(p.offset==t.hits[k].offset&&starter42::match(p.value,t.mon))return true;
    return false;
}
// B58: independent private native cores; coordinator alone owns the timeline,
// job order, logging and final verification. Batch jobs are immutable.
struct ScreenJob{
    std::shared_ptr<const std::vector<uint8_t>> snapshot;
    IdlePrefix idle{};
    U delay=0,cadence=16,main=0,enc=0;
    std::vector<WindowPick> frozen;
};
class ScreenPool{
    const std::vector<uint8_t>& rom;
    const std::vector<uint8_t>& bios;
    U axis;
    std::vector<std::unique_ptr<Instance>> cores;
    std::vector<std::thread> threads;
    std::vector<std::exception_ptr> errors;
    std::mutex mutex;
    std::condition_variable work,done;
    uint64_t epoch=0;
    bool stop=false;
    U active=0,finished=0;
    const std::vector<ScreenJob>* jobs=nullptr;
    std::vector<Trial>* outcomes=nullptr;
    void worker(U w){
        uint64_t seen=0;
        std::unique_lock<std::mutex> lock(mutex);
        for(;;){
            work.wait(lock,[&]{return stop||epoch!=seen;});
            if(stop)return;
            seen=epoch;
            if(w>=active)continue;
            auto* in=jobs;auto* out=outcomes;U stride=active;
            lock.unlock();
            try{
                for(size_t i=w;i<in->size();i+=stride){
                    const auto& job=(*in)[i];
                    (*out)[i]=run(rom,*job.snapshot,bios,0u,axis,job.cadence,-1,true,cores[w].get());
                }
            }catch(...){errors[w]=std::current_exception();}
            lock.lock();if(++finished==active)done.notify_one();
        }
    }
    void shutdown(){
        {std::lock_guard<std::mutex> lock(mutex);stop=true;}
        work.notify_all();for(auto& t:threads)if(t.joinable())t.join();
    }
public:
    ScreenPool(const std::vector<uint8_t>& r,const std::vector<uint8_t>& s,
            const std::vector<uint8_t>& b,U a,U n):rom(r),bios(b),axis(a),errors(n){
        require(n>0u,"screen pool requires workers");
        for(U i=0;i<n;++i)cores.push_back(std::make_unique<Instance>(r,-1,s,b,true));
        if(n>1u){
            threads.reserve(n);
            try{for(U w=0;w<n;++w)threads.emplace_back([this,w]{worker(w);});}
            catch(...){shutdown();throw;}
        }
    }
    ~ScreenPool(){shutdown();}
    U size()const{return U(cores.size());}
    std::vector<Trial> execute(const std::vector<ScreenJob>& batch){
        std::vector<Trial> out(batch.size());
        if(batch.empty())return out;
        if(cores.size()==1u){
            for(size_t i=0;i<batch.size();++i)
                out[i]=run(rom,*batch[i].snapshot,bios,0u,axis,batch[i].cadence,-1,true,cores[0].get());
            return out;
        }
        std::unique_lock<std::mutex> lock(mutex);
        jobs=&batch;outcomes=&out;active=U(std::min(batch.size(),cores.size()));finished=0;
        std::fill(errors.begin(),errors.end(),std::exception_ptr{});
        ++epoch;work.notify_all();done.wait(lock,[&]{return finished==active;});
        jobs=nullptr;outcomes=nullptr;
        for(auto& e:errors)if(e)std::rethrow_exception(e);
        return out;
    }
};
static bool same_screen(const Trial& a,const Trial& b){
    return replay(a,b)&&a.firstValid==b.firstValid&&a.fieldFrames==b.fieldFrames;
}
struct PoolChoice{U workers=1u;bool valid=false;double serial=0,best=0;};
static PoolChoice tune_pool(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U axis,U cap,bool balanced){
    PoolChoice result{};
    Instance timeline(rom,0,state,bios,true);
    std::vector<ScreenJob> jobs;
    U last=0;
    for(U delay:{0u,1u,3u,4u,7u,16u,19u,31u,47u,64u,127u,256u,511u,768u,1024u,1536u}){
        while(last<delay){timeline.core->setKeys(timeline.core,0);timeline.frame();++last;}
        require(wild49::field(timeline.core)&&!wild49::battle(timeline.core),"pool benchmark left overworld");
        auto snap=std::make_shared<std::vector<uint8_t>>(timeline.core->stateSize(timeline.core));
        require(timeline.core->saveState(timeline.core,snap->data()),"pool benchmark snapshot");
        for(U cadence:{16u,32u}){ScreenJob j;j.snapshot=snap;j.delay=delay;j.cadence=cadence;jobs.push_back(std::move(j));}
    }
    // Independent full native reference for every benchmark schedule.
    std::vector<Trial> full;
    for(const auto& j:jobs)full.push_back(run(rom,*j.snapshot,bios,0u,axis,j.cadence,0));
    std::vector<Trial> baseline;
    U hardware=std::max(1u,std::thread::hardware_concurrency());
    U limit=std::min(24u,std::min(hardware,cap?cap:24u));
    std::vector<U> counts{1u};for(U n:{2u,4u,8u,12u,16u,24u})if(n<=limit)counts.push_back(n);
    if(counts.back()!=limit)counts.push_back(limit);
    std::vector<std::pair<U,double>> passing;
    for(U n:counts){
        ScreenPool pool(rom,state,bios,axis,n);
        std::array<double,3> elapsed{};
        bool parity=true;
        for(U round=0;round<3u;++round){
            auto begin=Clock::now();auto out=pool.execute(jobs);
            elapsed[round]=std::chrono::duration<double>(Clock::now()-begin).count();
            for(size_t i=0;i<jobs.size();++i){
                if(!screen_parity(out[i],full[i]))parity=false;
                if(!baseline.empty()&&!same_screen(out[i],baseline[i]))parity=false;
            }
            if(n==1u&&round==0u)baseline=out;
        }
        std::sort(elapsed.begin(),elapsed.end());double median=elapsed[1];
        if(n==1u){result.serial=median;result.best=median;result.valid=parity;}
        if(parity&&result.valid){passing.emplace_back(n,median);if(median<result.best){result.best=median;result.workers=n;}}
        std::cout<<"WILD_POOL_BENCH workers="<<n<<" schedules="<<jobs.size()<<" rounds=3 parity="<<parity
            <<" median_seconds="<<median<<" encounters_per_second="<<jobs.size()/median
            <<" speedup="<<result.serial/median<<std::endl;
        if(n==1u&&!parity)break;
    }
    U fastestWorkers=result.workers;double fastestSeconds=result.best;
    // Balanced mode selects the smallest passing count with at least 93% of peak throughput.
    if(balanced&&result.valid)for(const auto& p:passing){if(p.second<=fastestSeconds/0.93){result.workers=p.first;result.best=p.second;break;}}
    std::cout<<"WILD_POOL_SELECTED policy="<<(balanced?"balanced":"maximum")<<" fastest_workers="<<fastestWorkers
        <<" fastest_seconds="<<fastestSeconds<<" workers="<<result.workers<<" valid="<<result.valid
        <<" serial_seconds="<<result.serial<<" selected_seconds="<<result.best
        <<" speedup="<<(result.best>0?result.serial/result.best:0.0)
        <<" (screening only, not end-to-end search)"<<std::endl;
    return result;
}
static void log_target_trace(const InstructionForecast& f,U lead){
    std::cout<<"WILD_TARGET_TRACE lead="<<lead<<" prefix_frame="<<f.prefixFrame<<" final_frame="<<f.finalFrame
        <<" entry_frame="<<f.entryFrame<<" entry="<<f.entry<<" args_valid="<<f.args<<" returned="<<f.returned
        <<" native_reference_match="<<f.nativeMatch<<" identity_match="<<f.identity<<" species="<<f.species
        <<" level="<<f.level<<" nature="<<f.nature<<" baseline_candidates="<<f.baselineCount
        <<" expanded_candidates="<<f.expandedCount<<" baseline_pid="<<f.baselinePid<<" expanded_pid="<<f.expandedPid
        <<" baseline_match="<<f.baselineMatch<<" expanded_match="<<f.expandedMatch
        <<" entry_rng_in_reference="<<f.entryRngKnown<<" entry_draw_offset="<<f.entryDrawOffset
        <<" return_rng_in_reference="<<f.returnRngKnown<<" return_draws="<<f.returnDraws<<" steps="<<f.steps
        <<" event_aligned="<<f.aligned<<" event_calls="<<f.eventCalls<<" boundary_checks="<<f.boundaryChecks
        <<" boundary_mismatches="<<f.boundaryMismatches<<" first_mismatch_frame="<<f.firstMismatchFrame
        <<" entry_pc_seen="<<f.entryPcSeen<<" wrong_enemy_pointer="<<f.wrongPointer<<std::endl;
}
static bool strict_trace(const InstructionForecast& f){
    return f.entry&&f.args&&f.returned&&f.nativeMatch&&f.identity&&f.entryRngKnown&&f.returnRngKnown&&f.expandedMatch
        &&(!f.aligned||(f.boundaryChecks>0u&&f.boundaryMismatches==0u));
}
// Direct RNG uses the bounded expanded forecast frozen at function entry.
// Unlike baseline-only calibration, it permits a modeled extra RNG draw,
// but only with exact native identity and event-aligned frame oracle parity.
static bool calibration_trace(const InstructionForecast& f,bool direct){
    return f.aligned&&f.entryPcSeen>0u&&f.wrongPointer==0u&&strict_trace(f)
        &&(direct||f.baselineMatch);
}
static void calibration_policy_test(){
    InstructionForecast f{};
    f.entry=f.args=f.returned=f.nativeMatch=f.identity=f.entryRngKnown=f.returnRngKnown=f.expandedMatch=f.aligned=true;
    f.entryPcSeen=1u;f.boundaryChecks=5u;
    // Route 1 trace: exact expanded match, baseline miss, zero boundary mismatches.
    require(calibration_trace(f,true)&&!calibration_trace(f,false),"direct expanded-only calibration");
    f.baselineMatch=true;
    require(calibration_trace(f,true)&&calibration_trace(f,false),"baseline calibration");
    f.baselineMatch=false;
    f.expandedMatch=false;require(!calibration_trace(f,true),"reject unmodeled PID/IV");f.expandedMatch=true;
    f.nativeMatch=false;require(!calibration_trace(f,true),"reject native mismatch");f.nativeMatch=true;
    f.identity=false;require(!calibration_trace(f,true),"reject identity mismatch");f.identity=true;
    f.returnRngKnown=false;require(!calibration_trace(f,true),"reject RNG discontinuity");f.returnRngKnown=true;
    f.boundaryMismatches=1u;require(!calibration_trace(f,true),"reject frame boundary mismatch");f.boundaryMismatches=0u;
    f.boundaryChecks=0u;require(!calibration_trace(f,true),"reject absent boundary oracle");f.boundaryChecks=5u;
    f.aligned=false;require(!calibration_trace(f,true),"reject legacy unaligned trace");f.aligned=true;
    f.wrongPointer=1u;require(!calibration_trace(f,true),"reject wrong enemy pointer");
    std::cout<<"WILD_DIRECT_CALIBRATION_POLICY_TEST status=PASS"<<std::endl;
}
// B70: opt into headless idle only after exact serialized checkpoints and
// per-frame game/RNG parity against the original rendered path. Existing
// independent full replay and target verification remain mandatory.
static const char* idle_mode_name(int mode){return mode==-1?"headless":mode==7?"frameskip7":"rendered";}
static int select_idle_mode(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U horizon,bool direct){
    if(direct||horizon<65536u)return 0;
    // Compare each candidate with an independent rendered core. No native
    // frame skipping: frameskip7 suppresses video output, not CPU execution.
    int selected=0;double bestRatio=1.0;
    for(int mode:{-1,7}){
        Instance full(rom,0,state,bios,true),candidateCore(rom,mode,state,bios,true);
        auto* a=full.core;auto* b=candidateCore.core;
        std::vector<uint8_t> x(a->stateSize(a)),y(b->stateSize(b));
        double fullSeconds=0,candidateSeconds=0;
        bool parity=x.size()==y.size();
        for(U delay=0;parity&&delay<=1024u;++delay){
            if(delay){
                auto t=Clock::now();
                if(delay&1u){
                    full.frame();fullSeconds+=std::chrono::duration<double>(Clock::now()-t).count();
                    t=Clock::now();candidateCore.frame();candidateSeconds+=std::chrono::duration<double>(Clock::now()-t).count();
                }else{
                    candidateCore.frame();candidateSeconds+=std::chrono::duration<double>(Clock::now()-t).count();
                    t=Clock::now();full.frame();fullSeconds+=std::chrono::duration<double>(Clock::now()-t).count();
                }
            }
            parity=a->rawRead32(a,starter42::rngAddr,0)==b->rawRead32(b,starter42::rngAddr,0)
                &&a->rawRead32(a,encAddr,0)==b->rawRead32(b,encAddr,0)
                &&battle(a)==battle(b)&&field(a)==field(b);
            if(parity&&(delay==0u||delay==3u||delay==47u||delay==256u||delay==1024u)){
                require(a->saveState(a,x.data())&&b->saveState(b,y.data()),"idle mode calibration snapshot failed");
                parity=x==y;
            }
        }
        double ratio=fullSeconds>0?candidateSeconds/fullSeconds:1.0;
        if(parity&&candidateSeconds>0&&ratio<bestRatio*0.97){selected=mode;bestRatio=ratio;}
        std::cout<<"WILD_IDLE_BENCH mode="<<idle_mode_name(mode)<<" parity="<<parity
            <<" rendered_seconds="<<fullSeconds<<" candidate_seconds="<<candidateSeconds<<" ratio="<<ratio<<std::endl;
    }
    std::cout<<"WILD_IDLE_MODE selected="<<idle_mode_name(selected)<<" ratio="<<bestRatio<<std::endl;
    return selected;
}
static int targeted_search(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U axis,U ot,const SearchOptions& opt){
    auto totalStart=Clock::now();
    constexpr U window=512u;
    int idleMode=select_idle_mode(rom,state,bios,opt.horizon,opt.replayDelay!=0xffffffffu);
    Instance idleCore(rom,idleMode,state,bios,true);auto* c=idleCore.core;
    IdlePrefix idle{};idle.mainStart=c->rawRead32(c,starter42::rngAddr,0);idle.encStart=c->rawRead32(c,encAddr,0);
    U main=idle.mainStart,enc=idle.encStart;
    std::vector<U> offsets;
    CompetitiveWindow competitive(main);
    if(opt.shinyOnly){
    auto indexStart=Clock::now();offsets=shiny_offsets(main,ot);
    // Independently check the sorted index over a contiguous initial slice.
    std::vector<U> brute;U seed=main;
    for(U i=0;i<=65536u;++i){if(starter42::is_shiny(starter42::predict(seed).pid,ot))brute.push_back(i);seed=starter42::next(seed);}
    auto stop=std::upper_bound(offsets.begin(),offsets.end(),65536u);
    require(std::vector<U>(offsets.begin(),stop)==brute,"wild shiny index bounded parity");
    const auto fullShinyCount=offsets.size();
    std::cout<<"WILD_SEARCH_INDEX full_period_shiny_offsets="<<fullShinyCount<<" bounded_parity=match seconds="
        <<std::chrono::duration<double>(Clock::now()-indexStart).count()<<std::endl;
    // Nature/IV constraints are mathematically applied before any movement.
    // Keep an offset when ANY supported method can satisfy every constraint.
    // Species cannot be inferred from the PID/IV state alone.
    auto profileStart=Clock::now();
    std::array<uint64_t,3> byMethod{};
    uint64_t qualifiedRecords=0;
    std::vector<U> qualified;qualified.reserve(offsets.size());
    constexpr U methods[]={1u,2u,4u};
    for(U offset:offsets){
        U pre=starter42::jump(main,offset);bool any=false;
        for(U k=0;k<3u;++k){
            auto p=candidate(pre,methods[k],false);
            if(target_fits(p,opt.profile,opt.minimumTotal)&&gender_fits(p,opt)){++byMethod[k];++qualifiedRecords;any=true;}
        }
        if(any)qualified.push_back(offset);
    }
    // Independently enumerate the same bounded slice without using the index.
    std::vector<U> profileBrute;seed=main;
    for(U i=0;i<=65536u;++i){
        if(starter42::is_shiny(starter42::predict(seed).pid,ot)){
            bool any=false;
            for(U method:methods)if(target_fits(candidate(seed,method,false),opt.profile,opt.minimumTotal)&&gender_fits(candidate(seed,method,false),opt))any=true;
            if(any)profileBrute.push_back(i);
        }
        seed=starter42::next(seed);
    }
    auto qualifiedStop=std::upper_bound(qualified.begin(),qualified.end(),65536u);
    require(std::vector<U>(qualified.begin(),qualifiedStop)==profileBrute,"wild competitive index bounded parity");
    offsets.swap(qualified);
    std::cout<<"WILD_PROFILE nature="<<opt.profile.nature<<" min_total="<<opt.minimumTotal<<" species="<<opt.species<<" gender="<<opt.gender<<" gender_ratio="<<opt.genderRatio<<" ability_slot="<<opt.abilitySlot<<" order=HP,Atk,Def,SpA,SpD,Spe";
    for(U k=0;k<6u;++k)std::cout<<" iv"<<k<<"="<<opt.profile.minimum[k]<<":"<<opt.profile.maximum[k];
    std::cout<<std::endl;
    std::cout<<"WILD_PROFILE_INDEX shiny_offsets="<<fullShinyCount<<" qualified_offsets="<<offsets.size()
        <<" qualified_method_records="<<qualifiedRecords<<" H1="<<byMethod[0]<<" H2="<<byMethod[1]<<" H4="<<byMethod[2]
        <<" bounded_parity=match seconds="<<std::chrono::duration<double>(Clock::now()-profileStart).count()
        <<" status="<<(offsets.empty()?"IMPOSSIBLE_IN_SUPPORTED_PID_IV_MODEL":"FEASIBLE_IN_SUPPORTED_PID_IV_MODEL")
        <<" (not species, ability or practical reachability)"<<std::endl;
    if(offsets.empty()){
        std::cout<<"WILD_TARGET_SUMMARY status=NO_MATHEMATICAL_PROFILE_MATCH (supported low-high H1/H2/H4 only)"<<std::endl;
        return 0;
    }
    }else{
        competitive_window_test();
        std::cout<<"WILD_PROFILE_INDEX shiny_required=0 strategy=rolling_window full_cycle_feasibility=not_tested"<<std::endl;
    }
    bool direct=opt.replayDelay!=0xffffffffu;
    require(!opt.benchmarkOnly||!direct,"benchmark only requires blank known replay delay");
    PoolChoice choice{};
    if(!direct&&(opt.workers!=1u||opt.benchmarkOnly))choice=tune_pool(rom,state,bios,axis,opt.workers,opt.balanced);
    if(opt.benchmarkOnly)return choice.valid?0:2;
    U selected=choice.valid?choice.workers:1u;
    std::unique_ptr<ScreenPool> pool;
    if(selected>1u)pool=std::make_unique<ScreenPool>(rom,state,bios,axis,selected);
    std::vector<uint8_t> snapshot(c->stateSize(c));
    Instance screeningCore(rom,-1,state,bios,true);
    bool fastScreen=direct||opt.workers==1u||choice.valid;U screenChecks=0,screenMatches=0,screened=0,fullRuns=0;
    uint64_t screenFrames=0,controlEarlyFrames=0,controlFullFrames=0;
    U tested=0,eligible=0,filtered=0,observed=0,outside=0,controls=0,controlMatches=0,shinySeen=0;
    U lastDelay=0,rejectedSpecies=0,rejectedProfile=0;bool verified=false,invalid=false;auto begin=Clock::now();
    double screenWall=0,flushWall=0,controlWall=0;
    size_t shinyFirst=0,shinyLast=0;

    require(opt.startDelay<=opt.horizon,"resume delay exceeds horizon");
    require(!direct||opt.replayDelay<=opt.horizon,"direct replay delay exceeds horizon");
    std::cout<<"WILD_SEARCH_PLAN horizon="<<opt.horizon<<" max_native_attempts="<<opt.attemptLimit
        <<" candidate_draw_window=0:"<<window<<" cadences=16,32 species_filter="<<opt.species
        <<" shiny_required="<<opt.shinyOnly<<" direct_replay="<<direct<<" replay_delay="<<(direct?opt.replayDelay:0u)
        <<" resume_delay="<<opt.startDelay<<" workers="<<selected<<" (heuristic; not exhaustive reachability)"<<std::endl;
    std::vector<ScreenJob> pendingJobs;
    const size_t batchLimit=selected>1u?size_t(selected)*4u:1u;
    pendingJobs.reserve(batchLimit);
    U dispatched=0,discarded=0,batches=0,lastConsumedDelay=0,lastConsumedCadence=0;
    auto consume=[&](const ScreenJob& job,Trial t,bool early){
        const auto& snapshot=*job.snapshot;const auto& idle=job.idle;
        U delay=job.delay,cadence=job.cadence,main=job.main,enc=job.enc;
        const auto& frozen=job.frozen;
        ++tested;lastConsumedDelay=delay;lastConsumedCadence=cadence;
        if(early){
            ++screened;screenFrames+=t.frames;
            bool check=!t.observed||!t.mainOk||!t.encOk||starter42::is_shiny(t.mon.pid,ot)||(!opt.shinyOnly&&(!opt.species||t.mon.species==opt.species)&&actual_fits(t.mon,opt))||tested%128u==0u;
            if(check){
                auto fullBranch=run(rom,snapshot,bios,0u,axis,cadence,-1);++fullRuns;
                bool ok=screen_parity(t,fullBranch);++screenChecks;if(ok)++screenMatches;
                if(!ok){
                    std::cout<<"WILD_SCREEN_MISMATCH delay="<<delay<<" cadence="<<cadence<<" status=VALIDATION_FAILED"<<std::endl;
                    invalid=true;return;
                }
                t=fullBranch;
            }
        }else ++fullRuns;
                    if(t.observed){
                        ++observed;
                        if(t.mon.ot!=ot||t.mainStart!=main||t.encStart!=enc||!t.mainOk||!t.encOk){invalid=true;return;}
                        U hits=0,offset=0;
                        for(U k:{0u,2u,4u}){hits+=t.hits[k].count;if(t.hits[k].count)offset=t.hits[k].offset;}
                        if(hits!=1u||offset>window)++outside;
                        const bool shiny=starter42::is_shiny(t.mon.pid,ot);
                        if(shiny)++shinySeen;
                        if(shiny||!opt.shinyOnly){
                            if(opt.species&&t.mon.species!=opt.species){++rejectedSpecies;return;}
                            if(!actual_fits(t.mon,opt)){
                                ++rejectedProfile;return;
                            }
                            bool predicted=matches_window(frozen,t);
                            std::cout<<"WILD_TARGET_CANDIDATE delay="<<delay<<" cadence="<<cadence<<" species="<<t.mon.species
                                <<" level="<<t.mon.level<<" nature="<<t.mon.pid%25u<<" frozen_window_match="<<predicted
                                <<" predicted_records="<<frozen.size()<<" shiny="<<shiny<<" meets_profile=1";starter42::log_ivs(t.mon.ivs);std::cout<<std::endl;
                            auto verifyStart=Clock::now();
                            std::vector<uint8_t> actionState,resultState;
                            auto full=run(rom,state,bios,delay,axis,cadence,0,false,nullptr,&actionState,opt.outputDir.empty()?nullptr:&resultState);
                            bool repeat=prefix_replay(t,full,idle);
                            double fullSeconds=std::chrono::duration<double>(Clock::now()-verifyStart).count();
                            // This snapshot originates from the independent full original-checkpoint replay,
                            // not the parallel worker. Require exact serialized equality with the search
                            // prefix before attempting the shorter trace; otherwise use original replay.
                            bool snapshotParity=actionState==snapshot&&!actionState.empty();
                            auto traceStart=Clock::now();
                            InstructionForecast f{};bool traceOk=false;
                            bool shortTrace=false;
                            if(predicted&&repeat&&snapshotParity){
                                // t uses branch-relative frames/draws, already tied to full by prefix_replay.
                                f=trace_forecast(rom,actionState,bios,0u,axis,cadence,t,6u,true);
                                std::cout<<"WILD_SHORT_TRACE action_snapshot_parity=1 origin_delay="<<delay<<std::endl;
                                log_target_trace(f,6u);
                                if(strict_trace(f)){traceOk=true;shortTrace=true;}
                            }
                            if(predicted&&repeat&&!traceOk){
                                for(U lead:{6u,12u,24u}){
                                    f=trace_forecast(rom,state,bios,delay,axis,cadence,full,lead,true);
                                    log_target_trace(f,lead);
                                    if(strict_trace(f)){traceOk=true;break;}
                                }
                                if(!traceOk){
                                    // Retain legacy trace only as a diagnostic, not a substitute for aligned verification.
                                    auto legacy=trace_forecast(rom,state,bios,delay,axis,cadence,full,6u,false);
                                    log_target_trace(legacy,6u);
                                }
                            }
                            std::cout<<"WILD_VERIFY_TIMING full_replay_seconds="<<fullSeconds<<" trace_seconds="
                                <<std::chrono::duration<double>(Clock::now()-traceStart).count()
                                <<" action_snapshot_parity="<<snapshotParity<<" short_trace_used="<<shortTrace<<std::endl;
                            bool actualProfile=full.observed&&actual_fits(full.mon,opt)
                                &&(!opt.species||full.mon.species==opt.species);
                            verified=predicted&&repeat&&traceOk&&actualProfile;
                            std::cout<<"WILD_TARGET_VERIFY delay="<<delay<<" cadence="<<cadence<<" prewalk_candidate_match="<<predicted
                                <<" original_checkpoint_replay="<<repeat<<" native_entry_forecast="<<traceOk
                                <<" baseline_match="<<f.baselineMatch<<" expanded_match="<<f.expandedMatch
                                <<" actual_profile_match="<<actualProfile<<" actual_shiny="<<(full.observed&&starter42::is_shiny(full.mon.pid,ot))<<" status="<<(verified?"VERIFIED":"UNVERIFIED")<<std::endl;
                            if(verified&&!opt.outputDir.empty()){
                                require(!resultState.empty(),"missing verified wild battle state");
                                Instance reload(rom,0,resultState,bios,true);auto* rc=reload.core;
                                bool ok=battle(rc)&&rc->rawRead32(rc,flagsAddr,0)==full.flags
                                    &&starter42::same(enemy(rc),full.mon)&&rc->rawRead32(rc,starter42::rngAddr,0)==full.mainEnd
                                    &&rc->rawRead32(rc,encAddr,0)==full.encEnd;
                                std::cout<<"TARGET_RELOAD mode=wild parity="<<ok<<std::endl;
                                if(!ok){verified=false;invalid=true;return;}
                                std::ostringstream report;
                                report<<"mode=wild\nrom_crc32="<<std::hex<<starter42::crc(rom)
                                    <<"\nsource_crc32="<<starter42::crc(state)<<"\ntarget_crc32="<<starter42::crc(resultState)
                                    <<std::dec<<"\ndelay="<<delay<<"\naxis="<<axis<<"\ncadence="<<cadence<<"\nspecies="<<full.mon.species
                                    <<"\nlevel="<<full.mon.level<<"\nnature="<<full.mon.pid%25u<<"\niv_total="<<starter42::iv_total(full.mon.ivs)
                                    <<"\nshiny="<<starter42::is_shiny(full.mon.pid,full.mon.ot)<<"\nexact_profile=1\nverified_reload=1\n";
                                for(U k=0;k<6u;++k)report<<"iv"<<k<<"="<<starter42::display_iv(full.mon.ivs,k)<<"\n";
                                report<<"pid="<<std::hex<<full.mon.pid<<"\not="<<full.mon.ot<<std::dec<<"\nability_slot="<<full.mon.abilitySlot<<"\n";
                                 if(opt.species)report<<"gender="<<gender_of(full.mon.pid,opt.genderRatio)<<"\n";
                                 report<<"acquisition=natural\n";
                                 export_verified_checkpoint(opt.outputDir,resultState,report.str());
                                 export_wild_record(opt.outputDir,rc);
                            }
                            if(!verified)invalid=true;
                            return;
                        }
                    }
    };
    auto flush=[&](){
        if(pendingJobs.empty())return;
        if(invalid||verified){pendingJobs.clear();return;}
        ++batches;
        auto flushStart=Clock::now();
        if(fastScreen&&!direct&&pool){
            auto screenStart=Clock::now();
            auto outcomes=pool->execute(pendingJobs);
            screenWall+=std::chrono::duration<double>(Clock::now()-screenStart).count();
            dispatched+=U(outcomes.size());
            for(size_t i=0;i<outcomes.size();++i){
                if(verified||invalid){discarded+=U(outcomes.size()-i);break;}
                consume(pendingJobs[i],outcomes[i],true);
            }
        }else{
            for(const auto& job:pendingJobs){
                if(verified||invalid)break;
                bool early=fastScreen&&!direct;
                auto screenStart=Clock::now();
                auto t=early?run(rom,*job.snapshot,bios,0u,axis,job.cadence,-1,true,&screeningCore):
                    run(rom,*job.snapshot,bios,0u,axis,job.cadence,-1);
                screenWall+=std::chrono::duration<double>(Clock::now()-screenStart).count();
                ++dispatched;consume(job,t,early);
            }
        }
        pendingJobs.clear();
        flushWall+=std::chrono::duration<double>(Clock::now()-flushStart).count();
    };
    for(U delay=0;delay<=opt.horizon;++delay){
        lastDelay=delay;
        if(delay){
            c->setKeys(c,0);idleCore.frame();++idle.frames;
            U m=c->rawRead32(c,starter42::rngAddr,0),e=c->rawRead32(c,encAddr,0),d=0;
            if(!starter42::distance(main,m,d)||idle.draws>0xffffffffu-window-d){invalid=true;break;}
            idle.draws+=d;
            if(!enc_distance(enc,e,d)||d>0xffffffffu-idle.encDraws){invalid=true;break;}
            idle.encDraws+=d;if(e!=enc)++idle.encChanges;
            main=m;enc=e;
        }
        if(battle(c)||!field(c)){invalid=true;break;}
        bool control=delay==0u||delay==3u||delay==47u||delay==256u||delay==1024u;
        if(!opt.shinyOnly)competitive.update(idle.draws,window,opt);
        const auto& activeOffsets=opt.shinyOnly?offsets:competitive.offsets;
        // The main draw offset never decreases. Skip already expired shiny
        // records instead of repeating binary searches on every idle frame.
        if(opt.shinyOnly){
            while(shinyFirst<offsets.size()&&offsets[shinyFirst]<idle.draws)++shinyFirst;
            shinyLast=std::max(shinyFirst,shinyLast);
            while(shinyLast<offsets.size()&&offsets[shinyLast]<=idle.draws+window)++shinyLast;
        }
        auto first=activeOffsets.begin()+(opt.shinyOnly?shinyFirst:0u);
        auto last=opt.shinyOnly?activeOffsets.begin()+shinyLast:activeOffsets.end();
        if(first==last)++filtered;else ++eligible;
        bool attemptHere=first!=last&&(direct?delay==opt.replayDelay:delay>=opt.startDelay);
        if(!direct&&delay==opt.startDelay)control=true;
        if(control||attemptHere){
            require(c->saveState(c,snapshot.data()),"idle checkpoint snapshot failed");
            if(control){
                flush();if(verified||invalid)break;
                auto controlStart=Clock::now();
                auto branch=run(rom,snapshot,bios,0u,axis,16u,-1);
                auto full=run(rom,state,bios,delay,axis,16u,0);
                bool ok=prefix_replay(branch,full,idle)&&branch.mainStart==main&&branch.encStart==enc&&branch.mon.ot==ot;
                ++controls;if(ok)++controlMatches;
                std::cout<<"WILD_IDLE_CONTROL delay="<<delay<<" parity="<<ok<<" branch_frames="<<branch.frames
                    <<" native_full_frames="<<full.frames<<std::endl;
                if(!ok){invalid=true;break;}
                if(fastScreen){
                    auto early=run(rom,snapshot,bios,0u,axis,16u,-1,true,&screeningCore);
                    auto second=run(rom,snapshot,bios,0u,axis,16u,-1,true,&screeningCore);
                    bool screenOk=screen_parity(early,branch)&&screen_parity(second,branch)&&early.frames==second.frames
                        &&early.mainEnd==second.mainEnd&&early.encEnd==second.encEnd;
                    ++screenChecks;if(screenOk){++screenMatches;controlEarlyFrames+=early.frames;controlFullFrames+=branch.frames;}
                    else fastScreen=false;
                    std::cout<<"WILD_SCREEN_CONTROL delay="<<delay<<" parity="<<screenOk<<" early_frames="<<early.frames
                        <<" full_frames="<<branch.frames<<" screening_enabled="<<fastScreen<<std::endl;
                }
                controlWall+=std::chrono::duration<double>(Clock::now()-controlStart).count();
            }
            if(attemptHere){
                std::vector<WindowPick> frozen;
                for(auto it=first;it!=last;++it){
                    U offset=*it-idle.draws,pre=starter42::jump(main,offset);
                    for(U method:{1u,2u,4u}){
                        auto p=candidate(pre,method,false);
                        if(target_fits(p,opt.profile,opt.minimumTotal)&&gender_fits(p,opt))frozen.push_back({offset,p});
                    }
                }
                auto shared=std::make_shared<const std::vector<uint8_t>>(snapshot);
                for(U cadence:{16u,32u}){
                    if(tested+pendingJobs.size()>=opt.attemptLimit)break;
                    ScreenJob job{shared,idle,delay,cadence,main,enc,frozen};
                    pendingJobs.push_back(std::move(job));
                    if(pendingJobs.size()>=batchLimit)flush();
                    if(verified||invalid)break;
                }
            }
        }
        // Sparse profiles must not leave a potentially matching encounter
        // queued until another distant eligible window fills the batch.
        if(!pendingJobs.empty()&&(!attemptHere||delay-pendingJobs.front().delay>=64u))flush();
        if(tested+pendingJobs.size()>=opt.attemptLimit||delay==opt.horizon||(direct&&delay==opt.replayDelay))flush();
        if((delay%2048u)==0u||verified||invalid||tested>=opt.attemptLimit){
            std::string nextGap="unknown";
            if(opt.shinyOnly&&shinyFirst<offsets.size()){
                U nextOffset=offsets[shinyFirst];
                nextGap=std::to_string(nextOffset>idle.draws+window?nextOffset-idle.draws-window:0u);
            }
            std::cout<<"WILD_SEARCH_PROGRESS idle_delay="<<delay<<" eligible_delays="<<eligible<<" filtered_delays="<<filtered
                <<" native_attempts="<<tested<<" queued="<<pendingJobs.size()<<" observed="<<observed<<" outside_window_or_ambiguous="<<outside
                <<" rng_draws="<<idle.draws<<" idle_mode="<<idle_mode_name(idleMode)
                <<" next_window_rng_gap="<<nextGap
                <<" seconds="<<std::chrono::duration<double>(Clock::now()-begin).count()<<std::endl;
        }
        if(verified||invalid||tested>=opt.attemptLimit||(direct&&delay==opt.replayDelay))break;
    }
    if(!invalid&&!verified)flush();
    std::cout<<"WILD_POOL_SUMMARY selected_workers="<<selected<<" batches="<<batches<<" dispatched="<<dispatched
        <<" consumed="<<tested<<" discarded_after_stop="<<discarded
        <<" last_consumed_delay="<<lastConsumedDelay<<" last_consumed_cadence="<<lastConsumedCadence<<std::endl;
    double searchWall=std::chrono::duration<double>(Clock::now()-begin).count();
    double timelineWall=std::max(0.0,searchWall-flushWall-controlWall);
    std::cout<<"WILD_TIMING persistent_workers="<<(pool?selected:0u)
        <<" timeline_and_prefilter_seconds="<<timelineWall<<" screening_seconds="<<screenWall
        <<" batch_verification_seconds="<<std::max(0.0,flushWall-screenWall)
        <<" control_seconds="<<controlWall<<" wall_seconds="<<searchWall
        <<" idle_frames_per_wall_second="<<(searchWall>0?double(idle.frames)/searchWall:0.0)<<std::endl;
    const char* status=verified?"VERIFIED":invalid?"VALIDATION_FAILED":tested>=opt.attemptLimit?"ATTEMPT_LIMIT":"NO_TARGET_IN_SEARCH";
    std::cout<<"WILD_TARGET_SUMMARY status="<<status<<" last_delay="<<lastDelay<<" eligible_delays="<<eligible
        <<" filtered_delays="<<filtered<<" native_attempts="<<tested<<" observed="<<observed<<" shiny_seen="<<shinySeen
        <<" outside_window_or_ambiguous="<<outside<<" species_rejected="<<rejectedSpecies<<" profile_rejected="<<rejectedProfile<<" idle_controls="<<controls<<" idle_controls_matched="<<controlMatches
        <<" seconds="<<std::chrono::duration<double>(Clock::now()-begin).count()
        <<" total_seconds_including_index_and_tuning="<<std::chrono::duration<double>(Clock::now()-totalStart).count()
        <<" (bounded prefilter plus native input testing; no live save or memory edits)"<<std::endl;
    std::cout<<"WILD_SCREEN_SUMMARY checks="<<screenChecks<<" matched="<<screenMatches<<" early_attempts="<<screened
        <<" full_attempts="<<fullRuns<<" early_frames="<<screenFrames<<" control_early_frames="<<controlEarlyFrames
        <<" control_full_frames="<<controlFullFrames<<" enabled="<<fastScreen
        <<" (negative screening experimental; all accepted targets fully replayed)"<<std::endl;
    return invalid?2:0;
}
// Direct wild is experimental. Species/level/nature are chosen by the
// real encounter routine before its entry; only the main RNG is changed.
// Native replay and reload remain mandatory. No party/save writes.
struct DirectEntry {
    std::vector<uint8_t> state;
    U species=0,level=0,nature=0,delay=0,cadence=0;
};
struct DirectResult {
    Mon mon{};U mainEnd=0,encEnd=0,frames=0;std::vector<uint8_t> state;
};
static DirectResult direct_entry_run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& bios,
        const DirectEntry& entry,U seed){
    DirectResult out;
    Instance inst(rom,0,entry.state,bios,true);auto* c=inst.core;
    auto* cpu=static_cast<ARMCore*>(c->cpu);
    if(cpu->executionMode!=MODE_THUMB||U(cpu->gprs[15])-2u!=0x0803ddacu
        ||U(cpu->gprs[0])!=enemyAddr||U(cpu->gprs[1])!=entry.species)return out;
    c->rawWrite32(c,starter42::rngAddr,0,seed);
    require(c->rawRead32(c,starter42::rngAddr,0)==seed,"wild direct seed readback failed");
    Mon pending{};
    for(U i=0;i<240u;++i){
        c->setKeys(c,0);inst.frame();++out.frames;
        if(!battle(c))continue;
        if(c->rawRead32(c,flagsAddr,0)!=0u)return out;
        Mon mon=enemy(c);
        if(mon.valid&&starter42::same(mon,pending)){
            out.mon=mon;out.mainEnd=c->rawRead32(c,starter42::rngAddr,0);
            out.encEnd=c->rawRead32(c,encAddr,0);
            out.state.resize(c->stateSize(c));
            require(c->saveState(c,out.state.data()),"wild direct snapshot failed");return out;
        }
        pending=mon;
    }
    return out;
}
static int direct_wild_search(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U axis,U ot,const SearchOptions& opt){
    require(opt.shinyOnly&&!opt.outputDir.empty()&&!opt.benchmarkOnly&&opt.replayDelay==0xffffffffu,
        "direct wild requires shiny target, fresh output and no known delay");
    // Find exact candidate PID/IV seeds once across the complete main RNG cycle.
    // This is not a complete encounter-slot model. Native entry selection below
    // must actually produce the desired species and nature.
    std::array<std::vector<U>,25> seeds;
    U excluded=0;
    auto offsets=shiny_offsets(0u,ot);
    for(U offset:offsets){
        U seed=pfbridge::advance(0u,offset);U pid=candidate(seed,1u,false).pid;
        if(excluded_pid(opt,pid)){++excluded;continue;}
        U nature=pid%25u;
        if(seeds[nature].size()>=64u)continue;
        for(U method:{1u,2u,4u}){
            auto p=candidate(seed,method,false);
            if(target_fits(p,opt.profile,opt.minimumTotal)&&gender_fits(p,opt)
               &&(opt.abilitySlot==2u||(p.pid&1u)==opt.abilitySlot)){
                seeds[nature].push_back(seed);break;
            }
        }
    }
    U total=0;for(const auto& list:seeds)total+=U(list.size());
    std::cout<<"WILD_DIRECT_INDEX candidate_seeds_retained="<<total<<" excluded_existing_pid_candidates="<<excluded<<" excluded_pids="<<opt.excludedPids.size()<<std::endl;
    if(!total){std::cout<<"WILD_TARGET_SUMMARY status=NO_MATHEMATICAL_PROFILE_MATCH (supported H1/H2/H4 PID/IV model)\n";return 0;}
    U attempted=0,entryCount=0;
    const U cap=std::min(opt.attemptLimit,256u);
    for(U delay=0;delay<256u&&attempted<cap;++delay)for(U cadence:{16u,32u}){
        if(attempted>=cap)break;
        if(delay>opt.horizon)break;
        auto natural=run(rom,state,bios,delay,axis,cadence,0);
        if(!natural.observed||natural.mon.ot!=ot||(opt.species&&natural.mon.species!=opt.species))continue;
        U nature=natural.mon.pid%25u;
        if(seeds[nature].empty())continue;
        DirectEntry entry;entry.delay=delay;entry.cadence=cadence;
        auto f=trace_forecast(rom,state,bios,delay,axis,cadence,natural,6u,true,&entry.state);
        if(!calibration_trace(f,true)||entry.state.empty())continue;
        entry.species=f.species;entry.level=f.level;entry.nature=f.nature;
        if(entry.nature!=nature||entry.species!=natural.mon.species)continue;
        // A seed-preserving control checks that the instruction checkpoint can
        // actually resume, before attempting any manipulated candidate.
        U original=pfbridge::advance(natural.mainStart,f.entryDrawOffset);
        auto control=direct_entry_run(rom,bios,entry,original);
        if(!starter42::same(control.mon,natural.mon))continue;
        ++entryCount;
        for(U seed:seeds[nature]){
            if(attempted>=cap)break;
            ++attempted;
            auto a=direct_entry_run(rom,bios,entry,seed);
            if(!a.mon.valid||a.mon.ot!=ot||a.mon.species!=entry.species||a.mon.level!=entry.level
                ||excluded_pid(opt,a.mon.pid)||!actual_fits(a.mon,opt))continue;
            bool predicted=false;
            for(U method:{1u,2u,4u})if(starter42::match(candidate(seed,method,false),a.mon))predicted=true;
            if(!predicted)continue;
            auto b=direct_entry_run(rom,bios,entry,seed);
            if(!starter42::same(a.mon,b.mon)||a.mainEnd!=b.mainEnd||a.encEnd!=b.encEnd
                ||a.frames!=b.frames||b.state.empty())continue;
            Instance reload(rom,0,b.state,bios,true);auto* c=reload.core;
            if(!battle(c)||c->rawRead32(c,flagsAddr,0)!=0u||!starter42::same(enemy(c),b.mon)
                ||c->rawRead32(c,starter42::rngAddr,0)!=b.mainEnd||c->rawRead32(c,encAddr,0)!=b.encEnd)continue;
            std::ostringstream report;
            report<<"mode=wild\nrom_crc32="<<std::hex<<starter42::crc(rom)
                <<"\nsource_crc32="<<starter42::crc(state)<<"\ntarget_crc32="<<starter42::crc(b.state)
                <<std::dec<<"\ndelay="<<delay<<"\naxis="<<axis<<"\ncadence="<<cadence
                <<"\nspecies="<<b.mon.species<<"\nlevel="<<b.mon.level<<"\nnature="<<b.mon.pid%25u
                <<"\niv_total="<<starter42::iv_total(b.mon.ivs)<<"\nshiny=1\nexact_profile=1\nverified_reload=1\nacquisition=direct_rng\n";
            for(U k=0;k<6u;++k)report<<"iv"<<k<<"="<<starter42::display_iv(b.mon.ivs,k)<<"\n";
            report<<"pid="<<std::hex<<b.mon.pid<<"\not="<<b.mon.ot<<std::dec<<"\nability_slot="<<b.mon.abilitySlot<<"\n";
            if(opt.species)report<<"gender="<<gender_of(b.mon.pid,opt.genderRatio)<<"\n";
            export_verified_checkpoint(opt.outputDir,b.state,report.str());export_wild_record(opt.outputDir,c);
            std::cout<<"WILD_TARGET_SUMMARY status=VERIFIED acquisition=direct_rng attempts="<<attempted<<" native_entries="<<entryCount<<std::endl;
            return 0;
        }
        std::cout<<"WILD_DIRECT_PROGRESS schedules="<<delay*2u+(cadence==16u?1u:2u)
            <<" native_entries="<<entryCount<<" attempts="<<attempted<<std::endl;
    }
    std::cout<<"WILD_TARGET_SUMMARY status=NO_DIRECT_MATCH attempts="<<attempted<<" native_entries="<<entryCount
        <<" (bounded native entry trials; not mathematical impossibility)"<<std::endl;
    return 0;
}
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios,U axis,const SearchOptions& options){
    self_test();
    const U hash=starter42::crc(rom);
    require(rom.size()==16u*1024u*1024u&&starter42::supports_wild(hash),"Wild probe requires clean English FireRed or LeafGreen v1.1");
    require(!state.empty(),"wild probe requires raw overworld checkpoint");
    check_limits(options);
    require(options.profile.nature<=25u&&options.minimumTotal<=186u&&options.gender<=3u&&options.genderRatio<=255u&&options.abilitySlot<=2u,"invalid wild profile");
    require((!options.gender&&options.abilitySlot==2u)||options.species,"gender/ability filters require a specific species");
    for(U i=0;i<6u;++i)require(options.profile.minimum[i]<=options.profile.maximum[i]&&options.profile.maximum[i]<=31u,"invalid wild IV range");
    std::cout<<"WILD_CHECKPOINT bytes="<<state.size()<<" crc32="<<std::hex<<std::setw(8)<<std::setfill('0')<<starter42::crc(state)<<std::dec<<std::setfill(' ')<<std::endl;
    std::cout<<"WILD_PROBE B68 "<<starter42::rom_name(hash)<<" verified local encounter checkpoint export, axis="<<(axis?"vertical":"horizontal")<<" (replay-assisted prospective generation test, not input timing prediction)"<<std::endl;
    constexpr const char* names[]={"H1_lowhigh","H1_highlow","H2_lowhigh","H2_highlow","H4_lowhigh","H4_highlow"};
    U observed=0,repeated=0,correlated=0,encContinuous=0;std::vector<Mon> unique;
    std::array<U,6> totals{};
    U trainerOt=0;bool trainerSet=false,trainerConsistent=true;
    U entries=0,returned=0,referenceMatches=0,baseMatches=0,expandedMatches=0,newTests=0,newMatches=0,alignedTests=0,alignedPass=0;
    for(U cadence:{16u,32u})for(U delay:{0u,4u,16u,64u,3u,7u,19u,47u}){
        auto t=run(rom,state,bios,delay,axis,cadence,0);bool repeat=false;U hits=0;
        if(t.observed){
            ++observed;if(t.encOk)++encContinuous;
            if(!trainerSet){trainerOt=t.mon.ot;trainerSet=true;}else if(trainerOt!=t.mon.ot)trainerConsistent=false;
            if(std::none_of(unique.begin(),unique.end(),[&](const Mon& m){return starter42::same(t.mon,m);}))unique.push_back(t.mon);
            auto r=run(rom,state,bios,delay,axis,cadence,-1);repeat=replay(t,r);if(repeat)++repeated;
            for(U k=0;k<6u;++k){hits+=t.hits[k].count;if(t.hits[k].count)++totals[k];}
            if(hits==1u)++correlated;
        }
        std::cout<<"WILD_TRIAL cadence="<<cadence<<" idle_delay="<<delay<<" frames="<<t.frames
            <<" field_frames="<<t.fieldFrames<<" observed="<<t.observed<<" nonstandard_battle="<<t.nonstandard
            <<" flags="<<t.flags<<" main_continuous="<<t.mainOk<<" main_draws="<<t.mainDraws
            <<" encounter_continuous="<<t.encOk<<" encounter_draws="<<t.encDraws<<" encounter_changes="<<t.encChanges
            <<" matches="<<hits<<" headless_replay_match="<<repeat;
        if(t.observed){
            std::cout<<" species="<<t.mon.species<<" level="<<t.mon.level<<" nature="<<t.mon.pid%25u
                <<" shiny="<<starter42::is_shiny(t.mon.pid,t.mon.ot);
            starter42::log_ivs(t.mon.ivs);
            for(U k=0;k<6u;++k)if(t.hits[k].count)std::cout<<" "<<names[k]<<"="<<t.hits[k].count<<":"<<t.hits[k].offset;
        }
        std::cout<<std::endl;
        bool heldout=delay==3u||delay==7u||delay==19u||delay==47u;
        if(heldout)++newTests;
        if(t.observed&&repeat){
            // B64.1: the old calibration used unaligned ARM stepping, which can
            // cross a native frame boundary before returning to the caller.
            // Require event-aligned oracle parity for EVERY schedule, retrying
            // with a longer independent prefix when a trace fails. Preserve
            // baseline acceptance for natural search. Direct uses the bounded
            // expanded model only when native/event-aligned verification agrees.
            InstructionForecast f{};bool ok=false;
            ++alignedTests;
            for(U lead:{6u,12u,24u}){
                f=trace_forecast(rom,state,bios,delay,axis,cadence,t,lead,true);
                ok=calibration_trace(f,options.directRng);
                std::cout<<"WILD_CALIBRATION_TRACE cadence="<<cadence<<" delay="<<delay<<" lead="<<lead<<" status="<<(ok?"PASS":"FAIL")<<std::endl;
                log_target_trace(f,lead);
                if(ok)break;
            }
            if(ok)++alignedPass;
            else {
                auto legacy=trace_forecast(rom,state,bios,delay,axis,cadence,t,6u,false);
                std::cout<<"WILD_CALIBRATION_LEGACY_DIAGNOSTIC cadence="<<cadence<<" delay="<<delay<<std::endl;
                log_target_trace(legacy,6u);
            }
            if(f.entry)++entries;
            if(f.returned)++returned;
            if(f.nativeMatch&&f.identity)++referenceMatches;
            if(strict_trace(f)&&f.baselineMatch)++baseMatches;
            if(ok&&f.expandedMatch){++expandedMatches;if(heldout)++newMatches;}
            std::cout<<"WILD_FORECAST cadence="<<cadence<<" idle_delay="<<delay<<" heldout_schedule="<<heldout
                <<" first_valid_frame="<<t.firstValid<<" entry_frame="<<f.entryFrame<<" entry="<<f.entry
                <<" args_valid="<<f.args<<" returned="<<f.returned<<" native_reference_match="<<f.nativeMatch
                <<" identity_match="<<f.identity<<" nature="<<f.nature<<" baseline_candidates="<<f.baselineCount
                <<" expanded_candidates="<<f.expandedCount<<" baseline_match="<<f.baselineMatch
                <<" expanded_match="<<f.expandedMatch<<" native_steps="<<f.steps<<std::endl;
        }
    }
    std::cout<<"FORECAST_SUMMARY entries="<<entries<<" returned="<<returned<<" native_identity_matches="<<referenceMatches
        <<" baseline_matches="<<baseMatches<<" expanded_matches="<<expandedMatches
        <<" calibration_model="<<(options.directRng?"expanded_aligned":"baseline_aligned")
        <<" new_schedules="<<newTests<<" new_schedule_matches="<<newMatches
        <<" status="<<(observed&&expandedMatches==observed&&newMatches==newTests?"CANDIDATE_MODEL_VERIFIED":"PARTIAL")
        <<" (candidate sets frozen before PID generation; species/level/nature supplied by native routine; replay-assisted)"<<std::endl;
    for(U k=0;k<6u;++k)std::cout<<"WILD_METHOD method="<<names[k]<<" trials_with_match="<<totals[k]<<std::endl;
    std::cout<<"WILD_SUMMARY observed="<<observed<<" unique="<<unique.size()<<" uniquely_correlated="<<correlated
        <<" headless_repeated="<<repeated<<" encounter_continuous="<<encContinuous
        <<" status="<<(!observed?"NO_ENCOUNTERS":repeated!=observed?"REPLAY_MISMATCH":correlated==observed?"CORRELATED":"PARTIAL")
        <<" (retrospective, no save writes, no shiny target execution)"<<std::endl;
    std::cout<<"WILD_ALIGNED_SUMMARY controls="<<alignedTests<<" passed="<<alignedPass<<std::endl;
    // All schedules must pass the independent native-frame oracle. No legacy bypass.
    if(observed==16u&&repeated==16u&&correlated==16u&&encContinuous==16u
        &&(options.directRng||baseMatches==16u)&&expandedMatches==16u
        &&alignedTests==16u&&alignedPass==16u&&newMatches==8u&&trainerConsistent&&trainerSet)
        return options.directRng?direct_wild_search(rom,state,bios,axis,trainerOt,options):targeted_search(rom,state,bios,axis,trainerOt,options);
    std::cout<<"WILD_TARGET_SUMMARY status=SKIPPED reason=calibration_gate\n";
    return 2;
}
}
