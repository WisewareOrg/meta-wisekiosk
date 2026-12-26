/* Boot CPU and disk-I/O sampler for the Pi Zero W kiosk.
 *
 * Usage: kiosk-bootprof [duration_s [interval_ms [out_path [dev]]]]
 *
 * Each sample is three lseek+read pairs against already-open fds into a
 * preallocated buffer; one write at the end. No forks, execs, allocation or
 * I/O during the measurement window.
 *
 *   - Samples land on an absolute CLOCK_MONOTONIC grid, so a saturated core
 *     delays a sample rather than shifting every later one.
 *   - The output header carries the sampler's own CPU cost, from getrusage.
 *   - Every source is parsed once at startup; the sampler exits 1 if one fails,
 *     and exits 1 if the profile is not all written.
 *
 * cross-compile:
 *   $CC --sysroot=$SYSROOT -O2 -Wall -Wextra -static \
 *       -march=armv6 -mfpu=vfp -mfloat-abi=hard -o kiosk-bootprof kiosk-bootprof.c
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

#define MAX_SAMPLES 8192
#define RAWBUF 2048
/* First-seen time per kernel module, from /proc/modules. */
#define MAX_MODS 512
#define MODNAME 32

/* /proc/stat "cpu" line: user nice system idle iowait irq softirq [steal...] */
#define NCPU 7
/* /sys/block/<dev>/stat: rd_ios rd_merges rd_sec rd_ms wr_ios wr_merges
 *                        wr_sec wr_ms inflight io_ticks time_in_queue [...]  */
#define NDISK 11
/* One output line, the longest a header with a device name diskpath holds. */
#define LINE 512
#define BOOTID 64
/* A CLOCK_MONOTONIC time, and a step added to one, is below 2^62 ns (146 years), and its seconds below 2^33. */
#define MAX_TIME_NS (1ULL << 62)
#define MAX_TIME_S (1ULL << 33)
/* A process's CPU time from getrusage is below 2^40 s. */
#define MAX_CPU_S (1ULL << 40)

struct sample {
    uint64_t up_ns; /* CLOCK_MONOTONIC -- same clock as journalctl -o short-monotonic */
    uint64_t cpu[NCPU];
    uint64_t disk[NDISK];
    unsigned int nrun;
    unsigned int nproc;
};

static struct sample samples[MAX_SAMPLES];
static unsigned int n_samples;
static unsigned int n_late; /* samples that missed their grid slot */

struct modrec {
    char name[MODNAME];
    uint64_t first_ns;
};
static struct modrec mods[MAX_MODS];
static unsigned int n_mods;
static int mods_overflow;

static int fd_stat = -1, fd_disk = -1, fd_load = -1, fd_mods = -1;
static const char* out_path = "/data/boot-cpu-io";
static const char* dev_name = "mmcblk0";
static unsigned int interval_ms = 1000;
static uint64_t stop_ns;
static volatile sig_atomic_t stop_now;

static void on_signal(int32_t sig) {
    (void)sig;
    stop_now = 1;
}

/* Re-read a proc/sysfs file from offset 0 into buf, which holds cap bytes. Returns length, or -1. */
static ssize_t reread(int fd, char* buf, size_t cap) {
    ssize_t n;
    off_t offset;

    assert(cap >= 1);
    offset = lseek(fd, 0, SEEK_SET);
    if (offset == (off_t)-1)
        return -1;
    n = read(fd, buf, cap - 1);
    if (n < 0)
        return -1;
    buf[n] = '\0';
    return n;
}

/* Read the decimal digits at *s, at most RAWBUF, the size of the buffers read, and step *s past them. A value too large
 * for the type saturates, as strtoull does. */
static uint64_t parse_decimal(const char** s) {
    uint64_t value = 0;

    assert(s != NULL && *s != NULL);
    for (uint32_t k = 0; k < RAWBUF; k++) {
        const int32_t c = **s;

        if (c < '0' || c > '9')
            break;
        const uint64_t digit = (uint64_t)(c - '0');

        if (value > UINT64_MAX / 10U) {
            value = UINT64_MAX;
        } else {
            const uint64_t tens = value * 10U;

            value = UINT64_MAX - tens < digit ? UINT64_MAX : tens + digit;
        }
        (*s)++;
    }
    return value;
}

/* Step past the spaces and tabs at s, at most RAWBUF. */
static const char* skip_blanks(const char* s) {
    for (uint32_t k = 0; k < RAWBUF && (*s == ' ' || *s == '\t'); k++)
        s++;
    return s;
}

/* Parse up to want unsigned decimals, each after blanks. Returns the count parsed. */
static uint32_t parse_ulls(const char* s, uint64_t* out, uint32_t want) {
    uint32_t i;

    for (i = 0; i < want; i++) {
        s = skip_blanks(s);
        if (*s < '0' || *s > '9')
            break;
        out[i] = parse_decimal(&s);
    }
    return i;
}

static int32_t read_cpu(uint64_t* out) {
    char buf[RAWBUF];
    ssize_t length = reread(fd_stat, buf, sizeof buf);
    uint32_t parsed;

    assert(out != NULL);
    if (length < 0)
        return -1;
    if (strncmp(buf, "cpu ", 4) != 0)
        return -1;
    parsed = parse_ulls(buf + 4, out, NCPU);
    return parsed == NCPU ? 0 : -1;
}

static int32_t read_disk(uint64_t* out) {
    char buf[RAWBUF];
    ssize_t length = reread(fd_disk, buf, sizeof buf);
    uint32_t parsed;

    if (length < 0)
        return -1;
    parsed = parse_ulls(buf, out, NDISK);
    return parsed == NDISK ? 0 : -1;
}

/* /proc/loadavg field 4 is "<runnable>/<total>". */
static int32_t read_load(uint32_t* nrun, uint32_t* nproc) {
    char buf[RAWBUF];
    const char* p;
    uint32_t spaces = 0;
    size_t k;
    ssize_t length = reread(fd_load, buf, sizeof buf);

    assert(nrun != NULL && nproc != NULL);
    if (length < 0)
        return -1;
    const size_t end = (size_t)length;

    /* Stops one past the third space, or at the end of the text. */
    for (k = 0; k < end; k++) {
        if (buf[k] == '\0' || spaces >= 3)
            break;
        if (buf[k] == ' ')
            spaces++;
    }
    p = buf + k;
    if (spaces != 3 || *p < '0' || *p > '9')
        return -1;
    *nrun = (uint32_t)parse_decimal(&p);
    if (*p != '/')
        return -1;
    p++;
    *nproc = (uint32_t)parse_decimal(&p);
    return 0;
}

static int32_t same_chars(const char* a, const char* b, size_t len) {
    for (size_t k = 0; k < len; k++) {
        if (a[k] != b[k])
            return 0;
    }
    return 1;
}

/* Add the module named by the len characters at p, first seen at now, unless the table holds it already. */
static void note_module(const char* p, size_t len, uint64_t now) {
    uint32_t i;
    uint32_t count = n_mods;

    assert(len > 0 && len < MODNAME && count <= MAX_MODS);
    for (i = 0; i < count; i++) {
        if (mods[i].name[len] == '\0' && same_chars(mods[i].name, p, len))
            return;
    }
    if (count == MAX_MODS) {
        mods_overflow = 1;
        return;
    }
    for (size_t k = 0; k < len; k++)
        mods[count].name[k] = p[k];
    mods[count].name[len] = '\0';
    mods[count].first_ns = now;
    count++;
    n_mods = count;
}

/* Record the first time each module appears in /proc/modules. Entries are
 * appended on first sight, so discovery order is already time order. */
static void scan_modules(uint64_t now) {
    static char buf[16384];
    const char* p = buf;
    const char* e;
    size_t len;
    ssize_t length;

    if (fd_mods < 0)
        return;
    length = reread(fd_mods, buf, sizeof buf);
    if (length <= 0)
        return;
    const size_t size = (size_t)length;
    const char* const end = buf + size;

    assert(size < sizeof buf);
    /* Each line is at least one character, so there are at most size lines. */
    for (size_t line = 0; line < size; line++) {
        if (*p == '\0')
            break;
        for (e = p; e < end && *e != '\0' && *e != ' ' && *e != '\n'; e++)
            ;
        len = (size_t)(e - p);
        if (len > 0 && len < MODNAME)
            note_module(p, len, now);
        while (e < end && *e != '\0' && *e != '\n')
            e++;
        if (*e == '\n')
            e++;
        p = e;
    }
}

static uint64_t now_ns(void) {
    struct timespec ts;

    (void)clock_gettime(CLOCK_MONOTONIC, &ts);
    const uint64_t sec = (uint64_t)ts.tv_sec;
    const uint64_t nsec = (uint64_t)ts.tv_nsec;

    assert(sec < MAX_TIME_S && nsec < 1000000000U);
    return sec * 1000000000U + nsec;
}

static uint64_t add_ns(uint64_t t, uint64_t step) {
    assert(t < MAX_TIME_NS && step < MAX_TIME_NS);
    return t + step;
}

/* Read the boot id into bootid without its newline; it is left as it is if the file cannot be read. */
static void read_bootid(char bootid[BOOTID]) {
    const int fd = open("/proc/sys/kernel/random/boot_id", O_RDONLY);

    if (fd < 0)
        return;
    const ssize_t len = read(fd, bootid, BOOTID - 1);

    if (len > 0) {
        const size_t n = (size_t)len;

        assert(n < BOOTID);
        bootid[n] = '\0';
        for (size_t i = 0; i < n; i++)
            if (bootid[i] == '\n')
                bootid[i] = '\0';
    }
    (void)close(fd);
}

/* The sampler's own CPU time, user and system, in microseconds. */
static uint64_t self_cpu_us(void) {
    struct rusage ru;

    (void)getrusage(RUSAGE_SELF, &ru);
    const uint64_t user_s = (uint64_t)ru.ru_utime.tv_sec;
    const uint64_t user_us = (uint64_t)ru.ru_utime.tv_usec;
    const uint64_t sys_s = (uint64_t)ru.ru_stime.tv_sec;
    const uint64_t sys_us = (uint64_t)ru.ru_stime.tv_usec;

    assert(user_s < MAX_CPU_S && sys_s < MAX_CPU_S && user_us < 1000000U && sys_us < 1000000U);
    return user_s * 1000000U + user_us + sys_s * 1000000U + sys_us;
}

/* Write the len bytes snprintf put in line. Returns whether they were all written. */
static bool put_line(int fd, const char* line, int32_t len) {
    ssize_t written;

    assert(len >= 0 && len < LINE);
    written = write(fd, line, (size_t)len);
    return written == (ssize_t)len;
}

/* Returns whether the header was written. */
static bool write_header(int fd, uint64_t self_us) {
    char line[LINE];
    const int32_t len =
        snprintf(line, sizeof line,
                 "# dev=%s interval=%u samples=%u late=%u self_cpu_us=%" PRIu64
                 " "
                 "first_sample_s=%.3f\n"
                 "# up user nice sys idle iowait irq softirq rd_ios rd_ms wr_ios "
                 "wr_ms inflight io_ticks nrun nproc\n",
                 dev_name, interval_ms, n_samples, n_late, self_us, n_samples ? (double)samples[0].up_ns / 1e9 : 0.0);

    return put_line(fd, line, len);
}

/* Write every sample, stopping at the first line not written. Returns whether all were written. */
static bool write_samples(int fd) {
    char line[LINE];

    for (uint32_t i = 0; i < n_samples; i++) {
        const struct sample* s = &samples[i];
        const int32_t len = snprintf(
            line, sizeof line,
            "%.2f %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64
            " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %u %u\n",
            (double)s->up_ns / 1e9, s->cpu[0], s->cpu[1], s->cpu[2], s->cpu[3], s->cpu[4], s->cpu[5], s->cpu[6],
            s->disk[0], s->disk[3], s->disk[4], s->disk[7], s->disk[8], s->disk[9], s->nrun, s->nproc);
        const bool put = put_line(fd, line, len);

        if (!put)
            return false;
    }
    return true;
}

/* Module first-seen timeline, in discovery order. '#' prefixed so the sample analyzer skips it. Returns whether
 * every line was written, stopping at the first that was not. */
static bool write_modules(int fd) {
    char line[LINE];
    int32_t len = snprintf(line, sizeof line, "#M count=%u overflow=%d\n", n_mods, mods_overflow);
    bool put = put_line(fd, line, len);

    if (!put)
        return false;
    for (uint32_t i = 0; i < n_mods; i++) {
        len = snprintf(line, sizeof line, "#M %.2f %s\n", (double)mods[i].first_ns / 1e9, mods[i].name);
        put = put_line(fd, line, len);
        if (!put)
            return false;
    }
    return true;
}

/* Write the profile to <out_path>.<boot id>.txt. The samples are written only after the header is, and a sample line
 * not written still leaves the module lines to be written. Returns 0, or -1 if the profile was not all written. */
static int32_t flush_output(void) {
    char bootid[BOOTID] = "unknown";
    char path[512];
    bool written;

    assert(out_path != NULL);
    read_bootid(bootid);
    const uint64_t self_us = self_cpu_us();
    const int32_t named = snprintf(path, sizeof path, "%s.%s.txt", out_path, bootid);

    /* A negative result converts to a size past the buffer too. */
    if ((size_t)named >= sizeof path)
        return -1;
    const int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);

    if (fd < 0)
        return -1;
    written = write_header(fd, self_us);
    if (written) {
        const bool samples_written = write_samples(fd);
        const bool modules_written = write_modules(fd);

        written = samples_written && modules_written;
    }
    const int32_t synced = fsync(fd);
    const int32_t closed = close(fd);

    return written && synced == 0 && closed == 0 ? 0 : -1;
}

/* Open the sources and parse each once. Returns whether they parsed; if not, the reason is on stderr. */
static bool open_sources(void) {
    char diskpath[256];
    uint64_t c[NCPU];
    uint64_t d[NDISK];
    uint32_t a;
    uint32_t b;
    int32_t status;
    const int32_t named = snprintf(diskpath, sizeof diskpath, "/sys/block/%s/stat", dev_name);

    /* A negative result converts to a size past the buffer too. */
    if ((size_t)named >= sizeof diskpath) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: the device name is too long: %s\n", dev_name);
        return false;
    }
    fd_stat = open("/proc/stat", O_RDONLY);
    fd_disk = open(diskpath, O_RDONLY);
    fd_load = open("/proc/loadavg", O_RDONLY);
    fd_mods = open("/proc/modules", O_RDONLY); /* optional; -1 is tolerated */
    if (fd_stat < 0 || fd_disk < 0 || fd_load < 0) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: open failed (%s): %s\n", diskpath, strerror(errno));
        return false;
    }
    status = read_cpu(c);
    if (status < 0) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: /proc/stat cpu line did not parse %d fields\n", NCPU);
        return false;
    }
    status = read_disk(d);
    if (status < 0) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: %s did not parse %d fields\n", diskpath, NDISK);
        return false;
    }
    status = read_load(&a, &b);
    if (status < 0) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: /proc/loadavg field 4 did not parse\n");
        return false;
    }
    return true;
}

/* Sample on the interval_ms grid until stop_ns, a signal, a read that fails, or a full buffer. */
static void sample_all(void) {
    struct timespec target;
    uint64_t grid = now_ns();
    uint64_t next_modscan = 0;
    uint64_t now;
    uint32_t count = 0;
    uint32_t late = 0;
    int32_t status;

    while (!stop_now && count < MAX_SAMPLES) {
        struct sample* s = &samples[count];
        const uint64_t up = now_ns();

        s->up_ns = up;
        /* Each source is read only while the ones before it parsed. */
        status = read_cpu(s->cpu);
        if (status >= 0)
            status = read_disk(s->disk);
        if (status >= 0)
            status = read_load(&s->nrun, &s->nproc);
        if (status < 0)
            break;
        count++;
        n_samples = count;

        /* /proc/modules is scanned at most once a second. */
        if (up >= next_modscan) {
            scan_modules(up);
            next_modscan = add_ns(up, 1000000000U);
        }

        if (up >= stop_ns)
            break;

        grid = add_ns(grid, (uint64_t)interval_ms * 1000000U);
        now = now_ns();
        if (grid <= now) {
            /* A missed grid slot is counted, at most once a sample, and the grid resyncs. */
            assert(late < count);
            late++;
            n_late = late;
            grid = add_ns(now_ns(), (uint64_t)interval_ms * 1000000U);
        }
        target.tv_sec = (time_t)(grid / 1000000000U);
        target.tv_nsec = (long)(grid % 1000000000U);
        (void)clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &target, NULL);
    }
}

int32_t main(int32_t argc, char** argv) {
    double duration_s = 150.0;
    int32_t status;

    assert(argv != NULL);
    if (argc > 1 && sscanf(argv[1], "%lf", &duration_s) != 1)
        duration_s = 0.0;
    if (argc > 2 && sscanf(argv[2], "%u", &interval_ms) != 1)
        interval_ms = 0;
    if (argc > 3)
        out_path = argv[3];
    if (argc > 4)
        dev_name = argv[4];
    if (interval_ms == 0)
        interval_ms = 1000;

    const bool opened = open_sources();

    if (!opened)
        return 1;

    (void)signal(SIGTERM, on_signal);
    (void)signal(SIGINT, on_signal);
    stop_ns = (uint64_t)(duration_s * 1e9);
    sample_all();

    status = flush_output();
    if (status < 0) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: the profile was not all written to %s\n", out_path);
        return 1;
    }
    return 0;
}
