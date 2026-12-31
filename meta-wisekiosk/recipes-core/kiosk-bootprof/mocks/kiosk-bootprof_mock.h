/** The mocks kiosk-bootprof_test_exports.c redirects the sampler's OS calls to, and the scenario they answer from. */
#ifndef KIOSK_BOOTPROF_MOCK_H
#define KIOSK_BOOTPROF_MOCK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#include <time.h>

#ifdef __cplusplus
extern "C" {
#endif

/** The fixed sources the sampler opens, in the order source_path holds them. */
enum source { SRC_STAT, SRC_LOAD, SRC_MODULES, SRC_BOOTID, SRC_DISK, SRC_COUNT };

/** What each mock answers, and how many times each was called. */
struct kiosk_bootprof_mock {
    const char* source_path[SRC_COUNT];  ///< The file opened in place of each source, or NULL: it does not exist.
    uint32_t lseek_calls;                ///< lseek calls made.
    uint32_t lseek_fail_at;              ///< The lseek call that fails with ESPIPE, or 0.
    uint32_t read_calls;                 ///< read calls made.
    uint32_t read_fail_at;               ///< The read call that fails with EIO, or 0.
    uint32_t write_calls;                ///< write calls made.
    uint32_t write_fail_at;              ///< The write call that fails with ENOSPC, or 0.
    uint64_t clock_now_ns;               ///< What clock_gettime reads next.
    uint64_t clock_step_ns;              ///< How far the clock moves at each read.
    uint32_t sleep_calls;                ///< clock_nanosleep calls made.
    uint32_t sleep_stop_at;              ///< The clock_nanosleep call that raises SIGTERM, or 0.
    ssize_t read_claims;                 ///< read returns this count in place of what it read, or 0.
    uint32_t snprintf_calls;             ///< snprintf calls made.
    uint32_t snprintf_fail_at;           ///< The snprintf call that returns -1, or 0.
    bool fsync_fails;                    ///< fsync fails with EIO.
    bool close_fails;                    ///< close closes, then fails with EIO.
};

/** The scenario the mocks answer from. */
extern struct kiosk_bootprof_mock bootprof_mock;

/** Zero the scenario. */
void mock_reset(void);

/**
 * open: a file created under /data/ fails with EACCES, another created file is created; a fixed source opens the
 * scenario's file for it, or fails with ENOENT, and any other path opens as it is.
 * @param path The path.
 * @param flags The flags.
 * @return The descriptor, or -1.
 */
int32_t mock_open(const char* path, int32_t flags, ...);

/**
 * lseek: seeks, unless this is the call the scenario fails.
 * @param fd The descriptor.
 * @param offset The offset.
 * @param whence Where the offset counts from.
 * @return The new offset, or -1.
 */
off_t mock_lseek(int32_t fd, off_t offset, int32_t whence);

/**
 * read: reads, unless this is the call the scenario fails; where the scenario names a count, it returns that count
 * in place of what it read, with nothing written past count.
 * @param fd The descriptor.
 * @param buf Receives the bytes.
 * @param count How many to read at most.
 * @return How many were read, or -1.
 */
ssize_t mock_read(int32_t fd, void* buf, size_t count);

/**
 * snprintf: formats, unless this is the call the scenario fails.
 * @param buf Receives the text.
 * @param size Its size.
 * @param format The format.
 * @return The length the text has, or -1.
 */
int32_t mock_snprintf(char* buf, size_t size, const char* format, ...) __attribute__((format(printf, 3, 4)));

/**
 * write: writes, unless this is the call the scenario fails.
 * @param fd The descriptor.
 * @param buf The bytes.
 * @param count How many.
 * @return How many were written, or -1.
 */
ssize_t mock_write(int32_t fd, const void* buf, size_t count);

/**
 * clock_gettime: reads the scenario's clock, then moves it on by its step.
 * @param clock The clock, which is not read.
 * @param ts Receives the time.
 * @return 0.
 */
int32_t mock_clock_gettime(clockid_t clock, struct timespec* ts);

/**
 * clock_nanosleep: returns at once, and raises SIGTERM at the call the scenario names.
 * @param clock The clock.
 * @param flags The flags.
 * @param request The time asked for.
 * @param remain Receives the time left.
 * @return 0.
 */
int32_t mock_clock_nanosleep(clockid_t clock, int32_t flags, const struct timespec* request, struct timespec* remain);

/**
 * fsync: syncs, or fails with EIO.
 * @param fd The descriptor.
 * @return 0, or -1.
 */
int32_t mock_fsync(int32_t fd);

/**
 * close: closes, then fails with EIO if the scenario says so.
 * @param fd The descriptor.
 * @return 0, or -1.
 */
int32_t mock_close(int32_t fd);

#ifdef __cplusplus
}
#endif

#endif
