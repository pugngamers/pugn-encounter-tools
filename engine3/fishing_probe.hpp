// B57 experimental registered-rod fishing probe, FireRed English v1.1.
// Only native input and private disposable cores; no changes to live saves.
namespace fish57 {
using starter42::U;using starter42::Mon;using starter42::Pair;
constexpr U tasksAddr=0x03005090u,taskFunc=0x0805d318u,taskSize=40u;
constexpr U window=4096u;
struct Task{bool active=false,valid=false;U step=0,counter=0,rod=0,rounds=0;};
static Task read_task(mCore* c){
    Task t{};
    for(U i=0;i<16u;++i){
        U a=tasksAddr+i*taskSize;
        if(c->rawRead8(c,a+4u,0)!=1u||(c->rawRead32(c,a,0)&~1u)!=taskFunc)continue;
        if(t.active){t.valid=false;return t;}
        t.active=true;t.step=c->rawRead16(c,a+8u,0);t.counter=c->rawRead16(c,a+10u,0);
        t.rounds=c->rawRead16(c,a+32u,0);t.rod=c->rawRead16(c,a+38u,0);
        t.valid=t.step<16u&&t.rod<3u;
    }
    return t;
}
static U reel_key(Task t,U reaction){
    constexpr U timeout[]={36u,33u,30u};
    return t.active&&t.valid&&t.step==7u&&t.counter>=reaction&&t.counter+1u<timeout[t.rod]?1u:0u;
}
static int self_test(){
    for(U rod=0;rod<3u;++rod){
        Task t{true,true,7u,0u,rod,1u};
        require(reel_key(t,0u)==1u&&reel_key(t,5u)==0u,"fishing reaction threshold");
        t.counter=5u;require(reel_key(t,5u)==1u,"fishing response");
        t.counter=35u-rod*3u;require(reel_key(t,0u)==0u,"fishing timeout");
        t.step=4u;t.counter=0u;require(reel_key(t,0u)==0u,"no premature reel");
    }
    std::cout<<"FISH_SELF_TEST rods=3 state_input_policy=PASS (synthetic only)"<<std::endl;return 0;
}
struct Trial{
    U frames=0,draws=0,castSeed=0,end=0,encStart=0,encEnd=0,encDraws=0;
    U stageMask=0,reels=0,rod=0,flags=0;
    bool seen=false,observed=false,continuous=true,encContinuous=true,noCatch=false,invalid=false;
    Mon mon{};wild49::Hits hits{};
};
static Trial run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U rod,U delay,U reaction,int mode){
    Instance inst(rom,mode,state,bios,true);auto* c=inst.core;
    require(!wild49::battle(c)&&wild49::field(c)&&!read_task(c).active,"fishing state must face water in normal overworld before Select");
    require(c->rawRead8(c,starter42::countAddr,0)>=1u&&c->rawRead8(c,starter42::countAddr,0)<=6u
        &&starter42::party(c).valid,"fishing state needs valid player party");
    Trial t;t.rod=rod;
    for(U i=0;i<delay;++i){
        c->setKeys(c,0u);inst.frame();if(wild49::battle(c)||!wild49::field(c)||read_task(c).active){t.invalid=true;return t;}
    }
    Mon stale=wild49::enemy(c),pending{};
    t.castSeed=c->rawRead32(c,starter42::rngAddr,0);t.end=t.castSeed;
    t.encStart=c->rawRead32(c,wild49::encAddr,0);t.encEnd=t.encStart;
    U previousKey=0;
    for(U i=0;i<3000u;++i){
        Task task=read_task(c);
        U key=0;
        if(task.active){
            if(!task.valid||task.rod!=rod){t.invalid=true;return t;}
            t.seen=true;t.stageMask|=1u<<task.step;
            // Failure result stages: one cast per trial, no extra menu inputs.
            if(task.step>=11u){t.noCatch=true;return t;}
            if(reel_key(task,reaction)&&previousKey!=1u){key=1u;++t.reels;}
        }else if(i==0u)key=4u; // registered rod on Select
        if(!t.seen&&i>=180u){t.invalid=true;return t;}
        if(wild49::battle(c))key=0;
        c->setKeys(c,key);inst.frame();++t.frames;previousKey=key;
        U a=c->rawRead32(c,starter42::rngAddr,0),b=c->rawRead32(c,wild49::encAddr,0),d=0;
        if(t.continuous&&starter42::distance(t.end,a,d))t.draws+=d;else t.continuous=false;
        if(t.encContinuous&&wild49::enc_distance(t.encEnd,b,d))t.encDraws+=d;else t.encContinuous=false;
        t.end=a;t.encEnd=b;
        if(!wild49::battle(c))continue;
        t.flags=c->rawRead32(c,wild49::flagsAddr,0);
        if(!t.seen||!(t.stageMask&(1u<<10u))||t.flags!=0u){t.invalid=true;return t;}
        Mon m=wild49::enemy(c);
        if(!m.valid||starter42::same(m,stale)){pending=Mon{};continue;}
        if(starter42::same(m,pending)){
            t.observed=true;t.mon=m;
            if(t.continuous)t.hits=wild49::locate_wild_candidates(t.castSeed,t.draws,m);
            return t;
        }
        pending=m;
    }
    t.invalid=true;return t;
}
static U unique_count(const Trial& t){U n=0;for(auto h:t.hits)n+=h.count;return n;}
static bool same_fish(const Trial& a,const Trial& b){
    return a.observed==b.observed&&a.noCatch==b.noCatch&&!a.invalid&&!b.invalid
        &&a.seen&&b.seen&&a.continuous&&b.continuous&&a.encContinuous&&b.encContinuous
        &&a.frames==b.frames&&a.draws==b.draws&&a.castSeed==b.castSeed&&a.end==b.end
        &&a.encStart==b.encStart&&a.encEnd==b.encEnd&&a.encDraws==b.encDraws
        &&a.stageMask==b.stageMask&&a.reels==b.reels&&a.rod==b.rod&&a.flags==b.flags
        &&(!a.observed||starter42::same(a.mon,b.mon))&&wild49::equal_hits(a.hits,b.hits);
}
static std::vector<wild49::WindowPick> frozen_shinies(U seed,U ot){
    std::vector<wild49::WindowPick> v;
    for(U i=0;i<=window;++i){
        auto p=starter42::predict(seed);
        if(starter42::is_shiny(p.pid,ot))
            for(U method:{1u,2u,4u})v.push_back({i,wild49::candidate(seed,method,false)});
        seed=starter42::next(seed);
    }
    return v;
}
static bool candidate_match(const std::vector<wild49::WindowPick>& v,const Trial& t){
    if(!t.observed||!t.continuous||unique_count(t)!=1u)return false;
    for(U k:{0u,2u,4u})if(t.hits[k].count==1u)
        for(const auto& p:v)if(p.offset==t.hits[k].offset&&starter42::match(p.value,t.mon))return true;
    return false;
}
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U rod,U attempts){
    self_test();
    require(rom.size()==16u*1024u*1024u&&starter42::crc(rom)==0x84ee4776u,"fishing requires clean English FireRed v1.1");
    require(!state.empty()&&rod<3u,"choose registered rod and raw state");
    std::cout<<"FISH_PROBE B57 experimental rod="<<rod<<" checkpoint_crc32="<<std::hex<<starter42::crc(state)<<std::dec
        <<" search_attempt_limit="<<attempts<<std::endl;
    U trials=0,observed=0,repeated=0,correlated=0,failures=0,outside=0,ot=0;
    bool trainerSet=false,trainerConsistent=true;
    for(U reaction:{0u,5u})for(U delay:{0u,1u,3u,7u,16u,31u,64u,127u,256u,511u,768u,1024u}){
        ++trials;auto t=run(rom,state,bios,rod,delay,reaction,0);
        auto r=run(rom,state,bios,rod,delay,reaction,-1);
        bool repeat=same_fish(t,r);if(repeat)++repeated;
        if(t.noCatch)++failures;
        if(t.observed){
            ++observed;
            if(!trainerSet){ot=t.mon.ot;trainerSet=true;}else if(ot!=t.mon.ot)trainerConsistent=false;
            if(unique_count(t)==1u){
                for(U k:{0u,2u,4u})if(t.hits[k].count==1u){++correlated;if(t.hits[k].offset>window)++outside;}
            }
        }
        std::cout<<"FISH_TRIAL delay="<<delay<<" reaction="<<reaction<<" task_seen="<<t.seen
            <<" stage_mask="<<t.stageMask<<" reels="<<t.reels<<" frames="<<t.frames<<" observed="<<t.observed
            <<" no_catch="<<t.noCatch<<" invalid="<<t.invalid<<" continuous="<<t.continuous
            <<" encounter_continuous="<<t.encContinuous<<" draws="<<t.draws<<" matches="<<unique_count(t)
            <<" replay="<<repeat;
        if(t.observed){
            std::cout<<" species="<<t.mon.species<<" level="<<t.mon.level<<" nature="<<t.mon.pid%25u
                <<" shiny="<<starter42::is_shiny(t.mon.pid,t.mon.ot);starter42::log_ivs(t.mon.ivs);
            for(U k=0;k<6u;++k)if(t.hits[k].count)std::cout<<" shape"<<k<<"="<<t.hits[k].count<<":"<<t.hits[k].offset;
        }
        std::cout<<std::endl;
        if(t.invalid||r.invalid)break;
    }
    bool gate=trials==24u&&repeated==24u&&observed>=4u&&correlated==observed&&outside==0u&&trainerSet&&trainerConsistent;
    std::cout<<"FISH_SUMMARY trials="<<trials<<" catches="<<observed<<" no_catch="<<failures
        <<" repeated="<<repeated<<" uniquely_correlated="<<correlated<<" outside_window="<<outside
        <<" status="<<(gate?"CORRELATED":"OBSERVATION_ONLY")<<" (no exact pre-cast timing model)"<<std::endl;
    if(!gate||!attempts)return 0;
    Instance idle(rom,0,state,bios,true);auto* c=idle.core;
    std::vector<uint8_t> snap(c->stateSize(c));U tested=0,skipped=0;
    for(U delay=0;delay<=32768u&&tested<attempts;++delay){
        if(delay){c->setKeys(c,0u);idle.frame();}
        if(wild49::battle(c)||!wild49::field(c)||read_task(c).active)return 2;
        U seed=c->rawRead32(c,starter42::rngAddr,0);
        auto frozen=frozen_shinies(seed,ot);
        if(frozen.empty()){++skipped;continue;}
        require(c->saveState(c,snap.data()),"fishing private snapshot failed");
        for(U reaction:{0u,5u,12u}){
            if(tested>=attempts)break;
            ++tested;auto t=run(rom,snap,bios,rod,0u,reaction,-1);
            if(t.invalid||!t.continuous||!t.encContinuous||t.castSeed!=seed)return 2;
            if(!t.observed||!starter42::is_shiny(t.mon.pid,t.mon.ot))continue;
            auto full=run(rom,state,bios,rod,delay,reaction,0);
            bool pred=t.mon.ot==ot&&candidate_match(frozen,t),replay=same_fish(t,full);
            bool ok=pred&&replay;
            std::cout<<"FISH_TARGET delay="<<delay<<" reaction="<<reaction<<" species="<<t.mon.species
                <<" frozen_candidate_match="<<pred<<" original_replay="<<replay
                <<" status="<<(ok?"VERIFIED_CANDIDATE_REPLAY":"UNVERIFIED")<<" shiny=1";
            starter42::log_ivs(t.mon.ivs);std::cout<<std::endl;
            return ok?0:2;
        }
        if(tested%96u==0u)std::cout<<"FISH_PROGRESS delay="<<delay<<" attempts="<<tested<<" skipped="<<skipped<<std::endl;
    }
    std::cout<<"FISH_TARGET_SUMMARY status=NO_TARGET_IN_BOUNDS attempts="<<tested<<" skipped="<<skipped<<std::endl;
    return 0;
}
}
