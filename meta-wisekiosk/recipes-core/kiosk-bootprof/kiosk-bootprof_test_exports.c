/* The unit kiosk-bootprof_test.cpp tests: files/kiosk-bootprof.c, the file the recipe compiles, included whole, with
 * the OS calls it makes (open, lseek, read, write, the clocks, fsync, close, snprintf) redirected by the macros
 * before the include to the mocks of mocks/kiosk-bootprof_mock.c, and main renamed kiosk_bootprof_main. Below the
 * include, each static the test reaches is exported as kiosk-bootprof_test_exports.h declares. The headers the file
 * includes come first, so the macros rename only the file's own calls.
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

#include "kiosk-bootprof_mock.h"
#include "kiosk-bootprof_test_exports.h"

#define open mock_open
#define lseek mock_lseek
#define read mock_read
#define write mock_write
#define clock_gettime mock_clock_gettime
#define clock_nanosleep mock_clock_nanosleep
#define fsync mock_fsync
#define close mock_close
#define main(argc, argv) kiosk_bootprof_main(argc, argv)
#define snprintf mock_snprintf
#include "files/kiosk-bootprof.c"

_Static_assert(NCPU >= 7, "the profile line the tests expect holds seven CPU fields");
_Static_assert(NDISK >= 11, "the disk fields the tests parse are eleven");

const uint32_t kiosk_bootprof_ncpu = NCPU;
const uint32_t kiosk_bootprof_ndisk = NDISK;
const uint32_t kiosk_bootprof_max_mods = MAX_MODS;
const uint32_t kiosk_bootprof_max_samples = MAX_SAMPLES;
const uint32_t kiosk_bootprof_modname = MODNAME;
const uint32_t kiosk_bootprof_line = LINE;
const uint32_t kiosk_bootprof_bootid = BOOTID;

uint32_t* const kiosk_bootprof_n_samples = &n_samples;
uint32_t* const kiosk_bootprof_n_late = &n_late;
uint32_t* const kiosk_bootprof_n_mods = &n_mods;
int32_t* const kiosk_bootprof_mods_overflow = &mods_overflow;
int32_t* const kiosk_bootprof_fd_stat = &fd_stat;
int32_t* const kiosk_bootprof_fd_disk = &fd_disk;
int32_t* const kiosk_bootprof_fd_load = &fd_load;
int32_t* const kiosk_bootprof_fd_mods = &fd_mods;
const char** const kiosk_bootprof_out_path = &out_path;
const char** const kiosk_bootprof_dev_name = &dev_name;
uint32_t* const kiosk_bootprof_interval_ms = &interval_ms;
volatile sig_atomic_t* const kiosk_bootprof_stop_now = &stop_now;

/* The statics the shipped file gives a written initializer, as they stand before the first test. */
static struct start {
    int fd_stat, fd_disk, fd_load, fd_mods;
    const char* out_path;
    const char* dev_name;
    uint32_t interval_ms;
} start;

static struct start current_start(void) {
    return (struct start){.fd_stat = fd_stat,
                          .fd_disk = fd_disk,
                          .fd_load = fd_load,
                          .fd_mods = fd_mods,
                          .out_path = out_path,
                          .dev_name = dev_name,
                          .interval_ms = interval_ms};
}

static void save_start_once(void) {
    static bool saved;

    if (!saved)
        start = current_start();
    saved = true;
}

static void restore_initialized_statics(void) {
    fd_stat = start.fd_stat;
    fd_disk = start.fd_disk;
    fd_load = start.fd_load;
    fd_mods = start.fd_mods;
    out_path = start.out_path;
    dev_name = start.dev_name;
    interval_ms = start.interval_ms;
}

static void zero_uninitialized_statics(void) {
    (void)memset(samples, 0, sizeof samples);
    (void)memset(mods, 0, sizeof mods);
    n_samples = 0;
    n_late = 0;
    n_mods = 0;
    mods_overflow = 0;
    stop_ns = 0;
    stop_now = 0;
}

void kiosk_bootprof_reset(void) {
    save_start_once();
    restore_initialized_statics();
    zero_uninitialized_statics();
}

void kiosk_bootprof_put_sample(uint32_t at,
                               uint64_t up_ns,
                               const uint64_t* cpu,
                               const uint64_t* disk,
                               uint32_t nrun,
                               uint32_t nproc) {
    assert(at < MAX_SAMPLES && cpu != NULL && disk != NULL);
    samples[at].up_ns = up_ns;
    (void)memcpy(samples[at].cpu, cpu, sizeof samples[at].cpu);
    (void)memcpy(samples[at].disk, disk, sizeof samples[at].disk);
    samples[at].nrun = nrun;
    samples[at].nproc = nproc;
}

void kiosk_bootprof_put_module(uint32_t at, const char* name, uint64_t first_ns) {
    assert(at < MAX_MODS && name != NULL);
    const size_t len = strlen(name);

    assert(len < MODNAME);
    (void)memcpy(mods[at].name, name, len);
    mods[at].name[len] = '\0';
    mods[at].first_ns = first_ns;
}

const char* kiosk_bootprof_module(uint32_t at, uint64_t* first_ns) {
    assert(at < MAX_MODS && first_ns != NULL);
    *first_ns = mods[at].first_ns;
    return mods[at].name;
}

void kiosk_bootprof_on_signal(int32_t sig) {
    on_signal(sig);
}

ssize_t kiosk_bootprof_reread(int fd, char* buf, size_t cap) {
    return reread(fd, buf, cap);
}

bool kiosk_bootprof_parse_ulls(const char* s, uint64_t* out, uint32_t want) {
    return parse_ulls(s, out, want);
}

int32_t kiosk_bootprof_read_cpu(uint64_t* out) {
    return read_cpu(out);
}

int32_t kiosk_bootprof_read_disk(uint64_t* out) {
    return read_disk(out);
}

int32_t kiosk_bootprof_read_load(uint32_t* nrun, uint32_t* nproc) {
    return read_load(nrun, nproc);
}

void kiosk_bootprof_scan_modules(uint64_t now) {
    scan_modules(now);
}

void kiosk_bootprof_note_module(const char* p, size_t len, uint64_t now) {
    note_module(p, len, now);
}

void kiosk_bootprof_sample_all(void) {
    sample_all();
}

uint64_t kiosk_bootprof_now_ns(void) {
    return now_ns();
}

bool kiosk_bootprof_flush_output(void) {
    return flush_output();
}
