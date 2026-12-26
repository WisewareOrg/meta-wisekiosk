/* Unit tests for files/kiosk-drmgrab.c, the file the recipe compiles, included whole at the end of this file.
 *
 * libdrm and the kernel's dma-buf header are mocks (mocks/), and the system calls the tool makes are replaced by mocks
 * through macros defined before the include: each returns what the test scenario says, so every error path runs.
 * exit returns to the test, and stdout and stderr are captured in files, so a test reads what the tool wrote.
 * The tests come before the include, so the macros never reach them.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <inttypes.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <linux/dma-buf.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#define BUFFER_SIZE 64
#define PLANE_OFFSET 16
#define PATH_SIZE 160

struct scenario_state {
    int32_t card;           /* what opening the card returns */
    drmModeRes* resources;  /* what drmModeGetResources returns */
    drmModeCrtc* crtcs[4];  /* what drmModeGetCrtc returns for crtc id 0..3 */
    drmModeFB2* fb;         /* what drmModeGetFB2 returns */
    int32_t export_status;  /* what drmPrimeHandleToFD returns */
    off_t end;              /* what lseek returns */
    int32_t map_fails;      /* mmap fails */
    int32_t malloc_fails;   /* malloc fails */
    int32_t ioctl_status;   /* what ioctl returns */
    int32_t short_write;    /* fwrite writes one byte fewer than asked */
    int32_t flush_status;   /* what fflush returns */
    int32_t dropped_master; /* drmDropMaster was called */
    uint32_t requested;     /* the buffer id drmModeGetFB2 was asked for */
};

static struct scenario_state scenario;

static char buffer_bytes[BUFFER_SIZE];
static char copy_bytes[BUFFER_SIZE];
static jmp_buf exit_point;
static int32_t exit_status;

static int32_t mock_open(const char* path, int32_t flags, ...) {
    (void)path;
    (void)flags;
    errno = ENOENT;
    return scenario.card;
}

static off_t mock_lseek(int32_t fd, off_t offset, int32_t whence) {
    (void)fd;
    (void)offset;
    (void)whence;
    errno = ESPIPE;
    return scenario.end;
}

static void* mock_mmap(void* address, size_t length, int32_t protection, int32_t flags, int32_t fd, off_t offset) {
    (void)address;
    (void)fd;
    (void)offset;
    assert(protection == PROT_READ);
    assert(flags == MAP_SHARED);
    if (scenario.map_fails || length > BUFFER_SIZE) {
        errno = ENOMEM;
        return MAP_FAILED;
    }
    return buffer_bytes;
}

static void* mock_malloc(size_t size) {
    if (scenario.malloc_fails || size > sizeof copy_bytes)
        return NULL;
    return copy_bytes;
}

static int32_t mock_ioctl(int32_t fd, uint64_t request, ...) {
    (void)fd;
    errno = EBUSY;
    return request == DMA_BUF_IOCTL_SYNC ? scenario.ioctl_status : -1;
}

static size_t mock_fwrite(const void* data, size_t size, size_t count, FILE* stream) {
    if (scenario.short_write && count > 0)
        return fwrite(data, size, count - 1, stream);
    return fwrite(data, size, count, stream);
}

static int32_t mock_fflush(FILE* stream) {
    int status = fflush(stream);

    return scenario.flush_status ? scenario.flush_status : status;
}

static void mock_exit(int32_t status) __attribute__((noreturn));

static void mock_exit(int32_t status) {
    exit_status = status;
    longjmp(exit_point, 1);
}

int32_t drmDropMaster(int32_t fd) {
    (void)fd;
    scenario.dropped_master = 1;
    return 0;
}

int32_t drmPrimeHandleToFD(int32_t fd, uint32_t handle, uint32_t flags, int32_t* prime_fd) {
    (void)fd;
    (void)handle;
    (void)flags;
    if (prime_fd == NULL)
        return -1;
    *prime_fd = 7;
    return scenario.export_status;
}

drmModeRes* drmModeGetResources(int32_t fd) {
    (void)fd;
    errno = EACCES;
    return scenario.resources;
}

drmModeCrtc* drmModeGetCrtc(int32_t fd, uint32_t crtcId) {
    (void)fd;
    if (crtcId >= sizeof scenario.crtcs / sizeof scenario.crtcs[0])
        return NULL;
    return scenario.crtcs[crtcId];
}

drmModeFB2* drmModeGetFB2(int32_t fd, uint32_t bufferId) {
    (void)fd;
    scenario.requested = bufferId;
    errno = EINVAL;
    return scenario.fb;
}

int32_t kiosk_drmgrab_main(void);

static int32_t failures;

static void check(bool holds, const char* file, int32_t line, const char* condition) {
    if (!holds) {
        failures++;
        if (fprintf(stderr, "%s:%d: check failed: %s\n", file, line, condition) < 0)
            exit(2);
    }
}

#define CHECK(condition) check((condition), __FILE__, __LINE__, #condition)

static void require(bool holds, const char* what) {
    if (!holds) {
        perror(what);
        exit(2);
    }
}

static char out_path[PATH_SIZE];
static char err_path[PATH_SIZE];
static drmModeRes resources;
static drmModeCrtc dark = {.buffer_id = 0, .mode_valid = 1};
static drmModeCrtc idle = {.buffer_id = 5, .mode_valid = 0};
static drmModeFB2 framebuffer;

static void reset(void) {
    static uint32_t crtc_ids[4] = {0, 1, 2, 3};
    static drmModeCrtc lit = {.buffer_id = 9, .mode_valid = 1};

    scenario = (struct scenario_state){0};
    for (size_t i = 0; i < BUFFER_SIZE; i++) {
        buffer_bytes[i] = (char)('a' + i % 26);
        copy_bytes[i] = 0;
    }
    resources.count_crtcs = 3;
    resources.crtcs = crtc_ids;
    framebuffer = (drmModeFB2){.width = 800,
                               .height = 480,
                               .pixel_format = 0x34325258,
                               .modifier = 72057594037927935ULL,
                               .handles = {11, 0, 0, 0},
                               .pitches = {3200, 0, 0, 0},
                               .offsets = {PLANE_OFFSET, 0, 0, 0}};
    scenario.card = 5;
    scenario.resources = &resources;
    scenario.crtcs[0] = &idle;
    scenario.crtcs[1] = &dark;
    scenario.crtcs[2] = &lit;
    scenario.fb = &framebuffer;
    scenario.end = BUFFER_SIZE;
    assert(scenario.fb->handles[0] != 0);
}

/* The tool's stdout and stderr, as it wrote them, and its exit status. */
static struct {
    char out[512];
    size_t out_size;
    char err[512];
    size_t err_size;
    int32_t status;
    int32_t exited;
} result;

static size_t slurp(const char* path, char* out, size_t cap) {
    FILE* file;
    size_t length = 0;
    int32_t closed;

    if (cap == 0)
        return 0;
    file = fopen(path, "r");
    if (file) {
        length = fread(out, 1, cap - 1, file);
        closed = fclose(file);
        require(closed == 0, "fclose");
    }
    out[length] = '\0';
    return length;
}

static void run(void) {
    int saved_out;
    int saved_err;
    int out_fd;
    int err_fd;

    require(fflush(stdout) == 0, "fflush");
    saved_out = dup(1);
    saved_err = dup(2);
    out_fd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    err_fd = open(err_path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    require(saved_out >= 0 && saved_err >= 0 && out_fd >= 0 && err_fd >= 0, "open");
    require(dup2(out_fd, 1) == 1, "dup2");
    require(dup2(err_fd, 2) == 2, "dup2");
    require(close(out_fd) == 0, "close");
    require(close(err_fd) == 0, "close");
    result.exited = 0;
    result.status = 0;
    if (setjmp(exit_point) == 0) {
        result.status = kiosk_drmgrab_main();
    } else {
        result.exited = 1;
        result.status = exit_status;
    }
    require(fflush(stdout) == 0, "fflush");
    require(dup2(saved_out, 1) == 1, "dup2");
    require(dup2(saved_err, 2) == 2, "dup2");
    require(close(saved_out) == 0, "close");
    require(close(saved_err) == 0, "close");
    result.out_size = slurp(out_path, result.out, sizeof result.out);
    result.err_size = slurp(err_path, result.err, sizeof result.err);
    assert(result.out_size < sizeof result.out && result.err_size < sizeof result.err);
}

static void expect_failure(const char* message) {
    CHECK(result.exited && result.status == 1);
    CHECK(result.out_size == 0);
    CHECK(strstr(result.err, message) != NULL);
}

static void test_success(void) {
    char expected[512];
    int header;

    reset();
    run();
    header = snprintf(expected, sizeof expected, "800 480 3200 XR24 72057594037927935\n");
    assert(header > 0 && (size_t)header < sizeof expected);
    CHECK(!result.exited && result.status == 0);
    CHECK(scenario.dropped_master && scenario.requested == 9);
    CHECK(result.out_size == (size_t)header + BUFFER_SIZE - PLANE_OFFSET);
    CHECK(memcmp(result.out, expected, (size_t)header) == 0);
    CHECK(memcmp(result.out + header, buffer_bytes + PLANE_OFFSET, BUFFER_SIZE - PLANE_OFFSET) == 0);
    CHECK(result.err_size == 0);
}

static void test_scanout_errors(void) {
    reset();
    assert(resources.count_crtcs == 3);
    scenario.card = -1;
    run();
    expect_failure("kiosk-drmgrab: /dev/dri/card0: No such file or directory");

    reset();
    scenario.resources = NULL;
    run();
    expect_failure("kiosk-drmgrab: no display resources: Permission denied");

    reset();
    resources.count_crtcs = 0;
    run();
    expect_failure("kiosk-drmgrab: the panel is driven at no mode, or shows no buffer");

    reset();
    scenario.crtcs[2] = NULL;
    run();
    expect_failure("shows no buffer");

    reset();
    scenario.crtcs[2] = &idle;
    run();
    expect_failure("shows no buffer");

    reset();
    scenario.crtcs[2] = &dark;
    run();
    expect_failure("shows no buffer");
}

static void test_buffer_errors(void) {
    reset();
    assert(framebuffer.handles[0] != 0);
    scenario.fb = NULL;
    run();
    expect_failure("kiosk-drmgrab: describe the buffer: Invalid argument");

    reset();
    framebuffer.handles[0] = 0;
    run();
    expect_failure("kiosk-drmgrab: the driver gives this user no handle to the buffer");

    reset();
    scenario.export_status = -1;
    run();
    expect_failure("kiosk-drmgrab: export the buffer:");

    reset();
    scenario.end = -1;
    run();
    expect_failure("kiosk-drmgrab: size the buffer: Illegal seek");

    reset();
    scenario.end = PLANE_OFFSET - 1;
    run();
    expect_failure("kiosk-drmgrab: the buffer ends before its first plane");

    reset();
    scenario.map_fails = 1;
    run();
    expect_failure("kiosk-drmgrab: map the buffer: Cannot allocate memory");

    reset();
    scenario.malloc_fails = 1;
    run();
    expect_failure("kiosk-drmgrab: map the buffer:");

    reset();
    scenario.ioctl_status = -1;
    run();
    expect_failure("kiosk-drmgrab: wait for the buffer: Device or resource busy");

    reset();
    scenario.short_write = 1;
    run();
    CHECK(result.exited && result.status == 1);
    CHECK(strstr(result.err, "kiosk-drmgrab: write the buffer:") != NULL);

    reset();
    scenario.flush_status = -1;
    run();
    CHECK(result.exited && result.status == 1);
    CHECK(strstr(result.err, "kiosk-drmgrab: write the buffer:") != NULL);
}

static int32_t remove_entry(const char* path, const struct stat* info, int32_t type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

int32_t main(void) {
    const char* tmp = getenv("TMPDIR");
    char dir[128];
    char* made;
    int written;

    assert(failures == 0);
    written = snprintf(dir, sizeof dir, "%s/kiosk-drmgrab-test-XXXXXX", tmp ? tmp : "/tmp");
    require(written > 0 && (size_t)written < sizeof dir, "snprintf");
    made = mkdtemp(dir);
    if (made == NULL) {
        perror("mkdtemp");
        return 2;
    }
    written = snprintf(out_path, sizeof out_path, "%s/stdout", dir);
    require(written > 0 && (size_t)written < sizeof out_path, "snprintf");
    written = snprintf(err_path, sizeof err_path, "%s/stderr", dir);
    require(written > 0 && (size_t)written < sizeof err_path, "snprintf");
    test_success();
    test_scanout_errors();
    test_buffer_errors();
    require(nftw(dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS) == 0, "nftw");
    if (failures) {
        written = fprintf(stderr, "%d checks failed\n", failures);
        require(written > 0, "fprintf");
    }
    return failures ? 1 : 0;
}

#define open mock_open
#define lseek mock_lseek
#define mmap mock_mmap
#define malloc mock_malloc
#define ioctl mock_ioctl
#define fwrite mock_fwrite
#define fflush mock_fflush
#define exit mock_exit
#define main kiosk_drmgrab_main
#include "files/kiosk-drmgrab.c"
