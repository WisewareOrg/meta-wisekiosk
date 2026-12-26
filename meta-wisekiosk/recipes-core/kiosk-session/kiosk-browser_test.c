/* Unit tests for files/kiosk-browser.c, the file the recipe compiles, included whole.
 *
 * GLib, WPE WebKit and systemd's notification calls are mocks (mocks/) that record what the program asks of them in
 * browser_mock and answer as the case says; the console switch file is a scratch file the case writes. open and poll
 * are redirected by the macros before the include to the mocks of mocks/kiosk-browser_mock.c. exit is the C
 * library's: each case runs in a child (testing/case.h), which judges how the program ended and what it wrote.
 * A name redirected by an object-like macro reaches its mock from test code too; where the real call is wanted, the
 * redirection is function-like and the call is written (name)(...), as the real open is here.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <glib-unix.h>
#include <systemd/sd-daemon.h>
#include <wpe/webkit.h>

#include "case.h"
#include "kiosk-browser_mock.h"

#define poll mock_poll
#define open(path, flags) mock_open(path, flags)
#define main(argc, argv) kiosk_browser_main(argc, argv)
#include "files/kiosk-browser.c"

/* The program's start, the console in front (tty2), and WebKit with the damage feature. */
static void reset(void) {
    mock_reset();
    url = NULL;
    failed = FALSE;
    logged = FALSE;
    browser_mock.active_exists = true;
    case_put(MOCK_ACTIVE, "tty2\n");
    browser_mock.has_damage_feature = true;
    browser_mock.fd_added = -1;
}

static int32_t run_main(int32_t argc, const char* second) {
    char* argv[3] = {(char*)"kiosk-browser", (char*)second, (char*)"extra"};

    return kiosk_browser_main(argc, argv);
}

static void test_load(size_t row) {
    gboolean removed;

    (void)row;
    reset();
    url = "http://localhost:8080";

    removed = load(&browser_mock.view_object);

    CHECK(removed == G_SOURCE_REMOVE && strcmp(browser_mock.loaded_uri, "http://localhost:8080") == 0);
}

static void test_die(size_t row) {
    (void)row;
    reset();

    die("why");
}

static void test_load_failed(size_t row) {
    GError cancelled = {.domain = WEBKIT_NETWORK_ERROR, .code = WEBKIT_NETWORK_ERROR_CANCELLED, .message = "cancelled"};
    GError refused = {.domain = WEBKIT_NETWORK_ERROR, .code = 99, .message = "refused"};
    GError other_domain = {.domain = 77, .code = WEBKIT_NETWORK_ERROR_CANCELLED, .message = "other"};
    gboolean handled;

    (void)row;
    reset();
    assert(failed == FALSE && logged == FALSE && browser_mock.notices[0] == '\0');

    handled = on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &cancelled);
    CHECK(handled == FALSE);
    CHECK(failed == TRUE && logged == FALSE && browser_mock.timeout_count == 0 && browser_mock.notices[0] == '\0');

    handled = on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &refused);
    CHECK(handled == FALSE);
    CHECK(logged == TRUE && browser_mock.timeout_count == 1 && browser_mock.timeout_interval == 5 &&
          browser_mock.timeout_function == load && browser_mock.timeout_data == &browser_mock.view_object);
    CHECK(strcmp(browser_mock.notices, "STATUS=load failed: refused\n") == 0);

    handled = on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED, (char*)"http://x", &other_domain);
    CHECK(handled == FALSE);
    CHECK(browser_mock.timeout_count == 2 && strstr(browser_mock.notices, "STATUS=load failed: other\n") != NULL);
}

static void test_load_changed(size_t row) {
    (void)row;
    reset();
    browser_mock.title = "Page";
    failed = TRUE;
    logged = TRUE;
    assert(browser_mock.notices[0] == '\0');

    on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_STARTED);
    CHECK(failed == FALSE && logged == TRUE && browser_mock.notices[0] == '\0');

    on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED);
    CHECK(logged == FALSE && strcmp(browser_mock.notices, "STATUS=loaded Page\n") == 0);

    browser_mock.notices[0] = '\0';
    logged = TRUE;
    failed = TRUE;
    on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED);
    CHECK(logged == TRUE && browser_mock.notices[0] == '\0');

    failed = FALSE;
    browser_mock.title = NULL;
    on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED);
    browser_mock.title = "";
    on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED);
    CHECK(logged == TRUE && browser_mock.notices[0] == '\0');
}

static void test_terminated(size_t row) {
    (void)row;
    reset();

    on_terminated(&browser_mock.view_object, WEBKIT_WEB_PROCESS_CRASHED);
}

/* ask registers on_answer as the script's callback; the case then calls on_answer as WebKit would. */
static void test_answers(size_t row) {
    gboolean continued;

    (void)row;
    reset();
    assert(browser_mock.notices[0] == '\0' && !browser_mock.answers);

    continued = ask(&browser_mock.view_object);
    CHECK(continued == G_SOURCE_CONTINUE);
    CHECK(strcmp(browser_mock.script_run, "0") == 0 && browser_mock.script_callback == on_answer);

    on_answer((GObject*)&browser_mock.view_object, NULL, NULL);
    CHECK(browser_mock.notices[0] == '\0');
    browser_mock.answers = true;
    on_answer((GObject*)&browser_mock.view_object, NULL, NULL);
    CHECK(strcmp(browser_mock.notices, "WATCHDOG=1\n") == 0);
}

static void test_console(size_t row) {
    int32_t fd;
    int32_t closed;
    gboolean continued;

    (void)row;
    reset();
    fd = (open)(case_path(MOCK_ACTIVE), O_RDONLY);
    assert(fd >= 0);

    CHECK(on_vt1(fd) == 0);
    case_put(MOCK_ACTIVE, "tty1\n");
    CHECK(on_vt1(fd) == 1);
    case_put(MOCK_ACTIVE, "tty12\n");
    CHECK(on_vt1(fd) == 0);
    case_put(MOCK_ACTIVE, "tty");
    CHECK(on_vt1(fd) == 0);
    case_put(MOCK_ACTIVE, "tty1\n");
    continued = on_switch(fd, G_IO_PRI, NULL);
    CHECK(continued == G_SOURCE_CONTINUE);
    closed = close(fd);
    CHECK(closed == 0);
    CHECK(on_vt1(-1) == 1);
}

static void test_switch_away(size_t row) {
    int32_t fd;

    (void)row;
    reset();
    fd = (open)(case_path(MOCK_ACTIVE), O_RDONLY);
    assert(fd >= 0);

    (void)on_switch(fd, G_IO_PRI, NULL);
}

static void test_usage(size_t row) {
    static const int32_t argcs[2] = {1, 3};

    assert(row < 2);
    reset();

    (void)run_main(argcs[row], "http://x");
}

static void test_waits_then_runs(size_t row) {
    int32_t status;

    (void)row;
    reset();
    browser_mock.poll_switches_at = 3;
    assert(browser_mock.fd_added == -1 && browser_mock.connected_count == 0);

    status = run_main(2, "http://localhost:8080");

    CHECK(status == 0);
    CHECK(browser_mock.poll_calls == 3 && strcmp(browser_mock.notices, "WATCHDOG=1\nWATCHDOG=1\nWATCHDOG=1\n") == 0);
    CHECK(strcmp(url, "http://localhost:8080") == 0 && strcmp(browser_mock.loaded_uri, url) == 0);
    CHECK(browser_mock.feature_disabled && browser_mock.connected_count == 3 && browser_mock.loops_run == 1);
    CHECK(strcmp(browser_mock.connected_names[0], "load-failed") == 0 &&
          browser_mock.connected[0] == G_CALLBACK(on_load_failed));
    CHECK(strcmp(browser_mock.connected_names[1], "load-changed") == 0 &&
          browser_mock.connected[1] == G_CALLBACK(on_load_changed));
    CHECK(strcmp(browser_mock.connected_names[2], "web-process-terminated") == 0 &&
          browser_mock.connected[2] == G_CALLBACK(on_terminated));
    CHECK(browser_mock.timeout_function == ask && browser_mock.timeout_interval == 5 &&
          browser_mock.timeout_data == &browser_mock.view_object);
    CHECK(browser_mock.fd_function == on_switch && browser_mock.fd_added >= 0);
}

static void test_vt1_at_start(size_t row) {
    int32_t status;

    (void)row;
    reset();
    case_put(MOCK_ACTIVE, "tty1\n");

    status = run_main(2, "http://x");

    CHECK(status == 0 && browser_mock.poll_calls == 0 && browser_mock.loops_run == 1);
}

static void test_no_switch_file(size_t row) {
    int32_t status;

    (void)row;
    reset();
    browser_mock.active_exists = false;

    status = run_main(2, "http://x");

    CHECK(status == 0 && browser_mock.poll_calls == 0 && browser_mock.loops_run == 1 && browser_mock.fd_added == -1);
}

static void test_no_damage_feature(size_t row) {
    (void)row;
    reset();
    case_put(MOCK_ACTIVE, "tty1\n");
    browser_mock.has_damage_feature = false;

    (void)run_main(2, "http://x");
}

/* A case: its body, its row, and how it must end. */
struct browser_case {
    const char* name;
    void (*body)(size_t row);
    size_t row;
    struct case_expected expected;
};

#define RETURNS {.exits = false}
#define EXITS(code, text) {.exits = true, .status = (code), .err = (text)}
#define USAGE "kiosk-browser: usage: kiosk-browser URL\n"

int32_t(main)(void) {
    static const struct browser_case cases[] = {
        {"load", test_load, 0, RETURNS},
        {"die", test_die, 0, EXITS(1, "kiosk-browser: why\n")},
        {"load failed",
         test_load_failed,
         0,
         {.exits = false, .err = "kiosk-browser: load of http://x failed: refused, retrying every 5 s\n"}},
        {"load changed", test_load_changed, 0, RETURNS},
        {"terminated", test_terminated, 0, EXITS(1, "kiosk-browser: the web process ended\n")},
        {"answers", test_answers, 0, RETURNS},
        {"console", test_console, 0, RETURNS},
        {"switch away", test_switch_away, 0, EXITS(0, NULL)},
        {"usage, argc 1", test_usage, 0, EXITS(1, USAGE)},
        {"usage, argc 3", test_usage, 1, EXITS(1, USAGE)},
        {"waits then runs", test_waits_then_runs, 0, RETURNS},
        {"vt1 at start", test_vt1_at_start, 0, RETURNS},
        {"no switch file", test_no_switch_file, 0, RETURNS},
        {"no damage feature", test_no_damage_feature, 0,
         EXITS(1, "kiosk-browser: this WebKit has no PropagateDamagingInformation\n")},
    };

    case_setup("kiosk-browser");
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        assert(cases[i].name != NULL && cases[i].body != NULL);
        case_assert(cases[i].name, cases[i].body, cases[i].row, cases[i].expected);
    }
    return case_finish();
}
