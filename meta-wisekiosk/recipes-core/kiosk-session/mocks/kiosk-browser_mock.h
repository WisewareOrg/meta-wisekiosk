/** The mocks kiosk-browser_test.c redirects the program's calls to, and what the library mocks answer and record. */
#ifndef KIOSK_BROWSER_MOCK_H
#define KIOSK_BROWSER_MOCK_H

#include <poll.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <glib-unix.h>
#include <wpe/webkit.h>

/** The size of the record of what was sent to the service manager. */
#define LOG_SIZE ((size_t)1024)
/** The scratch file (testing/case.h) that stands for the console switch file. */
#define MOCK_ACTIVE "active"

/** What the mocks answer, and what they record. */
struct kiosk_browser_mock {
    bool active_exists;                   ///< The console switch file exists.
    size_t poll_calls;                    ///< How many times poll was called.
    size_t poll_switches_at;              ///< The poll call that switches the console to vt1, or 0.
    char notices[LOG_SIZE];               ///< What was sent to the service manager, a line each.
    WebKitWebView view_object;            ///< The view g_object_new makes.
    const char* title;                    ///< The page's title.
    bool has_damage_feature;              ///< WebKit has the PropagateDamagingInformation feature.
    bool answers;                         ///< The page answers a script.
    GCallback connected[4];               ///< The handlers connected, in order.
    const char* connected_names[4];       ///< The signals they were connected to.
    size_t connected_count;               ///< How many were connected.
    GSourceFunc timeout_function;         ///< The function the last timeout runs.
    gpointer timeout_data;                ///< Its argument.
    guint timeout_interval;               ///< Its seconds.
    size_t timeout_count;                 ///< How many timeouts were added.
    GUnixFDSourceFunc fd_function;        ///< The function the file descriptor source runs.
    gint fd_added;                        ///< Its descriptor, or -1.
    size_t loops_run;                     ///< How many main loops ran.
    bool feature_disabled;                ///< The feature was switched off.
    const char* script_run;               ///< The script run.
    GAsyncReadyCallback script_callback;  ///< The function its outcome goes to.
    const char* loaded_uri;               ///< The page loaded.
};

/** What the mocks answer and record. */
extern struct kiosk_browser_mock browser_mock;

/** Zero what the mocks answer and record. */
void mock_reset(void);

/**
 * open: opens the scratch file MOCK_ACTIVE for the console switch file, unless it does not exist; any other path
 * fails.
 * @param path The path.
 * @param flags The flags.
 * @return The descriptor, or -1.
 */
int32_t mock_open(const char* path, int32_t flags);

/**
 * poll: returns at once, and at the call browser_mock.poll_switches_at writes "tty1" to the console switch file.
 * @param fds The descriptors.
 * @param count How many.
 * @param timeout The milliseconds to wait.
 * @return 0.
 */
int32_t mock_poll(struct pollfd* fds, nfds_t count, int32_t timeout);

#endif
