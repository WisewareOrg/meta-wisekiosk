/* Unit tests for files/kiosk-bootprof.c, the file the recipe compiles, included whole.
 *
 * The OS calls the sampler makes (open, lseek, read, write, the clocks) are replaced by mocks through macros defined
 * before the include: a mock opens a file this test wrote in place of the fixed /proc and /sys paths, and fails the
 * call a test names, so every error path runs. main is renamed so a test can call it with arguments.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <limits.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

typedef int I32;
typedef unsigned int U32;
typedef uint64_t U64;

enum source { SRC_STAT, SRC_LOAD, SRC_MODULES, SRC_BOOTID, SRC_DISK, SRC_COUNT };

static const char* source_path[SRC_COUNT];
static U32 lseek_calls, lseek_fail_at;
static U32 read_calls, read_fail_at;
static U32 write_calls, write_fail_at;
static U64 clock_now_ns, clock_step_ns;
static U32 sleep_calls, sleep_stop_at;
static I32 fsync_fails, close_fails;

static U32 bump(U32 count) {
    return count < UINT_MAX ? count + 1 : count;
}

static U64 add_saturating(U64 a, U64 b) {
    return b > ULLONG_MAX - a ? ULLONG_MAX : a + b;
}

static int mock_open(const char* path, int flags, ...) {
    static const char* const fixed[] = {"/proc/stat", "/proc/loadavg", "/proc/modules",
                                        "/proc/sys/kernel/random/boot_id"};
    int mode = 0;

    assert(path != NULL);
    if (flags & O_CREAT) {
        va_list args;

        va_start(args, flags);
        mode = va_arg(args, int);
        va_end(args);
        if (strncmp(path, "/data/", 6) == 0) {
            errno = EACCES;
            return -1;
        }
        return open(path, flags, (mode_t)mode);
    }
    const char* chosen = path;

    for (U32 i = 0; i < 4; i++) {
        if (strcmp(path, fixed[i]) == 0)
            chosen = source_path[i];
    }
    if (strncmp(path, "/sys/block/", 11) == 0)
        chosen = source_path[SRC_DISK];
    path = chosen;
    if (!path) {
        errno = ENOENT;
        return -1;
    }
    return open(path, flags);
}

static off_t mock_lseek(int fd, off_t offset, int whence) {
    lseek_calls = bump(lseek_calls);
    if (lseek_calls == lseek_fail_at) {
        errno = ESPIPE;
        return (off_t)-1;
    }
    return lseek(fd, offset, whence);
}

static ssize_t mock_read(int fd, void* buf, size_t count) {
    read_calls = bump(read_calls);
    if (read_calls == read_fail_at) {
        errno = EIO;
        return -1;
    }
    return read(fd, buf, count);
}

static ssize_t mock_write(int fd, const void* buf, size_t count) {
    write_calls = bump(write_calls);
    if (write_calls == write_fail_at) {
        errno = ENOSPC;
        return -1;
    }
    return write(fd, buf, count);
}

static I32 mock_clock_gettime(clockid_t clock, struct timespec* ts) {
    (void)clock;
    ts->tv_sec = (time_t)(clock_now_ns / 1000000000ULL);
    ts->tv_nsec = (long)(clock_now_ns % 1000000000ULL);
    clock_now_ns = add_saturating(clock_now_ns, clock_step_ns);
    return 0;
}

static I32 mock_fsync(int fd) {
    if (fsync_fails) {
        errno = EIO;
        return -1;
    }
    return fsync(fd);
}

static I32 mock_close(int fd) {
    const I32 closed = close(fd);

    if (close_fails) {
        errno = EIO;
        return -1;
    }
    return closed;
}

static I32 stop_now_target(void);

static I32 mock_clock_nanosleep(clockid_t clock, I32 flags, const struct timespec* request, struct timespec* remain) {
    (void)clock;
    (void)flags;
    (void)request;
    (void)remain;
    sleep_calls = bump(sleep_calls);
    if (sleep_calls == sleep_stop_at)
        return stop_now_target();
    return 0;
}

static I32 failures;

#define CHECK(condition)                                                                        \
    do {                                                                                        \
        if (!(condition)) {                                                                     \
            (void)fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            failures++;                                                                         \
        }                                                                                       \
    } while (0)

static char dir[128];

static I32 remove_entry(const char* path, const struct stat* info, I32 type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

static void test_signal(void);
static void test_parse(void);
static void test_parse_bounds(void);
static void test_readers(void);
static void test_clock(void);
static void test_modules(void);
static void test_flush_empty(void);
static void test_flush_samples(void);
static void test_flush_failures(void);
static void test_main_start_errors(void);
static void test_main_runs(void);

I32 main(void) {
    const char* tmp = getenv("TMPDIR");
    const I32 named = snprintf(dir, sizeof dir, "%s/kiosk-bootprof-test-XXXXXX", tmp ? tmp : "/tmp");
    char* made;

    if (named < 0)
        abort();
    made = mkdtemp(dir);
    if (!made) {
        perror("mkdtemp");
        return 2;
    }
    assert(made == dir);
    test_signal();
    test_parse();
    test_readers();
    test_clock();
    test_modules();
    test_flush_empty();
    test_flush_samples();
    test_flush_failures();
    test_main_start_errors();
    test_main_runs();
    const I32 cleaned = nftw(dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS);

    if (cleaned != 0)
        perror("nftw");
    if (failures)
        (void)fprintf(stderr, "%d checks failed\n", failures);
    return failures ? 1 : 0;
}

#define open mock_open
#define lseek mock_lseek
#define read mock_read
#define write mock_write
#define clock_gettime mock_clock_gettime
#define clock_nanosleep mock_clock_nanosleep
#define fsync mock_fsync
#define close mock_close
#define main kiosk_bootprof_main
#include "files/kiosk-bootprof.c"

static I32 stop_now_target(void) {
    stop_now = 1;
    return 0;
}

static char* path_of(const char* name) {
    static char paths[16][512];
    static U32 next;
    char* path = paths[next % 16];
    const I32 length = snprintf(path, 512, "%s/%.200s", dir, name);

    next = bump(next);
    if (length < 0)
        abort();
    return path;
}

static void put(const char* name, const char* content) {
    FILE* file = fopen(path_of(name), "w");

    if (!file)
        abort();
    const I32 written = fputs(content, file);
    const I32 closed = fclose(file);

    if (written < 0 || closed != 0)
        abort();
}

static void put_bytes(const char* name, const char* content, size_t size) {
    FILE* file = fopen(path_of(name), "w");

    if (!file)
        abort();
    const size_t written = fwrite(content, 1, size, file);
    const I32 closed = fclose(file);

    if (written != size || closed != 0)
        abort();
}

static void slurp(const char* name, char* out, size_t cap) {
    FILE* file;
    size_t length;

    if (cap == 0)
        return;
    out[0] = '\0';
    file = fopen(path_of(name), "r");
    if (!file)
        return;
    length = fread(out, 1, cap - 1, file);
    out[length] = '\0';
    (void)fclose(file);
}

static void reset(void) {
    static const char* const good_stat = "cpu  1 2 3 4 5 6 7 8 9 10\ncpu0 1 2 3 4 5 6 7 8 9 10\n";
    static const char* const good_disk = "  11 12 13 14 15 16 17 18 19 20 21\n";
    static const char* const good_load = "0.10 0.20 0.30 1/234 5678\n";
    static const char* const good_modules = "mod_a 1 0 - Live 0x0\nmod_b 2 1 mod_a Live 0x1\n";

    assert(dir[0] != '\0');
    (void)memset(samples, 0, sizeof samples);
    (void)memset(mods, 0, sizeof mods);
    n_samples = 0;
    n_late = 0;
    n_mods = 0;
    mods_overflow = 0;
    fd_stat = fd_disk = fd_load = fd_mods = -1;
    out_path = "/data/boot-cpu-io";
    dev_name = "mmcblk0";
    interval_ms = 1000;
    stop_ns = 0;
    stop_now = 0;
    lseek_calls = lseek_fail_at = 0;
    read_calls = read_fail_at = 0;
    write_calls = write_fail_at = 0;
    clock_now_ns = clock_step_ns = 0;
    sleep_calls = sleep_stop_at = 0;
    fsync_fails = close_fails = 0;
    put("stat", good_stat);
    put("disk", good_disk);
    put("load", good_load);
    put("modules", good_modules);
    put("bootid", "boot-1\n");
    source_path[SRC_STAT] = path_of("stat");
    source_path[SRC_DISK] = path_of("disk");
    source_path[SRC_LOAD] = path_of("load");
    source_path[SRC_MODULES] = path_of("modules");
    source_path[SRC_BOOTID] = path_of("bootid");
}

static int open_fd(const char* name) {
    return open(path_of(name), O_RDONLY);
}

static void test_signal(void) {
    reset();
    on_signal(SIGTERM);
    CHECK(stop_now == 1);
}

/* A run of digits or blanks is read at most RAWBUF long, the size of the buffers the readers fill. */
static void test_parse_bounds(void) {
    static char run[RAWBUF + 3];
    const char* at = run;
    U64 out[1] = {0};

    (void)memset(run, '9', RAWBUF + 1);
    run[RAWBUF + 1] = '\0';
    const U64 value = parse_decimal(&at);

    CHECK(value == ULLONG_MAX && at == run + RAWBUF);
    (void)memset(run, ' ', RAWBUF + 1);
    run[RAWBUF + 1] = '5';
    const U32 count = parse_ulls(run, out, 1);

    CHECK(count == 0);
}

static void test_parse(void) {
    U64 out[4] = {0};
    U32 count;

    assert(sizeof(U64) == 8);
    count = parse_ulls("1 2 3", out, 3);
    CHECK(count == 3 && out[0] == 1 && out[1] == 2 && out[2] == 3);
    count = parse_ulls(" \t 7\t8", out, 2);
    CHECK(count == 2 && out[0] == 7 && out[1] == 8);
    count = parse_ulls("1 2", out, 1);
    CHECK(count == 1);
    count = parse_ulls("1 x", out, 3);
    CHECK(count == 1);
    count = parse_ulls("1 -", out, 3);
    CHECK(count == 1);
    count = parse_ulls("1 ", out, 3);
    CHECK(count == 1);
    count = parse_ulls("", out, 3);
    CHECK(count == 0);
    count = parse_ulls("12x 3", out, 3);
    CHECK(count == 1 && out[0] == 12);
    count = parse_ulls("18446744073709551615", out, 1);
    CHECK(count == 1 && out[0] == ULLONG_MAX);
    count = parse_ulls("18446744073709551616", out, 1);
    CHECK(count == 1 && out[0] == ULLONG_MAX);
    count = parse_ulls("99999999999999999999999 4", out, 2);
    CHECK(count == 2 && out[0] == ULLONG_MAX && out[1] == 4);
    test_parse_bounds();
}

static void test_readers(void) {
    U64 cpu[NCPU];
    U64 disk[NDISK];
    U32 nrun;
    U32 nproc;
    char buf[16];
    ssize_t length;
    I32 status;
    int fd;

    assert(NCPU >= 7 && NDISK >= 11);
    reset();
    fd = open_fd("stat");
    length = reread(fd, buf, sizeof buf);
    CHECK(length == 15);
    length = reread(fd, buf, 4);
    CHECK(length == 3 && strcmp(buf, "cpu") == 0);
    (void)close(fd);
    length = reread(-1, buf, sizeof buf);
    CHECK(length < 0);
    fd = open(dir, O_RDONLY);
    length = reread(fd, buf, sizeof buf);
    CHECK(length < 0);
    (void)close(fd);

    fd_stat = open_fd("stat");
    status = read_cpu(cpu);
    CHECK(status == 0 && cpu[0] == 1 && cpu[6] == 7);
    put("stat", "intr 1 2 3\n");
    status = read_cpu(cpu);
    CHECK(status < 0);
    put("stat", "cpu  1 2 3\n");
    status = read_cpu(cpu);
    CHECK(status < 0);
    (void)close(fd_stat);
    fd_stat = -1;
    status = read_cpu(cpu);
    CHECK(status < 0);

    fd_disk = open_fd("disk");
    status = read_disk(disk);
    CHECK(status == 0 && disk[0] == 11 && disk[10] == 21);
    put("disk", "1 2 3\n");
    status = read_disk(disk);
    CHECK(status < 0);
    (void)close(fd_disk);
    fd_disk = -1;
    status = read_disk(disk);
    CHECK(status < 0);

    fd_load = open_fd("load");
    status = read_load(&nrun, &nproc);
    CHECK(status == 0 && nrun == 1 && nproc == 234);
    put("load", "0.1 0.2\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    put("load", "0.1 0.2 0.3 x/9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    put("load", "0.1 0.2 0.3 #/9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    put("load", "0.1 0.2 0.3 :/9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    put("load", "0.1 0.2 0.3 1 9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    put("load", "0.1 0.2 0.3 1/9");
    status = read_load(&nrun, &nproc);
    CHECK(status == 0 && nrun == 1 && nproc == 9);
    put_bytes("load", "0.1 0.2\0 0.3 1/9\n", 16);
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    (void)close(fd_load);
    fd_load = -1;
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
}

static void test_clock(void) {
    reset();
    clock_now_ns = 5 * 1000000000ULL + 7;
    const U64 now = now_ns();

    CHECK(now == 5 * 1000000000ULL + 7);
}

static void test_modules(void) {
    char text[16384];
    char* at = text;

    assert(((size_t)MAX_MODS + 2) * 8 < sizeof text);
    reset();
    scan_modules(1);
    CHECK(n_mods == 0);

    fd_mods = open_fd("modules");
    put("modules", "");
    scan_modules(2);
    CHECK(n_mods == 0);
    (void)close(fd_mods);

    put("modules",
        "alpha 1 0 - Live 0x0\n\n beta\nalphabet 1\nalpha 2\nthisnameislongerthanthirtytwocharacters 1\ngamma");
    fd_mods = open_fd("modules");
    scan_modules(3);
    CHECK(n_mods == 3 && strcmp(mods[0].name, "alpha") == 0 && strcmp(mods[1].name, "alphabet") == 0 &&
          strcmp(mods[2].name, "gamma") == 0 && mods[2].first_ns == 3);
    put("modules", "alpha\ndelta\n");
    scan_modules(4);
    CHECK(n_mods == 4 && mods[0].first_ns == 3 && mods[3].first_ns == 4);
    /* the text ends at a NUL inside a name; then a text of empty lines only */
    put_bytes("modules", "alpha\nab\0cd\n", 12);
    scan_modules(5);
    CHECK(n_mods == 5 && strcmp(mods[4].name, "ab") == 0 && mods[4].name[3] == '\0');
    put("modules", "\n\n\n");
    scan_modules(6);
    CHECK(n_mods == 5);
    (void)close(fd_mods);

    reset();
    for (I32 i = 0; i < MAX_MODS + 2; i++) {
        const I32 length = snprintf(at, 9, "m%06d\n", i);

        CHECK(length == 8);
        at += 8;
    }
    put("modules", text);
    fd_mods = open_fd("modules");
    scan_modules(5);
    CHECK(n_mods == MAX_MODS && mods_overflow == 1);
    (void)close(fd_mods);
    fd_mods = -1;
}

static void test_flush_empty(void) {
    char text[4096];

    assert(sizeof text > 512);
    /* no samples, no modules, a boot id with a newline, then one without */
    reset();
    out_path = path_of("flush");
    dev_name = "sda";
    I32 status = flush_output();
    CHECK(status == 0);
    slurp("flush.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "# dev=sda interval=1000 samples=0 late=0 self_cpu_us=") != NULL);
    CHECK(strstr(text, "first_sample_s=0.000\n# up user nice") != NULL);
    CHECK(strstr(text, "#M count=0 overflow=0\n") != NULL);

    reset();
    out_path = path_of("flush");
    put("bootid", "");
    status = flush_output();
    CHECK(status == 0);
    slurp("flush.unknown.txt", text, sizeof text);
    CHECK(text[0] == '#');
    source_path[SRC_BOOTID] = NULL;
    status = flush_output();
    CHECK(status == 0);
    CHECK(strstr(text, "samples=0") != NULL);
}

static void test_flush_samples(void) {
    char text[4096];

    assert(sizeof text > 512);
    reset();
    put("bootid", "ab\ncd");
    out_path = path_of("flush");
    samples[0].up_ns = 1500000000ULL;
    for (U32 i = 0; i < NCPU; i++)
        samples[0].cpu[i] = 10 + i;
    for (U32 i = 0; i < NDISK; i++)
        samples[0].disk[i] = 100 + i;
    samples[0].nrun = 3;
    samples[0].nproc = 44;
    n_samples = 1;
    strcpy(mods[0].name, "mod_a");
    mods[0].first_ns = 2500000000ULL;
    n_mods = 1;
    mods_overflow = 1;
    const I32 status = flush_output();
    CHECK(status == 0);
    slurp("flush.ab.txt", text, sizeof text);
    CHECK(strstr(text, "samples=1 late=0") != NULL);
    CHECK(strstr(text, "first_sample_s=1.500\n") != NULL);
    CHECK(strstr(text,
                 "\n1.50 10 11 12 13 14 15 16 100 103 104 107 108 109 3 44\n#M count=1 overflow=1\n#M 2.50 mod_a\n") !=
          NULL);
}

static void test_flush_failures(void) {
    static const U32 calls_made[4] = {1, 4, 3, 4};

    assert(sizeof calls_made / sizeof calls_made[0] == 4);
    /* the output cannot be created */
    reset();
    out_path = "/nonexistent-directory/out";
    I32 status = flush_output();
    CHECK(status < 0 && write_calls == 0);

    /* the output's name does not fit its buffer, though the name cut to fit would open */
    reset();
    static char long_path[506];
    const I32 named = snprintf(long_path, sizeof long_path, "%s/", dir);

    assert(named > 0 && (size_t)named < 300);
    for (size_t at = (size_t)named; at + 2 < 300; at += 2)
        (void)memcpy(long_path + at, "./", 2);
    for (size_t at = strlen(long_path); at < sizeof long_path - 1; at++)
        long_path[at] = 'f';
    out_path = long_path;
    status = flush_output();
    CHECK(status < 0 && write_calls == 0);

    /* the written profile does not reach the disk, or its close fails */
    reset();
    out_path = path_of("flush");
    fsync_fails = 1;
    status = flush_output();
    CHECK(status < 0 && write_calls == 2);
    reset();
    out_path = path_of("flush");
    close_fails = 1;
    status = flush_output();
    CHECK(status < 0 && write_calls == 2);

    /* each write in turn fails: header, sample, module count, module line */
    for (U32 at = 1; at <= 4; at++) {
        reset();
        out_path = path_of("flush");
        n_samples = 1;
        n_mods = 1;
        strcpy(mods[0].name, "mod_a");
        write_fail_at = at;
        status = flush_output();
        CHECK(status < 0 && write_calls == calls_made[at - 1]);
    }
}

static I32 run_main(I32 argc, const char* duration, const char* interval, const char* out, const char* dev) {
    const char* values[5] = {"kiosk-bootprof", duration, interval, out, dev};
    char* argv[5];

    for (I32 i = 0; i < argc; i++)
        argv[i] = (char*)values[i];
    return kiosk_bootprof_main(argc, argv);
}

static void test_main_start_errors(void) {
    static const enum source missing[3] = {SRC_STAT, SRC_DISK, SRC_LOAD};
    I32 status;

    assert(sizeof missing / sizeof missing[0] == 3);
    for (I32 i = 0; i < 3; i++) {
        reset();
        source_path[missing[i]] = NULL;
        status = run_main(5, "1", "10", path_of("m"), "sda");
        CHECK(status == 1);
    }
    reset();
    put("stat", "nonsense\n");
    status = run_main(1, NULL, NULL, NULL, NULL);
    CHECK(status == 1);
    reset();
    put("disk", "1 2\n");
    status = run_main(2, "1", NULL, NULL, NULL);
    CHECK(status == 1);
    reset();
    put("load", "0\n");
    status = run_main(3, "1", "0", NULL, NULL);
    CHECK(status == 1);

    /* a device name too long for its path */
    static char long_dev[300];
    (void)memset(long_dev, 'd', sizeof long_dev - 1);
    reset();
    status = run_main(5, "0", "1000", path_of("m"), long_dev);
    CHECK(status == 1 && read_calls == 0);

    /* the profile cannot be written */
    reset();
    status = run_main(4, "0", "1000", "/data/boot-cpu-io", NULL);
    CHECK(status == 1 && n_samples == 1);
}

static void test_main_runs(void) {
    char text[16384];
    I32 status;

    assert(MAX_SAMPLES < 100000UL * 1000UL);
    /* arguments that are not numbers read as zero */
    reset();
    status = run_main(5, "bad", "bad", path_of("run"), "sda");
    CHECK(status == 0 && n_samples == 1 && interval_ms == 1000);

    /* one sample, stopped by the duration; interval 0 becomes 1000 */
    reset();
    status = run_main(5, "0", "0", path_of("run"), "sda");
    CHECK(status == 0);
    CHECK(n_samples == 1 && interval_ms == 1000 && n_mods == 2);
    slurp("run.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "# dev=sda interval=1000 samples=1 late=0") != NULL);
    CHECK(strstr(text, "#M count=2 overflow=0\n#M 0.00 mod_a\n#M 0.00 mod_b\n") != NULL);

    /* stopped by a signal after three samples, on a frozen clock: no late sample, one module scan */
    reset();
    sleep_stop_at = 3;
    status = run_main(4, "100", "50", path_of("run"), NULL);
    CHECK(status == 0);
    CHECK(n_samples == 3 && n_late == 0 && stop_now == 1 && dev_name != NULL);

    /* a moving clock: every sample misses its slot, a module scan is due every third sample */
    reset();
    clock_step_ns = 400000000ULL;
    sleep_stop_at = 6;
    status = run_main(5, "100", "1", path_of("run"), "sda");
    CHECK(status == 0);
    CHECK(n_samples == 6 && n_late == 6);
    slurp("run.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "samples=6 late=6") != NULL);

    /* the module file is optional */
    reset();
    source_path[SRC_MODULES] = NULL;
    status = run_main(5, "0", "1000", path_of("run"), "sda");
    CHECK(status == 0 && fd_mods < 0 && n_mods == 0);

    /* stopped before the first sample */
    reset();
    stop_now = 1;
    status = run_main(5, "100", "1000", path_of("run"), "sda");
    CHECK(status == 0 && n_samples == 0);

    /* the sample buffer fills */
    reset();
    status = run_main(5, "100000", "1", path_of("run"), "sda");
    CHECK(status == 0 && n_samples == MAX_SAMPLES);

    /* a source fails while sampling: the cpu, disk and load reads of the first sample, then the module read */
    for (U32 at = 4; at <= 6; at++) {
        reset();
        read_fail_at = at;
        status = run_main(5, "100", "1000", path_of("run"), "sda");
        CHECK(status == 0 && n_samples == 0);
    }
    reset();
    read_fail_at = 7;
    status = run_main(5, "0", "1000", path_of("run"), "sda");
    CHECK(status == 0 && n_samples == 1 && n_mods == 0);
    reset();
    lseek_fail_at = 1;
    status = run_main(5, "0", "1000", path_of("run"), "sda");
    CHECK(status == 1);
}
