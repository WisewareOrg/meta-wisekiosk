/* Unit tests for files/kiosk-browser.c, the file the recipe compiles, included whole.
 *
 * GLib, WPE WebKit and systemd's notification calls are mocks (mocks/) that record what the program asks of them and
 * answer as the test says; the console switch file is a file this test writes. open, poll and exit are replaced through
 * macros defined before the include, and exit returns to the test, so every path of the program runs.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <poll.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include <glib-unix.h>
#include <systemd/sd-daemon.h>
#include <wpe/webkit.h>

enum { LOG_SIZE = 1024, COUNT_LIMIT = 1000000 };

static char active_path[256];
static gboolean active_exists;
static size_t poll_calls;
static size_t poll_switches_at;
static char notices[LOG_SIZE];
static char errors[LOG_SIZE];
static WebKitWebView view_object;
static const char* title;
static gboolean has_damage_feature;
static gboolean answers;
static GCallback connected[4];
static const char* connected_names[4];
static size_t connected_count;
static GSourceFunc timeout_function;
static gpointer timeout_data;
static guint timeout_interval;
static size_t timeout_count;
static GUnixFDSourceFunc fd_function;
static gint fd_added;
static size_t loops_run;
static gboolean feature_disabled;
static const char* script_run;
static GAsyncReadyCallback script_callback;
static const char* loaded_uri;
static jmp_buf exit_point;
static int32_t exit_status;

static size_t count_up(size_t count) {
    if (count >= COUNT_LIMIT)
        abort();
    return count + 1;
}

static void put(const char* content) {
    FILE* file = fopen(active_path, "w");
    int32_t written;
    int32_t closed;

    if (!file)
        abort();
    written = fputs(content, file);
    if (written < 0)
        abort();
    closed = fclose(file);
    if (closed != 0)
        abort();
}

static int mock_open(const char* path, int flags, ...) {
    if (strcmp(path, "/sys/class/tty/tty0/active") != 0)
        return -1;
    if (!active_exists) {
        errno = ENOENT;
        return -1;
    }
    return open(active_path, flags);
}

static int32_t mock_poll(struct pollfd* fds, nfds_t count, int32_t timeout) {
    (void)fds;
    (void)count;
    (void)timeout;
    poll_calls = count_up(poll_calls);
    if (poll_calls == poll_switches_at)
        put("tty1\n");
    return 0;
}

static void mock_exit(int32_t status) __attribute__((noreturn));

static void mock_exit(int32_t status) {
    exit_status = status;
    longjmp(exit_point, 1);
}

static void vappend(char* log, const char* format, va_list args) {
    size_t used = strlen(log);
    int32_t written;

    if (used >= LOG_SIZE)
        abort();
    written = vsnprintf(log + used, LOG_SIZE - used, format, args);
    if (written < 0)
        abort();
}

static void appendf(char* log, const char* format, ...) {
    va_list args;

    va_start(args, format);
    vappend(log, format, args);
    va_end(args);
}

void g_printerr(const char* format, ...) {
    va_list args;

    va_start(args, format);
    vappend(errors, format, args);
    va_end(args);
}

gboolean g_error_matches(const GError* error, GQuark domain, gint code) {
    return error->domain == domain && error->code == code;
}

guint g_timeout_add_seconds(guint interval, GSourceFunc function, gpointer data) {
    timeout_interval = interval;
    timeout_function = function;
    timeout_data = data;
    timeout_count = count_up(timeout_count);
    return (guint)timeout_count;
}

guint g_unix_fd_add(gint fd, GIOCondition condition, GUnixFDSourceFunc function, gpointer data) {
    (void)condition;
    (void)data;
    fd_added = fd;
    fd_function = function;
    return 1;
}

gulong g_signal_connect(gpointer instance, const char* signal, GCallback handler, gpointer data) {
    (void)instance;
    (void)data;
    connected_names[connected_count] = signal;
    connected[connected_count] = handler;
    connected_count = count_up(connected_count);
    return connected_count;
}

gpointer g_object_new(GType type, const char* first, ...) {
    (void)type;
    (void)first;
    return &view_object;
}

GMainLoop* g_main_loop_new(gpointer context, gboolean running) {
    static GMainLoop loop_object;

    (void)context;
    (void)running;
    return &loop_object;
}

void g_main_loop_run(GMainLoop* loop) {
    (void)loop;
    loops_run = count_up(loops_run);
}

int32_t sd_notify(int32_t unset_environment, const char* state) {
    (void)unset_environment;
    appendf(notices, "%s\n", state);
    return 1;
}

int32_t sd_notifyf(int32_t unset_environment, const char* format, ...) {
    va_list args;

    (void)unset_environment;
    va_start(args, format);
    vappend(notices, format, args);
    va_end(args);
    appendf(notices, "\n");
    return 1;
}

void webkit_web_view_load_uri(WebKitWebView* view, const char* uri) {
    (void)view;
    loaded_uri = uri;
}

const char* webkit_web_view_get_title(WebKitWebView* view) {
    (void)view;
    return title;
}

void webkit_web_view_evaluate_javascript(WebKitWebView* view,
                                         const char* script,
                                         gssize length,
                                         const char* world,
                                         const char* source,
                                         gpointer cancellable,
                                         GAsyncReadyCallback callback,
                                         gpointer data) {
    (void)view;
    (void)length;
    (void)world;
    (void)source;
    (void)cancellable;
    (void)data;
    assert(script != NULL && callback != NULL);
    script_run = script;
    script_callback = callback;
}

JSCValue* webkit_web_view_evaluate_javascript_finish(WebKitWebView* view, GAsyncResult* result, GError** error) {
    static JSCValue answer_object;

    (void)view;
    (void)result;
    (void)error;
    return answers ? &answer_object : NULL;
}

WebKitSettings* webkit_settings_new_with_settings(const char* first, ...) {
    static WebKitSettings settings_object;

    (void)first;
    return &settings_object;
}

WebKitFeatureList* webkit_settings_get_all_features(void) {
    static WebKitFeatureList features_object;

    return &features_object;
}

WebKitFeature* webkit_feature_list_find(WebKitFeatureList* features, const char* name) {
    static WebKitFeature feature_object;

    (void)features;
    return has_damage_feature && strcmp(name, "PropagateDamagingInformation") == 0 ? &feature_object : NULL;
}

void webkit_settings_set_feature_enabled(WebKitSettings* settings, WebKitFeature* feature, gboolean enabled) {
    (void)settings;
    (void)feature;
    feature_disabled = !enabled;
}

WebKitNetworkSession* webkit_network_session_new_ephemeral(void) {
    static WebKitNetworkSession session_object;

    return &session_object;
}

#define open(path, flags) mock_open(path, flags)
#define poll mock_poll
#define exit(status) mock_exit(status)
#define main(argc, argv) kiosk_browser_main(argc, argv)
#include "files/kiosk-browser.c"

static size_t failures;

static void check(gboolean held, const char* file, int32_t line, const char* text) {
    if (held)
        return;
    (void)fprintf(stderr, "%s:%d: check failed: %s\n", file, line, text);
    failures = count_up(failures);
}

#define CHECK(condition) check((condition), __FILE__, __LINE__, #condition)

static void reset(void) {
    assert(active_path[0] != '\0');
    url = NULL;
    failed = FALSE;
    logged = FALSE;
    active_exists = TRUE;
    put("tty2\n");
    poll_calls = poll_switches_at = 0;
    notices[0] = errors[0] = '\0';
    title = NULL;
    has_damage_feature = TRUE;
    answers = FALSE;
    connected_count = 0;
    timeout_function = NULL;
    timeout_data = NULL;
    timeout_interval = 0;
    timeout_count = 0;
    fd_function = NULL;
    fd_added = -1;
    loops_run = 0;
    feature_disabled = FALSE;
    script_run = NULL;
    script_callback = NULL;
    loaded_uri = NULL;
    exit_status = -1;
}

static int32_t run_main(int32_t argc, const char* second) {
    char* argv[3] = {(char*)"kiosk-browser", (char*)second, (char*)"extra"};
    int32_t status = -1;

    exit_status = -1;
    if (setjmp(exit_point) == 0)
        status = kiosk_browser_main(argc, argv);
    return status;
}

/* Runs fn and says whether it called exit. */
static gboolean exits(void (*const fn)(void)) {
    exit_status = -1;
    if (setjmp(exit_point) == 0) {
        fn();
        return FALSE;
    }
    return TRUE;
}

static void die_why(void) {
    die("why");
}

static gboolean test_die_and_load(void) {
    size_t before = failures;
    gboolean removed;
    gboolean exited;

    reset();
    url = "http://localhost:8080";
    removed = load(&view_object);
    CHECK(removed == G_SOURCE_REMOVE && strcmp(loaded_uri, "http://localhost:8080") == 0);
    exited = exits(die_why);
    CHECK(exited == TRUE);
    CHECK(exit_status == 1 && strcmp(errors, "kiosk-browser: why\n") == 0);
    return failures == before;
}

static gboolean test_load_failed(void) {
    size_t before = failures;
    GError cancelled = {.domain = WEBKIT_NETWORK_ERROR, .code = WEBKIT_NETWORK_ERROR_CANCELLED, .message = "cancelled"};
    GError refused = {.domain = WEBKIT_NETWORK_ERROR, .code = 99, .message = "refused"};
    GError other_domain = {.domain = 77, .code = WEBKIT_NETWORK_ERROR_CANCELLED, .message = "other"};
    gboolean handled;

    reset();
    handled = on_load_failed(&view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &cancelled);
    CHECK(handled == FALSE);
    CHECK(failed == TRUE && logged == FALSE && timeout_count == 0 && notices[0] == '\0' && errors[0] == '\0');

    handled = on_load_failed(&view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &refused);
    CHECK(handled == FALSE);
    CHECK(logged == TRUE && timeout_count == 1 && timeout_interval == 5 && timeout_function == load &&
          timeout_data == &view_object);
    CHECK(strcmp(errors, "kiosk-browser: load of http://x failed: refused, retrying every 5 s\n") == 0);
    CHECK(strcmp(notices, "STATUS=load failed: refused\n") == 0);

    handled = on_load_failed(&view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &other_domain);
    CHECK(handled == FALSE);
    CHECK(strstr(errors + 1, "kiosk-browser: load of") == NULL);
    CHECK(timeout_count == 2 && strstr(notices, "STATUS=load failed: other\n") != NULL);
    return failures == before;
}

static gboolean test_load_changed(void) {
    size_t before = failures;

    reset();
    title = "Page";
    failed = TRUE;
    logged = TRUE;
    on_load_changed(&view_object, WEBKIT_LOAD_STARTED);
    CHECK(failed == FALSE && logged == TRUE && notices[0] == '\0');

    on_load_changed(&view_object, WEBKIT_LOAD_FINISHED);
    CHECK(logged == FALSE && strcmp(notices, "STATUS=loaded Page\n") == 0);

    notices[0] = '\0';
    logged = TRUE;
    failed = TRUE;
    on_load_changed(&view_object, WEBKIT_LOAD_FINISHED);
    CHECK(logged == TRUE && notices[0] == '\0');

    failed = FALSE;
    title = NULL;
    on_load_changed(&view_object, WEBKIT_LOAD_FINISHED);
    title = "";
    on_load_changed(&view_object, WEBKIT_LOAD_FINISHED);
    CHECK(logged == TRUE && notices[0] == '\0');
    return failures == before;
}

static void terminated(void) {
    on_terminated(&view_object, WEBKIT_WEB_PROCESS_CRASHED);
}

static gboolean test_answers(void) {
    size_t before = failures;
    gboolean exited;
    gboolean continued;

    reset();
    exited = exits(terminated);
    CHECK(exited == TRUE && exit_status == 1);
    CHECK(strcmp(errors, "kiosk-browser: the web process ended\n") == 0);

    continued = ask(&view_object);
    CHECK(continued == G_SOURCE_CONTINUE);
    CHECK(strcmp(script_run, "0") == 0 && script_callback == on_answer);
    {
        GAsyncReadyCallback const callback = script_callback;

        callback((GObject*)&view_object, NULL, NULL);
        CHECK(notices[0] == '\0');
        answers = TRUE;
        callback((GObject*)&view_object, NULL, NULL);
        CHECK(strcmp(notices, "WATCHDOG=1\n") == 0);
    }
    return failures == before;
}

static int32_t switch_fd;

static void switch_away(void) {
    (void)on_switch(switch_fd, G_IO_PRI, NULL);
}

static gboolean test_console(void) {
    size_t before = failures;
    int32_t fd;
    int32_t closed;
    gboolean continued;
    gboolean exited;

    reset();
    fd = (open)(active_path, O_RDONLY);
    CHECK(on_vt1(fd) == 0);
    put("tty1\n");
    CHECK(on_vt1(fd) == 1);
    put("tty12\n");
    CHECK(on_vt1(fd) == 0);
    put("tty");
    CHECK(on_vt1(fd) == 0);
    put("tty1\n");
    continued = on_switch(fd, G_IO_PRI, NULL);
    CHECK(continued == G_SOURCE_CONTINUE);
    closed = close(fd);
    CHECK(closed == 0);
    CHECK(on_vt1(-1) == 1);

    fd = (open)(active_path, O_RDONLY);
    put("tty2\n");
    switch_fd = fd;
    exited = exits(switch_away);
    CHECK(exited == TRUE);
    CHECK(exit_status == 0);
    closed = close(fd);
    CHECK(closed == 0);
    return failures == before;
}

static gboolean test_main(void) {
    size_t before = failures;
    int32_t status;

    reset();
    status = run_main(1, NULL);
    CHECK(status == -1 && exit_status == 1);
    CHECK(strcmp(errors, "kiosk-browser: usage: kiosk-browser URL\n") == 0);
    status = run_main(3, "http://x");
    CHECK(status == -1 && exit_status == 1);

    /* on another console at the start: waits, petting the watchdog, until vt1 is in front */
    reset();
    poll_switches_at = 3;
    status = run_main(2, "http://localhost:8080");
    CHECK(status == 0);
    CHECK(poll_calls == 3 && strcmp(notices, "WATCHDOG=1\nWATCHDOG=1\nWATCHDOG=1\n") == 0);
    CHECK(strcmp(url, "http://localhost:8080") == 0 && strcmp(loaded_uri, url) == 0);
    CHECK(feature_disabled == 1 && connected_count == 3 && loops_run == 1);
    CHECK(strcmp(connected_names[0], "load-failed") == 0 && connected[0] == G_CALLBACK(on_load_failed));
    CHECK(strcmp(connected_names[1], "load-changed") == 0 && connected[1] == G_CALLBACK(on_load_changed));
    CHECK(strcmp(connected_names[2], "web-process-terminated") == 0 && connected[2] == G_CALLBACK(on_terminated));
    CHECK(timeout_function == ask && timeout_interval == 5 && timeout_data == &view_object);
    CHECK(fd_function == on_switch && fd_added >= 0);

    /* on vt1 at the start, and no switch file at all counts as vt1 */
    reset();
    put("tty1\n");
    status = run_main(2, "http://x");
    CHECK(status == 0 && poll_calls == 0 && loops_run == 1);
    reset();
    active_exists = FALSE;
    status = run_main(2, "http://x");
    CHECK(status == 0 && poll_calls == 0 && loops_run == 1 && fd_added == -1);

    /* a WebKit without the feature */
    reset();
    put("tty1\n");
    has_damage_feature = FALSE;
    status = run_main(2, "http://x");
    CHECK(status == -1 && exit_status == 1 && loops_run == 0);
    CHECK(strstr(errors, "kiosk-browser: this WebKit has no PropagateDamagingInformation\n") != NULL);
    return failures == before;
}

static int remove_entry(const char* path, const struct stat* info, int32_t type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

int32_t(main)(void) {
    static char dir[128];
    const char* tmp = getenv("TMPDIR");
    char* made;
    int32_t length;
    int32_t removed;
    gboolean passed;

    length = snprintf(dir, sizeof dir, "%s/kiosk-browser-test-XXXXXX", tmp ? tmp : "/tmp");
    assert(length > 0 && (size_t)length < sizeof dir);
    made = mkdtemp(dir);
    if (!made) {
        perror("mkdtemp");
        return 2;
    }
    length = snprintf(active_path, sizeof active_path, "%s/active", dir);
    assert(length > 0 && (size_t)length < sizeof active_path);
    passed = test_die_and_load();
    passed = test_load_failed() && passed;
    passed = test_load_changed() && passed;
    passed = test_answers() && passed;
    passed = test_console() && passed;
    passed = test_main() && passed;
    removed = nftw(dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS);
    CHECK(removed == 0);
    if (!passed || failures != 0) {
        (void)fprintf(stderr, "%zu checks failed\n", failures);
        return 1;
    }
    return 0;
}
