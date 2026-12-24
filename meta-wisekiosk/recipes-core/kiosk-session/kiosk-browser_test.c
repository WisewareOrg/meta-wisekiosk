/* Unit tests for files/kiosk-browser.c, the file the recipe compiles, included whole.
 *
 * GLib, WPE WebKit and systemd's notification calls are mocks (mocks/) that record what the program asks of them and
 * answer as the test says; the console switch file is a file this test writes. open and poll are replaced through
 * macros defined before the include, and exit returns to the test, so every path of the program runs.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <poll.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include <glib-unix.h>
#include <systemd/sd-daemon.h>
#include <wpe/webkit.h>

static char dir[128];
static char active_path[256];
static int active_exists;
static unsigned long poll_calls, poll_switches_at;
static char notices[1024];
static char errors[1024];
static WebKitWebView view_object;
static WebKitSettings settings_object;
static WebKitNetworkSession session_object;
static WebKitFeatureList features_object;
static WebKitFeature feature_object;
static GMainLoop loop_object;
static const char* title;
static int has_damage_feature;
static int answers;
static JSCValue answer_object;
static GCallback connected[4];
static const char* connected_names[4];
static unsigned long connected_count;
static GSourceFunc timeout_function;
static gpointer timeout_data;
static guint timeout_interval;
static unsigned long timeout_count;
static GUnixFDSourceFunc fd_function;
static gint fd_added;
static unsigned long loops_run;
static int feature_disabled;
static const char* script_run;
static GAsyncReadyCallback script_callback;
static const char* loaded_uri;
static jmp_buf exit_point;
static int exit_status;

static void put(const char* content) {
    FILE* file = fopen(active_path, "w");

    if (!file)
        abort();
    fputs(content, file);
    fclose(file);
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

static int mock_poll(struct pollfd* fds, nfds_t count, int timeout) {
    (void)fds;
    (void)count;
    (void)timeout;
    poll_calls++;
    if (poll_calls == poll_switches_at)
        put("tty1\n");
    return 0;
}

static void mock_exit(int status) __attribute__((noreturn));

static void mock_exit(int status) {
    exit_status = status;
    longjmp(exit_point, 1);
}

static void append(char* log, size_t cap, const char* format, va_list args) {
    size_t used = strlen(log);

    vsnprintf(log + used, cap - used, format, args);
}

void g_printerr(const char* format, ...) {
    va_list args;

    va_start(args, format);
    append(errors, sizeof errors, format, args);
    va_end(args);
}

gboolean g_error_matches(const GError* error, int domain, int code) {
    return error->domain == domain && error->code == code;
}

guint g_timeout_add_seconds(guint interval, GSourceFunc function, gpointer data) {
    timeout_interval = interval;
    timeout_function = function;
    timeout_data = data;
    return (guint)++timeout_count;
}

guint g_unix_fd_add(gint fd, GIOCondition condition, GUnixFDSourceFunc function, gpointer data) {
    (void)condition;
    (void)data;
    fd_added = fd;
    fd_function = function;
    return 1;
}

unsigned long g_signal_connect(gpointer instance, const char* signal, GCallback handler, gpointer data) {
    (void)instance;
    (void)data;
    connected_names[connected_count] = signal;
    connected[connected_count] = handler;
    return ++connected_count;
}

gpointer g_object_new(GType type, const char* first, ...) {
    (void)type;
    (void)first;
    return &view_object;
}

GMainLoop* g_main_loop_new(gpointer context, gboolean running) {
    (void)context;
    (void)running;
    return &loop_object;
}

void g_main_loop_run(GMainLoop* loop) {
    (void)loop;
    loops_run++;
}

int sd_notify(int unset_environment, const char* state) {
    (void)unset_environment;
    snprintf(notices + strlen(notices), sizeof notices - strlen(notices), "%s\n", state);
    return 1;
}

int sd_notifyf(int unset_environment, const char* format, ...) {
    va_list args;

    (void)unset_environment;
    va_start(args, format);
    append(notices, sizeof notices, format, args);
    va_end(args);
    strcat(notices, "\n");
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
                                         long length,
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
    script_run = script;
    script_callback = callback;
}

JSCValue* webkit_web_view_evaluate_javascript_finish(WebKitWebView* view, GAsyncResult* result, GError** error) {
    (void)view;
    (void)result;
    (void)error;
    return answers ? &answer_object : NULL;
}

WebKitSettings* webkit_settings_new_with_settings(const char* first, ...) {
    (void)first;
    return &settings_object;
}

WebKitFeatureList* webkit_settings_get_all_features(void) {
    return &features_object;
}

WebKitFeature* webkit_feature_list_find(WebKitFeatureList* features, const char* name) {
    (void)features;
    return has_damage_feature && strcmp(name, "PropagateDamagingInformation") == 0 ? &feature_object : NULL;
}

void webkit_settings_set_feature_enabled(WebKitSettings* settings, WebKitFeature* feature, gboolean enabled) {
    (void)settings;
    (void)feature;
    feature_disabled = !enabled;
}

WebKitNetworkSession* webkit_network_session_new_ephemeral(void) {
    return &session_object;
}

#define open mock_open
#define poll mock_poll
#define exit mock_exit
#define main kiosk_browser_main
#include "files/kiosk-browser.c"
#undef main
#undef exit
#undef poll
#undef open

static int failures;

#define CHECK(condition)                                                                  \
    do {                                                                                  \
        if (!(condition)) {                                                               \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            failures++;                                                                   \
        }                                                                                 \
    } while (0)

static void reset(void) {
    url = NULL;
    failed = FALSE;
    logged = FALSE;
    active_exists = 1;
    put("tty2\n");
    poll_calls = poll_switches_at = 0;
    notices[0] = errors[0] = '\0';
    title = NULL;
    has_damage_feature = 1;
    answers = 0;
    connected_count = 0;
    timeout_function = NULL;
    timeout_data = NULL;
    timeout_interval = 0;
    timeout_count = 0;
    fd_function = NULL;
    fd_added = -1;
    loops_run = 0;
    feature_disabled = 0;
    script_run = NULL;
    script_callback = NULL;
    loaded_uri = NULL;
    exit_status = -1;
}

static int run_main(int argc, const char* second) {
    char* argv[3] = {(char*)"kiosk-browser", (char*)second, (char*)"extra"};
    int status = -1;

    exit_status = -1;
    if (setjmp(exit_point) == 0)
        status = kiosk_browser_main(argc, argv);
    return status;
}

/* Runs fn and says whether it called exit. */
static int exits(void (*fn)(void)) {
    exit_status = -1;
    if (setjmp(exit_point) == 0) {
        fn();
        return 0;
    }
    return 1;
}

static void die_why(void) {
    die("why");
}

static void test_die_and_load(void) {
    reset();
    url = "http://localhost:8080";
    CHECK(load(&view_object) == G_SOURCE_REMOVE && strcmp(loaded_uri, "http://localhost:8080") == 0);
    CHECK(exits(die_why) == 1);
    CHECK(exit_status == 1 && strcmp(errors, "kiosk-browser: why\n") == 0);
}

static void test_load_failed(void) {
    GError cancelled = {.domain = WEBKIT_NETWORK_ERROR, .code = WEBKIT_NETWORK_ERROR_CANCELLED, .message = "cancelled"};
    GError refused = {.domain = WEBKIT_NETWORK_ERROR, .code = 99, .message = "refused"};
    GError other_domain = {.domain = 77, .code = WEBKIT_NETWORK_ERROR_CANCELLED, .message = "other"};

    reset();
    CHECK(on_load_failed(&view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &cancelled) == FALSE);
    CHECK(failed == TRUE && logged == FALSE && timeout_count == 0 && notices[0] == '\0' && errors[0] == '\0');

    CHECK(on_load_failed(&view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &refused) == FALSE);
    CHECK(logged == TRUE && timeout_count == 1 && timeout_interval == 5 && timeout_function == load &&
          timeout_data == &view_object);
    CHECK(strcmp(errors, "kiosk-browser: load of http://x failed: refused, retrying every 5 s\n") == 0);
    CHECK(strcmp(notices, "STATUS=load failed: refused\n") == 0);

    CHECK(on_load_failed(&view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &other_domain) == FALSE);
    CHECK(strstr(errors + 1, "kiosk-browser: load of") == NULL);
    CHECK(timeout_count == 2 && strstr(notices, "STATUS=load failed: other\n") != NULL);
}

static void test_load_changed(void) {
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
}

static void terminated(void) {
    on_terminated(&view_object, WEBKIT_WEB_PROCESS_CRASHED);
}

static void test_answers(void) {
    reset();
    CHECK(exits(terminated) == 1 && exit_status == 1);
    CHECK(strcmp(errors, "kiosk-browser: the web process ended\n") == 0);

    CHECK(ask(&view_object) == G_SOURCE_CONTINUE);
    CHECK(strcmp(script_run, "0") == 0 && script_callback == on_answer);
    script_callback((GObject*)&view_object, NULL, NULL);
    CHECK(notices[0] == '\0');
    answers = 1;
    script_callback((GObject*)&view_object, NULL, NULL);
    CHECK(strcmp(notices, "WATCHDOG=1\n") == 0);
}

static int switch_fd;

static void switch_away(void) {
    on_switch(switch_fd, G_IO_PRI, NULL);
}

static void test_console(void) {
    int fd;

    reset();
    fd = open(active_path, O_RDONLY);
    CHECK(on_vt1(fd) == 0);
    put("tty1\n");
    CHECK(on_vt1(fd) == 1);
    put("tty12\n");
    CHECK(on_vt1(fd) == 0);
    put("tty");
    CHECK(on_vt1(fd) == 0);
    put("tty1\n");
    CHECK(on_switch(fd, G_IO_PRI, NULL) == G_SOURCE_CONTINUE);
    close(fd);
    CHECK(on_vt1(-1) == 1);

    fd = open(active_path, O_RDONLY);
    put("tty2\n");
    switch_fd = fd;
    CHECK(exits(switch_away) == 1);
    CHECK(exit_status == 0);
    close(fd);
}

static void test_main(void) {
    reset();
    CHECK(run_main(1, NULL) == -1 && exit_status == 1);
    CHECK(strcmp(errors, "kiosk-browser: usage: kiosk-browser URL\n") == 0);
    CHECK(run_main(3, "http://x") == -1 && exit_status == 1);

    /* on another console at the start: waits, petting the watchdog, until vt1 is in front */
    reset();
    poll_switches_at = 3;
    CHECK(run_main(2, "http://localhost:8080") == 0);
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
    CHECK(run_main(2, "http://x") == 0 && poll_calls == 0 && loops_run == 1);
    reset();
    active_exists = 0;
    CHECK(run_main(2, "http://x") == 0 && poll_calls == 0 && loops_run == 1 && fd_added == -1);

    /* a WebKit without the feature */
    reset();
    put("tty1\n");
    has_damage_feature = 0;
    CHECK(run_main(2, "http://x") == -1 && exit_status == 1 && loops_run == 0);
    CHECK(strstr(errors, "kiosk-browser: this WebKit has no PropagateDamagingInformation\n") != NULL);
}

static int remove_entry(const char* path, const struct stat* info, int type, struct FTW* position) {
    (void)info;
    (void)type;
    (void)position;
    return remove(path);
}

int main(void) {
    const char* tmp = getenv("TMPDIR");

    snprintf(dir, sizeof dir, "%s/kiosk-browser-test-XXXXXX", tmp ? tmp : "/tmp");
    if (!mkdtemp(dir)) {
        perror("mkdtemp");
        return 2;
    }
    snprintf(active_path, sizeof active_path, "%s/active", dir);
    test_die_and_load();
    test_load_failed();
    test_load_changed();
    test_answers();
    test_console();
    test_main();
    nftw(dir, remove_entry, 8, FTW_DEPTH | FTW_PHYS);
    if (failures)
        fprintf(stderr, "%d checks failed\n", failures);
    return failures ? 1 : 0;
}
