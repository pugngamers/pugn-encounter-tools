// Read-only English FireRed v1.0/v1.1 and LeafGreen v1.1 starter observation and timing probe.
// Included by frame_bench.cpp after Instance; no independent game writes.
namespace starter42 {
using U=uint32_t;
constexpr U rngAddr=0x03005000u,partyAddr=0x02024284u,countAddr=0x02024029u;
constexpr U ivMask=0x3fffffffu;
// Exact ROM identities; matching FR/LG v1.1 symbols do not waive runtime calibration.
constexpr U fireRed10=0xdd88761cu,fireRed11=0x84ee4776u,leafGreen11=0xdaffececu;
static constexpr bool supports_starter(U hash){return hash==fireRed10||hash==fireRed11||hash==leafGreen11;}
static constexpr bool supports_wild(U hash){return hash==fireRed11||hash==leafGreen11;}
static constexpr const char* rom_name(U hash){return hash==fireRed10?"FireRed v1.0":hash==fireRed11?"FireRed v1.1":hash==leafGreen11?"LeafGreen v1.1":"Unsupported";}
static_assert(supports_starter(fireRed10)&&!supports_wild(fireRed10),"FireRed v1.0 remains starter-only");
static_assert(supports_starter(fireRed11)&&supports_wild(fireRed11),"FireRed v1.1 regression");
static_assert(supports_starter(leafGreen11)&&supports_wild(leafGreen11),"LeafGreen v1.1 routing");
static_assert(!supports_starter(0u)&&!supports_wild(0u),"Unknown ROM must be rejected");
static U next(U x){return x*0x41c64e6du+0x6073u;}
static U crc(const std::vector<uint8_t>& bytes){
    U c=0xffffffffu;
    for(auto b:bytes){c^=b;for(int i=0;i<8;++i)c=(c>>1u)^((0u-(c&1u))&0xedb88320u);}
    return ~c;
}
struct Mon {U pid=0,ot=0,ivs=0,species=0,level=0,abilitySlot=0;bool valid=false;};
static bool same(const Mon& a,const Mon& b){
    return a.valid&&b.valid&&a.pid==b.pid&&a.ot==b.ot&&a.ivs==b.ivs&&a.species==b.species&&a.level==b.level&&a.abilitySlot==b.abilitySlot;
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
            m.ivs=value&ivMask;m.abilitySlot=value>>31u;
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
static bool is_shiny(U pid,U ot){return ((pid&65535u)^(pid>>16u)^(ot&65535u)^(ot>>16u))<8u;}
static U iv_total(U ivs){U sum=0;for(U i=0;i<6u;++i)sum+=(ivs>>(5u*i))&31u;return sum;}
static U previous(U seed){return (seed-0x6073u)*0xeeb9eb65u;}
static bool meets_ivs(U ivs,const std::array<U,6>& minima){
    for(U i=0;i<6u;++i)if(((ivs>>(5u*i))&31u)<minima[i])return false;
    return true;
}
static void log_ivs(U ivs){
    std::cout<<" hp="<<(ivs&31u)<<" atk="<<((ivs>>5u)&31u)<<" def="<<((ivs>>10u)&31u)
        <<" spe="<<((ivs>>15u)&31u)<<" spa="<<((ivs>>20u)&31u)<<" spd="<<((ivs>>25u)&31u);
}
struct ExactSpread {U total=0,shiny=0;std::array<U,25> shinyNatures{};};
// Exhaust every possible state at the first IV draw with the required 15 bits.
// The upper ignored bit and lower 16 bits are free: exactly 131072 states.
// The bijective LCRNG determines the preceding PID and subsequent IV draw.
static ExactSpread exact_spread(U ivs,U ot){
    ExactSpread result;
    U first=ivs&32767u,second=(ivs>>15u)&32767u;
    for(U top:{0u,1u})for(U lo=0u;lo<65536u;++lo){
        U state=((first|(top<<15u))<<16u)|lo;
        if(((next(state)>>16u)&32767u)!=second)continue;
        U seed=previous(previous(previous(state)));
        Pair p=predict(seed);
        require(p.ivs==ivs,"inverse spread roundtrip mismatch");
        ++result.total;
        if(is_shiny(p.pid,ot)){++result.shiny;++result.shinyNatures[p.pid%25u];}
    }
    return result;
}
// Full-period distance via bit lifting. For this full-period mixed LCG,
// advancing 2^k toggles bit k without altering the lower k bits.
static U jump(U state,U n){
    U a=0x41c64e6du,b=0x6073u;
    while(n){if(n&1u)state=a*state+b;b=b*(a+1u);a=a*a;n>>=1u;}
    return state;
}
static U cycle_distance(U from,U to){
    U a=0x41c64e6du,b=0x6073u,n=0;
    for(U k=0;k<32u;++k){
        U bit=U(1u)<<k;
        if((from^to)&bit){from=a*from+b;n|=bit;}
        b=b*(a+1u);a=a*a;
    }
    require(from==to,"full-cycle distance mismatch");return n;
}
// If first PID output state is (h<<16)|lo, second output high word is
// A*h + carry (mod 65536). Since A is odd, bit k of h XOR second
// is independent of h's bit k and higher bits. Prune inconsistent prefixes
// from bit 3 upward; bits 0..2 are unconstrained by the shiny predicate.
template<class F>static void shiny_prefix(U lo,U carry,U tx,U h,U k,F& visit){
    if(k==16u){visit((h<<16u)|lo);return;}
    U bit=1u<<k;
    if((h^(h*0x41c64e6du+carry)^tx)&bit)return;
    shiny_prefix(lo,carry,tx,h,k+1u,visit);
    shiny_prefix(lo,carry,tx,h|bit,k+1u,visit);
}
template<class F>static void enumerate_low(U lo,U tx,F& visit){
    U carry=U((uint64_t(lo)*0x41c64e6dull+0x6073ull)>>16u);
    for(U h=0;h<8u;++h)shiny_prefix(lo,carry,tx,h,3u,visit);
}
static constexpr bool valid_starter_target(U species){return species==0u||species==1u||species==4u||species==7u;}
static constexpr bool starter_matches(U requested,U observed){return observed!=0u&&valid_starter_target(observed)&&(!requested||requested==observed);}
static_assert(starter_matches(0u,1u)&&starter_matches(4u,4u)&&!starter_matches(4u,7u)&&!starter_matches(0u,25u),"Starter species gate");
constexpr U starterReferenceHorizon=524288u,deepStarterHorizon=2147483648u,maxStarterHorizon=4294000000u;
static_assert(uint64_t(maxStarterHorizon)+240u<0xffffffffull,"starter frame counter safety margin");
struct HuntProfile{
    U species=0u;
    U nature=25u,horizon=65536u,minimumTotal=0u;
    bool shinyOnly=true,direct=false;
    // Display order HP,Atk,Def,SpA,SpD,Spe (not packed order).
    std::array<U,6> minimum={15,15,20,20,15,15},maximum={31,31,31,31,31,31};
};
static U display_iv(U packed,U i){
    constexpr U index[]={0,1,2,4,5,3};return (packed>>(5u*index[i]))&31u;
}
static U profile_deficit(U packed,const HuntProfile& profile){
    U result=0;
    for(U i=0;i<6u;++i){
        U v=display_iv(packed,i);
        if(v<profile.minimum[i])result+=profile.minimum[i]-v;
        if(v>profile.maximum[i])result+=v-profile.maximum[i];
    }
    U total=iv_total(packed);if(total<profile.minimumTotal)result+=profile.minimumTotal-total;
    return result;
}
static bool nature_ok(Pair p,const HuntProfile& profile){return profile.nature==25u||p.pid%25u==profile.nature;}
static bool fits(Pair p,const HuntProfile& profile){return nature_ok(p,profile)&&profile_deficit(p.ivs,profile)==0u;}
struct Pick{bool valid=false;U delay=0;Pair value{};};
static bool better(Pick a,Pick b,const HuntProfile& p){
    if(!b.valid)return true;
    bool an=nature_ok(a.value,p),bn=nature_ok(b.value,p);
    if(an!=bn)return an;
    U ad=profile_deficit(a.value.ivs,p),bd=profile_deficit(b.value.ivs,p);
    if(ad!=bd)return ad<bd;
    U as=iv_total(a.value.ivs),bs=iv_total(b.value.ivs);
    if(as!=bs)return as>bs;
    return a.delay<b.delay;
}
// Indexed search selects the earliest exact candidate, never a relaxed match.
static void consider_window(Pick candidate,const HuntProfile& profile,U low,U high,Pick& best,Pick& earliest,U& exact){
    if(candidate.delay<low||candidate.delay>high)return;
    if(better(candidate,best,profile))best=candidate;
    if(fits(candidate.value,profile)){++exact;if(!earliest.valid||candidate.delay<earliest.delay)earliest=candidate;}
}
// Independent reverse search for tight IV profiles. The bounded cost guard
// keeps broad profiles on the existing shiny-prefix index.
struct ReverseProfileResult{
    bool checked=false;uint64_t exact=0;Pick earliest{},windowEarliest{};
};
static ReverseProfileResult reverse_profile(U origin,U ot,const HuntProfile& profile,U low,U high){
    uint64_t combinations=1;
    for(U i=0;i<6u;++i){
        combinations*=uint64_t(profile.maximum[i]-profile.minimum[i]+1u);
        if(combinations>250000u)return {};
    }
    ReverseProfileResult result;result.checked=true;
    constexpr U shifts[]={0,5,10,20,25,15};
    auto visit=[&](auto&& self,U index,U packed)->void{
        if(index<6u){
            for(U v=profile.minimum[index];v<=profile.maximum[index];++v)
                self(self,index+1u,packed|(v<<shifts[index]));
            return;
        }
        for(U seed:pfbridge::origins(packed)){
            Pair value=predict(seed);
            require(value.ivs==packed,"PokéFinder reverse spread mismatch");
            if(!is_shiny(value.pid,ot)||!fits(value,profile))continue;
            U delay=pfbridge::distance(origin,seed);
            require(jump(origin,delay)==seed,"PokéFinder reverse candidate distance mismatch");
            ++result.exact;
            Pick p{true,delay,value};
            if(!result.earliest.valid||delay<result.earliest.delay)result.earliest=p;
            if(delay>=low&&delay<=high&&(!result.windowEarliest.valid||delay<result.windowEarliest.delay))
                result.windowEarliest=p;
        }
    };
    visit(visit,0u,0u);
    return result;
}
static void log_pick(const char* label,Pick p,const HuntProfile& profile){
    std::cout<<label<<" present="<<p.valid;
    if(p.valid){std::cout<<" delay="<<p.delay<<" nature="<<p.value.pid%25u
        <<" iv_total="<<iv_total(p.value.ivs)<<" meets_profile="<<fits(p.value,profile)
        <<" iv_deficit="<<profile_deficit(p.value.ivs,profile);log_ivs(p.value.ivs);}
    std::cout<<std::endl;
}
static void cycle_self_test(){
    for(U from:{0u,1u,0xffffffffu,0x12345678u})for(U offset:{0u,1u,2u,17u,65536u,0x80000000u,0xffffffffu}){
        U target=jump(from,offset);require(cycle_distance(from,target)==offset,"cycle distance test");
        if(offset<=17u)require(target==advance(from,offset),"jump vector");
    }
    for(U lo:{0u,1u,0x1234u,65535u})for(U tx:{0u,0x1234u,65535u}){
        std::vector<U> pruned,brute;
        auto add=[&](U state){pruned.push_back(state);};
        enumerate_low(lo,tx,add);
        for(U hi=0;hi<65536u;++hi){
            U state=(hi<<16u)|lo;
            if((hi^(next(state)>>16u)^tx)<8u)brute.push_back(state);
        }
        std::sort(pruned.begin(),pruned.end());require(pruned==brute,"shiny prefix exhaustive slice parity");
    }
    HuntProfile p;p.nature=15u;p.minimum={1,2,3,4,5,6};p.maximum=p.minimum;
    U ivs=1u|(2u<<5u)|(3u<<10u)|(6u<<15u)|(4u<<20u)|(5u<<25u);
    require(fits({15u,ivs},p)&&!fits({16u,ivs},p)&&profile_deficit(ivs,p)==0u,"profile IV order");
    ++p.maximum[5];require(fits({15u,ivs+(1u<<15u)},p),"upper IV threshold");
    require(!fits({15u,ivs+(2u<<15u)},p),"upper IV rejection");
}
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
    for(U seed:{0u,1u,0xffffffffu,0x12345678u})
        require(previous(next(seed))==seed&&next(previous(seed))==seed,"RNG inverse vector");
    auto perfect=exact_spread(0x3fffffffu,0u);
    require(perfect.total>0u&&perfect.total<=131072u,"perfect spread inverse count");
    auto generated=predict(0u);U testOt=(generated.pid&65535u)^(generated.pid>>16u);
    auto generatedSpread=exact_spread(generated.ivs,testOt);
    require(generatedSpread.shiny>0u&&generatedSpread.shinyNatures[generated.pid%25u]>0u,"known shiny spread missing");
    require(meets_ivs(0x3fffffffu,{31u,31u,31u,31u,31u,31u})&&!meets_ivs(0u,{1u,0u,0u,0u,0u,0u}),"minimum IV filter vector");
    auto target=predict(advance(0u,17u));Mon m;m.valid=true;m.pid=target.pid;m.ivs=target.ivs;
    auto found=locate(0u,21u,m);
    require(found.count==1u&&found.offset==17u&&locate(0u,20u,m).count==0u,"candidate range boundary");
    cycle_self_test();
    // An independently brute-forced exact spread has the same set of shiny
    // origins as the imported reverse solver, including zero-match cases.
    for(U origin:{0u,0x12345678u,0xffffffffu}){
        Pair sample=predict(origin);
        HuntProfile precise;precise.nature=25u;
        for(U i=0;i<6u;++i)precise.minimum[i]=precise.maximum[i]=display_iv(sample.ivs,i);
        for(U ot:{0u,(sample.pid&65535u)^(sample.pid>>16u)}){
            auto result=reverse_profile(origin,ot,precise,257u,maxStarterHorizon);
            require(result.checked&&result.exact==exact_spread(sample.ivs,ot).shiny,"PokéFinder exact profile parity");
        }
    }
    HuntProfile longProfile;longProfile.nature=25u;longProfile.minimum={0,0,0,0,0,0};
    Pick best{},earliest{};U exact=0;
    for(U delay:{maxStarterHorizon,deepStarterHorizon+1u,deepStarterHorizon,starterReferenceHorizon+1u,256u,maxStarterHorizon+1u}){
        Pair candidate=predict(jump(0u,delay));
        consider_window({true,delay,candidate},longProfile,257u,maxStarterHorizon,best,earliest,exact);
    }
    require(exact==4u&&earliest.delay==starterReferenceHorizon+1u,"extended indexed window selection");
    best={};earliest={};exact=0;
    consider_window({true,deepStarterHorizon+1u,predict(0u)},longProfile,257u,deepStarterHorizon,best,earliest,exact);
    require(!earliest.valid&&exact==0u,"deep window rejects beyond limit");
    longProfile.minimum={31,31,31,31,31,31};
    consider_window({true,deepStarterHorizon,predict(0u)},longProfile,257u,deepStarterHorizon,best,earliest,exact);
    require(!earliest.valid&&exact==0u,"extended window preserves exact IV gates");
    std::cout<<"STARTER_SELF_TEST permutations=24 cycle_prefix_slices=12 status=PASS (synthetic only)\n";return 0;
}
struct Trial {
    U delay=0,frames=0,draws=0,idle=0,startSeed=0,actionSeed=0,endSeed=0;
    bool continuous=true,observed=false,forecastMade=false,forecastMatch=false;
    Match found{};Mon mon{};
};
static Trial run(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,U delay,bool forecast,U baseOffset,const std::vector<uint8_t>& bios,int mode=0,bool progress=true,std::vector<uint8_t>* resultState=nullptr,const char* phase="execute",bool direct=false){
    Instance inst(rom,mode,state,bios,true);auto* c=inst.core;
    require(c->rawRead8(c,countAddr,0)==0u&&!party(c).valid,"starter checkpoint must have empty player party");
    Trial t;t.delay=delay;U start=c->rawRead32(c,rngAddr,0);
    // Explicit experimental seed manipulation in a disposable instance only.
    if(direct){
        start=pfbridge::advance(start,delay);
        c->rawWrite32(c,rngAddr,0,start);
        require(c->rawRead32(c,rngAddr,0)==start,"direct RNG seed readback failed");
        delay=0u;
    }
    U last=start;t.startSeed=start;
    Pair expected{};
    // Freeze the forecast before any idle or action input, from the checkpoint seed.
    if(forecast){require(uint64_t(baseOffset)+delay<0xffffffffull,"starter predicted offset overflow");expected=predict(jump(start,baseOffset+delay));t.forecastMade=true;}
    auto frame=[&](U keys){
        c->setKeys(c,keys);inst.frame();++t.frames;
        U s=c->rawRead32(c,rngAddr,0),d=0;
        if(t.continuous&&distance(last,s,d)&&uint64_t(t.draws)+d<0xffffffffull)t.draws+=d;
        else t.continuous=false;
        last=s;
    };
    auto idleStart=Clock::now(),lastProgress=idleStart;
    for(U i=0;i<delay;++i){
        frame(0u);
        if(progress&&delay>256u&&((i+1u)%2048u==0u||i+1u==delay)){
            auto now=Clock::now();
            if(i+1u==delay||i+1u==2048u||std::chrono::duration<double>(now-lastProgress).count()>=5.0){
                std::cout<<"TARGET_PROGRESS idle_frames="<<i+1u<<" requested="<<delay<<" phase="<<phase
                    <<" seconds="<<std::chrono::duration<double>(now-idleStart).count()<<std::endl;
                lastProgress=now;
            }
        }
    }
    t.idle=t.draws;t.actionSeed=last;
    Mon previous{};
    // A pulses only after setup; no changes to the original files.
    for(U i=0;i<240u;++i){
        frame(i%16u<2u?1u:0u);
        Mon observed=party(c);
        bool ready=c->rawRead8(c,countAddr,0)==1u&&starter(observed);
        if(ready&&same(previous,observed)){
            t.observed=true;t.mon=observed;t.endSeed=last;
            if(t.continuous)t.found=locate(start,t.draws,t.mon);
            t.forecastMatch=t.forecastMade&&t.continuous&&match(expected,t.mon)&&t.found.count==1u&&t.found.offset==baseOffset+delay;
            if(resultState){resultState->resize(c->stateSize(c));require(c->saveState(c,resultState->data()),"starter result snapshot failed");}
            return t;
        }
        previous=ready?observed:Mon{};
    }
    t.endSeed=last;return t;
}
static int probe(const std::vector<uint8_t>& rom,const std::vector<uint8_t>& state,const std::vector<uint8_t>& bios,const HuntProfile& profile,const std::filesystem::path& outputDir={}){
    self_test();
    require(rom.size()==16u*1024u*1024u,"Supported FRLG ROM must be 16 MiB");
    const U hash=crc(rom);
    require(supports_starter(hash),"Requires clean English FireRed v1.0/v1.1 or LeafGreen v1.1 (CRC32 DD88761C, 84EE4776, DAFFECEC)");
    require(!state.empty(),"B42 requires raw native checkpoint at starter confirmation");
    require(valid_starter_target(profile.species),"Invalid requested starter species");
    std::cout<<"STARTER_PROBE B48 native execution mode parity and cost-aware target selection\n";
    std::cout<<"STARTER_ROM revision="<<(hash==fireRed10?"1.0":"1.1")<<" game="<<rom_name(hash)<<std::endl;
    U observed=0,matched=0,repeated=0,forecasts=0,forecastMatches=0,baseOffset=0;
    Trial root{};bool calibrated=false;std::vector<Mon> unique;
    auto replay=[&](const Trial& t,const Trial& r){
        return r.observed&&same(t.mon,r.mon)&&t.startSeed==r.startSeed&&t.endSeed==r.endSeed&&t.frames==r.frames&&
            t.continuous==r.continuous&&t.draws==r.draws&&t.found.count==r.found.count&&
            t.found.offset==r.found.offset&&t.forecastMatch==r.forecastMatch;
    };
    for(U delay:{0u,1u,2u,3u,4u,8u,16u,31u,64u,127u,256u}){
        const bool heldout=calibrated&&delay>=2u;
        auto t=run(rom,state,delay,heldout,baseOffset,bios);
        bool uniqueMatch=t.observed&&t.continuous&&t.found.count==1u&&t.found.offset>=t.idle;
        bool replayMatch=false;
        if(t.observed){
            ++observed;
            if(std::none_of(unique.begin(),unique.end(),[&](const Mon& m){return same(m,t.mon);}))unique.push_back(t.mon);
            auto r=run(rom,state,delay,heldout,baseOffset,bios);
            replayMatch=replay(t,r);if(replayMatch)++repeated;
        }
        if(uniqueMatch)++matched;
        if(delay==0u){
            root=t;
            if(uniqueMatch&&replayMatch){
                if(!starter_matches(profile.species,t.mon.species)){
                    std::cout<<"TARGET_SUMMARY status=SKIPPED reason=starter_species_mismatch expected="<<profile.species<<" observed="<<t.mon.species<<std::endl;
                    return 0;
                }
                baseOffset=t.found.offset;
            }
        }
        bool identity=t.observed&&root.observed&&t.startSeed==root.startSeed&&t.mon.ot==root.mon.ot&&t.mon.species==root.mon.species;
        if(delay==1u){
            calibrated=root.observed&&root.continuous&&root.found.count==1u&&repeated==2u&&
                uniqueMatch&&identity&&t.found.offset==baseOffset+1u;
            std::cout<<"STARTER_CALIBRATION points=2 base_offset="<<baseOffset<<" slope=1 status="<<(calibrated?"PASS":"INCONCLUSIVE")<<std::endl;
        }
        bool forecastOk=t.forecastMatch&&identity&&replayMatch;
        if(t.forecastMade){++forecasts;if(forecastOk)++forecastMatches;}
        std::cout<<"STARTER_TRIAL delay_frames="<<delay<<" elapsed_frames="<<t.frames<<" observed="<<t.observed
            <<" rng_continuous="<<t.continuous<<" draws="<<t.draws<<" idle_draws="<<t.idle
            <<" method1_matches="<<t.found.count<<" replay_match="<<replayMatch;
        if(uniqueMatch)std::cout<<" candidate_offset="<<t.found.offset<<" action_offset="<<t.found.offset-t.idle;
        if(heldout)std::cout<<" predicted_offset="<<baseOffset+delay<<" identity_match="<<identity;
        if(t.observed)std::cout<<" species="<<t.mon.species<<" nature="<<t.mon.pid%25u
            <<" iv_total="<<iv_total(t.mon.ivs)<<" shiny="<<is_shiny(t.mon.pid,t.mon.ot);
        std::cout<<" prospective="<<(t.forecastMade?(forecastOk?"match":"miss"):"not_tested")<<std::endl;
    }
    bool ready=calibrated&&observed==11u&&matched==11u&&repeated==11u&&forecasts==9u&&forecastMatches==9u;
    std::cout<<"STARTER_SUMMARY observed="<<observed<<" unique_outcomes="<<unique.size()<<" method1_unique="<<matched
        <<" repeated="<<repeated<<" prospective_tests="<<forecasts<<" prospective_matches="<<forecastMatches
        <<" status="<<(ready?"PREDICTIVE":repeated!=observed?"REPLAY_MISMATCH":"INCONCLUSIVE")
        <<" (two calibration points; nine separate holdouts; no save writes)"<<std::endl;
    if(!ready){std::cout<<"TARGET_SUMMARY status=SKIPPED reason=holdout_gate\n";return repeated!=observed?2:0;}
    if(profile.direct){
        require(profile.shinyOnly&&!outputDir.empty(),"experimental direct mode requires shiny target and output directory");
        for(U delay:{257u,4096u}){
            auto natural=run(rom,state,delay,true,baseOffset,bios,0,false);
            auto direct=run(rom,state,delay,true,baseOffset,bios,0,false,nullptr,"control",true);
            auto again=run(rom,state,delay,true,baseOffset,bios,0,false,nullptr,"control",true);
            bool ok=natural.forecastMatch&&direct.forecastMatch&&same(natural.mon,direct.mon)&&
                natural.endSeed==direct.endSeed&&replay(direct,again)&&direct.frames<=240u;
            std::cout<<"DIRECT_CONTROL delay="<<delay<<" natural_frames="<<natural.frames
                <<" direct_frames="<<direct.frames<<" status="<<(ok?"PASS":"FAIL")<<std::endl;
            if(!ok){std::cout<<"TARGET_SUMMARY status=SKIPPED reason=direct_control_failed\n";return 2;}
        }
    }
    // Full-period mathematical feasibility of exact IV spreads, independent
    // of timing. No assertion that these states are practically reachable.
    for(const auto& s:std::vector<std::pair<const char*,U>>{
        {"six_perfect",0x3fffffffu},
        {"special_attacker_zero_atk",0x3fffffffu&~(31u<<5u)},
        {"trick_room_zero_spe",0x3fffffffu&~(31u<<15u)}}){
        auto begin=Clock::now();auto found=exact_spread(s.second,root.mon.ot);
        std::cout<<"SPREAD_FEASIBILITY profile="<<s.first<<" states_examined=131072 all_pid_matches="<<found.total
            <<" shiny_matches="<<found.shiny<<" adamant_shiny="<<found.shinyNatures[3]
            <<" modest_shiny="<<found.shinyNatures[15]<<" jolly_shiny="<<found.shinyNatures[13]
            <<" timid_shiny="<<found.shinyNatures[10]
            <<" seconds="<<std::chrono::duration<double>(Clock::now()-begin).count()
            <<" scope=full_lcrng_period_method1_not_reachability"<<std::endl;
    }
    constexpr U low=257u;const U high=profile.horizon;
    require(high>=low&&high<=maxStarterHorizon&&profile.nature<=25u,"profile range");
    for(U i=0;i<6u;++i)require(profile.minimum[i]<=profile.maximum[i]&&profile.maximum[i]<=31u,"invalid IV range");
    std::cout<<"CUSTOM_PROFILE nature="<<profile.nature<<" horizon="<<high<<" order=HP,Atk,Def,SpA,SpD,Spe";
    for(U i=0;i<6u;++i)std::cout<<" iv"<<i<<"="<<profile.minimum[i]<<":"<<profile.maximum[i];
    std::cout<<std::endl;
    const U origin=jump(root.startSeed,baseOffset);
    // Independently cross-check a bounded prefix; large shiny windows use the exact full-period index.
    using Record=std::array<U,3>;
    std::vector<Record> bounded,fromCycle;
    const U referenceHigh=profile.shinyOnly?std::min(high,starterReferenceHorizon):high;
    U seed=jump(origin,low),boundedExact=0;
    Pick boundedBest{},boundedEarliest{};
    for(U d=low;d<=referenceHigh;++d){
        Pair p=predict(seed);
        if(is_shiny(p.pid,root.mon.ot)||!profile.shinyOnly){
            if(profile.shinyOnly)bounded.push_back({d,p.pid,p.ivs});Pick candidate{true,d,p};
            if(better(candidate,boundedBest,profile))boundedBest=candidate;
            if(fits(p,profile)){++boundedExact;if(!boundedEarliest.valid)boundedEarliest=candidate;
                if(!profile.shinyOnly&&high>starterReferenceHorizon)break;}
        }
        seed=next(seed);
    }
    Pick fullEarliest{},nextExact{};
    if(!profile.shinyOnly){
        std::cout<<"COMPETITIVE_STARTER_SUMMARY bounded_exact="<<boundedExact<<" horizon="<<high<<" count_scope="<<(high>starterReferenceHorizon?"first_match_only":"complete")<<" full_cycle_feasibility=not_tested"<<std::endl;
        if(!boundedEarliest.valid){std::cout<<"TARGET_SUMMARY status=SKIPPED reason=no_exact_profile_in_execution_window"<<std::endl;return 0;}
    }else{
    auto searchStart=Clock::now();
    uint64_t fullShiny=0,fullExact=0;
    Pick fullBest{};
    // Cost/quality frontier: earliest exact and best exact per practical delay budget.
    constexpr std::array<U,10> budgets={8192u,16384u,65536u,262144u,starterReferenceHorizon,1048576u,16777216u,deepStarterHorizon,maxStarterHorizon,0xffffffffu};
    std::array<Pick,budgets.size()> frontier{};
    std::array<uint64_t,budgets.size()> frontierCount{};
    std::array<uint64_t,25> natureCounts{};
    Pick indexedBest{},indexedEarliest{};U indexedExact=0,indexedShiny=0;
    U tx=(root.mon.ot&65535u)^(root.mon.ot>>16u);
    auto visit=[&](U first){
        U pre=previous(first);Pair p=predict(pre);
        require(is_shiny(p.pid,root.mon.ot),"nonshiny generated by prefix enumeration");
        ++fullShiny;++natureCounts[p.pid%25u];
        U d=cycle_distance(origin,pre);Pick candidate{true,d,p};
        if(better(candidate,fullBest,profile))fullBest=candidate;
        if(fits(p,profile)){
            ++fullExact;if(!fullEarliest.valid||d<fullEarliest.delay)fullEarliest=candidate;
            if(d>high&&(!nextExact.valid||d<nextExact.delay))nextExact=candidate;
            for(size_t i=0;i<budgets.size();++i)if(d<=budgets[i]){
                ++frontierCount[i];if(better(candidate,frontier[i],profile))frontier[i]=candidate;
            }
        }
        if(d>=low&&d<=referenceHigh)fromCycle.push_back({d,p.pid,p.ivs});
        if(d>=low&&d<=high){++indexedShiny;consider_window(candidate,profile,low,high,indexedBest,indexedEarliest,indexedExact);}
    };
    for(U lo=0u;lo<65536u;++lo)enumerate_low(lo,tx,visit);
    std::sort(fromCycle.begin(),fromCycle.end());
    require(fromCycle==bounded,"full-period enumeration and bounded sequential reference mismatch");
    require(fullExact>=indexedExact&&fullShiny>=indexedShiny&&indexedExact>=boundedExact,"full-period counts inconsistent");
    if(referenceHigh==high)require(indexedExact==boundedExact&&indexedShiny==bounded.size()&&indexedEarliest.valid==boundedEarliest.valid&&(!indexedEarliest.valid||indexedEarliest.delay==boundedEarliest.delay),"bounded exact selection mismatch");
    auto reverse=reverse_profile(origin,root.mon.ot,profile,low,high);
    if(reverse.checked){
        auto equal=[](Pick a,Pick b){return a.valid==b.valid&&(!a.valid||
            (a.delay==b.delay&&a.value.pid==b.value.pid&&a.value.ivs==b.value.ivs));};
        require(reverse.exact==fullExact&&equal(reverse.earliest,fullEarliest)&&
            equal(reverse.windowEarliest,indexedEarliest),"PokéFinder full-profile parity mismatch");
        std::cout<<"POKEFINDER_PROFILE_CHECK exact="<<reverse.exact<<" status=PASS"<<std::endl;
    }else std::cout<<"POKEFINDER_PROFILE_CHECK status=SKIPPED reason=broad_iv_range"<<std::endl;
    boundedBest=indexedBest;boundedEarliest=indexedEarliest;boundedExact=indexedExact;
    std::cout<<"CYCLE_SUMMARY mathematical_states=4294967296 shiny_candidates="<<fullShiny
        <<" exact_profile_matches="<<fullExact<<" bounded_shinies="<<indexedShiny
        <<" bounded_exact="<<boundedExact<<" seconds="<<std::chrono::duration<double>(Clock::now()-searchStart).count()
        <<" reference_horizon="<<referenceHigh<<" bounded_exact_record_parity=match status="<<(fullExact?"FEASIBLE":"IMPOSSIBLE_IN_METHOD1_MODEL")
        <<" (not practical reachability; every shiny state enumerated by exact prefix pruning)"<<std::endl;
    for(U i=0;i<25u;++i)std::cout<<"NATURE_COUNT nature="<<i<<" shinies="<<natureCounts[i]<<std::endl;
    log_pick("FULL_CYCLE_EARLIEST_EXACT",fullEarliest,profile);
    log_pick("FULL_CYCLE_BEST_SHINY",fullBest,profile);
    log_pick("BOUNDED_EARLIEST_EXACT",boundedEarliest,profile);
    log_pick("BOUNDED_BEST_SHINY",boundedBest,profile);
    for(size_t i=0;i<budgets.size();++i){
        std::cout<<"COST_FRONTIER max_modeled_delay="<<budgets[i]<<" exact_matches="<<frontierCount[i];
        if(frontier[i].valid){
            std::cout<<" best_delay="<<frontier[i].delay<<" best_iv_total="<<iv_total(frontier[i].value.ivs);
            log_ivs(frontier[i].value.ivs);
        }
        std::cout<<std::endl;
    }
    }
    // The GUI requires exact targets. Do not spend time replaying a closest
    // shiny which cannot be exported. Standalone diagnostic probes still
    // retain their original closest-shiny behavior.
    if(!outputDir.empty()&&!boundedEarliest.valid){
        std::cout<<"TARGET_SUMMARY status=SKIPPED reason=no_exact_starter_in_window horizon="<<high
            <<" next_modeled_delay="<<(nextExact.valid?std::to_string(nextExact.delay):"none")
            <<" (mathematical prediction only; distant reachability is not verified)"<<std::endl;
        return 0;
    }
    // Measure native modes against the same deterministic checkpoint and inputs.
    // No raw RNG writes or assumed equivalence between video modes.
    constexpr U speedDelay=4096u;
    const int modes[]={0,7,-1};const char* names[]={"full","skip7","headless"};
    std::array<Trial,3> controls{};
    std::array<double,3> medians{};
    std::array<bool,3> modeOk{};
    std::array<std::array<double,3>,3> timings{};
    int fastest=0;
    if(!profile.direct){
    for(U pass=0;pass<3u;++pass)for(U pos=0;pos<3u;++pos){
        U i=(pass+pos)%3u;
        auto begin=Clock::now();auto t=run(rom,state,speedDelay,true,baseOffset,bios,modes[i],false);
        timings[i][pass]=std::chrono::duration<double>(Clock::now()-begin).count();
        bool correct=t.forecastMatch&&t.startSeed==root.startSeed&&t.mon.ot==root.mon.ot&&t.mon.species==root.mon.species;
        if(pass==0u){controls[i]=t;modeOk[i]=correct;}
        else modeOk[i]=modeOk[i]&&correct&&replay(controls[i],t);
        std::cout<<"EXECUTION_MODE_TRIAL mode="<<names[i]<<" trial="<<pass+1u<<" delay="<<speedDelay
            <<" seconds="<<timings[i][pass]<<" exact_prediction="<<correct<<std::endl;
    }
    for(U i=0;i<3u;++i){
        auto sorted=timings[i];std::sort(sorted.begin(),sorted.end());medians[i]=sorted[1];
        modeOk[i]=modeOk[i]&&replay(controls[0],controls[i]);
        if(modeOk[i]&&medians[i]<medians[fastest])fastest=int(i);
        std::cout<<"EXECUTION_MODE_SUMMARY mode="<<names[i]<<" median_seconds="<<medians[i]
            <<" min_seconds="<<sorted[0]<<" max_seconds="<<sorted[2]
            <<" speedup_vs_full="<<(medians[i]>0?medians[0]/medians[i]:0)
            <<" native_outcome_parity="<<modeOk[i]<<std::endl;
    }
    if(!modeOk[0]){std::cout<<"TARGET_SUMMARY status=SKIPPED reason=full_control_failed\n";return 2;}
    std::cout<<"EXECUTION_MODE_SELECTED mode="<<names[fastest]<<" median_seconds="<<medians[fastest]
        <<" (selected by same-checkpoint native parity; not full serialized state equivalence)"<<std::endl;
    if(fullEarliest.valid){
        double fps=double(controls[fastest].frames)/medians[fastest];
        std::cout<<"EXACT_COST_ESTIMATE earliest_modeled_delay="<<fullEarliest.delay
            <<" measured_frames_per_second="<<fps<<" extrapolated_seconds="<<double(fullEarliest.delay)/fps
            <<" (rough extrapolation, not verified distant reachability)"<<std::endl;
    }
    }
    // Exact profile first; otherwise nearest shiny, explicitly labeled.
    if(!boundedBest.valid){std::cout<<"TARGET_SUMMARY status=SKIPPED reason=no_shiny_in_execution_window\n";return 0;}
    Pick chosen=boundedEarliest.valid?boundedEarliest:boundedBest;
    U target=chosen.delay;Pair wanted=chosen.value;
    // Independently verify the chosen target against upstream reverse IV recovery.
    U expectedOrigin=jump(origin,target);
    auto upstreamOrigins=pfbridge::origins(wanted.ivs);
    require(std::find(upstreamOrigins.begin(),upstreamOrigins.end(),expectedOrigin)!=upstreamOrigins.end(),
        "PokéFinder reverse IV origin mismatch");
    require(pfbridge::advance(origin,target)==expectedOrigin&&pfbridge::distance(origin,expectedOrigin)==target,
        "PokéFinder jump/distance mismatch");
    std::cout<<"POKEFINDER_TARGET_CHECK origin="<<expectedOrigin<<" delay="<<target<<" status=PASS"<<std::endl;
    std::cout<<"TARGET_PLAN kind="<<(boundedEarliest.valid?"exact_profile":"closest_shiny")
        <<" selected_delay="<<target<<" predicted_offset="<<baseOffset+target
        <<" predicted_shiny="<<is_shiny(wanted.pid,root.mon.ot)<<" predicted_nature="<<wanted.pid%25u<<" predicted_iv_total="<<iv_total(wanted.ivs)
        <<" meets_profile="<<fits(wanted,profile)<<" iv_deficit="<<profile_deficit(wanted.ivs,profile);
    log_ivs(wanted.ivs);std::cout<<std::endl;
    auto executeStart=Clock::now();auto t=run(rom,state,target,true,baseOffset,bios,modes[fastest],true,nullptr,"execute",profile.direct);
    double seconds=std::chrono::duration<double>(Clock::now()-executeStart).count();
    bool exact=t.forecastMatch&&match(wanted,t.mon)&&t.startSeed==(profile.direct?pfbridge::advance(root.startSeed,target):root.startSeed)&&t.mon.ot==root.mon.ot&&t.mon.species==root.mon.species
        &&(!profile.shinyOnly||is_shiny(t.mon.pid,t.mon.ot))&&fits({t.mon.pid,t.mon.ivs},profile)==fits(wanted,profile);
    bool repeat=false;double replaySeconds=0;std::vector<uint8_t> resultState;
    if(exact){auto begin=Clock::now();auto r=run(rom,state,target,true,baseOffset,bios,0,true,outputDir.empty()?nullptr:&resultState,"replay",profile.direct);repeat=replay(t,r);replaySeconds=std::chrono::duration<double>(Clock::now()-begin).count();}
    std::cout<<"TARGET_SUMMARY kind="<<(boundedEarliest.valid?"exact_profile":"closest_shiny")<<" delay="<<target
        <<" acquisition="<<(profile.direct?"direct_rng":"natural")<<" actual_frames="<<t.frames
        <<" observed="<<t.observed<<" continuous="<<t.continuous<<" candidate_matches="<<t.found.count
        <<" exact_prediction="<<exact<<" replay_match="<<repeat<<" execution_mode="<<names[fastest]<<" replay_mode=full execution_seconds="<<seconds<<" replay_seconds="<<replaySeconds;
    if(t.observed){std::cout<<" actual_shiny="<<is_shiny(t.mon.pid,t.mon.ot)<<" actual_nature="<<t.mon.pid%25u
        <<" actual_iv_total="<<iv_total(t.mon.ivs)<<" actual_meets_profile="<<fits({t.mon.pid,t.mon.ivs},profile);log_ivs(t.mon.ivs);}
    std::cout<<" status="<<(exact&&repeat?"VERIFIED":"MISS")<<" (disposable native instance; no save writes)"<<std::endl;
    if(exact&&repeat&&!outputDir.empty()){
        // Closest-shiny fallback must not silently become an acquired exact target.
        if(!fits(wanted,profile)){
            std::cout<<"TARGET_EXPORT status=SKIPPED reason=closest_shiny_not_exact_profile"<<std::endl;
        }else{
            require(!resultState.empty(),"missing verified starter state");
            Instance reload(rom,0,resultState,bios,true);auto* c=reload.core;
            bool ok=c->rawRead8(c,countAddr,0)==1u&&same(party(c),t.mon)&&c->rawRead32(c,rngAddr,0)==t.endSeed;
            std::cout<<"TARGET_RELOAD mode=starter parity="<<ok<<std::endl;
            if(!ok)return 2;
            std::ostringstream report;report<<"mode=starter\nrom_crc32="<<std::hex<<crc(rom)<<"\nsource_crc32="<<crc(state)
                <<"\ntarget_crc32="<<crc(resultState)<<std::dec<<"\ndelay="<<target<<"\nspecies="<<t.mon.species
                <<"\nnature="<<t.mon.pid%25u<<"\niv_total="<<iv_total(t.mon.ivs)<<"\nshiny="<<is_shiny(t.mon.pid,t.mon.ot)<<"\nexact_profile=1\nverified_reload=1\n";
            report<<"acquisition="<<(profile.direct?"direct_rng":"natural")<<"\n";
            report<<"pid="<<std::hex<<t.mon.pid<<"\not="<<t.mon.ot<<std::dec<<"\nability_slot="<<t.mon.abilitySlot<<"\n";
            for(U k=0;k<6u;++k)report<<"iv"<<k<<"="<<display_iv(t.mon.ivs,k)<<"\n";
            export_verified_checkpoint(outputDir,resultState,report.str());
            // Read-only diagnostic copy of the actual, independently replayed party Pokémon.
            // Never use this file to replace the game save.
            std::ofstream pk(outputDir/"verified-starter.pk3",std::ios::binary|std::ios::out);
            for(U i=0;i<100u;++i){auto b=uint8_t(c->rawRead8(c,partyAddr+i,0));pk.put(char(b));}
            pk.close();require(bool(pk),"starter PK3 diagnostic export failed");
        }
    }
    return exact&&repeat?0:2;
}
}
