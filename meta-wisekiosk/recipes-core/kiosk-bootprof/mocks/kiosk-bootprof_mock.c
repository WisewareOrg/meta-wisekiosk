/* The mocks of kiosk-bootprof_mock.h. Each answers from bootprof_mock, and each that makes a call fail sets errno as
 * the real call would. No redirection reaches this file, so a mock that calls the real function gets the real one. */
#define _GNU_SOURCE
#include "kiosk-bootprof_mock.h"

#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

struct kiosk_bootprof_mock bootprof_mock;

static uint32_t bump(uint32_t count) {
    return count < UINT32_MAX ? count + 1U : count;
}

static uint64_t add_saturating(uint64_t a, uint64_t b) {
    return b > UINT64_MAX - a ? UINT64_MAX : a + b;
}

void mock_reset(void) {
    bootprof_mock = (struct kiosk_bootprof_mock){0};
}

/* The scenario's file for a fixed source's path, the path itself for any other. */
static const char* chosen_path(const char* path) {
    static const char* const fixed[] = {"/proc/stat", "/proc/loadavg", "/proc/modules",
                                        "/proc/sys/kernel/random/boot_id"};
    const char* chosen = path;

    assert(path != NULL);
    for (uint32_t i = 0; i < 4; i++) {
        if (strcmp(path, fixed[i]) == 0)
            chosen = bootprof_mock.source_path[i];
    }
    if (strncmp(path, "/sys/block/", 11) == 0)
        chosen = bootprof_mock.source_path[SRC_DISK];
    return chosen;
}

int32_t mock_open(const char* path, int32_t flags, ...) {
    const char* chosen;

    assert(path != NULL);
    if ((flags & O_CREAT) != 0) {
        va_list args;

        va_start(args, flags);
        const mode_t mode = (mode_t)va_arg(args, int32_t);
        va_end(args);
        if (strncmp(path, "/data/", 6) == 0) {
            errno = EACCES;
            return -1;
        }
        return open(path, flags, mode);
    }
    chosen = chosen_path(path);
    if (chosen == NULL) {
        errno = ENOENT;
        return -1;
    }
    return open(chosen, flags);
}

off_t mock_lseek(int32_t fd, off_t offset, int32_t whence) {
    bootprof_mock.lseek_calls = bump(bootprof_mock.lseek_calls);
    if (bootprof_mock.lseek_calls == bootprof_mock.lseek_fail_at) {
        errno = ESPIPE;
        return (off_t)-1;
    }
    return lseek(fd, offset, whence);
}

ssize_t mock_read(int32_t fd, void* buf, size_t count) {
    bootprof_mock.read_calls = bump(bootprof_mock.read_calls);
    if (bootprof_mock.read_calls == bootprof_mock.read_fail_at) {
        errno = EIO;
        return -1;
    }
    const ssize_t got = read(fd, buf, count);

    if (bootprof_mock.read_claims != 0 && got >= 0)
        return bootprof_mock.read_claims;
    return got;
}

int32_t mock_snprintf(char* buf, size_t size, const char* format, ...) {
    va_list args;

    bootprof_mock.snprintf_calls = bump(bootprof_mock.snprintf_calls);
    if (bootprof_mock.snprintf_calls == bootprof_mock.snprintf_fail_at)
        return -1;
    va_start(args, format);
    const int32_t length = vsnprintf(buf, size, format, args);
    va_end(args);
    return length;
}

ssize_t mock_write(int32_t fd, const void* buf, size_t count) {
    bootprof_mock.write_calls = bump(bootprof_mock.write_calls);
    if (bootprof_mock.write_calls == bootprof_mock.write_fail_at) {
        errno = ENOSPC;
        return -1;
    }
    return write(fd, buf, count);
}

int32_t mock_clock_gettime(clockid_t clock, struct timespec* ts) {
    (void)clock;
    assert(ts != NULL);
    ts->tv_sec = (time_t)(bootprof_mock.clock_now_ns / 1000000000ULL);
    ts->tv_nsec = (long)(bootprof_mock.clock_now_ns % 1000000000ULL);
    bootprof_mock.clock_now_ns = add_saturating(bootprof_mock.clock_now_ns, bootprof_mock.clock_step_ns);
    return 0;
}

int32_t mock_fsync(int32_t fd) {
    if (bootprof_mock.fsync_fails) {
        errno = EIO;
        return -1;
    }
    return fsync(fd);
}

int32_t mock_close(int32_t fd) {
    const int32_t closed = close(fd);

    if (bootprof_mock.close_fails) {
        errno = EIO;
        return -1;
    }
    return closed;
}

/* The stop is a real SIGTERM, so it goes through the handler the sampler installs. */
int32_t mock_clock_nanosleep(clockid_t clock, int32_t flags, const struct timespec* request, struct timespec* remain) {
    (void)clock;
    (void)flags;
    (void)request;
    (void)remain;
    bootprof_mock.sleep_calls = bump(bootprof_mock.sleep_calls);
    if (bootprof_mock.sleep_calls == bootprof_mock.sleep_stop_at) {
        const int32_t raised = raise(SIGTERM);

        assert(raised == 0);
    }
    return 0;
}
