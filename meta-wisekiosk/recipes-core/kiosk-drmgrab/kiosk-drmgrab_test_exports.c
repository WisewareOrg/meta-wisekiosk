/* The unit kiosk-drmgrab_test.cpp tests: files/kiosk-drmgrab.c, the file the recipe compiles, included whole, with
 * its system calls redirected by the macros before the include to the mocks of mocks/kiosk-drmgrab_mock.c, and main
 * renamed kiosk_drmgrab_main, which kiosk-drmgrab_test_exports.h declares. libdrm is a mock (mocks/); the kernel's
 * dma-buf header is the compiler's own. The headers the file includes come first, so the macros rename only the
 * file's own calls.
 */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <linux/dma-buf.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include "kiosk-drmgrab_mock.h"
#include "kiosk-drmgrab_test_exports.h"

#define open mock_open
#define lseek mock_lseek
#define mmap mock_mmap
#define malloc mock_malloc
#define ioctl mock_ioctl
#define fwrite mock_fwrite
#define fflush mock_fflush
#define main(parameters) kiosk_drmgrab_main(parameters)
#include "files/kiosk-drmgrab.c"
