// A simulated 7200 rpm, 1 TB hard drive, as one file for a loop device.
#define FUSE_USE_VERSION 312
#include <fuse_lowlevel.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#define REV 8.3333e-3           // one turn, s
#define TRACK 1310720.0         // bytes per track: 157 MB/s
#define HEADS 2
#define DISK 1e12
#define SETTLE 1.0e-3           // next track
#define STROKE 14.1e-3          // extra for a full stroke; average seek 8.5 ms
#define OVERHEAD 0.1e-3
#define SEGS 16                 // drive cache segments
#define AHEAD (8<<20)
static int fd; static off_t size;
typedef struct req { fuse_req_t r; off_t off; size_t len; double at; struct req *next; } req;
static req *head; static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static double pos;              // where the head is, bytes
static struct { off_t a; off_t b; double t0; off_t from; int live; double used; } seg[SEGS];
static unsigned long n_req,n_hit; static double t_busy;
static double now(void){ struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec+t.tv_nsec*1e-9; }
static void until(double t){ struct timespec s={(time_t)t,(long)((t-(time_t)t)*1e9)}; while(clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&s,0)==EINTR); }
static double rate=TRACK/REV;
static double access_time(off_t off,double t){  // seek, then wait for the platter
  double cyl=TRACK*HEADS, d=fabs(floor(off/cyl)-floor(pos/cyl)), track=fabs(floor(off/TRACK)-floor(pos/TRACK));
  double s=d>0?SETTLE+STROKE*sqrt(d*cyl/DISK):track>0?SETTLE:0;
  double angle=fmod((t+s)/REV,1), want=fmod(off/TRACK,1), w=want-angle; if(w<0) w+=1;
  return s+w*REV; }
static off_t have(int i,double t){ off_t e=seg[i].b; if(seg[i].live){ e=seg[i].from+(off_t)((t-seg[i].t0)*rate); if(e>seg[i].from+AHEAD) e=seg[i].from+AHEAD; } return e; }
static int hit(req*q,double t){ for(int i=0;i<SEGS;i++) if(q->off>=seg[i].a && seg[i].a<seg[i].b){ off_t lim=seg[i].live?seg[i].from+AHEAD:seg[i].b;
    if(q->off+(off_t)q->len<=lim && (q->off<=have(i,t)+65536)) return i; } return -1; }
static void *drive(void*x){ (void)x; char *buf=malloc(1<<21);
  for(;;){ pthread_mutex_lock(&mu); while(!head) pthread_cond_wait(&cv,&mu);
    double t=now(); req **best=0; double bt=1e9; int bs=-1,k=0;
    for(req**p=&head;*p&&k<32;p=&(*p)->next,k++){ int h=hit(*p,t); double c=h>=0?0:access_time((*p)->off,t+OVERHEAD); c-= (t-(*p)->at)>0.5?1:0; if(c<bt){bt=c;best=p;bs=h;} }
    req*q=*best; *best=q->next; pthread_mutex_unlock(&mu);
    double end; n_req++;
    if(bs>=0){ n_hit++; double need=t; off_t e=q->off+q->len; if(seg[bs].live && have(bs,t)<e) need=seg[bs].t0+(e-seg[bs].from)/rate; end=need+OVERHEAD; seg[bs].used=t; }
    else { for(int i=0;i<SEGS;i++) if(seg[i].live){ seg[i].b=have(i,t); pos=seg[i].b; seg[i].live=0; }
      double a=access_time(q->off,t+OVERHEAD); end=t+OVERHEAD+a+q->len/rate; pos=q->off+q->len;
      int o=0; for(int i=1;i<SEGS;i++) if(seg[i].used<seg[o].used) o=i;
      seg[o].a=q->off; seg[o].b=seg[o].from=q->off+q->len; seg[o].t0=end; seg[o].live=1; seg[o].used=t; }
    ssize_t g=pread(fd,buf,q->len,q->off); until(end); t_busy+=end-t;
    if(g<0) fuse_reply_err(q->r,errno); else fuse_reply_buf(q->r,buf,g); free(q); }
  return 0; }
static void st(struct stat*s,fuse_ino_t i){ memset(s,0,sizeof*s); s->st_ino=i; if(i==1){s->st_mode=S_IFDIR|0755;s->st_nlink=2;} else {s->st_mode=S_IFREG|0644;s->st_nlink=1;s->st_size=size;s->st_blksize=4096;} }
static void f_init(void*u,struct fuse_conn_info*c){ (void)u; c->max_background=128; c->max_read=1048576; c->congestion_threshold=128; c->want|=c->capable&(FUSE_CAP_ASYNC_DIO|FUSE_CAP_ASYNC_READ); }
static void f_lookup(fuse_req_t r,fuse_ino_t p,const char*n){ if(p!=1||strcmp(n,"disk")){fuse_reply_err(r,ENOENT);return;} struct fuse_entry_param e={0}; e.ino=2;e.attr_timeout=e.entry_timeout=1e6; st(&e.attr,2); fuse_reply_entry(r,&e); }
static void f_getattr(fuse_req_t r,fuse_ino_t i,struct fuse_file_info*f){ (void)f; struct stat s; st(&s,i); fuse_reply_attr(r,&s,1e6); }
static void f_open(fuse_req_t r,fuse_ino_t i,struct fuse_file_info*f){ (void)i; f->direct_io=1; fuse_reply_open(r,f); }
static void f_read(fuse_req_t r,fuse_ino_t i,size_t n,off_t o,struct fuse_file_info*f){ (void)i;(void)f; req*q=malloc(sizeof*q); q->r=r;q->off=o;q->len=n;q->at=now();q->next=0;
  pthread_mutex_lock(&mu); req**p=&head; while(*p)p=&(*p)->next; *p=q; pthread_cond_signal(&cv); pthread_mutex_unlock(&mu); }
static void stats(int s){ (void)s; FILE*f=fopen("/tmp/hddstats","w"); fprintf(f,"%lu %lu %.3f\n",n_req,n_hit,t_busy); fclose(f); }
int main(int c,char**v){ fd=open(v[1],O_RDONLY); struct stat s; if(c<3||fd<0||fstat(fd,&s))return 1; size=s.st_size; signal(SIGUSR1,stats);
  struct fuse_lowlevel_ops op={.init=f_init,.lookup=f_lookup,.getattr=f_getattr,.open=f_open,.read=f_read};
  struct fuse_args a=FUSE_ARGS_INIT(0,NULL); fuse_opt_add_arg(&a,"hdd"); fuse_opt_add_arg(&a,"-oallow_other,max_read=1048576");
  struct fuse_session*se=fuse_session_new(&a,&op,sizeof op,0); if(!se||fuse_session_mount(se,v[2]))return 2;
  pthread_t t; pthread_create(&t,0,drive,0); fuse_session_loop(se); return 0; }
