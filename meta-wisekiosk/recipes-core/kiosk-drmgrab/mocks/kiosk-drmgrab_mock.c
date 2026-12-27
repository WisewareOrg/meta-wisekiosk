/* The mocks of kiosk-drmgrab_mock.h, and the libdrm calls xf86drm.h and xf86drmMode.h declare. Each answers from
 * drmgrab_mock, and each that makes a call fail sets errno as the real call would. No redirection reaches this file,
 * so a mock that calls the real function gets the real one. */
#include "kiosk-drmgrab_mock.h"

#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>

#include <linux/dma-buf.h>
#include <xf86drm.h>

struct kiosk_drmgrab_mock drmgrab_mock;

void mock_reset(void) {
    drmgrab_mock = (struct kiosk_drmgrab_mock){0};
}

int32_t mock_open(const char* path, int32_t flags, ...) {
    (void)path;
    (void)flags;
    errno = ENOENT;
    return drmgrab_mock.card;
}

off_t mock_lseek(int32_t fd, off_t offset, int32_t whence) {
    (void)fd;
    (void)offset;
    (void)whence;
    errno = ESPIPE;
    return drmgrab_mock.end;
}

void* mock_mmap(void* address, size_t length, int32_t protection, int32_t flags, int32_t fd, off_t offset) {
    (void)address;
    (void)fd;
    (void)offset;
    assert(protection == PROT_READ);
    assert(flags == MAP_SHARED);
    if (drmgrab_mock.map_fails || length > BUFFER_SIZE) {
        errno = ENOMEM;
        return MAP_FAILED;
    }
    return drmgrab_mock.buffer_bytes;
}

void* mock_malloc(size_t size) {
    if (drmgrab_mock.malloc_fails || size > sizeof drmgrab_mock.copy_bytes) {
        errno = ENOMEM;
        return NULL;
    }
    return drmgrab_mock.copy_bytes;
}

int32_t mock_ioctl(int32_t fd, uint64_t request, ...) {
    (void)fd;
    errno = EBUSY;
    return request == DMA_BUF_IOCTL_SYNC ? drmgrab_mock.ioctl_status : -1;
}

size_t mock_fwrite(const void* data, size_t size, size_t count, FILE* stream) {
    if (drmgrab_mock.short_write && count > 0) {
        const size_t written = fwrite(data, size, count - 1, stream);

        errno = ENOSPC;
        return written;
    }
    return fwrite(data, size, count, stream);
}

int32_t mock_fflush(FILE* stream) {
    const int32_t status = fflush(stream);

    if (drmgrab_mock.flush_status != 0) {
        errno = EIO;
        return drmgrab_mock.flush_status;
    }
    return status;
}

int32_t drmDropMaster(int32_t fd) {
    (void)fd;
    drmgrab_mock.dropped_master = true;
    return 0;
}

int32_t drmPrimeHandleToFD(int32_t fd, uint32_t handle, uint32_t flags, int32_t* prime_fd) {
    (void)fd;
    (void)handle;
    (void)flags;
    if (prime_fd == NULL)
        return -1;
    *prime_fd = 7;
    errno = ENOENT;
    return drmgrab_mock.export_status;
}

drmModeRes* drmModeGetResources(int32_t fd) {
    (void)fd;
    errno = EACCES;
    return drmgrab_mock.resources;
}

drmModeCrtc* drmModeGetCrtc(int32_t fd, uint32_t crtcId) {
    (void)fd;
    if (crtcId >= sizeof drmgrab_mock.crtcs / sizeof drmgrab_mock.crtcs[0])
        return NULL;
    return drmgrab_mock.crtcs[crtcId];
}

drmModeFB2* drmModeGetFB2(int32_t fd, uint32_t bufferId) {
    (void)fd;
    drmgrab_mock.requested = bufferId;
    errno = EINVAL;
    return drmgrab_mock.fb;
}
