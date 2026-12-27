/* The unit kiosk-browser_test.cpp tests: files/kiosk-browser.c, the file the recipe compiles, included whole, with
 * open and poll redirected by the macros before the include to the mocks of mocks/kiosk-browser_mock.c, and main
 * renamed kiosk_browser_main. GLib, WPE WebKit and systemd's notification calls are mocks (mocks/). Below the include,
 * each static the test reaches is exported as kiosk-browser_test_exports.h declares. The headers the file includes
 * come first, so the macros rename only the file's own calls.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <glib-unix.h>
#include <systemd/sd-daemon.h>
#include <wpe/webkit.h>

#include "kiosk-browser_mock.h"
#include "kiosk-browser_test_exports.h"

#define poll mock_poll
#define open(path, flags) mock_open(path, flags)
#define main(argc, argv) kiosk_browser_main(argc, argv)
#include "files/kiosk-browser.c"

const char** const kiosk_browser_url = &url;
gboolean* const kiosk_browser_failed = &failed;
gboolean* const kiosk_browser_logged = &logged;

void kiosk_browser_die(const char* why) {
    die(why);
}

gboolean kiosk_browser_load(gpointer view) {
    return load(view);
}

gboolean kiosk_browser_on_load_failed(WebKitWebView* view, WebKitLoadEvent event, char* uri, GError* error) {
    return on_load_failed(view, event, uri, error);
}

void kiosk_browser_on_load_changed(WebKitWebView* view, WebKitLoadEvent event) {
    on_load_changed(view, event);
}

void kiosk_browser_on_terminated(WebKitWebView* view, WebKitWebProcessTerminationReason reason) {
    on_terminated(view, reason);
}

void kiosk_browser_on_answer(GObject* view, GAsyncResult* result, gpointer data) {
    on_answer(view, result, data);
}

gboolean kiosk_browser_ask(gpointer view) {
    return ask(view);
}

gboolean kiosk_browser_on_vt1(int active) {
    return on_vt1(active);
}

gboolean kiosk_browser_on_switch(int active, GIOCondition condition, gpointer data) {
    return on_switch(active, condition, data);
}

void (*const kiosk_browser_on_load_failed_address)(void) = G_CALLBACK(on_load_failed);
void (*const kiosk_browser_on_load_changed_address)(void) = G_CALLBACK(on_load_changed);
void (*const kiosk_browser_on_terminated_address)(void) = G_CALLBACK(on_terminated);
gboolean (*const kiosk_browser_load_address)(gpointer data) = load;
gboolean (*const kiosk_browser_ask_address)(gpointer data) = ask;
gboolean (*const kiosk_browser_on_switch_address)(gint fd, GIOCondition condition, gpointer data) = on_switch;
void (*const kiosk_browser_on_answer_address)(GObject* source, GAsyncResult* result, gpointer data) = on_answer;
