/* SPDX-License-Identifier: GPL-2.0-only
 * Host-only structural inspection; no firmware transmission or execution.
 */
#include "PugNFirmware.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc,char **argv) {
    FILE *f;
    long size;
    unsigned char *bytes;
    PugNFwPlan plan;
    int ok;
    unsigned i;
    if(argc!=3 || (strcmp(argv[1],"patch") && strcmp(argv[1],"ram"))) return 2;
    f=fopen(argv[2],"rb");
    if(!f) return 2;
    if(fseek(f,0,SEEK_END) || (size=ftell(f))<=0 ||
       (unsigned long)size>PUGN_FW_MAX_BYTES || fseek(f,0,SEEK_SET)) {
        fclose(f);return 2;
    }
    bytes=malloc((size_t)size);
    if(!bytes) {fclose(f);return 2;}
    if(fread(bytes,1,(size_t)size,f)!=(size_t)size || fgetc(f)!=EOF || ferror(f)) {
        fclose(f);free(bytes);return 2;
    }
    fclose(f);
    ok=!strcmp(argv[1],"patch")?PugNParsePatch(bytes,(size_t)size,&plan):
                                PugNParseRam(bytes,(size_t)size,&plan);
    free(bytes);
    if(!ok) {
        printf("STRUCTURAL_REJECT kind=%s bytes=%ld\n",argv[1],size);
        return 1;
    }
    printf("STRUCTURAL_PASS kind=%s bytes=%ld regions=%u override_present=%u\n",
           argv[1],size,plan.count,plan.overridePresent);
    for(i=0;i<plan.count;++i)
        printf("REGION index=%u length=%lu flags=%08lx\n",i,
            (unsigned long)plan.regions[i].length,(unsigned long)plan.regions[i].flags);
    return 0;
}
