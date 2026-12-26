/* The case runner of testing/case.h.
 *
 * Each case runs in a forked child whose stdout and stderr go to capture files in the scratch directory. The child
 * marks a shared report page when its body returns, then ends through the C library's exit, so stdio is flushed and
 * gcov writes its counts. The parent waits for it and passes the case only when it ended as expected, no CHECK
 * failed, and both captured streams equal the expected text byte for byte. The code under test never runs in the
 * parent, so no exit it makes can end the run.
 */
#define _GNU_SOURCE
#include "case.h"

#include <assert.h>
#include <fcntl.h>
#include <ftw.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#define PATHS 32
#define NAME_SIZE 64
#define PATH_SIZE 512
#define DIR_SIZE 256
#define CAPTURE_SIZE ((size_t)8192)
#define OUT_NAME ".case-stdout"
#define ERR_NAME ".case-stderr"

/* What a child reports: it writes the page, and the parent reads it only after waitpid. */
struct case_page {
    bool finished;          /* the body returned */
    uint32_t failed_checks; /* CHECKs that did not hold */
};

/* How a child ended. */
struct ending {
    bool exited;            /* it called exit, rather than being killed by a signal */
    int32_t status;         /* the exit status, or the signal's number */
    bool finished;          /* the body returned */
    uint32_t failed_checks; /* CHECKs that did not hold */
};

static struct {
    const char* unit;
    char dir[DIR_SIZE];
    char names[PATHS][NAME_SIZE];
    char paths[PATHS][PATH_SIZE];
    uint32_t used;
    struct case_page* page;
    bool in_child;
    uint32_t cases;
    uint32_t failed;
} run;

static void fatal(const char* what) __attribute__((noreturn));

/* A failure of the runner itself, not of a case: it ends the process with status 2. */
static void fatal(const char* what) {
    perror(what);
    exit(2);
}

static uint32_t count_up(uint32_t count) {
    return count < UINT32_MAX ? count + 1U : count;
}

void case_setup(const char* unit) {
    const char* tmp = getenv("TMPDIR");
    const char* base = tmp != NULL ? tmp : "/tmp";
    char* made;
    void* page;
    int32_t named;

    assert(unit != NULL && run.page == NULL);
    named = snprintf(run.dir, sizeof run.dir, "%s/%s-test-XXXXXX", base, unit);
    if (named < 0 || (size_t)named >= sizeof run.dir)
        fatal("the scratch directory's name is too long");
    made = mkdtemp(run.dir);
    if (made == NULL)
        fatal("mkdtemp");
    page = mmap(NULL, sizeof *run.page, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED)
        fatal("mmap");
    run.page = page;
    run.unit = unit;
}

const char* case_path(const char* name) {
    const uint32_t slot = run.used;
    int32_t written;

    assert(name != NULL && run.dir[0] != '\0');
    for (uint32_t i = 0; i < slot; i++) {
        if (strcmp(run.names[i], name) == 0)
            return run.paths[i];
    }
    assert(slot < PATHS);
    written = snprintf(run.names[slot], NAME_SIZE, "%s", name);
    assert(written >= 0 && written < NAME_SIZE);
    written = snprintf(run.paths[slot], PATH_SIZE, "%s/%s", run.dir, name);
    assert(written >= 0 && written < PATH_SIZE);
    run.used = slot + 1U;
    return run.paths[slot];
}

void case_put_bytes(const char* name, const char* bytes, size_t size) {
    FILE* file = fopen(case_path(name), "w");
    size_t written;
    int32_t closed;

    assert(bytes != NULL);
    if (file == NULL)
        fatal(name);
    written = fwrite(bytes, 1, size, file);
    closed = fclose(file);
    if (written != size || closed != 0)
        fatal(name);
}

void case_put(const char* name, const char* text) {
    assert(text != NULL);
    case_put_bytes(name, text, strlen(text));
}

size_t case_read(const char* name, char* out, size_t cap) {
    FILE* file;
    size_t length = 0;
    int32_t closed;

    assert(out != NULL && cap > 0);
    file = fopen(case_path(name), "r");
    if (file != NULL) {
        length = fread(out, 1, cap - 1, file);
        closed = fclose(file);
        if (closed != 0)
            fatal(name);
    }
    out[length] = '\0';
    return length;
}

void case_check(bool held, const char* file, int32_t line, const char* text) {
    assert(run.in_child && run.page != NULL);
    if (held)
        return;
    run.page->failed_checks = count_up(run.page->failed_checks);
    (void)fprintf(stderr, "%s:%" PRId32 ": check failed: %s\n", file, line, text);
}

static int32_t open_capture(const char* name) {
    const int32_t fd = open(case_path(name), O_WRONLY | O_CREAT | O_TRUNC, 0600);

    if (fd < 0)
        fatal(name);
    return fd;
}

static void run_child(void (*const body)(size_t row), size_t row, int32_t out, int32_t err) __attribute__((noreturn));

/* The child: send stdout and stderr to the capture files, run the case, and exit through the C library's exit. */
static void run_child(void (*const body)(size_t row), size_t row, int32_t out, int32_t err) {
    const int32_t to_out = dup2(out, STDOUT_FILENO);
    const int32_t to_err = dup2(err, STDERR_FILENO);
    const int32_t closed_out = close(out);
    const int32_t closed_err = close(err);

    assert(body != NULL && run.page != NULL);
    if (to_out != STDOUT_FILENO || to_err != STDERR_FILENO || closed_out != 0 || closed_err != 0)
        fatal("dup2");
    run.in_child = true;
    run.page->finished = false;
    run.page->failed_checks = 0;
    body(row);
    run.page->finished = true;
    exit(0);
}

static bool ended_as_expected(struct ending ending, struct case_expected expected) {
    if (!ending.exited || ending.failed_checks != 0)
        return false;
    if (expected.exits)
        return ending.status == expected.status && !ending.finished;
    return ending.status == 0 && ending.finished;
}

/* Whether a captured stream holds exactly the expected text; NULL expects it empty. */
static bool stream_is(const char* captured, size_t length, const char* expected) {
    const char* const text = expected != NULL ? expected : "";
    const size_t size = strlen(text);

    assert(size < CAPTURE_SIZE - 1U);
    return size == length && memcmp(captured, text, length) == 0;
}

static void print_ending(struct ending ending) {
    assert(ending.exited || ending.status > 0);
    if (!ending.exited)
        (void)fprintf(stderr, "killed by signal %" PRId32, ending.status);
    else if (!ending.finished)
        (void)fprintf(stderr, "exited %" PRId32 " before the body finished", ending.status);
    else if (ending.status == 0)
        (void)fputs("returned", stderr);
    else
        (void)fprintf(stderr, "returned, then exited %" PRId32, ending.status);
}

static void print_stream(const char* stream, const char* expected, const char* captured) {
    (void)fprintf(stderr, "--- %s, expected ---\n%s", stream, expected != NULL ? expected : "");
    (void)fprintf(stderr, "--- %s, captured ---\n%s--- end of %s ---\n", stream, captured, stream);
}

static void report(const char* name,
                   struct ending ending,
                   struct case_expected expected,
                   const char* out,
                   const char* err) {
    assert(name != NULL && run.unit != NULL);
    (void)fprintf(stderr, "%s: case \"%s\" failed: ", run.unit, name);
    print_ending(ending);
    if (expected.exits)
        (void)fprintf(stderr, ", where it should exit %" PRId32 " before the body finishes", expected.status);
    else
        (void)fputs(", where it should return", stderr);
    (void)fprintf(stderr, "; %" PRIu32 " checks failed\n", ending.failed_checks);
    print_stream("stdout", expected.out, out);
    print_stream("stderr", expected.err, err);
}

void case_assert(const char* name, void (*const body)(size_t row), size_t row, struct case_expected expected) {
    char out[CAPTURE_SIZE];
    char err[CAPTURE_SIZE];
    int32_t wait_status;

    assert(name != NULL && body != NULL && run.page != NULL && !run.in_child);
    const int32_t flushed_out = fflush(stdout);
    const int32_t flushed_err = fflush(stderr);

    if (flushed_out != 0 || flushed_err != 0)
        fatal("fflush");
    const int32_t out_fd = open_capture(OUT_NAME);
    const int32_t err_fd = open_capture(ERR_NAME);
    const pid_t child = fork();

    if (child < 0)
        fatal("fork");
    if (child == 0)
        run_child(body, row, out_fd, err_fd);
    const int32_t closed_out = close(out_fd);
    const int32_t closed_err = close(err_fd);
    const pid_t waited = waitpid(child, &wait_status, 0);

    if (closed_out != 0 || closed_err != 0 || waited != child)
        fatal("waitpid");
    const bool exited = WIFEXITED(wait_status);
    const struct ending ending = {.exited = exited,
                                  .status = exited ? WEXITSTATUS(wait_status) : WTERMSIG(wait_status),
                                  .finished = run.page->finished,
                                  .failed_checks = run.page->failed_checks};
    const size_t out_length = case_read(OUT_NAME, out, sizeof out);
    const size_t err_length = case_read(ERR_NAME, err, sizeof err);
    const bool ended = ended_as_expected(ending, expected);
    const bool out_held = stream_is(out, out_length, expected.out);
    const bool err_held = stream_is(err, err_length, expected.err);

    run.cases = count_up(run.cases);
    if (ended && out_held && err_held)
        return;
    run.failed = count_up(run.failed);
    report(name, ending, expected, out, err);
}

static int32_t remove_entry(const char* path, const struct stat* info, int32_t type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

int32_t case_finish(void) {
    int32_t removed;

    assert(run.page != NULL && !run.in_child);
    removed = nftw(run.dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS);
    if (removed != 0)
        fatal("nftw");
    if (run.failed != 0)
        (void)fprintf(stderr, "%s: %" PRIu32 " of %" PRIu32 " cases failed\n", run.unit, run.failed, run.cases);
    return run.failed == 0 ? 0 : 1;
}
