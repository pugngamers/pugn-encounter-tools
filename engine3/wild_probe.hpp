// B49 FireRed English v1.1 native wild encounter observation.
// Addresses checked against revision-1 symbols; no RNG or game memory writes.
namespace wild49 {
using starter42::U;using starter42::Mon;using starter42::Pair;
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
    std::cout<<"WILD_SELF_TEST method_shapes=6 nature_models=25 status=PASS (synthetic only)"<<std::endl;return 0;
}
struct Trial{
    U frames=0,mainDraws=0,encDraws=0,mainStart=0,mainEnd=0,encStart=0,encEnd=0,flags=0;
    U encChanges=0,fieldFrames=0,firstValid=0;bool mainOk=true,encOk=true,observed=false,nonstandard=false;
    Mon mon{};Hits hits{};
};
static Trial run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios,U delay,U axis,U cadence,int mode){
    Instance inst(rom,mode,state,bios,true);auto* c=inst.core;
    require(!battle(c)&&field(c),"wild checkpoint must be in normal overworld, not menu or battle");
    require(c->rawRead8(c,starter42::countAddr,0)>=1u&&c->rawRead8(c,starter42::countAddr,0)<=6u&&starter42::party(c).valid,"wild checkpoint needs a valid player party");
    const Mon stale=enemy(c);
    Trial t;t.mainStart=c->rawRead32(c,starter42::rngAddr,0);t.encStart=c->rawRead32(c,encAddr,0);
    t.mainEnd=t.mainStart;t.encEnd=t.encStart;
    auto frame=[&](U keys){
        c->setKeys(c,keys);inst.frame();++t.frames;
        U a=c->rawRead32(c,starter42::rngAddr,0),b=c->rawRead32(c,encAddr,0),d=0;
        if(t.mainOk&&starter42::distance(t.mainEnd,a,d))t.mainDraws+=d;else t.mainOk=false;
        if(t.encOk&&enc_distance(t.encEnd,b,d))t.encDraws+=d;else t.encOk=false;
        if(b!=t.encEnd)++t.encChanges;
        t.mainEnd=a;t.encEnd=b;if(field(c))++t.fieldFrames;
    };
    Mon pending{};
    for(U i=0;i<delay+2400u;++i){
        U key=0;
        if(i>=delay&&!battle(c)){
            U phase=((i-delay)/cadence)%2u;
            key=axis==0u?(phase?32u:16u):(phase?64u:128u);
        }
        frame(key);
        Mon m=enemy(c);
        if(!t.firstValid&&m.valid&&!starter42::same(m,stale))t.firstValid=t.frames;
        if(battle(c)){
            t.flags=c->rawRead32(c,flagsAddr,0);
            if(t.flags!=0u){t.nonstandard=true;return t;}
            if(m.valid&&!starter42::same(m,stale)){
                if(starter42::same(m,pending)){
                    t.observed=true;t.mon=m;
                    if(t.mainOk)t.hits=locate_wild_candidates(t.mainStart,t.mainDraws,m);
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
};
// Replay only the prefix around the generation routine; use the earlier
// discovery run's first-valid frame solely to locate the instruction window.
// No previously observed PID/IV/nature is used to construct predictions.
static InstructionForecast trace_forecast(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U delay,U axis,U cadence,const Trial& reference){
    InstructionForecast out;
    if(!reference.firstValid)return out;
    Instance inst(rom,0,state,bios,true);auto* c=inst.core;
    auto* cpu=static_cast<ARMCore*>(c->cpu);
    U prefix=reference.firstValid>6u?reference.firstValid-6u:0u;
    auto keys=[&](U frame){
        if(frame<delay||battle(c))return 0u;
        U phase=((frame-delay)/cadence)%2u;
        return axis==0u?(phase?32u:16u):(phase?64u:128u);
    };
    for(U i=0;i<prefix;++i){c->setKeys(c,keys(i));inst.frame();}
    const U startCounter=c->frameCounter(c);
    U previousFrame=prefix,returnPc=0;
    Forecast f;
    c->setKeys(c,keys(prefix));
    for(U i=0;i<3000000u;++i){
        out.steps=i+1u;
        U frame=prefix+(c->frameCounter(c)-startCounter);
        if(frame>reference.firstValid+6u)break;
        if(frame!=previousFrame){
            c->setKeys(c,keys(frame));previousFrame=frame;
            for(int ch=0;ch<2;++ch){auto* audio=c->getAudioChannel(c,ch);if(audio)blip_clear(audio);}
        }
        if(!cpu->halted&&cpu->cycles<cpu->nextEvent&&cpu->executionMode==MODE_THUMB){
            U pc=U(cpu->gprs[15])-2u;
            // FireRed v1.1 function entry, thumb AAPCS stack argument #5.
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
                // Freeze forecasts now, before the native nature/PID loop executes.
                f=forecast_nature(c->rawRead32(c,starter42::rngAddr,0),out.nature);
                out.baselineCount=U(f.baseline.size());out.expandedCount=U(f.all.size());
            }else if(out.entry&&pc==returnPc){
                out.returned=true;Mon m=enemy(c);
                out.nativeMatch=starter42::same(m,reference.mon);
                out.identity=m.valid&&m.species==out.species&&m.level==out.level&&m.pid%25u==out.nature;
                out.baselineMatch=out.identity&&includes_mon(f.baseline,m);
                out.expandedMatch=out.identity&&includes_mon(f.all,m);
                break;
            }
        }
        c->step(c);
    }
    return out;
}
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios,U axis){
    self_test();
    require(rom.size()==16u*1024u*1024u&&starter42::crc(rom)==0x84ee4776u,"B49 wild probe requires clean English FireRed v1.1");
    require(!state.empty(),"wild probe requires raw overworld checkpoint");
    std::cout<<"WILD_PROBE B50 FireRed v1.1 nature-loop instruction forecasts, axis="<<(axis?"vertical":"horizontal")<<" (replay-assisted prospective generation test, not input timing prediction)"<<std::endl;
    constexpr const char* names[]={"H1_lowhigh","H1_highlow","H2_lowhigh","H2_highlow","H4_lowhigh","H4_highlow"};
    U observed=0,repeated=0,correlated=0,encContinuous=0;std::vector<Mon> unique;
    std::array<U,6> totals{};
    U entries=0,returned=0,referenceMatches=0,baseMatches=0,expandedMatches=0,newTests=0,newMatches=0;
    for(U cadence:{16u,32u})for(U delay:{0u,4u,16u,64u,3u,7u,19u,47u}){
        auto t=run(rom,state,bios,delay,axis,cadence,0);bool repeat=false;U hits=0;
        if(t.observed){
            ++observed;if(t.encOk)++encContinuous;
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
            auto f=trace_forecast(rom,state,bios,delay,axis,cadence,t);
            if(f.entry)++entries;
            if(f.returned)++returned;
            if(f.nativeMatch&&f.identity)++referenceMatches;
            if(f.nativeMatch&&f.baselineMatch)++baseMatches;
            if(f.nativeMatch&&f.expandedMatch){++expandedMatches;if(heldout)++newMatches;}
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
        <<" new_schedules="<<newTests<<" new_schedule_matches="<<newMatches
        <<" status="<<(observed&&expandedMatches==observed&&newMatches==newTests?"CANDIDATE_MODEL_VERIFIED":"PARTIAL")
        <<" (candidate sets frozen before PID generation; species/level/nature supplied by native routine; replay-assisted)"<<std::endl;
    for(U k=0;k<6u;++k)std::cout<<"WILD_METHOD method="<<names[k]<<" trials_with_match="<<totals[k]<<std::endl;
    std::cout<<"WILD_SUMMARY observed="<<observed<<" unique="<<unique.size()<<" uniquely_correlated="<<correlated
        <<" headless_repeated="<<repeated<<" encounter_continuous="<<encContinuous
        <<" status="<<(!observed?"NO_ENCOUNTERS":repeated!=observed?"REPLAY_MISMATCH":correlated==observed?"CORRELATED":"PARTIAL")
        <<" (retrospective, no save writes, no shiny target execution)"<<std::endl;
    return repeated!=observed?2:0;
}
}
