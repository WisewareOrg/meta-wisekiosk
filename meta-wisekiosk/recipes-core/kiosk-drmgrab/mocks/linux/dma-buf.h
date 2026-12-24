/** Mock of the kernel's dma-buf header: the synchronization request kiosk-drmgrab sends. */
#ifndef MOCK_LINUX_DMA_BUF_H
#define MOCK_LINUX_DMA_BUF_H

#include <stdint.h>
#include <sys/ioctl.h>

/** The access a synchronization request brackets. */
struct dma_buf_sync {
    uint64_t flags;  ///< The bits of DMA_BUF_SYNC_START and DMA_BUF_SYNC_READ.
};

/** Reads bracket the access. */
#define DMA_BUF_SYNC_READ (1 << 0)
/** Begin the access. */
#define DMA_BUF_SYNC_START (0 << 2)
/** The ioctl group of dma-buf. */
#define DMA_BUF_BASE 'b'
/** The synchronization request. */
#define DMA_BUF_IOCTL_SYNC _IOW(DMA_BUF_BASE, 0, struct dma_buf_sync)

#endif
