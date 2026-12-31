/** The mocks kiosk-drmgrab_test_exports.c redirects the tool's system calls to, and the scenario they answer from. */
#ifndef KIOSK_DRMGRAB_MOCK_H
#define KIOSK_DRMGRAB_MOCK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/types.h>

#include <xf86drmMode.h>

#ifdef __cplusplus
extern "C" {
#endif

/** The size of the mapped screen buffer. */
#define BUFFER_SIZE 64

/** What each mock answers, and what the mocks record. */
struct kiosk_drmgrab_mock {
    int32_t card;                    ///< What opening the card returns.
    drmModeRes* resources;           ///< What drmModeGetResources returns.
    drmModeCrtc* crtcs[4];           ///< What drmModeGetCrtc returns for crtc id 0..3.
    drmModeFB2* fb;                  ///< What drmModeGetFB2 returns.
    int32_t export_status;           ///< What drmPrimeHandleToFD returns; a failure sets errno to ENOENT.
    off_t end;                       ///< What lseek returns.
    bool map_fails;                  ///< mmap fails with ENOMEM.
    bool malloc_fails;               ///< malloc fails with ENOMEM.
    int32_t ioctl_status;            ///< What ioctl returns.
    bool short_write;                ///< fwrite writes one byte fewer than asked, with ENOSPC.
    int32_t flush_status;            ///< What fflush returns; a failure sets errno to EIO.
    bool dropped_master;             ///< drmDropMaster was called.
    uint32_t requested;              ///< The buffer id drmModeGetFB2 was asked for.
    char buffer_bytes[BUFFER_SIZE];  ///< The mapped screen buffer.
    char copy_bytes[BUFFER_SIZE];    ///< What malloc returns.
};

/** The scenario the mocks answer from. */
extern struct kiosk_drmgrab_mock drmgrab_mock;

/** Zero the scenario. */
void mock_reset(void);

/**
 * open: returns the scenario's card, with errno ENOENT.
 * @param path The path.
 * @param flags The flags.
 * @return The scenario's card.
 */
int32_t mock_open(const char* path, int32_t flags, ...);

/**
 * lseek: returns the scenario's end, with errno ESPIPE.
 * @param fd The descriptor.
 * @param offset The offset.
 * @param whence Where the offset counts from.
 * @return The scenario's end.
 */
off_t mock_lseek(int32_t fd, off_t offset, int32_t whence);

/**
 * mmap: returns the scenario's buffer, or MAP_FAILED with errno ENOMEM.
 * @param address The address asked for.
 * @param length The length.
 * @param protection The protection, which must be PROT_READ.
 * @param flags The flags, which must be MAP_SHARED.
 * @param fd The descriptor.
 * @param offset The offset.
 * @return The buffer, or MAP_FAILED.
 */
void* mock_mmap(void* address, size_t length, int32_t protection, int32_t flags, int32_t fd, off_t offset);

/**
 * malloc: returns the scenario's copy buffer, or NULL with errno ENOMEM.
 * @param size The size.
 * @return The copy buffer, or NULL.
 */
void* mock_malloc(size_t size);

/**
 * ioctl: returns the scenario's status for DMA_BUF_IOCTL_SYNC, and -1 for any other request, with errno EBUSY.
 * @param fd The descriptor.
 * @param request The request.
 * @return The status.
 */
int32_t mock_ioctl(int32_t fd, uint64_t request, ...);

/**
 * fwrite: writes what it is given, or one item fewer with errno ENOSPC.
 * @param data The items.
 * @param size The size of an item.
 * @param count How many items.
 * @param stream The stream.
 * @return How many items were written.
 */
size_t mock_fwrite(const void* data, size_t size, size_t count, FILE* stream);

/**
 * fflush: flushes the stream, then returns the scenario's status in place of its own when that is not 0.
 * @param stream The stream.
 * @return The status.
 */
int32_t mock_fflush(FILE* stream);

#ifdef __cplusplus
}
#endif

#endif
