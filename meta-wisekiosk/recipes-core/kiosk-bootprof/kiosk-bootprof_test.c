/* Unit tests for files/kiosk-bootprof.c, the file the recipe compiles, included whole.
 *
 * The OS calls the sampler makes (open, lseek, read, write, the clocks, fsync, close) are redirected by the macros
 * before the include to the mocks of mocks/kiosk-bootprof_mock.c: a mock opens a scratch file this test wrote in place
 * of the fixed /proc and /sys paths, and fails the call the case names, so every error path runs. main is renamed so
 * a case can call it with arguments. Each case runs in a child (testing/case.h), which judges how it ended and what
 * the sampler wrote. A name redirected by an object-like macro reaches its mock from test code too (open and close
 * here, whose mocks pass the call through); where the real call is wanted, the redirection becomes function-like and
 * the call is written (name)(...).
 */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

#include "case.h"
#include "kiosk-bootprof_mock.h"

#define open mock_open
#define lseek mock_lseek
#define read mock_read
#define write mock_write
#define clock_gettime mock_clock_gettime
#define clock_nanosleep mock_clock_nanosleep
#define fsync mock_fsync
#define close mock_close
#define main(argc, argv) kiosk_bootprof_main(argc, argv)
#include "files/kiosk-bootprof.c"

static void reset(void) {
    static const char* const good_stat = "cpu  1 2 3 4 5 6 7 8 9 10\ncpu0 1 2 3 4 5 6 7 8 9 10\n";
    static const char* const good_disk = "  11 12 13 14 15 16 17 18 19 20 21\n";
    static const char* const good_load = "0.10 0.20 0.30 1/234 5678\n";
    static const char* const good_modules = "mod_a 1 0 - Live 0x0\nmod_b 2 1 mod_a Live 0x1\n";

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
    mock_reset();
    case_put("stat", good_stat);
    case_put("disk", good_disk);
    case_put("load", good_load);
    case_put("modules", good_modules);
    case_put("bootid", "boot-1\n");
    bootprof_mock.source_path[SRC_STAT] = case_path("stat");
    bootprof_mock.source_path[SRC_DISK] = case_path("disk");
    bootprof_mock.source_path[SRC_LOAD] = case_path("load");
    bootprof_mock.source_path[SRC_MODULES] = case_path("modules");
    bootprof_mock.source_path[SRC_BOOTID] = case_path("bootid");
    assert(bootprof_mock.source_path[SRC_STAT] != bootprof_mock.source_path[SRC_DISK]);
}

static int32_t open_fd(const char* name) {
    return open(case_path(name), O_RDONLY);
}

static void test_signal(size_t row) {
    (void)row;
    reset();

    on_signal(SIGTERM);

    CHECK(stop_now == 1);
}

/* A run of digits is read at most RAWBUF long, the size of the buffers the readers fill. */
static void parse_bounds_digits(void) {
    static char digits[RAWBUF + 2];
    const char* at = digits;

    (void)memset(digits, '9', RAWBUF + 1);
    digits[RAWBUF + 1] = '\0';
    const uint64_t value = parse_decimal(&at);

    CHECK(value == UINT64_MAX && at == digits + RAWBUF);
}

/* A run of blanks is skipped at most RAWBUF long. */
static void parse_bounds_blanks(void) {
    static char blanks[RAWBUF + 3];
    uint64_t out[1] = {0};

    (void)memset(blanks, ' ', RAWBUF + 1);
    blanks[RAWBUF + 1] = '5';
    const uint32_t count = parse_ulls(blanks, out, 1);

    CHECK(count == 0);
}

static void test_parse(size_t row) {
    uint64_t out[4] = {0};
    uint32_t count;

    (void)row;
    assert(sizeof(uint64_t) == 8);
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
    CHECK(count == 1 && out[0] == UINT64_MAX);
    count = parse_ulls("18446744073709551616", out, 1);
    CHECK(count == 1 && out[0] == UINT64_MAX);
    count = parse_ulls("99999999999999999999999 4", out, 2);
    CHECK(count == 2 && out[0] == UINT64_MAX && out[1] == 4);
    parse_bounds_digits();
    parse_bounds_blanks();
}

static void readers_reread(void) {
    char buf[16];
    ssize_t length;
    int32_t fd = open_fd("stat");

    assert(fd >= 0);
    length = reread(fd, buf, sizeof buf);
    CHECK(length == 15);
    length = reread(fd, buf, 4);
    CHECK(length == 3 && strcmp(buf, "cpu") == 0);
    (void)close(fd);
    length = reread(-1, buf, sizeof buf);
    CHECK(length < 0);
    fd = open(case_path(""), O_RDONLY);
    length = reread(fd, buf, sizeof buf);
    CHECK(length < 0);
    (void)close(fd);
}

static void readers_cpu(void) {
    uint64_t cpu[NCPU];
    int32_t status;

    fd_stat = open_fd("stat");
    assert(fd_stat >= 0);
    status = read_cpu(cpu);
    CHECK(status == 0 && cpu[0] == 1 && cpu[6] == 7);
    case_put("stat", "intr 1 2 3\n");
    status = read_cpu(cpu);
    CHECK(status < 0);
    case_put("stat", "cpu  1 2 3\n");
    status = read_cpu(cpu);
    CHECK(status < 0);
    (void)close(fd_stat);
    fd_stat = -1;
    status = read_cpu(cpu);
    CHECK(status < 0);
}

static void readers_disk(void) {
    uint64_t disk[NDISK];
    int32_t status;

    fd_disk = open_fd("disk");
    assert(fd_disk >= 0);
    status = read_disk(disk);
    CHECK(status == 0 && disk[0] == 11 && disk[10] == 21);
    case_put("disk", "1 2 3\n");
    status = read_disk(disk);
    CHECK(status < 0);
    (void)close(fd_disk);
    fd_disk = -1;
    status = read_disk(disk);
    CHECK(status < 0);
}

static void readers_load(void) {
    uint32_t nrun;
    uint32_t nproc;
    int32_t status;

    fd_load = open_fd("load");
    assert(fd_load >= 0);
    status = read_load(&nrun, &nproc);
    CHECK(status == 0 && nrun == 1 && nproc == 234);
    case_put("load", "0.1 0.2\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    case_put("load", "0.1 0.2 0.3 x/9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    case_put("load", "0.1 0.2 0.3 #/9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    case_put("load", "0.1 0.2 0.3 :/9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    case_put("load", "0.1 0.2 0.3 1 9\n");
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    case_put("load", "0.1 0.2 0.3 1/9");
    status = read_load(&nrun, &nproc);
    CHECK(status == 0 && nrun == 1 && nproc == 9);
    case_put_bytes("load", "0.1 0.2\0 0.3 1/9\n", 16);
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
    (void)close(fd_load);
    fd_load = -1;
    status = read_load(&nrun, &nproc);
    CHECK(status < 0);
}

static void test_readers(size_t row) {
    (void)row;
    assert(NCPU >= 7 && NDISK >= 11);
    reset();

    readers_reread();
    readers_cpu();
    readers_disk();
    readers_load();
}

static void test_clock(size_t row) {
    (void)row;
    reset();
    bootprof_mock.clock_now_ns = 5 * 1000000000ULL + 7;

    const uint64_t now = now_ns();

    CHECK(now == 5 * 1000000000ULL + 7);
}

static void test_modules(size_t row) {
    char text[16384];
    char* at = text;

    (void)row;
    assert(((size_t)MAX_MODS + 2) * 8 < sizeof text);
    reset();
    scan_modules(1);
    CHECK(n_mods == 0);

    fd_mods = open_fd("modules");
    case_put("modules", "");
    scan_modules(2);
    CHECK(n_mods == 0);
    (void)close(fd_mods);

    case_put("modules",
             "alpha 1 0 - Live 0x0\n\n beta\nalphabet 1\nalpha 2\nthisnameislongerthanthirtytwocharacters 1\ngamma");
    fd_mods = open_fd("modules");
    scan_modules(3);
    CHECK(n_mods == 3 && strcmp(mods[0].name, "alpha") == 0 && strcmp(mods[1].name, "alphabet") == 0 &&
          strcmp(mods[2].name, "gamma") == 0 && mods[2].first_ns == 3);
    case_put("modules", "alpha\ndelta\n");
    scan_modules(4);
    CHECK(n_mods == 4 && mods[0].first_ns == 3 && mods[3].first_ns == 4);
    /* the text ends at a NUL inside a name; then a text of empty lines only */
    case_put_bytes("modules", "alpha\nab\0cd\n", 12);
    scan_modules(5);
    CHECK(n_mods == 5 && strcmp(mods[4].name, "ab") == 0 && mods[4].name[3] == '\0');
    case_put("modules", "\n\n\n");
    scan_modules(6);
    CHECK(n_mods == 5);
    (void)close(fd_mods);

    reset();
    for (uint32_t i = 0; i < (uint32_t)MAX_MODS + 2U; i++) {
        const int32_t length = snprintf(at, 9, "m%06" PRIu32 "\n", i);

        CHECK(length == 8);
        at += 8;
    }
    case_put("modules", text);
    fd_mods = open_fd("modules");
    scan_modules(5);
    CHECK(n_mods == MAX_MODS && mods_overflow == 1);
    (void)close(fd_mods);
    fd_mods = -1;
}

static void test_flush_empty(size_t row) {
    char text[4096];

    (void)row;
    assert(sizeof text > 512);
    /* no samples, no modules, a boot id with a newline, then one without */
    reset();
    out_path = case_path("flush");
    dev_name = "sda";
    int32_t status = flush_output();
    CHECK(status == 0);
    (void)case_read("flush.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "# dev=sda interval=1000 samples=0 late=0 self_cpu_us=") != NULL);
    CHECK(strstr(text, "first_sample_s=0.000\n# up user nice") != NULL);
    CHECK(strstr(text, "#M count=0 overflow=0\n") != NULL);

    reset();
    out_path = case_path("flush");
    case_put("bootid", "");
    status = flush_output();
    CHECK(status == 0);
    (void)case_read("flush.unknown.txt", text, sizeof text);
    CHECK(text[0] == '#');
    bootprof_mock.source_path[SRC_BOOTID] = NULL;
    status = flush_output();
    CHECK(status == 0);
    CHECK(strstr(text, "samples=0") != NULL);
}

static void test_flush_samples(size_t row) {
    char text[4096];

    (void)row;
    assert(sizeof text > 512);
    reset();
    case_put("bootid", "ab\ncd");
    out_path = case_path("flush");
    samples[0].up_ns = 1500000000ULL;
    for (uint32_t i = 0; i < NCPU; i++)
        samples[0].cpu[i] = 10 + i;
    for (uint32_t i = 0; i < NDISK; i++)
        samples[0].disk[i] = 100 + i;
    samples[0].nrun = 3;
    samples[0].nproc = 44;
    n_samples = 1;
    (void)memcpy(mods[0].name, "mod_a", sizeof "mod_a");
    mods[0].first_ns = 2500000000ULL;
    n_mods = 1;
    mods_overflow = 1;
    const int32_t status = flush_output();
    CHECK(status == 0);
    (void)case_read("flush.ab.txt", text, sizeof text);
    CHECK(strstr(text, "samples=1 late=0") != NULL);
    CHECK(strstr(text, "first_sample_s=1.500\n") != NULL);
    CHECK(strstr(text,
                 "\n1.50 10 11 12 13 14 15 16 100 103 104 107 108 109 3 44\n#M count=1 overflow=1\n#M 2.50 mod_a\n") !=
          NULL);
}

static void test_flush_failures(size_t row) {
    static const uint32_t calls_made[4] = {1, 4, 3, 4};

    (void)row;
    assert(sizeof calls_made / sizeof calls_made[0] == 4);
    /* the output cannot be created */
    reset();
    out_path = "/nonexistent-directory/out";
    int32_t status = flush_output();
    CHECK(status < 0 && bootprof_mock.write_calls == 0);

    /* the output's name does not fit its buffer, though the name cut to fit would open */
    reset();
    static char long_path[506];
    const int32_t named = snprintf(long_path, sizeof long_path, "%s", case_path(""));

    assert(named > 0 && (size_t)named < 300);
    for (size_t at = (size_t)named; at < 298; at += 2)
        (void)memcpy(long_path + at, "./", 2);
    for (size_t at = strlen(long_path); at < sizeof long_path - 1; at++)
        long_path[at] = 'f';
    out_path = long_path;
    status = flush_output();
    CHECK(status < 0 && bootprof_mock.write_calls == 0);

    /* the written profile does not reach the disk, or its close fails */
    reset();
    out_path = case_path("flush");
    bootprof_mock.fsync_fails = true;
    status = flush_output();
    CHECK(status < 0 && bootprof_mock.write_calls == 2);
    reset();
    out_path = case_path("flush");
    bootprof_mock.close_fails = true;
    status = flush_output();
    CHECK(status < 0 && bootprof_mock.write_calls == 2);

    /* each write in turn fails: header, sample, module count, module line */
    for (uint32_t at = 1; at <= 4; at++) {
        reset();
        out_path = case_path("flush");
        n_samples = 1;
        n_mods = 1;
        (void)memcpy(mods[0].name, "mod_a", sizeof "mod_a");
        bootprof_mock.write_fail_at = at;
        status = flush_output();
        CHECK(status < 0 && bootprof_mock.write_calls == calls_made[at - 1]);
    }
}

static int32_t run_main(int32_t argc, const char* duration, const char* interval, const char* out, const char* dev) {
    const char* values[5] = {"kiosk-bootprof", duration, interval, out, dev};
    char* argv[5];

    for (int32_t i = 0; i < argc; i++)
        argv[i] = (char*)values[i];
    return kiosk_bootprof_main(argc, argv);
}

/* A device name too long for the disk path's buffer. */
static const char* long_dev_name(void) {
    static char name[300];

    (void)memset(name, 'd', sizeof name - 1);
    return name;
}

static void test_main_start_errors(size_t row) {
    static const enum source missing[3] = {SRC_STAT, SRC_DISK, SRC_LOAD};
    int32_t status;

    (void)row;
    assert(sizeof missing / sizeof missing[0] == 3);
    for (uint32_t i = 0; i < 3; i++) {
        reset();
        bootprof_mock.source_path[missing[i]] = NULL;
        status = run_main(5, "1", "10", case_path("m"), "sda");
        CHECK(status == 1);
    }
    reset();
    case_put("stat", "nonsense\n");
    status = run_main(1, NULL, NULL, NULL, NULL);
    CHECK(status == 1);
    reset();
    case_put("disk", "1 2\n");
    status = run_main(2, "1", NULL, NULL, NULL);
    CHECK(status == 1);
    reset();
    case_put("load", "0\n");
    status = run_main(3, "1", "0", NULL, NULL);
    CHECK(status == 1);

    /* a device name too long for its path */
    reset();
    status = run_main(5, "0", "1000", case_path("m"), long_dev_name());
    CHECK(status == 1 && bootprof_mock.read_calls == 0);

    /* the profile cannot be written */
    reset();
    status = run_main(4, "0", "1000", "/data/boot-cpu-io", NULL);
    CHECK(status == 1 && n_samples == 1);
}

/* What the start-error case prints, a line for each start that fails. */
static const char* start_errors_err(void) {
    static char text[2048];
    const int32_t written = snprintf(text, sizeof text,
                                     "kiosk-bootprof: open failed (/sys/block/sda/stat): No such file or directory\n"
                                     "kiosk-bootprof: open failed (/sys/block/sda/stat): No such file or directory\n"
                                     "kiosk-bootprof: open failed (/sys/block/sda/stat): No such file or directory\n"
                                     "kiosk-bootprof: /proc/stat cpu line did not parse 7 fields\n"
                                     "kiosk-bootprof: /sys/block/mmcblk0/stat did not parse 11 fields\n"
                                     "kiosk-bootprof: /proc/loadavg field 4 did not parse\n"
                                     "kiosk-bootprof: the device name is too long: %s\n"
                                     "kiosk-bootprof: the profile was not all written to /data/boot-cpu-io\n",
                                     long_dev_name());

    assert(written > 0 && (size_t)written < sizeof text);
    return text;
}

static void main_runs_arguments(void) {
    char text[16384];
    int32_t status;

    /* arguments that are not numbers read as zero */
    reset();
    status = run_main(5, "bad", "bad", case_path("run"), "sda");
    CHECK(status == 0 && n_samples == 1 && interval_ms == 1000);

    /* one sample, stopped by the duration; interval 0 becomes 1000 */
    reset();
    assert(bootprof_mock.source_path[SRC_MODULES] != NULL);
    status = run_main(5, "0", "0", case_path("run"), "sda");
    CHECK(status == 0);
    CHECK(n_samples == 1 && interval_ms == 1000 && n_mods == 2);
    (void)case_read("run.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "# dev=sda interval=1000 samples=1 late=0") != NULL);
    CHECK(strstr(text, "#M count=2 overflow=0\n#M 0.00 mod_a\n#M 0.00 mod_b\n") != NULL);
}

static void main_runs_stops(void) {
    char text[16384];
    int32_t status;

    /* stopped by a signal after three samples, on a frozen clock: no late sample, one module scan */
    reset();
    bootprof_mock.sleep_stop_at = 3;
    assert(bootprof_mock.clock_step_ns == 0);
    status = run_main(4, "100", "50", case_path("run"), NULL);
    CHECK(status == 0);
    CHECK(n_samples == 3 && n_late == 0 && stop_now == 1 && dev_name != NULL);

    /* a moving clock: every sample misses its slot, a module scan is due every third sample */
    reset();
    bootprof_mock.clock_step_ns = 400000000ULL;
    bootprof_mock.sleep_stop_at = 6;
    status = run_main(5, "100", "1", case_path("run"), "sda");
    CHECK(status == 0);
    CHECK(n_samples == 6 && n_late == 6);
    (void)case_read("run.boot-1.txt", text, sizeof text);
    CHECK(strstr(text, "samples=6 late=6") != NULL);

    /* the module file is optional */
    reset();
    bootprof_mock.source_path[SRC_MODULES] = NULL;
    status = run_main(5, "0", "1000", case_path("run"), "sda");
    CHECK(status == 0 && fd_mods < 0 && n_mods == 0);

    /* stopped before the first sample */
    reset();
    stop_now = 1;
    status = run_main(5, "100", "1000", case_path("run"), "sda");
    CHECK(status == 0 && n_samples == 0);

    /* the sample buffer fills */
    reset();
    status = run_main(5, "100000", "1", case_path("run"), "sda");
    CHECK(status == 0 && n_samples == MAX_SAMPLES);
}

static void main_runs_source_failures(void) {
    int32_t status;

    /* a source fails while sampling: the cpu, disk and load reads of the first sample, then the module read */
    for (uint32_t at = 4; at <= 6; at++) {
        reset();
        bootprof_mock.read_fail_at = at;
        status = run_main(5, "100", "1000", case_path("run"), "sda");
        CHECK(status == 0 && n_samples == 0);
    }
    reset();
    assert(bootprof_mock.read_calls == 0 && bootprof_mock.lseek_calls == 0);
    bootprof_mock.read_fail_at = 7;
    status = run_main(5, "0", "1000", case_path("run"), "sda");
    CHECK(status == 0 && n_samples == 1 && n_mods == 0);
    reset();
    bootprof_mock.lseek_fail_at = 1;
    status = run_main(5, "0", "1000", case_path("run"), "sda");
    CHECK(status == 1);
}

static void test_main_runs(size_t row) {
    (void)row;
    assert(MAX_SAMPLES < 100000UL * 1000UL);

    main_runs_arguments();
    main_runs_stops();
    main_runs_source_failures();
}

/* A case, and what it prints to stderr; every case returns and prints nothing to stdout. */
struct bootprof_case {
    const char* name;
    void (*body)(size_t row);
    const char* err;
};

int32_t(main)(void) {
    const struct bootprof_case cases[] = {
        {"signal", test_signal, NULL},
        {"parse", test_parse, NULL},
        {"readers", test_readers, NULL},
        {"clock", test_clock, NULL},
        {"modules", test_modules, NULL},
        {"flush empty", test_flush_empty, NULL},
        {"flush samples", test_flush_samples, NULL},
        {"flush failures", test_flush_failures, NULL},
        {"main start errors", test_main_start_errors, start_errors_err()},
        {"main runs", test_main_runs, "kiosk-bootprof: /proc/stat cpu line did not parse 7 fields\n"},
    };

    case_setup("kiosk-bootprof");
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        assert(cases[i].name != NULL && cases[i].body != NULL);
        case_assert(cases[i].name, cases[i].body, 0, (struct case_expected){.exits = false, .err = cases[i].err});
    }
    return case_finish();
}
