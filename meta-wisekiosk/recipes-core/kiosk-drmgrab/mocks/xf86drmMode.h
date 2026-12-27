/** Mock of libdrm's mode-setting header: the types and calls kiosk-drmgrab uses, which kiosk-drmgrab_mock.c defines. */
#ifndef MOCK_XF86DRMMODE_H
#define MOCK_XF86DRMMODE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** The display resources of a card. */
typedef struct _drmModeRes {
    int32_t count_crtcs;  ///< How many scanout engines there are.
    uint32_t* crtcs;      ///< Their identifiers.
} drmModeRes;

/** One scanout engine. */
typedef struct _drmModeCrtc {
    uint32_t buffer_id;  ///< The framebuffer it scans out, or 0.
    int32_t mode_valid;  ///< Whether it is driven at a mode.
} drmModeCrtc;

/** A framebuffer's description. */
typedef struct _drmModeFB2 {
    uint32_t width;         ///< Width in pixels.
    uint32_t height;        ///< Height in pixels.
    uint32_t pixel_format;  ///< The four-character pixel format.
    uint64_t modifier;      ///< The layout modifier.
    uint32_t handles[4];    ///< The handle of each plane's buffer.
    uint32_t pitches[4];    ///< The bytes per row of each plane.
    uint32_t offsets[4];    ///< The byte offset of each plane.
} drmModeFB2;

/**
 * Read a card's display resources.
 * @param fd The card's descriptor.
 * @return The resources, or NULL.
 */
drmModeRes* drmModeGetResources(int32_t fd);

/**
 * Read one scanout engine.
 * @param fd The card's descriptor.
 * @param crtcId Its identifier.
 * @return The engine, or NULL.
 */
drmModeCrtc* drmModeGetCrtc(int32_t fd, uint32_t crtcId);

/**
 * Read a framebuffer's description.
 * @param fd The card's descriptor.
 * @param bufferId The framebuffer's identifier.
 * @return The description, or NULL.
 */
drmModeFB2* drmModeGetFB2(int32_t fd, uint32_t bufferId);

#ifdef __cplusplus
}
#endif

#endif
