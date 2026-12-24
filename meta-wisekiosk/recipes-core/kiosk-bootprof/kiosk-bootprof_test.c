/* Unit tests for files/kiosk-bootprof.c, the file the recipe compiles, included whole.
 *
 * The OS calls the sampler makes (open, lseek, read, write, the clocks) are replaced by mocks through macros defined
 * before the include: a mock opens a file this test wrote in place of the fixed /proc and /sys paths, and fails the
 * call a test names, so every error path runs. main is renamed so a test can call it with arguments.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

enum source { SRC_STAT, SRC_LOAD, SRC_MODULES, SRC_BOOTID, SRC_DISK, SRC_COUNT };

static const char* source_path[SRC_COUNT];
static unsigned long open_count;
static unsigned long lseek_calls, lseek_fail_at;
static unsigned long read_calls, read_fail_at;
static unsigned long write_calls, write_fail_at;
static unsigned long long clock_now_ns, clock_step_ns;
static unsigned long sleep_calls, sleep_stop_at;
static int stop_flag_on_sleep;

static int mock_open(const char* path, int flags, ...) {
    static const char* const fixed[] = {"/proc/stat", "/proc/loadavg", "/proc/modules",
                                        "/proc/sys/kernel/random/boot_id"};
    int mode = 0;

    open_count++;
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

    for (int i = 0; i < 4; i++) {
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
    lseek_calls++;
    if (lseek_calls == lseek_fail_at) {
        errno = ESPIPE;
        return (off_t)-1;
    }
    return lseek(fd, offset, whence);
}

static ssize_t mock_read(int fd, void* buf, size_t count) {
    read_calls++;
    if (read_calls == read_fail_at) {
        errno = EIO;
        return -1;
    }
    return read(fd, buf, count);
}

static ssize_t mock_write(int fd, const void* buf, size_t count) {
    write_calls++;
    if (write_calls == write_fail_at) {
        errno = ENOSPC;
        return -1;
    }
    return write(fd, buf, count);
}

static int mock_clock_gettime(clockid_t clock, struct timespec* ts) {
    (void)clock;
    ts->tv_sec = (time_t)(clock_now_ns / 1000000000ULL);
    ts->tv_nsec = (long)(clock_now_ns % 1000000000ULL);
    clock_now_ns += clock_step_ns;
    return 0;
}

static int stop_now_target(void);

static int mock_clock_nanosleep(clockid_t clock, int flags, const struct timespec* request, struct timespec* remain) {
    (void)clock;
    (void)flags;
    (void)request;
    (void)remain;
    sleep_calls++;
    if (sleep_calls == sleep_stop_at)
        return stop_now_target();
    return 0;
}

#define open mock_open
#define lseek mock_lseek
#define read mock_read
#define write mock_write
#define clock_gettime mock_clock_gettime
#define clock_nanosleep mock_clock_nanosleep
#define main kiosk_bootprof_main
#include "files/kiosk-bootprof.c"
#undef main
#undef clock_nanosleep
#undef clock_gettime
#undef write
#undef read
#undef lseek
#undef open

static int stop_now_target(void) {
    stop_now = 1;
    return 0;
}

static int failures;

#define CHECK(condition)                                                                  \
    do {                                                                                  \
        if (!(condition)) {                                                               \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            failures++;                                                                   \
        }                                                                                 \
    } while (0)

static char dir[128];

static char* path_of(const char* name) {
    static char paths[16][512];
    static int next;
    char* path = paths[next++ % 16];

    snprintf(path, 512, "%s/%.200s", dir, name);
    return path;
}

static void put(const char* name, const char* content) {
    FILE* file = fopen(path_of(name), "w");

    if (!file)
        abort();
    fputs(content, file);
    fclose(file);
}

static void slurp(const char* name, char* out, size_t cap) {
    FILE* file = fopen(path_of(name), "r");
    size_t length;

    out[0] = '\0';
    if (!file)
        return;
    length = fread(out, 1, cap - 1, file);
    out[length] = '\0';
    fclose(file);
}

static const char* const good_stat = "cpu  1 2 3 4 5 6 7 8 9 10\ncpu0 1 2 3 4 5 6 7 8 9 10\n";
static const char* const good_disk = "  11 12 13 14 15 16 17 18 19 20 21\n";
static const char* const good_load = "0.10 0.20 0.30 1/234 5678\n";
static const char* const good_modules = "mod_a 1 0 - Live 0x0\nmod_b 2 1 mod_a Live 0x1\n";

static void reset(void) {
    memset(samples, 0, sizeof samples);
    memset(mods, 0, sizeof mods);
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
    open_count = 0;
    lseek_calls = lseek_fail_at = 0;
    read_calls = read_fail_at = 0;
    write_calls = write_fail_at = 0;
    clock_now_ns = clock_step_ns = 0;
    sleep_calls = sleep_stop_at = 0;
    stop_flag_on_sleep = 0;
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

static void test_parse(void) {
    unsigned long long out[4] = {0};

    CHECK(parse_ulls("1 2 3", out, 3) == 3 && out[0] == 1 && out[1] == 2 && out[2] == 3);
    CHECK(parse_ulls(" \t 7\t8", out, 2) == 2 && out[0] == 7 && out[1] == 8);
    CHECK(parse_ulls("1 2", out, 1) == 1);
    CHECK(parse_ulls("1 x", out, 3) == 1);
    CHECK(parse_ulls("1 -", out, 3) == 1);
    CHECK(parse_ulls("1 ", out, 3) == 1);
    CHECK(parse_ulls("", out, 3) == 0);
    CHECK(parse_ulls("12x 3", out, 3) == 1 && out[0] == 12);
    CHECK(parse_ulls("18446744073709551615", out, 1) == 1 && out[0] == ULLONG_MAX);
    CHECK(parse_ulls("18446744073709551616", out, 1) == 1 && out[0] == ULLONG_MAX);
    CHECK(parse_ulls("99999999999999999999999 4", out, 2) == 2 && out[0] == ULLONG_MAX && out[1] == 4);
}

static void test_readers(void) {
    unsigned long long cpu[NCPU];
    unsigned long long disk[NDISK];
    unsigned int nrun, nproc;
    char buf[16];
    int fd;

    reset();
    fd = open_fd("stat");
    CHECK(reread(fd, buf, sizeof buf) == 15);
    CHECK(reread(fd, buf, 4) == 3 && strcmp(buf, "cpu") == 0);
    close(fd);
    CHECK(reread(-1, buf, sizeof buf) < 0);
    fd = open(dir, O_RDONLY);
    CHECK(reread(fd, buf, sizeof buf) < 0);
    close(fd);

    fd_stat = open_fd("stat");
    CHECK(read_cpu(cpu) == 0 && cpu[0] == 1 && cpu[6] == 7);
    put("stat", "intr 1 2 3\n");
    CHECK(read_cpu(cpu) < 0);
    put("stat", "cpu  1 2 3\n");
    CHECK(read_cpu(cpu) < 0);
    close(fd_stat);
    fd_stat = -1;
    CHECK(read_cpu(cpu) < 0);

    fd_disk = open_fd("disk");
    CHECK(read_disk(disk) == 0 && disk[0] == 11 && disk[10] == 21);
    put("disk", "1 2 3\n");
    CHECK(read_disk(disk) < 0);
    close(fd_disk);
    fd_disk = -1;
    CHECK(read_disk(disk) < 0);

    fd_load = open_fd("load");
    CHECK(read_load(&nrun, &nproc) == 0 && nrun == 1 && nproc == 234);
    put("load", "0.1 0.2\n");
    CHECK(read_load(&nrun, &nproc) < 0);
    put("load", "0.1 0.2 0.3 x/9\n");
    CHECK(read_load(&nrun, &nproc) < 0);
    put("load", "0.1 0.2 0.3 #/9\n");
    CHECK(read_load(&nrun, &nproc) < 0);
    put("load", "0.1 0.2 0.3 :/9\n");
    CHECK(read_load(&nrun, &nproc) < 0);
    put("load", "0.1 0.2 0.3 1 9\n");
    CHECK(read_load(&nrun, &nproc) < 0);
    put("load", "0.1 0.2 0.3 1/9");
    CHECK(read_load(&nrun, &nproc) == 0 && nrun == 1 && nproc == 9);
    close(fd_load);
    fd_load = -1;
    CHECK(read_load(&nrun, &nproc) < 0);
}

static void test_clock(void) {
    reset();
    clock_now_ns = 5 * 1000000000ULL + 7;
    CHECK(now_ns() == 5 * 1000000000ULL + 7);
}

static void test_modules(void) {
    char text[16384];
    size_t used = 0;

    reset();
    scan_modules(1);
    CHECK(n_mods == 0);

    fd_mods = open_fd("modules");
    put("modules", "");
    scan_modules(2);
    CHECK(n_mods == 0);
    close(fd_mods);

    put("modules",
        "alpha 1 0 - Live 0x0\n\n beta\nalphabet 1\nalpha 2\nthisnameislongerthanthirtytwocharacters 1\ngamma");
    fd_mods = open_fd("modules");
    scan_modules(3);
    CHECK(n_mods == 3 && strcmp(mods[0].name, "alpha") == 0 && strcmp(mods[1].name, "alphabet") == 0 &&
          strcmp(mods[2].name, "gamma") == 0 && mods[2].first_ns == 3);
    put("modules", "alpha\ndelta\n");
    scan_modules(4);
    CHECK(n_mods == 4 && mods[0].first_ns == 3 && mods[3].first_ns == 4);
    close(fd_mods);

    reset();
    for (int i = 0; i < MAX_MODS + 2; i++)
        used += (size_t)snprintf(text + used, sizeof text - used, "m%d\n", i);
    put("modules", text);
    fd_mods = open_fd("modules");
    scan_modules(5);
    CHECK(n_mods == MAX_MODS && mods_overflow == 1);
    close(fd_mods);
    fd_mods = -1;
}

static void test_flush(void) {
    char text[4096];

    /* no samples, no modules, a boot id with a newline, then one without */
    reset();
    out_path = path_of("flush");
    dev_name = "sda";
    flush_output();
    slurp("flush.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "# dev=sda interval=1000 samples=0 late=0 self_cpu_us=") != NULL);
    CHECK(strstr(text, "first_sample_s=0.000\n# up user nice") != NULL);
    CHECK(strstr(text, "#M count=0 overflow=0\n") != NULL);

    reset();
    out_path = path_of("flush");
    put("bootid", "");
    flush_output();
    slurp("flush.unknown.txt", text, sizeof text);
    CHECK(text[0] == '#');
    source_path[SRC_BOOTID] = NULL;
    flush_output();
    CHECK(strstr(text, "samples=0") != NULL);

    reset();
    put("bootid", "ab\ncd");
    out_path = path_of("flush");
    samples[0].up_ns = 1500000000ULL;
    for (unsigned int i = 0; i < NCPU; i++)
        samples[0].cpu[i] = 10 + i;
    for (unsigned int i = 0; i < NDISK; i++)
        samples[0].disk[i] = 100 + i;
    samples[0].nrun = 3;
    samples[0].nproc = 44;
    n_samples = 1;
    strcpy(mods[0].name, "mod_a");
    mods[0].first_ns = 2500000000ULL;
    n_mods = 1;
    mods_overflow = 1;
    flush_output();
    slurp("flush.ab.txt", text, sizeof text);
    CHECK(strstr(text, "samples=1 late=0") != NULL);
    CHECK(strstr(text, "first_sample_s=1.500\n") != NULL);
    CHECK(strstr(text,
                 "\n1.50 10 11 12 13 14 15 16 100 103 104 107 108 109 3 44\n#M count=1 overflow=1\n#M 2.50 mod_a\n") !=
          NULL);

    /* the output cannot be created */
    reset();
    out_path = "/nonexistent-directory/out";
    flush_output();
    CHECK(write_calls == 0);

    /* each write in turn fails: header, sample, module count, module line */
    for (unsigned long at = 1; at <= 4; at++) {
        static const unsigned long calls_made[4] = {1, 4, 3, 4};

        reset();
        out_path = path_of("flush");
        n_samples = 1;
        n_mods = 1;
        strcpy(mods[0].name, "mod_a");
        write_fail_at = at;
        flush_output();
        CHECK(write_calls == calls_made[at - 1]);
    }
}

static int run_main(int argc, const char* duration, const char* interval, const char* out, const char* dev) {
    const char* values[5] = {"kiosk-bootprof", duration, interval, out, dev};
    char* argv[5];

    for (int i = 0; i < argc; i++)
        argv[i] = (char*)values[i];
    return kiosk_bootprof_main(argc, argv);
}

static void test_main_start_errors(void) {
    static const enum source missing[3] = {SRC_STAT, SRC_DISK, SRC_LOAD};

    for (int i = 0; i < 3; i++) {
        reset();
        source_path[missing[i]] = NULL;
        CHECK(run_main(5, "1", "10", path_of("m"), "sda") == 1);
    }
    reset();
    put("stat", "nonsense\n");
    CHECK(run_main(1, NULL, NULL, NULL, NULL) == 1);
    reset();
    put("disk", "1 2\n");
    CHECK(run_main(2, "1", NULL, NULL, NULL) == 1);
    reset();
    put("load", "0\n");
    CHECK(run_main(3, "1", "0", NULL, NULL) == 1);
}

static void test_main_runs(void) {
    char text[16384];

    /* arguments that are not numbers read as zero */
    reset();
    CHECK(run_main(5, "bad", "bad", path_of("run"), "sda") == 0 && n_samples == 1 && interval_ms == 1000);

    /* one sample, stopped by the duration; interval 0 becomes 1000 */
    reset();
    CHECK(run_main(5, "0", "0", path_of("run"), "sda") == 0);
    CHECK(n_samples == 1 && interval_ms == 1000 && n_mods == 2);
    slurp("run.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "# dev=sda interval=1000 samples=1 late=0") != NULL);
    CHECK(strstr(text, "#M count=2 overflow=0\n#M 0.00 mod_a\n#M 0.00 mod_b\n") != NULL);

    /* stopped by a signal after three samples, on a frozen clock: no late sample, one module scan */
    reset();
    sleep_stop_at = 3;
    CHECK(run_main(4, "100", "50", path_of("run"), NULL) == 0);
    CHECK(n_samples == 3 && n_late == 0 && stop_now == 1 && dev_name != NULL);

    /* a moving clock: every sample misses its slot, a module scan is due every third sample */
    reset();
    clock_step_ns = 400000000ULL;
    sleep_stop_at = 6;
    CHECK(run_main(5, "100", "1", path_of("run"), "sda") == 0);
    CHECK(n_samples == 6 && n_late == 6);
    slurp("run.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "samples=6 late=6") != NULL);

    /* the module file is optional */
    reset();
    source_path[SRC_MODULES] = NULL;
    CHECK(run_main(5, "0", "1000", path_of("run"), "sda") == 0 && fd_mods < 0 && n_mods == 0);

    /* stopped before the first sample */
    reset();
    stop_now = 1;
    CHECK(run_main(5, "100", "1000", path_of("run"), "sda") == 0 && n_samples == 0);

    /* the sample buffer fills */
    reset();
    CHECK(run_main(5, "100000", "1", path_of("run"), "sda") == 0 && n_samples == MAX_SAMPLES);

    /* a source fails while sampling: the cpu, disk and load reads of the first sample, then the module read */
    for (unsigned long at = 4; at <= 6; at++) {
        reset();
        read_fail_at = at;
        CHECK(run_main(5, "100", "1000", path_of("run"), "sda") == 0 && n_samples == 0);
    }
    reset();
    read_fail_at = 7;
    CHECK(run_main(5, "0", "1000", path_of("run"), "sda") == 0 && n_samples == 1 && n_mods == 0);
    reset();
    lseek_fail_at = 1;
    CHECK(run_main(5, "0", "1000", path_of("run"), "sda") == 1);
}

static int remove_entry(const char* path, const struct stat* info, int type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

int main(void) {
    const char* tmp = getenv("TMPDIR");

    snprintf(dir, sizeof dir, "%s/kiosk-bootprof-test-XXXXXX", tmp ? tmp : "/tmp");
    if (!mkdtemp(dir)) {
        perror("mkdtemp");
        return 2;
    }
    test_signal();
    test_parse();
    test_readers();
    test_clock();
    test_modules();
    test_flush();
    test_main_start_errors();
    test_main_runs();
    nftw(dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS);
    if (failures)
        fprintf(stderr, "%d checks failed\n", failures);
    return failures ? 1 : 0;
}
