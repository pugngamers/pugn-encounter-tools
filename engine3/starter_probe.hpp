// B42 read-only FireRed USA v1.0 starter observation and prospective timing probe.
// Included by frame_bench.cpp after Instance; no independent game writes.
namespace starter42 {
using U=uint32_t;
constexpr U rngAddr=0x03005000u,partyAddr=0x02024284u,countAddr=0x02024029u;
constexpr U ivMask=0x3fffffffu;
static U next(U x){return x*0x41c64e6du+0x6073u;}
static U crc(const std::vector<uint8_t>& bytes){
    U c=0xffffffffu;
    for(auto b:bytes){c^=b;for(int i=0;i<8;++i)c=(c>>1u)^((0u-(c&1u))&0xedb88320u);}
    return ~c;
}
struct Mon {U pid=0,ot=0,ivs=0,species=0,level=0;bool valid=false;};
static bool same(const Mon& a,const Mon& b){
    return a.valid&&b.valid&&a.pid==b.pid&&a.ot==b.ot&&a.ivs==b.ivs&&a.species==b.species&&a.level==b.level;
}
static constexpr const char* orders[]={
    "GAEM","GAME","GEAM","GEMA","GMAE","GMEA","AGEM","AGME","AEGM","AEMG","AMGE","AMEG",
    "EGAM","EGMA","EAGM","EAMG","EMGA","EMAG","MGAE","MGEA","MAGE","MAEG","MEGA","MEAG"};
static Mon decode(const std::array<U,25>& raw){
    Mon m;m.pid=raw[0];m.ot=raw[1];m.level=raw[21]&255u;
    U flags=(raw[4]>>24u)&255u;
    if((flags&7u)!=2u)return m;
    std::array<U,12> plain{};U checksum=0;
    for(U i=0;i<12u;++i){
        plain[i]=raw[8u+i]^m.pid^m.ot;
        checksum+=(plain[i]&65535u)+(plain[i]>>16u);
    }
    if((checksum&65535u)!=(raw[7]&65535u))return m;
    const char* order=orders[m.pid%24u];
    for(U i=0;i<4u;++i){
        if(order[i]=='G')m.species=plain[i*3u]&65535u;
        if(order[i]=='M'){
            U value=plain[i*3u+1u];
            if(value&0x40000000u)return m;
            m.ivs=value&ivMask;
        }
    }
    m.valid=m.species>0u&&m.species<=411u&&m.level>=1u&&m.level<=100u;return m;
}
static Mon party(mCore* c){
    std::array<U,25> raw{};
    for(U i=0;i<25u;++i)raw[i]=c->rawRead32(c,partyAddr+i*4u,0);
    return decode(raw);
}
struct Pair{U pid,ivs;};
static Pair predict(U s){
    U a=next(s),b=next(a),d=next(b),e=next(d);
    return {(a>>16u)|(b&0xffff0000u),((d>>16u)&32767u)|(((e>>16u)&32767u)<<15u)};
}
static bool match(Pair p,const Mon& m){return m.valid&&p.pid==m.pid&&p.ivs==m.ivs;}
static bool starter(const Mon& m){return m.valid&&m.level==5u&&(m.species==1u||m.species==4u||m.species==7u);}
static U advance(U seed,U n){while(n--)seed=next(seed);return seed;}
static bool distance(U from,U to,U& draws){
    // Actual frame boundary must be reachable by <=4096 standard RNG draws.
    for(U d=0;d<=4096u;++d){if(from==to){draws=d;return true;}from=next(from);}
    return false;
}
struct Match {U count=0,offset=0;};
static Match locate(U seed,U draws,const Mon& mon){
    Match result;
    if(draws<4u)return result;
    for(U i=0;i<=draws-4u;++i){
        if(match(predict(seed),mon)){++result.count;result.offset=i;}
        seed=next(seed);
    }
    return result;
}
static int self_test(){
    require(crc(std::vector<uint8_t>{'1','2','3','4','5','6','7','8','9'})==0xcbf43926u,"CRC test vector");
    auto p=predict(0u);require(p.pid==0xe97e0000u&&p.ivs==(0x5271u|(0x31b0u<<15u)),"Method 1 vector");
    // Encode with lexicographic numeric permutations, independently of decoder table.
    std::array<U,4> permutation={0,1,2,3};U pid=0;
    do{
        U ot=0x12345678u,ivs=0x2bcdef12u;
        std::array<U,25> raw{};raw[0]=pid;raw[1]=ot;raw[4]=0x02000000u;raw[21]=5u;
        std::array<U,12> blocks{};blocks[0]=4u;blocks[1]=123u;blocks[4]=0xabcdu;blocks[7]=0x1234u;blocks[10]=ivs|0x80000000u;
        U sum=0;
        for(U i=0;i<4;++i)for(U j=0;j<3;++j){
            U v=blocks[permutation[i]*3u+j];sum+=(v&65535u)+(v>>16u);
            raw[8u+i*3u+j]=v^pid^ot;
        }
        raw[7]=sum&65535u;
        auto m=decode(raw);
        require(m.valid&&m.species==4u&&m.pid==pid&&m.ot==ot&&m.ivs==ivs&&m.level==5u,"party permutation decode");
        raw[8]^=1u;require(!decode(raw).valid,"bad checksum accepted");++pid;
    }while(std::next_permutation(permutation.begin(),permutation.end()));
    require(pid==24u,"permutation test count");
    U d=0;require(distance(0u,advance(0u,4096u),d)&&d==4096u&&!distance(0u,advance(0u,4097u),d),"distance boundary");
    auto target=predict(advance(0u,17u));Mon m;m.valid=true;m.pid=target.pid;m.ivs=target.ivs;
    auto found=locate(0u,21u,m);
    require(found.count==1u&&found.offset==17u&&locate(0u,20u,m).count==0u,"candidate range boundary");
    std::cout<<"STARTER_SELF_TEST permutations=24 status=PASS (synthetic only)\n";return 0;
}
struct Trial {
    U delay=0,frames=0,draws=0,idle=0,actionSeed=0,endSeed=0;
    bool continuous=true,observed=false,forecastMade=false,forecastMatch=false;
    Match found{};Mon mon{};
};
static Trial run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,U delay,bool forecast,U actionOffset,const std::vector<uint8_t>& bios){
    Instance inst(rom,0,state,bios,true);auto* c=inst.core;
    require(c->rawRead8(c,countAddr,0)==0u&&!party(c).valid,"starter checkpoint must have empty player party");
    Trial t;t.delay=delay;U start=c->rawRead32(c,rngAddr,0),last=start;
    auto frame=[&](U keys){
        c->setKeys(c,keys);inst.frame();++t.frames;
        U s=c->rawRead32(c,rngAddr,0),d=0;
        if(t.continuous&&distance(last,s,d))t.draws+=d;
        else t.continuous=false;
        last=s;
    };
    for(U i=0;i<delay;++i)frame(0u);
    t.idle=t.draws;t.actionSeed=last;
    Pair expected{};
    if(forecast&&t.continuous){expected=predict(advance(last,actionOffset));t.forecastMade=true;}
    Mon previous{};
    // A pulses only, no movement, no memory writes and no changes to original files.
    for(U i=0;i<240u;++i){
        frame(i%16u<2u?1u:0u);
        Mon observed=party(c);
        bool ready=c->rawRead8(c,countAddr,0)==1u&&starter(observed);
        if(ready&&same(previous,observed)){
            t.observed=true;t.mon=observed;t.endSeed=last;
            if(t.continuous)t.found=locate(start,t.draws,t.mon);
            t.forecastMatch=t.forecastMade&&match(expected,t.mon);
            return t;
        }
        previous=ready?observed:Mon{};
    }
    t.endSeed=last;return t;
}
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios){
    self_test();
    require(rom.size()==16u*1024u*1024u,"FireRed ROM must be 16 MiB");
    const U hash=crc(rom);
    require(hash==0xdd88761cu||hash==0x84ee4776u,"Requires unmodified English FireRed v1.0 or v1.1 (CRC32 DD88761C or 84EE4776)");
    require(!state.empty(),"B42 requires raw native checkpoint at starter confirmation");
    std::cout<<"STARTER_PROBE B44 FireRed English read-only native input experiment; no GPU or shiny guarantee\n";
    std::cout<<"STARTER_ROM revision="<<(hash==0xdd88761cu?"1.0":"1.1")<<std::endl;
    U observed=0,matched=0,repeated=0,forecasts=0,forecastMatches=0,actionOffset=0;
    bool calibrated=false;std::vector<Mon> unique;
    for(U delay:{0u,1u,2u,4u,8u,16u}){
        bool heldout=calibrated;
        auto t=run(rom,state,delay,heldout,actionOffset,bios);
        if(t.forecastMade){++forecasts;if(t.forecastMatch)++forecastMatches;}
        bool uniqueMatch=t.observed&&t.continuous&&t.found.count==1u&&t.found.offset>=t.idle;
        bool replay=false;
        if(t.observed){
            ++observed;
            if(std::none_of(unique.begin(),unique.end(),[&](const Mon& m){return same(m,t.mon);}))unique.push_back(t.mon);
            auto r=run(rom,state,delay,heldout,actionOffset,bios);
            replay=r.observed&&same(t.mon,r.mon)&&t.endSeed==r.endSeed&&t.frames==r.frames&&
                t.continuous==r.continuous&&t.draws==r.draws&&t.found.count==r.found.count&&t.found.offset==r.found.offset;
            if(replay)++repeated;
        }
        if(uniqueMatch)++matched;
        if(!calibrated&&uniqueMatch&&replay){actionOffset=t.found.offset-t.idle;calibrated=true;}
        std::cout<<"STARTER_TRIAL delay_frames="<<delay<<" elapsed_frames="<<t.frames<<" observed="<<t.observed
            <<" rng_continuous="<<t.continuous<<" draws="<<t.draws<<" idle_draws="<<t.idle
            <<" method1_matches="<<t.found.count<<" replay_match="<<replay;
        if(uniqueMatch)std::cout<<" candidate_offset="<<t.found.offset<<" action_offset="<<t.found.offset-t.idle;
        if(t.observed)std::cout<<" species="<<t.mon.species<<" nature="<<t.mon.pid%25u
            <<" shiny="<<((((t.mon.pid&65535u)^(t.mon.pid>>16u)^(t.mon.ot&65535u)^(t.mon.ot>>16u)))<8u);
        std::cout<<" prospective="<<(t.forecastMade?(t.forecastMatch?"match":"miss"):"not_tested")<<std::endl;
    }
    const char* status=!observed?"INCONCLUSIVE":repeated!=observed?"REPLAY_MISMATCH":matched==observed?"CORRELATED":"PARTIAL";
    std::cout<<"STARTER_SUMMARY observed="<<observed<<" unique_outcomes="<<unique.size()<<" method1_unique="<<matched
        <<" repeated="<<repeated<<" prospective_tests="<<forecasts<<" prospective_matches="<<forecastMatches
        <<" status="<<status<<" (frame-boundary correlation, not instruction-level RNG trace; no save writes)\n";
    return repeated!=observed?2:0;
}
}
