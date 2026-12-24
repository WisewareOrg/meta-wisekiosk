/* Unit tests for files/kiosk-drmgrab.c, the file the recipe compiles, included whole.
 *
 * libdrm and the kernel's dma-buf header are mocks (mocks/), and the system calls the tool makes are replaced by mocks
 * through macros defined before the include: each returns what the test scenario says, so every error path runs.
 * exit returns to the test, and stdout and stderr are captured in files, so a test reads what the tool wrote.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <inttypes.h>
#include <setjmp.h>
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

static struct {
    int card;                /* what opening the card returns */
    drmModeRes* resources;   /* what drmModeGetResources returns */
    drmModeCrtc* crtcs[4];   /* what drmModeGetCrtc returns for crtc id 0..3 */
    drmModeFB2* fb;          /* what drmModeGetFB2 returns */
    int export_status;       /* what drmPrimeHandleToFD returns */
    off_t end;               /* what lseek returns */
    int map_fails;           /* mmap fails */
    int malloc_fails;        /* malloc fails */
    int ioctl_status;        /* what ioctl returns */
    int short_write;         /* fwrite writes one byte fewer than asked */
    int flush_status;        /* what fflush returns */
    int dropped_master;      /* drmDropMaster was called */
    unsigned long requested; /* the buffer id drmModeGetFB2 was asked for */
} scenario;

static char buffer_bytes[BUFFER_SIZE];
static uint32_t crtc_ids[4] = {0, 1, 2, 3};
static jmp_buf exit_point;
static int exit_status;

static int mock_open(const char* path, int flags, ...) {
    (void)path;
    (void)flags;
    errno = ENOENT;
    return scenario.card;
}

static off_t mock_lseek(int fd, off_t offset, int whence) {
    (void)fd;
    (void)offset;
    (void)whence;
    errno = ESPIPE;
    return scenario.end;
}

static void* mock_mmap(void* address, size_t length, int protection, int flags, int fd, off_t offset) {
    (void)address;
    (void)protection;
    (void)flags;
    (void)fd;
    (void)offset;
    if (scenario.map_fails || length > BUFFER_SIZE) {
        errno = ENOMEM;
        return MAP_FAILED;
    }
    return buffer_bytes;
}

static void* mock_malloc(size_t size) {
    if (scenario.malloc_fails)
        return NULL;
    return malloc(size);
}

static int mock_ioctl(int fd, unsigned long request, ...) {
    (void)fd;
    errno = EBUSY;
    return request == DMA_BUF_IOCTL_SYNC ? scenario.ioctl_status : -1;
}

static size_t mock_fwrite(const void* data, size_t size, size_t count, FILE* stream) {
    return fwrite(data, size, count - (size_t)scenario.short_write, stream);
}

static int mock_fflush(FILE* stream) {
    int status = fflush(stream);

    return scenario.flush_status ? scenario.flush_status : status;
}

static void mock_exit(int status) __attribute__((noreturn));

static void mock_exit(int status) {
    exit_status = status;
    longjmp(exit_point, 1);
}

int drmDropMaster(int fd) {
    (void)fd;
    scenario.dropped_master = 1;
    return 0;
}

int drmPrimeHandleToFD(int fd, uint32_t handle, uint32_t flags, int* prime_fd) {
    (void)fd;
    (void)handle;
    (void)flags;
    *prime_fd = 7;
    return scenario.export_status;
}

drmModeRes* drmModeGetResources(int fd) {
    (void)fd;
    errno = EACCES;
    return scenario.resources;
}

drmModeCrtc* drmModeGetCrtc(int fd, uint32_t crtcId) {
    (void)fd;
    return scenario.crtcs[crtcId];
}

drmModeFB2* drmModeGetFB2(int fd, uint32_t bufferId) {
    (void)fd;
    scenario.requested = bufferId;
    errno = EINVAL;
    return scenario.fb;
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
#undef main
#undef exit
#undef fflush
#undef fwrite
#undef ioctl
#undef malloc
#undef mmap
#undef lseek
#undef open

static int failures;

#define CHECK(condition)                                                                  \
    do {                                                                                  \
        if (!(condition)) {                                                               \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            failures++;                                                                   \
        }                                                                                 \
    } while (0)

static char dir[128];
static drmModeRes resources;
static drmModeCrtc lit = {.buffer_id = 9, .mode_valid = 1};
static drmModeCrtc dark = {.buffer_id = 0, .mode_valid = 1};
static drmModeCrtc idle = {.buffer_id = 5, .mode_valid = 0};
static drmModeFB2 framebuffer;

static char* path_of(const char* name) {
    static char paths[4][512];
    static int next;
    char* path = paths[next++ % 4];

    snprintf(path, 512, "%s/%.200s", dir, name);
    return path;
}

static void reset(void) {
    memset(&scenario, 0, sizeof scenario);
    for (int i = 0; i < BUFFER_SIZE; i++)
        buffer_bytes[i] = (char)('a' + i % 26);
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
}

/* The tool's stdout and stderr, as it wrote them, and its exit status. */
static struct {
    char out[512];
    size_t out_size;
    char err[512];
    int status;
    int exited;
} result;

static size_t slurp(const char* path, char* out, size_t cap) {
    FILE* file = fopen(path, "r");
    size_t length = 0;

    if (file) {
        length = fread(out, 1, cap - 1, file);
        fclose(file);
    }
    out[length] = '\0';
    return length;
}

static void run(void) {
    int saved_out, saved_err;
    int out_fd, err_fd;

    fflush(stdout);
    saved_out = dup(1);
    saved_err = dup(2);
    out_fd = open(path_of("stdout"), O_WRONLY | O_CREAT | O_TRUNC, 0600);
    err_fd = open(path_of("stderr"), O_WRONLY | O_CREAT | O_TRUNC, 0600);
    dup2(out_fd, 1);
    dup2(err_fd, 2);
    close(out_fd);
    close(err_fd);
    result.exited = 0;
    result.status = 0;
    if (setjmp(exit_point) == 0) {
        result.status = kiosk_drmgrab_main();
    } else {
        result.exited = 1;
        result.status = exit_status;
    }
    fflush(stdout);
    dup2(saved_out, 1);
    dup2(saved_err, 2);
    close(saved_out);
    close(saved_err);
    result.out_size = slurp(path_of("stdout"), result.out, sizeof result.out);
    slurp(path_of("stderr"), result.err, sizeof result.err);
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
    CHECK(!result.exited && result.status == 0);
    CHECK(scenario.dropped_master && scenario.requested == 9);
    CHECK(result.out_size == (size_t)header + BUFFER_SIZE - PLANE_OFFSET);
    CHECK(memcmp(result.out, expected, (size_t)header) == 0);
    CHECK(memcmp(result.out + header, buffer_bytes + PLANE_OFFSET, BUFFER_SIZE - PLANE_OFFSET) == 0);
    CHECK(result.err[0] == '\0');
}

static void test_scanout_errors(void) {
    reset();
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

static int remove_entry(const char* path, const struct stat* info, int type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

int main(void) {
    const char* tmp = getenv("TMPDIR");

    snprintf(dir, sizeof dir, "%s/kiosk-drmgrab-test-XXXXXX", tmp ? tmp : "/tmp");
    if (!mkdtemp(dir)) {
        perror("mkdtemp");
        return 2;
    }
    test_success();
    test_scanout_errors();
    test_buffer_errors();
    nftw(dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS);
    if (failures)
        fprintf(stderr, "%d checks failed\n", failures);
    return failures ? 1 : 0;
}
