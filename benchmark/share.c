// A share: folder0..9 with files; while $HANGFILE exists, nothing answers.
#define FUSE_USE_VERSION 31
#include <fuse.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
static char gate[500]; static unsigned long asked;
static void w(void){ __atomic_fetch_add(&asked,1,__ATOMIC_RELAXED); while(!access(gate,F_OK)) usleep(100000); }
static int depth(const char*p){ int n=0; if(!strcmp(p,"/"))return 0; for(;*p;p++) n+=*p=='/'; return n; }
static int ga(const char*p,struct stat*s,struct fuse_file_info*f){ (void)f; w(); memset(s,0,sizeof*s); s->st_uid=s->st_gid=1000;
 if(depth(p)==0||(depth(p)==1&&!strncmp(p,"/folder",7))){s->st_mode=S_IFDIR|0755;s->st_nlink=2;return 0;}
 if(!strncmp(strrchr(p,'/'),"/file",5)&&depth(p)<3){s->st_mode=S_IFREG|0644;s->st_nlink=1;s->st_size=1000000;return 0;} return -ENOENT; }
static int rd(const char*p,void*b,fuse_fill_dir_t fill,off_t o,struct fuse_file_info*f,enum fuse_readdir_flags g){ (void)o;(void)f;(void)g; w(); char n[20]; fill(b,".",0,0,0); fill(b,"..",0,0,0);
 for(int i=0;i<10;i++){ sprintf(n,depth(p)?"file%d":"folder%d",i); fill(b,n,0,0,0);} if(!depth(p)) fill(b,"file0",0,0,0); return 0; }
static struct fuse_operations op={.getattr=ga,.readdir=rd};
int main(int c,char**v){ strncpy(gate,getenv("HANGFILE"),499); int r=fuse_main(c,v,&op,0); if(getenv("ASKED")){ FILE*f=fopen(getenv("ASKED"),"w"); if(f){ fprintf(f,"%lu",asked); fclose(f);} } return r; }
