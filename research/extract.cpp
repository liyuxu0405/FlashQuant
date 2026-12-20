#ifndef WINDOW
#define WINDOW 240000
#endif
// Read one unzipped USD-M aggTrades CSV from stdin. Save only P event windows.
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <stdexcept>
#include <vector>
#include <cstdint>
using namespace std;
int main(int argc, char** argv) {
    if (argc != 2 && argc != 3) return 2;
    ifstream file(argv[1]);
    double step, minimum;
    file >> step >> minimum;
    vector<int64_t> events;
    int64_t t;
    while(file >> t) events.push_back(t);
    if (events.empty()) return 2;
    if (argc == 3) events.insert(events.begin(),strtoll(argv[2],nullptr,10));
    char line[1024];
    int64_t prev=-1, last=-1;
    size_t i=0;
    while(fgets(line, sizeof line, stdin)) {
        if(line[0]=='a' && prev==-1) continue;
        char* p;
        auto id=strtoll(line,&p,10);
        if(*p!=',' || (prev!=-1 && id!=prev+1)) return 3;
        prev=id;
        char *price=p+1;
        for(int n=0; n<4; ++n) {
            ++p;
            while(*p && *p!=',') ++p;
            if(!*p) return 4;
        }
        t=strtoll(p+1,&p,10);
        if(t<last || t>=1797177600000LL || *p!=',') return 5;
        last=t;
        while(i<events.size() && t>events[i]+WINDOW) ++i;
        if(i==events.size() || t<events[i]) continue;
        double px=strtod(price,&p);
        if(!(px>0) || *p!=',') return 6;
        if(!fwrite(&t,8,1,stdout) || !fwrite(&px,8,1,stdout)) return 7;
    }
    return last<events.back() || ferror(stdin) || fflush(stdout) ? 8:0;
}
