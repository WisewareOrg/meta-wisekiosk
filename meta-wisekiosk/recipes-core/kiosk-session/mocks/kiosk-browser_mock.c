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

/* A g_object_new call naming more properties than this, or whose list is not ended, is a call that is wrong. */
#define PROPERTY_LIMIT ((size_t)8)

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

guint g_timeout_add_seconds(guint interval, gboolean (*function)(void* data), void* data) {
    browser_mock.timeout_interval = interval;
    browser_mock.timeout_function = function;
    browser_mock.timeout_data = data;
    browser_mock.timeout_count = count_up(browser_mock.timeout_count);
    return (guint)browser_mock.timeout_count;
}

guint g_unix_fd_add(gint fd,
                    GIOCondition condition,
                    gboolean (*function)(gint fd, GIOCondition condition, void* data),
                    void* data) {
    (void)condition;
    (void)data;
    browser_mock.fd_added = fd;
    browser_mock.fd_function = function;
    return 1;
}

gulong g_signal_connect(void* instance, const char* signal, void (*handler)(void), void* data) {
    const size_t at = browser_mock.connected_count;

    (void)instance;
    (void)data;
    assert(at < sizeof browser_mock.connected / sizeof browser_mock.connected[0]);
    browser_mock.connected_names[at] = signal;
    browser_mock.connected[at] = handler;
    browser_mock.connected_count = count_up(at);
    return browser_mock.connected_count;
}

void* g_object_new(GType type, const char* first, ...) {
    va_list properties;
    const char* name = first;

    (void)type;
    assert(first != NULL);
    va_start(properties, first);
    for (size_t read = 0; read < PROPERTY_LIMIT && name != NULL; read++) {
        const void* value = va_arg(properties, const void*);

        if (strcmp(name, "settings") == 0)
            browser_mock.view_settings = value;
        if (strcmp(name, "network-session") == 0)
            browser_mock.view_session = value;
        name = va_arg(properties, const char*);
    }
    va_end(properties);
    assert(name == NULL);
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

void mock_evaluate_javascript(struct mock_evaluate_javascript_call call) {
    assert(call.script != NULL && call.callback != NULL);
    browser_mock.script_run = call.script;
    browser_mock.script_callback = call.callback;
}

JSCValue* webkit_web_view_evaluate_javascript_finish(WebKitWebView* view, GAsyncResult* result, GError** error) {
    static JSCValue answer_object;

    (void)view;
    (void)result;
    (void)error;
    return browser_mock.answers ? &answer_object : NULL;
}

WebKitSettings* webkit_settings_new_with_settings(const char* first, ...) {
    (void)first;
    return &browser_mock.settings_object;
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
    (void)feature;
    browser_mock.switched_settings = settings;
    browser_mock.feature_disabled = !enabled;
}

WebKitNetworkSession* webkit_network_session_new_ephemeral(void) {
    return &browser_mock.session_object;
}
