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
    std::cout<<"WILD_SELF_TEST method_shapes=6 status=PASS (synthetic only)"<<std::endl;return 0;
}
struct Trial{
    U frames=0,mainDraws=0,encDraws=0,mainStart=0,mainEnd=0,encStart=0,encEnd=0,flags=0;
    U encChanges=0,fieldFrames=0;bool mainOk=true,encOk=true,observed=false,nonstandard=false;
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
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios,U axis){
    self_test();
    require(rom.size()==16u*1024u*1024u&&starter42::crc(rom)==0x84ee4776u,"B49 wild probe requires clean English FireRed v1.1");
    require(!state.empty(),"wild probe requires raw overworld checkpoint");
    std::cout<<"WILD_PROBE B49 FireRed v1.1 dual-RNG observation, axis="<<(axis?"vertical":"horizontal")<<" (no prospective prediction yet)"<<std::endl;
    constexpr const char* names[]={"H1_lowhigh","H1_highlow","H2_lowhigh","H2_highlow","H4_lowhigh","H4_highlow"};
    U observed=0,repeated=0,correlated=0,encContinuous=0;std::vector<Mon> unique;
    std::array<U,6> totals{};
    for(U cadence:{16u,32u})for(U delay:{0u,1u,4u,16u,64u}){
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
    }
    for(U k=0;k<6u;++k)std::cout<<"WILD_METHOD method="<<names[k]<<" trials_with_match="<<totals[k]<<std::endl;
    std::cout<<"WILD_SUMMARY observed="<<observed<<" unique="<<unique.size()<<" uniquely_correlated="<<correlated
        <<" headless_repeated="<<repeated<<" encounter_continuous="<<encContinuous
        <<" status="<<(!observed?"NO_ENCOUNTERS":repeated!=observed?"REPLAY_MISMATCH":correlated==observed?"CORRELATED":"PARTIAL")
        <<" (retrospective, no save writes, no shiny target execution)"<<std::endl;
    return repeated!=observed?2:0;
}
}
