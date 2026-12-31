// The local server that comes with the app. It lives as long as any window that uses the same data folder.
//
// server.lock   Held by the server through an inherited descriptor, so the system lets go of it however the server
//               ends. Holds the port.
// server.alive  A pipe every window keeps open. When the last one is gone, by quitting or by a crash, the server
//               reads its end and stops.
#import <Foundation/Foundation.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>

extern char **environ;

static const uint16_t BCPort = 47831;
static NSString *BCDir, *BCServe;
static NSString *BCTrouble;
static NSData *BCSaying;
static uint16_t BCUsed;
static int BCAlive = -1;
static pid_t BCChild;
static int BCFailed;
static NSTimeInterval BCBorn, BCNext;
static dispatch_source_t BCTimer;

static void BCSay(NSString *text) { @synchronized (NSFileManager.class) { BCTrouble = text; } }

static NSString *BCPath(NSString *name) { return [BCDir stringByAppendingPathComponent:name]; }

// A port nobody listens on: the one asked for, or any.
static uint16_t BCFree(uint16_t wanted) {
    for (int i = 0; i < 2; i++) {
        int fd = socket(AF_INET,SOCK_STREAM,0), on = 1;
        if (fd < 0) return 0;
        setsockopt(fd,SOL_SOCKET,SO_REUSEADDR,&on,sizeof on);
        struct sockaddr_in at = {.sin_family = AF_INET,.sin_port = htons(i ? 0 : wanted),.sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
        socklen_t size = sizeof at;
        bool ok = !bind(fd,(struct sockaddr *)&at,size) && !getsockname(fd,(struct sockaddr *)&at,&size);
        close(fd);
        if (ok) return ntohs(at.sin_port);
    }
    return 0;
}

static bool BCIsPython(NSString *exe) {
    if (![NSFileManager.defaultManager isExecutableFileAtPath:exe]) return false;
    char *args[] = {(char *)exe.fileSystemRepresentation,"-I","-c","import sys; sys.exit(sys.version_info < (3, 9))",NULL};
    posix_spawn_file_actions_t files;
    posix_spawn_file_actions_init(&files);
    for (int fd = 0; fd < 3; fd++) posix_spawn_file_actions_addopen(&files,fd,"/dev/null",O_RDWR,0);
    posix_spawnattr_t how;
    posix_spawnattr_init(&how);
    posix_spawnattr_setflags(&how,POSIX_SPAWN_CLOEXEC_DEFAULT);
    pid_t pid;
    int status = 1;
    bool ok = !posix_spawn(&pid,args[0],&files,&how,args,environ);
    while (ok && waitpid(pid,&status,0) < 0) if (errno != EINTR) ok = false;
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&how);
    return ok && status == 0;
}

// The Python that came with the app, if one did.
static NSString *BCShipped(void) {
    NSString *home = [BCServe.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"python"];
    return [NSFileManager.defaultManager fileExistsAtPath:home] ? home : nil;
}

// Not /usr/bin/python3: without the command line tools that only opens a dialog.
static NSString *BCPython(void) {
    const char *own = getenv("BLOODCANVAS_PYTHON");
    if (own && *own) return BCIsPython(@(own)) ? @(own) : nil;
    if (BCShipped()) {
        NSString *exe = [BCShipped() stringByAppendingPathComponent:@"bin/python3"];
        return BCIsPython(exe) ? exe : nil;
    }
    for (NSString *exe in @[@"/opt/homebrew/bin/python3",@"/usr/local/bin/python3",
                            @"/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
                            [NSHomeDirectory() stringByAppendingPathComponent:@".local/bin/python3"],
                            @"/Library/Developer/CommandLineTools/usr/bin/python3",
                            @"/Applications/Xcode.app/Contents/Developer/usr/bin/python3"]) {
        if (BCIsPython(exe)) return exe;
    }
    return nil;
}

// Starts the server, which takes over `lock`.
static void BCLaunch(int lock) {
    NSString *python = BCPython();
    if (!python) {
        BCSay(BCShipped() && !getenv("BLOODCANVAS_PYTHON") ? @"应用文件不完整，请重新下载并安装，画过的内容不会丢"
                                                           : @"需要 Python 3.9：在终端运行 xcode-select --install");
        BCNext = NSProcessInfo.processInfo.systemUptime+5;
        return;
    }
    int alive = open(BCPath(@"server.alive").fileSystemRepresentation,O_RDONLY|O_NONBLOCK|O_CLOEXEC);
    if (alive < 0) { BCSay(@"数据目录不可写，助手无法启动"); return; }
    char port[8];
    snprintf(port,sizeof port,"%u",BCUsed);
    NSString *work = BCPath(@"workspace");
    char *args[] = {(char *)python.fileSystemRepresentation,"-I","-B",(char *)BCServe.fileSystemRepresentation,
        "--workspace",(char *)work.fileSystemRepresentation,"--port",port,NULL};
    // Copies above the targets: a descriptor that already has its number would stay closed on exec.
    int from_lock = fcntl(lock,F_DUPFD_CLOEXEC,10), from_alive = fcntl(alive,F_DUPFD_CLOEXEC,10);
    posix_spawn_file_actions_t files;
    posix_spawn_file_actions_init(&files);
    posix_spawn_file_actions_addopen(&files,0,"/dev/null",O_RDONLY,0);
    posix_spawn_file_actions_addopen(&files,1,BCPath(@"server.log").fileSystemRepresentation,O_WRONLY|O_CREAT|O_TRUNC,0600);
    posix_spawn_file_actions_adddup2(&files,1,2);
    posix_spawn_file_actions_adddup2(&files,from_lock,3);
    posix_spawn_file_actions_adddup2(&files,from_alive,4);
    posix_spawnattr_t how;
    posix_spawnattr_init(&how);
    // This queue's thread blocks signals, and the server would inherit that and never hear one.
    sigset_t none, all;
    sigemptyset(&none);
    sigfillset(&all);
    posix_spawnattr_setsigmask(&how,&none);
    posix_spawnattr_setsigdefault(&how,&all);
    posix_spawnattr_setflags(&how,POSIX_SPAWN_CLOEXEC_DEFAULT|POSIX_SPAWN_SETSID|POSIX_SPAWN_SETSIGMASK|POSIX_SPAWN_SETSIGDEF);
    pid_t pid;
    if (posix_spawn(&pid,args[0],&files,&how,args,environ)) BCSay(@"助手无法启动");
    else { BCChild = pid; BCBorn = NSProcessInfo.processInfo.systemUptime; if (BCFailed < 3) BCSay(nil); }
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&how);
    close(from_lock); close(from_alive); close(alive);
}

static int BCLock(void) {
    int fd = open(BCPath(@"server.lock").fileSystemRepresentation,O_RDWR|O_CREAT|O_CLOEXEC,0600);
    if (fd >= 0 && flock(fd,LOCK_EX|LOCK_NB)) { close(fd); return -1; }
    return fd;
}

static void BCWritePort(int lock) {
    char text[8];
    int size = snprintf(text,sizeof text,"%u",BCUsed);
    if (!ftruncate(lock,0)) pwrite(lock,text,(size_t)size,0);
}

// Whenever nobody holds the lock there is no server: this window starts one, where the editors look for it.
static void BCTend(void) {
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    if (BCChild && waitpid(BCChild,NULL,WNOHANG) == BCChild) {
        BCChild = 0;
        BCFailed = now-BCBorn < 10 ? BCFailed+1 : 0;
        if (BCFailed >= 3) { BCSay(@"助手启动后退出，原因见数据目录的 server.log"); BCNext = now+30; }
    }
    // It holds, so whatever was wrong is over.
    if (BCChild && BCFailed && now-BCBorn > 10) { BCFailed = 0; BCSay(nil); }
    if (now < BCNext) return;
    int lock = BCLock();
    if (lock < 0) { if (!BCChild) BCSay(nil); return; }
    BCWritePort(lock);
    BCLaunch(lock);
    close(lock);
}

static uint16_t BCStart(NSString *dir,NSString *serve,uint16_t wanted) {
    NSFileManager *disk = NSFileManager.defaultManager;
    if (![disk fileExistsAtPath:serve]) return 0;
    BCDir = dir; BCServe = serve;
    [disk createDirectoryAtPath:BCPath(@"workspace") withIntermediateDirectories:YES
                     attributes:@{NSFilePosixPermissions:@0700} error:NULL];
    const char *pipe = BCPath(@"server.alive").fileSystemRepresentation;
    mkfifo(pipe,0600);
    BCAlive = open(pipe,O_RDWR|O_NONBLOCK|O_CLOEXEC);
    struct stat kind;
    if (BCAlive < 0 || fstat(BCAlive,&kind) || !S_ISFIFO(kind.st_mode)) return 0;
    int lock = BCLock();
    if (lock >= 0) {
        BCUsed = BCFree(wanted);
        BCWritePort(lock);
    } else {
        // Another window is ahead. It may be about to write.
        usleep(50000);
        BCUsed = (uint16_t)[NSString stringWithContentsOfFile:BCPath(@"server.lock") encoding:NSUTF8StringEncoding error:NULL].intValue;
    }
    if (!BCUsed) { if (lock >= 0) close(lock); return 0; }
    dispatch_queue_t queue = dispatch_queue_create("canvas.server",DISPATCH_QUEUE_SERIAL);
    if (lock >= 0) dispatch_async(queue,^{ BCLaunch(lock); close(lock); });
    BCTimer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,queue);
    dispatch_source_set_timer(BCTimer,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),NSEC_PER_SEC,NSEC_PER_SEC/4);
    dispatch_source_set_event_handler(BCTimer,^{ @autoreleasepool { BCTend(); } });
    dispatch_resume(BCTimer);
    return BCUsed;
}

// The port of this app's server, or 0 when the app came without one.
uint32_t bc_server_start(const uint8_t *dir, size_t length) {
    @autoreleasepool {
        NSString *path = [[NSString alloc] initWithBytes:dir length:length encoding:NSUTF8StringEncoding];
        NSString *serve = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"server/serve.py"];
        return path.isAbsolutePath ? BCStart(path,serve,BCPort) : 0;
    }
}

// Why there is no server, as the answer to /v1/state it would have given. 0 when it can answer for itself.
uint64_t bc_server_says(void) {
    @autoreleasepool {
        NSString *text;
        @synchronized (NSFileManager.class) { text = BCTrouble; }
        BCSaying = text ? [NSJSONSerialization dataWithJSONObject:@{@"api":@1,@"trouble":text} options:0 error:NULL] : nil;
        return BCSaying.length;
    }
}

bool bc_server_take(uint8_t *dst, size_t length) {
    bool ok = BCSaying && BCSaying.length == length;
    if (ok) memcpy(dst,BCSaying.bytes,length);
    BCSaying = nil;
    return ok;
}
