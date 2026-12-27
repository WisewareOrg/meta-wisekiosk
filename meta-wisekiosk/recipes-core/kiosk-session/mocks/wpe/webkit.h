/** Mock of the WPE WebKit types and calls kiosk-browser uses. kiosk-browser_mock.c defines the calls. */
#ifndef MOCK_WPE_WEBKIT_H
#define MOCK_WPE_WEBKIT_H

#include <glib-unix.h>

#ifdef __cplusplus
extern "C" {
#endif

/** A web view. */
typedef struct _WebKitWebView {
    uint8_t unused;  ///< Nothing.
} WebKitWebView;

/** A web view's settings. */
typedef struct _WebKitSettings {
    uint8_t unused;  ///< Nothing.
} WebKitSettings;

/** A network session. */
typedef struct _WebKitNetworkSession {
    uint8_t unused;  ///< Nothing.
} WebKitNetworkSession;

/** One experimental feature. */
typedef struct _WebKitFeature {
    uint8_t unused;  ///< Nothing.
} WebKitFeature;

/** The features of a WebKit. */
typedef struct _WebKitFeatureList {
    uint8_t unused;  ///< Nothing.
} WebKitFeatureList;

/** A JavaScript value. */
typedef struct _JSCValue {
    uint8_t unused;  ///< Nothing.
} JSCValue;

/** The stages of a load. */
typedef enum {
    WEBKIT_LOAD_STARTED,     ///< The load began.
    WEBKIT_LOAD_REDIRECTED,  ///< The request was redirected.
    WEBKIT_LOAD_COMMITTED,   ///< The first data arrived.
    WEBKIT_LOAD_FINISHED     ///< The load ended, whether it worked or not.
} WebKitLoadEvent;

/** Why a web process ended. */
typedef enum {
    WEBKIT_WEB_PROCESS_CRASHED  ///< It crashed.
} WebKitWebProcessTerminationReason;

/** The type of a web view. */
#define WEBKIT_TYPE_WEB_VIEW 1UL
/** The domain of a network error. */
#define WEBKIT_NETWORK_ERROR 2U
/** The code of a load that failed. */
#define WEBKIT_NETWORK_ERROR_FAILED 399
/** The code of a load that was cancelled. */
#define WEBKIT_NETWORK_ERROR_CANCELLED 302
/** Cast an object to a web view. */
#define WEBKIT_WEB_VIEW(object) ((WebKitWebView*)(object))

/**
 * Load a page.
 * @param view The view.
 * @param uri The page's address.
 */
void webkit_web_view_load_uri(WebKitWebView* view, const char* uri);

/**
 * The title of the page shown.
 * @param view The view.
 * @return The title, or null.
 */
const char* webkit_web_view_get_title(WebKitWebView* view);

/** The arguments of one webkit_web_view_evaluate_javascript call, in WebKit's order and types. */
struct mock_evaluate_javascript_call {
    WebKitWebView* view;        ///< The view.
    const char* script;         ///< The script.
    gssize length;              ///< Its length, or -1 for a terminated string.
    const char* world;          ///< The world to run it in, or null.
    const char* source;         ///< The source name, or null.
    GCancellable* cancellable;  ///< A cancellation, or null.
    void (*callback)(GObject* source, GAsyncResult* result, gpointer data);  ///< Called with the outcome.
    gpointer data;                                                           ///< The callback's argument.
};

/**
 * Run JavaScript in the page.
 * @param call The arguments of webkit_web_view_evaluate_javascript.
 */
void mock_evaluate_javascript(struct mock_evaluate_javascript_call call);

/**
 * Run JavaScript in the page: WebKit's eight arguments, passed to mock_evaluate_javascript as one call, each converted
 * to its member's type as an argument would be to its parameter's. The parameters are named apart from the members,
 * since a parameter's name would also replace the designator after the dot.
 */
#define webkit_web_view_evaluate_javascript(the_view, the_script, the_length, the_world, the_source, the_cancellable, \
                                            the_callback, the_data)                                                   \
    mock_evaluate_javascript((struct mock_evaluate_javascript_call){.view = (the_view),                               \
                                                                    .script = (the_script),                           \
                                                                    .length = (the_length),                           \
                                                                    .world = (the_world),                             \
                                                                    .source = (the_source),                           \
                                                                    .cancellable = (the_cancellable),                 \
                                                                    .callback = (the_callback),                       \
                                                                    .data = (the_data)})

/**
 * Take the value of a finished script.
 * @param view The view.
 * @param result The outcome.
 * @param error Receives an error, or null.
 * @return The value, or null if the script failed.
 */
JSCValue* webkit_web_view_evaluate_javascript_finish(WebKitWebView* view, GAsyncResult* result, GError** error);

/**
 * Make settings with properties.
 * @param first The first property's name, then its value, and so on to a null name.
 * @return The settings.
 */
WebKitSettings* webkit_settings_new_with_settings(const char* first, ...);

/**
 * All the features of this WebKit.
 * @return The list.
 */
WebKitFeatureList* webkit_settings_get_all_features(void);

/**
 * Find a feature by name.
 * @param features The list.
 * @param name The feature's name.
 * @return The feature, or null.
 */
WebKitFeature* webkit_feature_list_find(WebKitFeatureList* features, const char* name);

/**
 * Switch a feature on or off.
 * @param settings The settings.
 * @param feature The feature.
 * @param enabled Whether it is on.
 */
void webkit_settings_set_feature_enabled(WebKitSettings* settings, WebKitFeature* feature, gboolean enabled);

/**
 * Make a session that keeps nothing.
 * @return The session.
 */
WebKitNetworkSession* webkit_network_session_new_ephemeral(void);

#ifdef __cplusplus
}
#endif

#endif
