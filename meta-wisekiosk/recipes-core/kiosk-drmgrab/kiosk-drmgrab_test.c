/* Unit tests for files/kiosk-drmgrab.c, the file the recipe compiles, included whole.
 *
 * libdrm and the kernel's dma-buf header are mocks (mocks/), and the system calls the tool makes are redirected by
 * the macros before the include to the mocks of mocks/kiosk-drmgrab_mock.c, which answer from drmgrab_mock, so every
 * error path runs. Each case runs in a child (testing/case.h), which judges how the tool ended and what it wrote.
 * A name redirected by an object-like macro reaches its mock from test code too; where the real call is wanted, the
 * redirection becomes function-like and the call is written (name)(...).
 */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <linux/dma-buf.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include "case.h"
#include "kiosk-drmgrab_mock.h"

#define open mock_open
#define lseek mock_lseek
#define mmap mock_mmap
#define malloc mock_malloc
#define ioctl mock_ioctl
#define fwrite mock_fwrite
#define fflush mock_fflush
#define main(parameters) kiosk_drmgrab_main(parameters)
#include "files/kiosk-drmgrab.c"

#define PLANE_OFFSET 16
/* The header line the good scenario's framebuffer gives. */
#define HEADER "800 480 3200 XR24 72057594037927935\n"
/* The good scenario's buffer from PLANE_OFFSET, less its last byte. */
#define IMAGE_LESS_LAST "qrstuvwxyzabcdefghijklmnopqrstuvwxyzabcdefghijk"

/* Each way the tool fails. */
enum fault {
    FAULT_OPEN,
    FAULT_RESOURCES,
    FAULT_NO_CRTCS,
    FAULT_CRTC_MISSING,
    FAULT_CRTC_IDLE,
    FAULT_CRTC_DARK,
    FAULT_FRAMEBUFFER,
    FAULT_HANDLE,
    FAULT_EXPORT,
    FAULT_LSEEK,
    FAULT_BEFORE_PLANE,
    FAULT_MMAP,
    FAULT_MALLOC,
    FAULT_IOCTL,
    FAULT_SHORT_WRITE,
    FAULT_FLUSH
};

/* A fault, and what the tool writes before it exits 1. */
struct failure {
    const char* name;
    enum fault fault;
    const char* out;
    const char* err;
};

static const struct failure failures[] = {
    {"open", FAULT_OPEN, NULL, "kiosk-drmgrab: /dev/dri/card0: No such file or directory\n"},
    {"no resources", FAULT_RESOURCES, NULL, "kiosk-drmgrab: no display resources: Permission denied\n"},
    {"no CRTCs", FAULT_NO_CRTCS, NULL, "kiosk-drmgrab: the panel is driven at no mode, or shows no buffer\n"},
    {"CRTC missing", FAULT_CRTC_MISSING, NULL, "kiosk-drmgrab: the panel is driven at no mode, or shows no buffer\n"},
    {"CRTC idle", FAULT_CRTC_IDLE, NULL, "kiosk-drmgrab: the panel is driven at no mode, or shows no buffer\n"},
    {"CRTC dark", FAULT_CRTC_DARK, NULL, "kiosk-drmgrab: the panel is driven at no mode, or shows no buffer\n"},
    {"no framebuffer", FAULT_FRAMEBUFFER, NULL, "kiosk-drmgrab: describe the buffer: Invalid argument\n"},
    {"no handle", FAULT_HANDLE, NULL, "kiosk-drmgrab: the driver gives this user no handle to the buffer\n"},
    {"export", FAULT_EXPORT, NULL, "kiosk-drmgrab: export the buffer: No such file or directory\n"},
    {"lseek", FAULT_LSEEK, NULL, "kiosk-drmgrab: size the buffer: Illegal seek\n"},
    {"ends before its plane", FAULT_BEFORE_PLANE, NULL, "kiosk-drmgrab: the buffer ends before its first plane\n"},
    {"mmap", FAULT_MMAP, NULL, "kiosk-drmgrab: map the buffer: Cannot allocate memory\n"},
    {"malloc", FAULT_MALLOC, NULL, "kiosk-drmgrab: map the buffer: Cannot allocate memory\n"},
    {"ioctl", FAULT_IOCTL, NULL, "kiosk-drmgrab: wait for the buffer: Device or resource busy\n"},
    {"short write", FAULT_SHORT_WRITE, HEADER IMAGE_LESS_LAST,
     "kiosk-drmgrab: write the buffer: No space left on device\n"},
    {"flush", FAULT_FLUSH, HEADER IMAGE_LESS_LAST "l", "kiosk-drmgrab: write the buffer: Input/output error\n"},
};

#define FAILURE_ROWS (sizeof failures / sizeof failures[0])

static drmModeRes resources;
static drmModeCrtc dark = {.buffer_id = 0, .mode_valid = 1};
static drmModeCrtc idle = {.buffer_id = 5, .mode_valid = 0};
static drmModeFB2 framebuffer;

/* The good scenario: the third CRTC is lit and shows buffer 9, an 800x480 XR24 frame whose plane starts at
 * PLANE_OFFSET in a buffer of BUFFER_SIZE bytes. */
static void reset(void) {
    static uint32_t crtc_ids[4] = {0, 1, 2, 3};
    static drmModeCrtc lit = {.buffer_id = 9, .mode_valid = 1};

    mock_reset();
    for (size_t i = 0; i < BUFFER_SIZE; i++)
        drmgrab_mock.buffer_bytes[i] = (char)('a' + i % 26);
    resources.count_crtcs = 3;
    resources.crtcs = crtc_ids;
    framebuffer = (drmModeFB2){.width = 800,
                               .height = 480,
                               .pixel_format = 0x34325258,
                               .modifier = 72057594037927935ULL,
                               .handles = {11, 0, 0, 0},
                               .pitches = {3200, 0, 0, 0},
                               .offsets = {PLANE_OFFSET, 0, 0, 0}};
    drmgrab_mock.card = 5;
    drmgrab_mock.resources = &resources;
    drmgrab_mock.crtcs[0] = &idle;
    drmgrab_mock.crtcs[1] = &dark;
    drmgrab_mock.crtcs[2] = &lit;
    drmgrab_mock.fb = &framebuffer;
    drmgrab_mock.end = BUFFER_SIZE;
    assert(resources.count_crtcs == 3 && framebuffer.handles[0] != 0);
}

static void apply_fault(size_t row) {
    assert(row < FAILURE_ROWS);
    switch (failures[row].fault) {
        case FAULT_OPEN:
            drmgrab_mock.card = -1;
            break;
        case FAULT_RESOURCES:
            drmgrab_mock.resources = NULL;
            break;
        case FAULT_NO_CRTCS:
            resources.count_crtcs = 0;
            break;
        case FAULT_CRTC_MISSING:
            drmgrab_mock.crtcs[2] = NULL;
            break;
        case FAULT_CRTC_IDLE:
            drmgrab_mock.crtcs[2] = &idle;
            break;
        case FAULT_CRTC_DARK:
            drmgrab_mock.crtcs[2] = &dark;
            break;
        case FAULT_FRAMEBUFFER:
            drmgrab_mock.fb = NULL;
            break;
        case FAULT_HANDLE:
            framebuffer.handles[0] = 0;
            break;
        case FAULT_EXPORT:
            drmgrab_mock.export_status = -1;
            break;
        case FAULT_LSEEK:
            drmgrab_mock.end = -1;
            break;
        case FAULT_BEFORE_PLANE:
            drmgrab_mock.end = PLANE_OFFSET - 1;
            break;
        case FAULT_MMAP:
            drmgrab_mock.map_fails = true;
            break;
        case FAULT_MALLOC:
            drmgrab_mock.malloc_fails = true;
            break;
        case FAULT_IOCTL:
            drmgrab_mock.ioctl_status = -1;
            break;
        case FAULT_SHORT_WRITE:
            drmgrab_mock.short_write = true;
            break;
        case FAULT_FLUSH:
            drmgrab_mock.flush_status = -1;
            break;
    }
}

static void test_success(size_t row) {
    int32_t status;

    (void)row;
    reset();

    status = kiosk_drmgrab_main();

    CHECK(status == 0);
    CHECK(drmgrab_mock.dropped_master);
    CHECK(drmgrab_mock.requested == 9);
}

/* The tool exits in every row, so the call never returns here. */
static void test_failure(size_t row) {
    reset();
    apply_fault(row);

    (void)kiosk_drmgrab_main();
}

int32_t(main)(void) {
    const struct case_expected writes_the_frame = {.exits = false, .status = 0, .out = HEADER IMAGE_LESS_LAST "l"};

    case_setup("kiosk-drmgrab");
    case_assert("success", test_success, 0, writes_the_frame);
    for (size_t row = 0; row < FAILURE_ROWS; row++) {
        const struct case_expected exits_1 = {
            .exits = true, .status = 1, .out = failures[row].out, .err = failures[row].err};

        assert(failures[row].name != NULL && failures[row].err != NULL);
        case_assert(failures[row].name, test_failure, row, exits_1);
    }
    return case_finish();
}
