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
#include "rows.hpp"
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

class KioskDrmgrabDeathTest;

/* A way the tool fails, and what it writes before it exits 1. */
struct Failure {
    const char* name;
    void (*const arrange)(KioskDrmgrabDeathTest&);
    std::string out;
    std::string err;
};

class KioskDrmgrabDeathTest : public KioskDrmgrab, public testing::WithParamInterface<Failure> {
  public:
    static void the_card_does_not_open(KioskDrmgrabDeathTest&) { drmgrab_mock.card = -1; }

    static void no_resources(KioskDrmgrabDeathTest&) { drmgrab_mock.resources = nullptr; }

    static void no_crtcs(KioskDrmgrabDeathTest& test) { test.resources_.count_crtcs = 0; }

    static void a_negative_crtc_count(KioskDrmgrabDeathTest& test) {
        test.resources_.count_crtcs = -1;
        test.resources_.crtcs = nullptr;
    }

    static void the_third_crtc_missing(KioskDrmgrabDeathTest&) { drmgrab_mock.crtcs[2] = nullptr; }

    static void the_third_crtc_idle(KioskDrmgrabDeathTest& test) { drmgrab_mock.crtcs[2] = &test.idle_; }

    static void the_third_crtc_dark(KioskDrmgrabDeathTest& test) { drmgrab_mock.crtcs[2] = &test.dark_; }

    static void no_framebuffer(KioskDrmgrabDeathTest&) { drmgrab_mock.fb = nullptr; }

    static void no_handle(KioskDrmgrabDeathTest& test) { test.framebuffer_.handles[0] = 0; }

    static void the_export_fails(KioskDrmgrabDeathTest&) { drmgrab_mock.export_status = -1; }

    static void the_lseek_fails(KioskDrmgrabDeathTest&) { drmgrab_mock.end = -1; }

    static void the_buffer_ends_before_its_plane(KioskDrmgrabDeathTest&) { drmgrab_mock.end = PLANE_OFFSET - 1; }

    static void the_map_fails(KioskDrmgrabDeathTest&) { drmgrab_mock.map_fails = true; }

    static void the_malloc_fails(KioskDrmgrabDeathTest&) { drmgrab_mock.malloc_fails = true; }

    static void the_ioctl_fails(KioskDrmgrabDeathTest&) { drmgrab_mock.ioctl_status = -1; }

    static void a_short_write(KioskDrmgrabDeathTest&) { drmgrab_mock.short_write = true; }

    static void the_flush_fails(KioskDrmgrabDeathTest&) { drmgrab_mock.flush_status = -1; }
};

TEST_P(KioskDrmgrabDeathTest, ExitsOneWithTheReason) {
    const Failure& failure = GetParam();
    failure.arrange(*this);

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_drmgrab_main(); });

    EXPECT_EQ(ended.exit_code, 1) << "the status the tool exited with";
    EXPECT_EQ(ended.written.err, failure.err) << "stderr: the reason";
    EXPECT_EQ(ended.written.out, failure.out) << "stdout, up to the failure";
}

const std::string NO_FRAME = "kiosk-drmgrab: the panel is driven at no mode, or shows no buffer\n";

const auto EACH_FAULT = testing::Values(
    Failure{"open", KioskDrmgrabDeathTest::the_card_does_not_open, "",
            "kiosk-drmgrab: /dev/dri/card0: No such file or directory\n"},
    Failure{"no_resources", KioskDrmgrabDeathTest::no_resources, "",
            "kiosk-drmgrab: no display resources: Permission denied\n"},
    Failure{"no_CRTCs", KioskDrmgrabDeathTest::no_crtcs, "", NO_FRAME},
    Failure{"negative_CRTC_count", KioskDrmgrabDeathTest::a_negative_crtc_count, "", NO_FRAME},
    Failure{"CRTC_missing", KioskDrmgrabDeathTest::the_third_crtc_missing, "", NO_FRAME},
    Failure{"CRTC_idle", KioskDrmgrabDeathTest::the_third_crtc_idle, "", NO_FRAME},
    Failure{"CRTC_dark", KioskDrmgrabDeathTest::the_third_crtc_dark, "", NO_FRAME},
    Failure{"no_framebuffer", KioskDrmgrabDeathTest::no_framebuffer, "",
            "kiosk-drmgrab: describe the buffer: Invalid argument\n"},
    Failure{"no_handle", KioskDrmgrabDeathTest::no_handle, "",
            "kiosk-drmgrab: the driver gives this user no handle to the buffer\n"},
    Failure{"export", KioskDrmgrabDeathTest::the_export_fails, "",
            "kiosk-drmgrab: export the buffer: No such file or directory\n"},
    Failure{"lseek", KioskDrmgrabDeathTest::the_lseek_fails, "", "kiosk-drmgrab: size the buffer: Illegal seek\n"},
    Failure{"ends_before_its_plane", KioskDrmgrabDeathTest::the_buffer_ends_before_its_plane, "",
            "kiosk-drmgrab: the buffer ends before its first plane\n"},
    Failure{"mmap", KioskDrmgrabDeathTest::the_map_fails, "",
            "kiosk-drmgrab: map the buffer: Cannot allocate memory\n"},
    Failure{"malloc", KioskDrmgrabDeathTest::the_malloc_fails, "",
            "kiosk-drmgrab: map the buffer: Cannot allocate memory\n"},
    Failure{"ioctl", KioskDrmgrabDeathTest::the_ioctl_fails, "",
            "kiosk-drmgrab: wait for the buffer: Device or resource busy\n"},
    Failure{"short_write", KioskDrmgrabDeathTest::a_short_write, HEADER + IMAGE_LESS_LAST,
            "kiosk-drmgrab: write the buffer: No space left on device\n"},
    Failure{"flush", KioskDrmgrabDeathTest::the_flush_fails, HEADER + IMAGE_LESS_LAST + "l",
            "kiosk-drmgrab: write the buffer: Input/output error\n"});

INSTANTIATE_TEST_SUITE_P(EachFault, KioskDrmgrabDeathTest, EACH_FAULT, row_name<Failure>);

/* A libdrm output the tool asserts on, broken: the tool aborts, and stderr names the function that asserted and the
 * expression asserted. */
class KioskDrmgrabAssertDeathTest : public KioskDrmgrab {};

TEST_F(KioskDrmgrabAssertDeathTest, ACountWithNoCrtcTableAborts) {
    resources_.crtcs = nullptr;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_drmgrab_main(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err,
                streams::failed_assertion_in("scanned_out", "resources->count_crtcs <= 0 || resources->crtcs != NULL"))
        << "stderr: scanned_out's assertion that a positive CRTC count comes with a table";
}

}  // namespace
