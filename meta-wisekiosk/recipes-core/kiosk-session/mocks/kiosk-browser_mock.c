/* The mocks of kiosk-browser_mock.h, and the GLib, WPE WebKit and sd_notify calls the mock headers declare. Each
 * records what the program asks of it in browser_mock and answers from it. No redirection reaches this file, so a
 * mock that calls the real function gets the real one. */
#include "kiosk-browser_mock.h"

#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <systemd/sd-daemon.h>

/* A mock called this many times in one case is a test that does not end. */
#define COUNT_LIMIT ((size_t)1000000)

struct kiosk_browser_mock browser_mock;

static size_t count_up(size_t count) {
    assert(count < COUNT_LIMIT);
    return count + 1U;
}

void mock_reset(void) {
    browser_mock = (struct kiosk_browser_mock){0};
}

int32_t mock_open(const char* path, int32_t flags) {
    if (strcmp(path, "/sys/class/tty/tty0/active") != 0)
        return -1;
    if (!browser_mock.active_exists) {
        errno = ENOENT;
        return -1;
    }
    return open(browser_mock.active_path, flags);
}

/* Write vt1's name to the console switch file. A scratch file that cannot be written is the mock's failure, never the
 * program's. */
static void switch_console_to_vt1(const char* path) {
    FILE* const active = fopen(path, "w");

    if (active == NULL)
        abort();
    const int32_t put = fputs("tty1\n", active);
    const int32_t closed = fclose(active);

    if (put < 0 || closed != 0)
        abort();
}

int32_t mock_poll(struct pollfd* fds, nfds_t count, int32_t timeout) {
    (void)fds;
    (void)count;
    (void)timeout;
    browser_mock.poll_calls = count_up(browser_mock.poll_calls);
    if (browser_mock.poll_calls == browser_mock.poll_switches_at)
        switch_console_to_vt1(browser_mock.active_path);
    return 0;
}

static void vappend(char* log, const char* format, va_list args) {
    const size_t used = strlen(log);
    int32_t written;

    assert(used < LOG_SIZE);
    written = vsnprintf(log + used, LOG_SIZE - used, format, args);
    assert(written >= 0);
}

static void appendf(char* log, const char* format, ...) {
    va_list args;

    va_start(args, format);
    vappend(log, format, args);
    va_end(args);
}

/* As GLib's default print handler does, the text goes to stderr. */
void g_printerr(const char* format, ...) {
    va_list args;

    va_start(args, format);
    (void)vfprintf(stderr, format, args);
    va_end(args);
}

gboolean g_error_matches(const GError* error, GQuark domain, gint code) {
    assert(error != NULL);
    return error->domain == domain && error->code == code;
}

guint g_timeout_add_seconds(guint interval, gboolean (*function)(gpointer data), gpointer data) {
    browser_mock.timeout_interval = interval;
    browser_mock.timeout_function = function;
    browser_mock.timeout_data = data;
    browser_mock.timeout_count = count_up(browser_mock.timeout_count);
    return (guint)browser_mock.timeout_count;
}

guint g_unix_fd_add(gint fd,
                    GIOCondition condition,
                    gboolean (*function)(gint fd, GIOCondition condition, gpointer data),
                    gpointer data) {
    (void)condition;
    (void)data;
    browser_mock.fd_added = fd;
    browser_mock.fd_function = function;
    return 1;
}

gulong g_signal_connect(gpointer instance, const char* signal, void (*handler)(void), gpointer data) {
    const size_t at = browser_mock.connected_count;

    (void)instance;
    (void)data;
    assert(at < sizeof browser_mock.connected / sizeof browser_mock.connected[0]);
    browser_mock.connected_names[at] = signal;
    browser_mock.connected[at] = handler;
    browser_mock.connected_count = count_up(at);
    return browser_mock.connected_count;
}

gpointer g_object_new(GType type, const char* first, ...) {
    (void)type;
    (void)first;
    return &browser_mock.view_object;
}

GMainLoop* g_main_loop_new(GMainContext* context, gboolean running) {
    static GMainLoop loop_object;

    (void)context;
    (void)running;
    return &loop_object;
}

void g_main_loop_run(GMainLoop* loop) {
    (void)loop;
    browser_mock.loops_run = count_up(browser_mock.loops_run);
}

int32_t sd_notify(int32_t unset_environment, const char* state) {
    (void)unset_environment;
    appendf(browser_mock.notices, "%s\n", state);
    return 1;
}

int32_t sd_notifyf(int32_t unset_environment, const char* format, ...) {
    va_list args;

    (void)unset_environment;
    va_start(args, format);
    vappend(browser_mock.notices, format, args);
    va_end(args);
    appendf(browser_mock.notices, "\n");
    return 1;
}

void webkit_web_view_load_uri(WebKitWebView* view, const char* uri) {
    (void)view;
    browser_mock.loaded_uri = uri;
}

const char* webkit_web_view_get_title(WebKitWebView* view) {
    (void)view;
    return browser_mock.title;
}

void webkit_web_view_evaluate_javascript(WebKitWebView* view,
                                         const char* script,
                                         gssize length,
                                         const char* world,
                                         const char* source,
                                         GCancellable* cancellable,
                                         void (*callback)(GObject* source, GAsyncResult* result, gpointer data),
                                         gpointer data) {
    (void)view;
    (void)length;
    (void)world;
    (void)source;
    (void)cancellable;
    (void)data;
    assert(script != NULL && callback != NULL);
    browser_mock.script_run = script;
    browser_mock.script_callback = callback;
}

JSCValue* webkit_web_view_evaluate_javascript_finish(WebKitWebView* view, GAsyncResult* result, GError** error) {
    static JSCValue answer_object;

    (void)view;
    (void)result;
    (void)error;
    return browser_mock.answers ? &answer_object : NULL;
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
    return browser_mock.has_damage_feature && strcmp(name, "PropagateDamagingInformation") == 0 ? &feature_object
                                                                                                : NULL;
}

void webkit_settings_set_feature_enabled(WebKitSettings* settings, WebKitFeature* feature, gboolean enabled) {
    (void)settings;
    (void)feature;
    browser_mock.feature_disabled = !enabled;
}

WebKitNetworkSession* webkit_network_session_new_ephemeral(void) {
    static WebKitNetworkSession session_object;

    return &session_object;
}
