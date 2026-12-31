/** Mock of systemd's notification calls kiosk-browser makes. kiosk-browser_mock.c defines them. */
#ifndef MOCK_SD_DAEMON_H
#define MOCK_SD_DAEMON_H

#include <stdint.h>

/**
 * Send a status to the service manager.
 * @param unset_environment Whether to unset the environment variable.
 * @param state The text to send.
 * @return A positive number if sent.
 */
int32_t sd_notify(int32_t unset_environment, const char* state);

/**
 * Send a formatted status to the service manager.
 * @param unset_environment Whether to unset the environment variable.
 * @param format The printf format of the text.
 * @return A positive number if sent.
 */
int32_t sd_notifyf(int32_t unset_environment, const char* format, ...);

#endif
