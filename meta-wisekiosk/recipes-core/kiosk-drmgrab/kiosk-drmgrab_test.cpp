/* Unit tests for files/kiosk-drmgrab.c, linked through kiosk-drmgrab_test_exports.c. The mocks answer from
 * drmgrab_mock, which each test sets to a scenario before it runs the tool. Each failure exits or aborts, so it runs
 * in a child process (streams::capture_in_child), and the test reads how the child ended and what it wrote.
 */
#include <stdlib.h>

#include <csignal>
#include <cstdint>
#include <filesystem>
#include <string>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "kiosk-drmgrab_mock.h"
#include "kiosk-drmgrab_test_exports.h"
#include "streams.hpp"

namespace {

constexpr uint32_t PLANE_OFFSET = 16;
/* The header line the good scenario's framebuffer gives. */
const std::string HEADER = "800 480 3200 XR24 72057594037927935\n";
/* The good scenario's buffer from PLANE_OFFSET, less its last byte. */
const std::string IMAGE_LESS_LAST = "qrstuvwxyzabcdefghijklmnopqrstuvwxyzabcdefghijk";

/* The good scenario: the third CRTC is lit and shows buffer 9, an 800x480 XR24 frame whose plane starts at
 * PLANE_OFFSET in a buffer of BUFFER_SIZE bytes. Each test has its own scratch directory. */
class KioskDrmgrab : public testing::Test {
  protected:
    void SetUp() override {
        std::string pattern = testing::TempDir() + "kiosk-drmgrab-XXXXXX";

        ASSERT_NE(mkdtemp(pattern.data()), nullptr) << "the scratch directory under " << testing::TempDir();
        dir_ = pattern;
        mock_reset();
        for (size_t i = 0; i < BUFFER_SIZE; i++)
            drmgrab_mock.buffer_bytes[i] = static_cast<char>('a' + i % 26);
        resources_.count_crtcs = 3;
        resources_.crtcs = crtc_ids_;
        framebuffer_.width = 800;
        framebuffer_.height = 480;
        framebuffer_.pixel_format = 0x34325258;
        framebuffer_.modifier = 72057594037927935ULL;
        framebuffer_.handles[0] = 11;
        framebuffer_.pitches[0] = 3200;
        framebuffer_.offsets[0] = PLANE_OFFSET;
        drmgrab_mock.card = 5;
        drmgrab_mock.resources = &resources_;
        drmgrab_mock.crtcs[0] = &idle_;
        drmgrab_mock.crtcs[1] = &dark_;
        drmgrab_mock.crtcs[2] = &lit_;
        drmgrab_mock.fb = &framebuffer_;
        drmgrab_mock.end = BUFFER_SIZE;
    }

    void TearDown() override { (void)std::filesystem::remove_all(dir_); }

    std::string dir_;
    uint32_t crtc_ids_[4] = {0, 1, 2, 3};
    drmModeCrtc lit_ = {9, 1};
    drmModeCrtc idle_ = {5, 0};
    drmModeCrtc dark_ = {0, 1};
    drmModeRes resources_ = {};
    drmModeFB2 framebuffer_ = {};
};

TEST_F(KioskDrmgrab, WritesTheFrameThePanelScansOut) {
    int32_t status = -1;

    const streams::Written written = streams::capture(dir_, [&status] { status = kiosk_drmgrab_main(); });

    EXPECT_EQ(status, 0) << "main's status, where the frame was written";
    EXPECT_EQ(written.out, HEADER + IMAGE_LESS_LAST + "l") << "stdout: the header line, then the plane's bytes";
    EXPECT_EQ(written.err, "") << "stderr, where nothing failed";
    EXPECT_TRUE(drmgrab_mock.dropped_master) << "whether the tool gave up the master role the open made it";
    EXPECT_EQ(drmgrab_mock.requested, 9U) << "the framebuffer described: the one the lit CRTC shows";
}

/* Each way the tool fails. */
enum class Fault {
    OPEN,
    RESOURCES,
    NO_CRTCS,
    NEGATIVE_CRTC_COUNT,
    CRTC_MISSING,
    CRTC_IDLE,
    CRTC_DARK,
    FRAMEBUFFER,
    HANDLE,
    EXPORT,
    LSEEK,
    BEFORE_PLANE,
    MMAP,
    MALLOC,
    IOCTL,
    SHORT_WRITE,
    FLUSH,
};

/* A fault, and what the tool writes before it exits 1. */
struct Failure {
    const char* name;
    Fault fault;
    std::string out;
    std::string err;
};

class KioskDrmgrabDeathTest : public KioskDrmgrab, public testing::WithParamInterface<Failure> {
  protected:
    void apply(Fault fault) {
        switch (fault) {
            case Fault::OPEN:
                drmgrab_mock.card = -1;
                break;
            case Fault::RESOURCES:
                drmgrab_mock.resources = nullptr;
                break;
            case Fault::NO_CRTCS:
                resources_.count_crtcs = 0;
                break;
            case Fault::NEGATIVE_CRTC_COUNT:
                resources_.count_crtcs = -1;
                resources_.crtcs = nullptr;
                break;
            case Fault::CRTC_MISSING:
                drmgrab_mock.crtcs[2] = nullptr;
                break;
            case Fault::CRTC_IDLE:
                drmgrab_mock.crtcs[2] = &idle_;
                break;
            case Fault::CRTC_DARK:
                drmgrab_mock.crtcs[2] = &dark_;
                break;
            case Fault::FRAMEBUFFER:
                drmgrab_mock.fb = nullptr;
                break;
            case Fault::HANDLE:
                framebuffer_.handles[0] = 0;
                break;
            case Fault::EXPORT:
                drmgrab_mock.export_status = -1;
                break;
            case Fault::LSEEK:
                drmgrab_mock.end = -1;
                break;
            case Fault::BEFORE_PLANE:
                drmgrab_mock.end = PLANE_OFFSET - 1;
                break;
            case Fault::MMAP:
                drmgrab_mock.map_fails = true;
                break;
            case Fault::MALLOC:
                drmgrab_mock.malloc_fails = true;
                break;
            case Fault::IOCTL:
                drmgrab_mock.ioctl_status = -1;
                break;
            case Fault::SHORT_WRITE:
                drmgrab_mock.short_write = true;
                break;
            case Fault::FLUSH:
                drmgrab_mock.flush_status = -1;
                break;
        }
    }
};

TEST_P(KioskDrmgrabDeathTest, ExitsOneWithTheReason) {
    const Failure& failure = GetParam();
    apply(failure.fault);

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_drmgrab_main(); });

    EXPECT_EQ(ended.exit_code, 1) << "the status the tool exited with";
    EXPECT_EQ(ended.written.err, failure.err) << "stderr: the reason";
    EXPECT_EQ(ended.written.out, failure.out) << "stdout, up to the failure";
}

const std::string NO_FRAME = "kiosk-drmgrab: the panel is driven at no mode, or shows no buffer\n";

INSTANTIATE_TEST_SUITE_P(
    EachFault,
    KioskDrmgrabDeathTest,
    testing::Values(
        Failure{"open", Fault::OPEN, "", "kiosk-drmgrab: /dev/dri/card0: No such file or directory\n"},
        Failure{"no_resources", Fault::RESOURCES, "", "kiosk-drmgrab: no display resources: Permission denied\n"},
        Failure{"no_CRTCs", Fault::NO_CRTCS, "", NO_FRAME},
        Failure{"negative_CRTC_count", Fault::NEGATIVE_CRTC_COUNT, "", NO_FRAME},
        Failure{"CRTC_missing", Fault::CRTC_MISSING, "", NO_FRAME},
        Failure{"CRTC_idle", Fault::CRTC_IDLE, "", NO_FRAME},
        Failure{"CRTC_dark", Fault::CRTC_DARK, "", NO_FRAME},
        Failure{"no_framebuffer", Fault::FRAMEBUFFER, "", "kiosk-drmgrab: describe the buffer: Invalid argument\n"},
        Failure{"no_handle", Fault::HANDLE, "", "kiosk-drmgrab: the driver gives this user no handle to the buffer\n"},
        Failure{"export", Fault::EXPORT, "", "kiosk-drmgrab: export the buffer: No such file or directory\n"},
        Failure{"lseek", Fault::LSEEK, "", "kiosk-drmgrab: size the buffer: Illegal seek\n"},
        Failure{"ends_before_its_plane", Fault::BEFORE_PLANE, "",
                "kiosk-drmgrab: the buffer ends before its first plane\n"},
        Failure{"mmap", Fault::MMAP, "", "kiosk-drmgrab: map the buffer: Cannot allocate memory\n"},
        Failure{"malloc", Fault::MALLOC, "", "kiosk-drmgrab: map the buffer: Cannot allocate memory\n"},
        Failure{"ioctl", Fault::IOCTL, "", "kiosk-drmgrab: wait for the buffer: Device or resource busy\n"},
        Failure{"short_write", Fault::SHORT_WRITE, HEADER + IMAGE_LESS_LAST,
                "kiosk-drmgrab: write the buffer: No space left on device\n"},
        Failure{"flush", Fault::FLUSH, HEADER + IMAGE_LESS_LAST + "l",
                "kiosk-drmgrab: write the buffer: Input/output error\n"}),
    [](const testing::TestParamInfo<Failure>& info) { return std::string(info.param.name); });

/* A libdrm output the tool asserts on, broken: the tool aborts, and stderr names the function that asserted. */
class KioskDrmgrabAssertDeathTest : public KioskDrmgrab {};

TEST_F(KioskDrmgrabAssertDeathTest, ACountWithNoCrtcTableAborts) {
    resources_.crtcs = nullptr;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_drmgrab_main(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("scanned_out")) << "stderr: scanned_out's assertion";
}

}  // namespace
