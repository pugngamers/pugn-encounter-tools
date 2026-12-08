// B56: stationary scripted encounter probe, FireRed English v1.1.
namespace static56 {
using starter42::U;using starter42::Mon;using starter42::Pair;
static bool supported(U species){
    return species==143u||species==144u||species==145u||species==146u||species==150u;
}
static bool allowed_flags(U flags){
    constexpr U allowed=(1u<<13u)|(1u<<17u)|(1u<<18u);
    return (flags&~allowed)==0u;
}
struct Trial{
    U frames=0,draws=0,idleDraws=0,start=0,end=0,flags=0;
    bool observed=false,continuous=true,unexpected=false;
    Mon mon{};wild49::Hits hits{};
};
static Trial run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U species,U delay,int mode){
    Instance inst(rom,mode,state,bios,true);auto* c=inst.core;
    require(!wild49::battle(c)&&wild49::field(c),"static checkpoint must be normal overworld facing target, not a menu or battle");
    require(c->rawRead8(c,starter42::countAddr,0)>=1u&&c->rawRead8(c,starter42::countAddr,0)<=6u
        &&starter42::party(c).valid,"static checkpoint needs valid player party");
    Mon stale=wild49::enemy(c),pending{};
    Trial t;t.start=c->rawRead32(c,starter42::rngAddr,0);t.end=t.start;
    auto frame=[&](U key){
        c->setKeys(c,key);inst.frame();++t.frames;
        U s=c->rawRead32(c,starter42::rngAddr,0),d=0;
        if(t.continuous&&starter42::distance(t.end,s,d))t.draws+=d;else t.continuous=false;
        t.end=s;
    };
    for(U i=0;i<delay;++i){frame(0u);if(wild49::battle(c)){t.unexpected=true;return t;}}
    t.idleDraws=t.draws;
    for(U i=0;i<1800u;++i){
        frame(!wild49::battle(c)&&i%16u<2u?1u:0u);
        if(!wild49::battle(c))continue;
        t.flags=c->rawRead32(c,wild49::flagsAddr,0);
        if(!allowed_flags(t.flags)){t.unexpected=true;return t;}
        Mon m=wild49::enemy(c);
        if(!m.valid||starter42::same(m,stale)){pending=Mon{};continue;}
        if(starter42::same(m,pending)){
            if(m.species!=species){t.unexpected=true;return t;}
            t.observed=true;t.mon=m;
            if(t.continuous)t.hits=wild49::locate_wild_candidates(t.start,t.draws,m);
            return t;
        }
        pending=m;
    }
    return t;
}
static bool repeat(const Trial& a,const Trial& b){
    return a.observed&&b.observed&&starter42::same(a.mon,b.mon)&&a.frames==b.frames
        &&a.draws==b.draws&&a.idleDraws==b.idleDraws&&a.start==b.start&&a.end==b.end
        &&a.flags==b.flags&&a.continuous&&b.continuous&&wild49::equal_hits(a.hits,b.hits);
}
static U hit_count(const Trial& t){U n=0;for(auto h:t.hits)n+=h.count;return n;}
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,
        const std::vector<uint8_t>& bios,U species,U horizon){
    require(rom.size()==16u*1024u*1024u&&starter42::crc(rom)==0x84ee4776u,"static probe requires clean English FireRed v1.1");
    require(!state.empty()&&supported(species),"choose Snorlax, Articuno, Zapdos, Moltres or Mewtwo and a raw checkpoint");
    std::cout<<"STATIC_PROBE B56 species="<<species<<" checkpoint_crc32="<<std::hex<<starter42::crc(state)<<std::dec<<" horizon="<<horizon<<std::endl;
    constexpr U delays[]={0u,1u,2u,3u,4u,8u,16u,31u,64u,127u,256u};
    U observed=0,correlated=0,repeated=0,holdouts=0,matched=0,base=0,slope=0,origin=0,ot=0,level=0;
    bool model=true;
    for(U delay:delays){
        bool forecast=delay>=2u&&model;
        Pair expected{};
        if(forecast)expected=starter42::predict(starter42::jump(origin,base+slope*delay));
        auto t=run(rom,state,bios,species,delay,0);
        if(t.observed){
            ++observed;auto r=run(rom,state,bios,species,delay,-1);if(repeat(t,r))++repeated;
            if(hit_count(t)==1u&&t.hits[0].count==1u)++correlated;
        }
        bool unique=t.observed&&t.continuous&&hit_count(t)==1u&&t.hits[0].count==1u;
        if(delay==0u){model=unique;base=t.hits[0].offset;origin=t.start;ot=t.mon.ot;level=t.mon.level;}
        else if(delay==1u){
            model=model&&unique&&t.hits[0].offset>=base&&t.hits[0].offset-base<=4u
                &&t.start==origin&&t.mon.ot==ot&&t.mon.level==level;
            if(model)slope=t.hits[0].offset-base;
        }else{
            ++holdouts;
            bool ok=forecast&&unique&&t.start==origin&&t.mon.ot==ot&&t.mon.level==level
                &&t.hits[0].offset==base+slope*delay&&starter42::match(expected,t.mon);
            if(ok)++matched;
        }
        std::cout<<"STATIC_TRIAL delay="<<delay<<" frames="<<t.frames<<" observed="<<t.observed
            <<" unexpected="<<t.unexpected<<" flags="<<t.flags<<" continuous="<<t.continuous
            <<" draws="<<t.draws<<" idle_draws="<<t.idleDraws<<" candidate_matches="<<hit_count(t)
            <<" method1_matches="<<t.hits[0].count<<" offset="<<t.hits[0].offset;
        if(t.observed){
            std::cout<<" species="<<t.mon.species<<" level="<<t.mon.level<<" nature="<<t.mon.pid%25u
                <<" shiny="<<starter42::is_shiny(t.mon.pid,t.mon.ot);
            starter42::log_ivs(t.mon.ivs);
            for(U k=0;k<6u;++k)if(t.hits[k].count)std::cout<<" shape"<<k<<"="<<t.hits[k].count<<":"<<t.hits[k].offset;
        }
        if(delay>=2u)std::cout<<" forecast="<<(forecast&&unique&&t.start==origin&&t.mon.ot==ot
            &&t.mon.level==level&&t.hits[0].offset==base+slope*delay&&starter42::match(expected,t.mon));
        std::cout<<std::endl;
        if(t.unexpected)break;
    }
    bool gate=model&&slope>0u&&observed==11u&&correlated==11u&&repeated==11u&&holdouts==9u&&matched==9u;
    std::cout<<"STATIC_SUMMARY observed="<<observed<<" method1_unique="<<correlated<<" headless_repeated="<<repeated
        <<" base_offset="<<base<<" slope="<<slope<<" holdouts="<<holdouts<<" matched="<<matched
        <<" status="<<(gate?"PREDICTIVE":"OBSERVATION_ONLY")<<std::endl;
    if(!gate)return 0;
    U count=0,chosen=0;Pair best{};
    auto begin=Clock::now();
    for(U delay=257u;delay<=horizon;++delay){
        Pair p=starter42::predict(starter42::jump(origin,base+slope*delay));
        if(!starter42::is_shiny(p.pid,ot))continue;
        ++count;
        if(!chosen||starter42::iv_total(p.ivs)>starter42::iv_total(best.ivs)){chosen=delay;best=p;}
    }
    std::cout<<"STATIC_SEARCH modeled_shinies="<<count<<" selected_delay="<<chosen
        <<" seconds="<<std::chrono::duration<double>(Clock::now()-begin).count()<<std::endl;
    if(!chosen)return 0;
    std::cout<<"STATIC_TARGET_PLAN delay="<<chosen<<" nature="<<best.pid%25u<<" iv_total="<<starter42::iv_total(best.ivs);
    starter42::log_ivs(best.ivs);std::cout<<std::endl;
    auto t=run(rom,state,bios,species,chosen,-1);
    auto r=run(rom,state,bios,species,chosen,0);
    bool predicted=t.observed&&t.continuous&&t.start==origin&&t.mon.ot==ot&&t.mon.level==level
        &&hit_count(t)==1u&&t.hits[0].count==1u&&t.hits[0].offset==base+slope*chosen&&starter42::match(best,t.mon)
        &&starter42::is_shiny(t.mon.pid,ot);
    bool replayed=repeat(t,r),verified=predicted&&replayed;
    std::cout<<"STATIC_TARGET_VERIFY exact_prediction="<<predicted<<" full_replay="<<replayed
        <<" actual_shiny="<<(t.observed&&starter42::is_shiny(t.mon.pid,ot))
        <<" status="<<(verified?"VERIFIED":"UNVERIFIED")<<" (disposable native instance; no save writes)"<<std::endl;
    return verified?0:2;
}
}
