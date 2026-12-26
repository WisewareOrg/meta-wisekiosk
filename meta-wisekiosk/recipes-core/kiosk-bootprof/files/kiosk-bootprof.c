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
 *   - Every source is parsed once at startup; the sampler exits 1 if one fails.
 *
 * cross-compile:
 *   $CC --sysroot=$SYSROOT -O2 -Wall -Wextra -static \
 *       -march=armv6 -mfpu=vfp -mfloat-abi=hard -o kiosk-bootprof kiosk-bootprof.c
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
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

/* Re-read a proc/sysfs file from offset 0 into buf. Returns length, or -1. */
static ssize_t reread(int fd, char* buf, size_t cap) {
    ssize_t n;
    off_t offset = lseek(fd, 0, SEEK_SET);

    if (offset == (off_t)-1)
        return -1;
    n = read(fd, buf, cap - 1);
    if (n < 0)
        return -1;
    buf[n] = '\0';
    return n;
}

/* Read the decimal digits at *s and step *s past them. A value too large for the type saturates, as strtoull does. */
static uint64_t parse_decimal(const char** s) {
    uint64_t value = 0;

    for (; **s >= '0' && **s <= '9'; (*s)++) {
        uint32_t digit = (uint32_t)(**s - '0');

        value = value > (UINT64_MAX - digit) / 10 ? UINT64_MAX : value * 10 + digit;
    }
    return value;
}

/* Parse up to want unsigned longs following prefix. Returns count parsed. */
static uint32_t parse_ulls(const char* s, uint64_t* out, uint32_t want) {
    uint32_t i = 0;

    while (i < want) {
        while (*s == ' ' || *s == '\t')
            s++;
        if (*s < '0' || *s > '9')
            break;
        out[i++] = parse_decimal(&s);
    }
    return i;
}

static int32_t read_cpu(uint64_t* out) {
    char buf[RAWBUF];
    ssize_t length = reread(fd_stat, buf, sizeof buf);
    uint32_t parsed;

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
    ssize_t length = reread(fd_load, buf, sizeof buf);

    if (length < 0)
        return -1;
    /* Stops one past the third space, or at the end of the text. */
    for (p = buf; *p && spaces < 3; p++) {
        if (*p == ' ')
            spaces++;
    }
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

/* Record the first time each module appears in /proc/modules. Entries are
 * appended on first sight, so discovery order is already time order. */
static void scan_modules(uint64_t now) {
    static char buf[16384];
    char* p;
    char* e;
    size_t len;
    unsigned int i;
    ssize_t length;

    if (fd_mods < 0)
        return;
    length = reread(fd_mods, buf, sizeof buf);
    if (length <= 0)
        return;

    for (p = buf; *p; p = e) {
        for (e = p; *e && *e != ' ' && *e != '\n'; e++)
            ;
        len = (size_t)(e - p);
        if (len > 0 && len < MODNAME) {
            for (i = 0; i < n_mods; i++)
                if (mods[i].name[len] == '\0' && same_chars(mods[i].name, p, len))
                    break;
            if (i == n_mods) {
                if (n_mods < MAX_MODS) {
                    for (size_t k = 0; k < len; k++)
                        mods[n_mods].name[k] = p[k];
                    mods[n_mods].name[len] = '\0';
                    mods[n_mods].first_ns = now;
                    n_mods++;
                } else {
                    mods_overflow = 1;
                }
            }
        }
        while (*e && *e != '\n')
            e++;
        if (*e == '\n')
            e++;
    }
}

static uint64_t now_ns(void) {
    struct timespec ts;

    (void)clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void flush_output(void) {
    char path[512];
    char line[512];
    char bootid[64] = "unknown";
    struct rusage ru;
    unsigned long long self_us;
    unsigned int i;
    unsigned int j;
    int fd;
    ssize_t len;
    ssize_t written;

    fd = open("/proc/sys/kernel/random/boot_id", O_RDONLY);
    if (fd >= 0) {
        len = read(fd, bootid, sizeof bootid - 1);
        if (len > 0) {
            bootid[len] = '\0';
            for (i = 0; bootid[i]; i++)
                if (bootid[i] == '\n')
                    bootid[i] = '\0';
        }
        (void)close(fd);
    }

    (void)getrusage(RUSAGE_SELF, &ru);
    self_us = (unsigned long long)ru.ru_utime.tv_sec * 1000000ULL + (unsigned long long)ru.ru_utime.tv_usec +
              (unsigned long long)ru.ru_stime.tv_sec * 1000000ULL + (unsigned long long)ru.ru_stime.tv_usec;

    snprintf(path, sizeof path, "%s.%s.txt", out_path, bootid);
    fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0)
        return;

    len = snprintf(line, sizeof line,
                   "# dev=%s interval=%u samples=%u late=%u self_cpu_us=%llu "
                   "first_sample_s=%.3f\n"
                   "# up user nice sys idle iowait irq softirq rd_ios rd_ms wr_ios "
                   "wr_ms inflight io_ticks nrun nproc\n",
                   dev_name, interval_ms, n_samples, n_late, self_us, n_samples ? (double)samples[0].up_ns / 1e9 : 0.0);
    written = write(fd, line, (size_t)len);
    if (written != len)
        goto done;

    for (i = 0; i < n_samples; i++) {
        struct sample* s = &samples[i];

        j = (unsigned int)snprintf(line, sizeof line, "%.2f", (double)s->up_ns / 1e9);
        j += (unsigned int)snprintf(line + j, sizeof line - j,
                                    " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64,
                                    s->cpu[0], s->cpu[1], s->cpu[2], s->cpu[3], s->cpu[4], s->cpu[5], s->cpu[6]);
        j += (unsigned int)snprintf(line + j, sizeof line - j,
                                    " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %u %u\n",
                                    s->disk[0], s->disk[3], s->disk[4], s->disk[7], s->disk[8], s->disk[9], s->nrun,
                                    s->nproc);
        written = write(fd, line, j);
        if (written != (ssize_t)j)
            break;
    }

    /* Module first-seen timeline, in discovery order. '#' prefixed so the
     * sample analyzer skips it. */
    len = snprintf(line, sizeof line, "#M count=%u overflow=%d\n", n_mods, mods_overflow);
    written = write(fd, line, (size_t)len);
    if (written != len)
        goto done;
    for (i = 0; i < n_mods; i++) {
        len = snprintf(line, sizeof line, "#M %.2f %s\n", (double)mods[i].first_ns / 1e9, mods[i].name);
        written = write(fd, line, (size_t)len);
        if (written != len)
            break;
    }
done:
    fsync(fd);
    close(fd);
}

int32_t main(int32_t argc, char** argv) {
    char diskpath[256];
    struct timespec target;
    uint64_t start;
    uint64_t grid;
    int32_t status;
    uint64_t now;
    double duration_s = 150.0;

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

    snprintf(diskpath, sizeof diskpath, "/sys/block/%s/stat", dev_name);

    fd_stat = open("/proc/stat", O_RDONLY);
    fd_disk = open(diskpath, O_RDONLY);
    fd_load = open("/proc/loadavg", O_RDONLY);
    fd_mods = open("/proc/modules", O_RDONLY); /* optional; -1 is tolerated */
    if (fd_stat < 0 || fd_disk < 0 || fd_load < 0) {
        (void)dprintf(STDERR_FILENO, "kiosk-bootprof: open failed (%s): %s\n", diskpath, strerror(errno));
        return 1;
    }

    /* Every source must parse before sampling starts. */
    {
        uint64_t c[NCPU];
        uint64_t d[NDISK];
        uint32_t a;
        uint32_t b;

        status = read_cpu(c);

        if (status < 0) {
            (void)dprintf(STDERR_FILENO,
                          "kiosk-bootprof: /proc/stat cpu line "
                          "did not parse %d fields\n",
                          NCPU);
            return 1;
        }
        status = read_disk(d);
        if (status < 0) {
            (void)dprintf(STDERR_FILENO,
                          "kiosk-bootprof: %s did not parse %d "
                          "fields\n",
                          diskpath, NDISK);
            return 1;
        }
        status = read_load(&a, &b);
        if (status < 0) {
            (void)dprintf(STDERR_FILENO,
                          "kiosk-bootprof: /proc/loadavg field 4 "
                          "did not parse\n");
            return 1;
        }
    }

    (void)signal(SIGTERM, on_signal);
    (void)signal(SIGINT, on_signal);

    start = now_ns();
    stop_ns = (uint64_t)(duration_s * 1e9);
    grid = start;

    uint64_t next_modscan = 0;

    while (!stop_now && n_samples < MAX_SAMPLES) {
        struct sample* s = &samples[n_samples];

        s->up_ns = now_ns();
        /* Each source is read only while the ones before it parsed. */
        status = read_cpu(s->cpu);
        if (status >= 0)
            status = read_disk(s->disk);
        if (status >= 0)
            status = read_load(&s->nrun, &s->nproc);
        if (status < 0)
            break;
        n_samples++;

        /* /proc/modules is scanned at most once a second. */
        if (s->up_ns >= next_modscan) {
            scan_modules(s->up_ns);
            next_modscan = s->up_ns + 1000000000ULL;
        }

        if (s->up_ns >= stop_ns)
            break;

        grid += (uint64_t)interval_ms * 1000000ULL;
        now = now_ns();
        if (grid <= now) {
            /* A missed grid slot is counted and the grid resyncs. */
            n_late++;
            grid = now_ns() + (uint64_t)interval_ms * 1000000ULL;
        }
        target.tv_sec = (time_t)(grid / 1000000000ULL);
        target.tv_nsec = (long)(grid % 1000000000ULL);
        (void)clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &target, NULL);
    }

    flush_output();
    return 0;
}
