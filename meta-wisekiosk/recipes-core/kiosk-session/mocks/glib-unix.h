/** Mock of the GLib types and calls kiosk-browser uses. kiosk-browser_mock.c defines the calls. */
#ifndef MOCK_GLIB_UNIX_H
#define MOCK_GLIB_UNIX_H

#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

/** GLib's integer. */
typedef int32_t gint;
/** GLib's boolean. */
typedef gint gboolean;
/** GLib's untyped pointer. */
typedef void* gpointer;
/** GLib's unsigned integer. */
typedef uint32_t guint;
/** GLib's unsigned long, as wide as a pointer on Linux. */
typedef uintptr_t gulong;
/** GLib's signed size. */
typedef ssize_t gssize;
/** GLib's type identifier. */
typedef size_t GType;
/** GLib's error domain. */
typedef uint32_t GQuark;
/** The false value. */
#define FALSE 0
/** The true value. */
#define TRUE 1
/** A source function's return value that removes the source. */
#define G_SOURCE_REMOVE FALSE
/** A source function's return value that keeps the source. */
#define G_SOURCE_CONTINUE TRUE

/** What a file descriptor source waits for. */
typedef enum {
    G_IO_PRI = 2  ///< Urgent data to read.
} GIOCondition;

/** An error GLib reports. */
typedef struct {
    GQuark domain;  ///< The error's domain.
    gint code;      ///< The error's code in its domain.
    char* message;  ///< What went wrong.
} GError;

/** The object every GLib type derives from. */
typedef struct _GObject {
    uint8_t unused;  ///< Nothing.
} GObject;

/** The outcome of an asynchronous call. */
typedef struct _GAsyncResult {
    uint8_t unused;  ///< Nothing.
} GAsyncResult;

/** A main loop. */
typedef struct _GMainLoop {
    uint8_t unused;  ///< Nothing.
} GMainLoop;

/** A function a timeout runs. */
typedef gboolean (*GSourceFunc)(gpointer data);
/** A function a file descriptor source runs. */
typedef gboolean (*GUnixFDSourceFunc)(gint fd, GIOCondition condition, gpointer data);
/** A function that finishes an asynchronous call. */
typedef void (*GAsyncReadyCallback)(GObject* source, GAsyncResult* result, gpointer data);
/** A signal handler, to be cast back to its own type. */
typedef void (*GCallback)(void);

/** Cast a function to a signal handler. */
#define G_CALLBACK(function) ((GCallback)(function))
/** Declare a pointer that GLib frees at the end of its scope; the mock does not free. */
#define g_autoptr(type) type*

/**
 * Print to standard error.
 * @param format The printf format.
 */
void g_printerr(const char* format, ...);

/**
 * Whether an error is of a domain and code.
 * @param error The error.
 * @param domain The domain.
 * @param code The code.
 * @return Whether it is.
 */
gboolean g_error_matches(const GError* error, GQuark domain, gint code);

/**
 * Run a function after a number of seconds, and again every time it returns true.
 * @param interval The seconds.
 * @param function The function.
 * @param data Its argument.
 * @return The source's identifier.
 */
guint g_timeout_add_seconds(guint interval, GSourceFunc function, gpointer data);

/**
 * Run a function when a file descriptor has a condition.
 * @param fd The descriptor.
 * @param condition The condition.
 * @param function The function.
 * @param data Its argument.
 * @return The source's identifier.
 */
guint g_unix_fd_add(gint fd, GIOCondition condition, GUnixFDSourceFunc function, gpointer data);

/**
 * Connect a handler to a signal.
 * @param instance The object.
 * @param signal The signal's name.
 * @param handler The handler.
 * @param data Its argument.
 * @return The connection's identifier.
 */
gulong g_signal_connect(gpointer instance, const char* signal, GCallback handler, gpointer data);

/**
 * Make an object with properties.
 * @param type The object's type.
 * @param first The first property's name, then its value, and so on to a null name.
 * @return The object.
 */
gpointer g_object_new(GType type, const char* first, ...);

/**
 * Make a main loop.
 * @param context The context, or null for the default.
 * @param running Whether it is already running.
 * @return The loop.
 */
GMainLoop* g_main_loop_new(gpointer context, gboolean running);

/**
 * Run a main loop until it quits.
 * @param loop The loop.
 */
void g_main_loop_run(GMainLoop* loop);

#endif
