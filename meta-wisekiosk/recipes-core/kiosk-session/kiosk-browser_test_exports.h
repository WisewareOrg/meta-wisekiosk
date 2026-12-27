/** What kiosk-browser_test_exports.c gives kiosk-browser_test.cpp of files/kiosk-browser.c. */
#ifndef KIOSK_BROWSER_TEST_EXPORTS_H
#define KIOSK_BROWSER_TEST_EXPORTS_H

#include <glib-unix.h>
#include <wpe/webkit.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * The program's main, renamed.
 * @param argc The argument count.
 * @param argv The arguments.
 * @return Its exit status, where it returns.
 */
int kiosk_browser_main(int argc, char** argv);

/** The program's url: the page it shows. */
extern const char** const kiosk_browser_url;
/** The program's failed: the load under way failed or was cancelled. */
extern gboolean* const kiosk_browser_failed;
/** The program's logged: a failure has been logged since a page last loaded. */
extern gboolean* const kiosk_browser_logged;

/**
 * The program's die.
 * @param why The reason printed.
 */
void kiosk_browser_die(const char* why) __attribute__((noreturn));

/**
 * The program's load.
 * @param view The view.
 * @return What the timeout source is told.
 */
gboolean kiosk_browser_load(gpointer view);

/**
 * The program's on_load_failed.
 * @param view The view.
 * @param event The stage of the load.
 * @param uri The page that failed.
 * @param error Why.
 * @return Whether the failure was handled.
 */
gboolean kiosk_browser_on_load_failed(WebKitWebView* view, WebKitLoadEvent event, char* uri, GError* error);

/**
 * The program's on_load_changed.
 * @param view The view.
 * @param event The stage of the load.
 */
void kiosk_browser_on_load_changed(WebKitWebView* view, WebKitLoadEvent event);

/**
 * The program's on_terminated.
 * @param view The view.
 * @param reason Why the web process ended.
 */
void kiosk_browser_on_terminated(WebKitWebView* view, WebKitWebProcessTerminationReason reason);

/**
 * The program's on_answer.
 * @param view The view.
 * @param result The script's outcome.
 * @param data Nothing.
 */
void kiosk_browser_on_answer(GObject* view, GAsyncResult* result, gpointer data);

/**
 * The program's ask.
 * @param view The view.
 * @return What the timeout source is told.
 */
gboolean kiosk_browser_ask(gpointer view);

/**
 * The program's on_vt1.
 * @param active The console switch file's descriptor.
 * @return Whether vt1 is in front.
 */
gboolean kiosk_browser_on_vt1(int active);

/**
 * The program's on_switch.
 * @param active The console switch file's descriptor.
 * @param condition What the source waited for.
 * @param data Nothing.
 * @return What the file descriptor source is told.
 */
gboolean kiosk_browser_on_switch(int active, GIOCondition condition, gpointer data);

/** The address of on_load_failed, as G_CALLBACK gives it to g_signal_connect. */
extern void (*const kiosk_browser_on_load_failed_address)(void);
/** The address of on_load_changed, as G_CALLBACK gives it to g_signal_connect. */
extern void (*const kiosk_browser_on_load_changed_address)(void);
/** The address of on_terminated, as G_CALLBACK gives it to g_signal_connect. */
extern void (*const kiosk_browser_on_terminated_address)(void);
/** The address of load, as a timeout source runs it. */
extern gboolean (*const kiosk_browser_load_address)(gpointer data);
/** The address of ask, as a timeout source runs it. */
extern gboolean (*const kiosk_browser_ask_address)(gpointer data);
/** The address of on_switch, as a file descriptor source runs it. */
extern gboolean (*const kiosk_browser_on_switch_address)(gint fd, GIOCondition condition, gpointer data);
/** The address of on_answer, as a script's outcome goes to it. */
extern void (*const kiosk_browser_on_answer_address)(GObject* source, GAsyncResult* result, gpointer data);

#ifdef __cplusplus
}
#endif

#endif
