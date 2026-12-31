/** The mocks kiosk-browser_test_exports.c redirects the program's calls to, and what the library mocks answer and
 * record. */
#ifndef KIOSK_BROWSER_MOCK_H
#define KIOSK_BROWSER_MOCK_H

#include <poll.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <glib-unix.h>
#include <wpe/webkit.h>

#ifdef __cplusplus
extern "C" {
#endif

/** The size of the record of what was sent to the service manager. */
#define LOG_SIZE ((size_t)1024)

/** What the mocks answer, and what they record. */
struct kiosk_browser_mock {
    bool active_exists;                        ///< The console switch file exists.
    const char* active_path;                   ///< The scratch file that stands for the console switch file.
    size_t poll_calls;                         ///< How many times poll was called.
    size_t poll_switches_at;                   ///< The poll call that switches the console to vt1, or 0.
    char notices[LOG_SIZE];                    ///< What was sent to the service manager, a line each.
    WebKitWebView view_object;                 ///< The view g_object_new makes.
    WebKitSettings settings_object;            ///< The settings webkit_settings_new_with_settings makes.
    WebKitNetworkSession session_object;       ///< The session webkit_network_session_new_ephemeral makes.
    const WebKitSettings* switched_settings;   ///< The settings the feature was switched on or off on.
    const WebKitSettings* view_settings;       ///< The "settings" property g_object_new was given.
    const WebKitNetworkSession* view_session;  ///< The "network-session" property g_object_new was given.
    const char* title;                         ///< The page's title.
    bool has_damage_feature;                   ///< WebKit has the PropagateDamagingInformation feature.
    bool answers;                              ///< The page answers a script.
    /** The handlers connected, in order. */
    void (*connected[4])(void);
    const char* connected_names[4];  ///< The signals they were connected to.
    size_t connected_count;          ///< How many were connected.
    /** The function the last timeout runs. */
    gboolean (*timeout_function)(void* data);
    void* timeout_data;      ///< Its argument.
    guint timeout_interval;  ///< Its seconds.
    size_t timeout_count;    ///< How many timeouts were added.
    /** The function the file descriptor source runs. */
    gboolean (*fd_function)(gint fd, GIOCondition condition, void* data);
    gint fd_added;           ///< Its descriptor, or -1.
    size_t loops_run;        ///< How many main loops ran.
    bool feature_disabled;   ///< The feature was switched off.
    const char* script_run;  ///< The script run.
    /** The function its outcome goes to. */
    void (*script_callback)(GObject* source, GAsyncResult* result, void* data);
    const char* loaded_uri;  ///< The page loaded.
};

/** What the mocks answer and record. */
extern struct kiosk_browser_mock browser_mock;

/** Zero what the mocks answer and record. */
void mock_reset(void);

/**
 * open: opens the scratch file browser_mock.active_path for the console switch file, unless it does not exist; any
 * other path fails.
 * @param path The path.
 * @param flags The flags.
 * @return The descriptor, or -1.
 */
int32_t mock_open(const char* path, int32_t flags);

/**
 * poll: returns at once, and at the call browser_mock.poll_switches_at writes "tty1" to the console switch file;
 * a write that fails aborts.
 * @param fds The descriptors.
 * @param count How many.
 * @param timeout The milliseconds to wait.
 * @return 0.
 */
int32_t mock_poll(struct pollfd* fds, nfds_t count, int32_t timeout);

#ifdef __cplusplus
}
#endif

#endif
