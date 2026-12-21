// Stream consecutive trades and precompute the P 30-second scanner, no position state.
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <cstdint>
struct Bar { int64_t sec; double price; long double quote; };
struct Tick { int64_t t; double px, qty, ref; int64_t maker; };
int main() {
    std::deque<Bar> bars;
    long double flow=0;
    char buf[1024];
    int64_t last=-1, prev=-1;
    while(fgets(buf,sizeof buf,stdin)) {
        if(buf[0]=='a' && prev==-1) continue;
        char* p;
        auto id=strtoll(buf,&p,10);
        if(*p!=',' || (prev!=-1 && id!=prev+1)) return 3;
        prev=id;
        double px=strtod(p+1,&p);
        if(*p!=',' || !(px>0)) return 4;
        double qty=strtod(p+1,&p);
        if(*p!=',' || !(qty>0)) return 5;
        for(int i=0;i<2;i++){
            ++p;
            while(*p && *p!=',') ++p;
            if(!*p) return 6;
        }
        int64_t t=strtoll(p+1,&p,10);
        if(t<last || t>=1797177600000LL || *p!=',') return 7;
        last=t;
        if(p[1]!='t' && p[1]!='f' && p[1]!='T' && p[1]!='F') return 8;
        int64_t sec=t/1000;
        while(!bars.empty() && sec-bars.front().sec>30) {
            flow-=bars.front().quote;
            bars.pop_front();
        }
        if(bars.empty() || bars.back().sec!=sec) bars.push_back({sec,px,0});
        bars.back().price=px;
        long double q=(long double)px*qty;
        flow+=q;
        bars.back().quote+=q;
        double ref=0;
#ifdef REVERSAL
        if (bars.size()>=10 && sec-bars.front().sec==30 && flow>=50000) {
            if (px>=bars.front().price*1.04) ref=-1;
            if (px<=bars.front().price*0.96) ref=1;
        }
#ifndef FULL_HISTORY
        static bool triggered=false;
        if(ref!=0) triggered=true;
        if(!triggered) continue;
#endif
#else
        if(bars.size()>=10 && sec-bars.front().sec==30 && flow>=50000 &&
           px>=bars.front().price*1.02-1e-14) ref=bars.front().price;
#endif
        Tick x={t,px,qty,ref,p[1]=='t'||p[1]=='T'};
        if(fwrite(&x,sizeof x,1,stdout)!=1) return 9;
#ifdef PASSIVE
        int64_t shock=0;
        if(bars.size()>=10 && sec-bars.front().sec==30 && flow>=50000) {
            if(px>=bars.front().price*1.04) shock=-1;
            if(px<=bars.front().price*0.96) shock=1;
        }
        if(fwrite(&shock,sizeof shock,1,stdout)!=1) return 9;
#endif
    }
    return last<0 || ferror(stdin) || fflush(stdout) ? 10:0;
}
