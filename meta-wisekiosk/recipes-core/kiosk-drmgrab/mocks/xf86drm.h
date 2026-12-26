/** Mock of libdrm's device header: the calls kiosk-drmgrab makes. kiosk-drmgrab_mock.c defines them. */
#ifndef MOCK_XF86DRM_H
#define MOCK_XF86DRM_H

#include <fcntl.h>
#include <stdint.h>

/** Close the exported file descriptor on exec. */
#define DRM_CLOEXEC O_CLOEXEC

/**
 * Give up the master role of a card.
 * @param fd The card's descriptor.
 * @return 0, or a negative error.
 */
int32_t drmDropMaster(int32_t fd);

/**
 * Export a buffer handle as a file descriptor.
 * @param fd The card's descriptor.
 * @param handle The buffer's handle.
 * @param flags Flags of the descriptor.
 * @param prime_fd Receives the descriptor.
 * @return 0, or a negative error.
 */
int32_t drmPrimeHandleToFD(int32_t fd, uint32_t handle, uint32_t flags, int32_t* prime_fd);

#endif
