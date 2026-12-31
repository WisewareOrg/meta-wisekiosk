/* Unit tests for files/kiosk-browser.c, linked through kiosk-browser_test_exports.c. GLib, WPE WebKit and systemd's
 * notification calls are mocks that record in browser_mock what the program asks of them and answer as the test
 * says; the console switch file is a scratch file the test writes. A path that returns runs in process with both
 * streams captured; a path that exits or aborts runs in a child process (streams::capture_in_child), and the test
 * reads how the child ended and what it wrote.
 */
#include <fcntl.h>
#include <stdlib.h>
#include <unistd.h>

#include <cerrno>
#include <csignal>
#include <filesystem>
#include <fstream>
#include <string>
#include <system_error>
#include <vector>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "kiosk-browser_mock.h"
#include "kiosk-browser_test_exports.h"
#include "rows.hpp"
#include "streams.hpp"

namespace {

const std::string USAGE = "kiosk-browser: usage: kiosk-browser URL\n";

/* What a run of main ended with, and wrote to each stream. */
struct Ran {
    int32_t status;
    streams::Written written;
};

/* The program's start: the console in front is tty2, and WebKit has the damage feature. Each test has its own
 * scratch directory, and a descriptor open on its console switch file. */
class KioskBrowser : public testing::Test {
  protected:
    void SetUp() override {
        std::string pattern = testing::TempDir() + "kiosk-browser-XXXXXX";

        ASSERT_NE(mkdtemp(pattern.data()), nullptr) << "the scratch directory under " << testing::TempDir();
        dir_ = pattern;
        active_ = dir_ + "/active";
        mock_reset();
        *kiosk_browser_url = nullptr;
        *kiosk_browser_failed = FALSE;
        *kiosk_browser_logged = FALSE;
        browser_mock.active_exists = true;
        browser_mock.active_path = active_.c_str();
        browser_mock.has_damage_feature = true;
        browser_mock.fd_added = -1;
        put_active("tty2\n");
        active_fd_ = open(active_.c_str(), O_RDONLY | O_CLOEXEC);
        ASSERT_GE(active_fd_, 0) << "the descriptor on " << active_;
    }

    void TearDown() override {
        if (active_fd_ >= 0) {
            const int32_t closed = close(active_fd_);

            EXPECT_EQ(closed, 0) << "closing the descriptor on the console switch file";
        }
        (void)std::filesystem::remove_all(dir_);
    }

    /* Write the console switch file, replacing what it held. */
    void put_active(const std::string& text) const {
        std::ofstream file(active_, std::ios::binary | std::ios::trunc);

        (void)(file << text);
        file.close();
        if (file.fail())
            throw std::system_error(errno, std::generic_category(), active_);
    }

    /* Run main with these arguments, argv[0] first. */
    static int32_t run_main(std::vector<const char*> args) {
        return kiosk_browser_main(static_cast<int>(args.size()), const_cast<char**>(args.data()));
    }

    /* Run main with these arguments, argv[0] first, with both streams captured. */
    Ran run_captured(std::vector<const char*> args) {
        int32_t status = -1;

        const streams::Written written = streams::capture(dir_, [&status, &args] { status = run_main(args); });
        return Ran{status, written};
    }

    std::string dir_;
    std::string active_;
    int32_t active_fd_ = -1;
};

TEST_F(KioskBrowser, LoadAsksForThePageOnce) {
    *kiosk_browser_url = "http://localhost:8080";
    gboolean kept = TRUE;

    const streams::Written written =
        streams::capture(dir_, [&kept] { kept = kiosk_browser_load(&browser_mock.view_object); });

    EXPECT_EQ(kept, G_SOURCE_REMOVE) << "what load tells its timeout source: run no more";
    EXPECT_STREQ(browser_mock.loaded_uri, "http://localhost:8080") << "the page the view was asked to load";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, ACancelledLoadIsNotRetried) {
    GError cancelled = {WEBKIT_NETWORK_ERROR, WEBKIT_NETWORK_ERROR_CANCELLED, const_cast<char*>("cancelled")};
    gboolean handled = TRUE;

    const streams::Written written = streams::capture(dir_, [&handled, &cancelled] {
        handled = kiosk_browser_on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED,
                                               const_cast<char*>("http://x"), &cancelled);
    });

    EXPECT_EQ(handled, FALSE) << "whether the failure was handled, which leaves WebKit's own handling to run";
    EXPECT_EQ(*kiosk_browser_failed, TRUE) << "failed, which keeps the finish of this load from reading as loaded";
    EXPECT_EQ(*kiosk_browser_logged, FALSE) << "logged: a cancel is no failure to log";
    EXPECT_EQ(browser_mock.timeout_count, 0U) << "the retries scheduled";
    EXPECT_STREQ(browser_mock.notices, "") << "what was sent to the service manager";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AFailedLoadIsLoggedAndRetriedEveryFiveSeconds) {
    GError refused = {WEBKIT_NETWORK_ERROR, WEBKIT_NETWORK_ERROR_FAILED, const_cast<char*>("refused")};
    gboolean handled = TRUE;

    const streams::Written written = streams::capture(dir_, [&handled, &refused] {
        handled = kiosk_browser_on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED,
                                               const_cast<char*>("http://x"), &refused);
    });

    EXPECT_EQ(handled, FALSE) << "whether the failure was handled, which leaves WebKit's own handling to run";
    EXPECT_EQ(*kiosk_browser_logged, TRUE) << "logged, so the next failure is not logged again";
    EXPECT_EQ(browser_mock.timeout_count, 1U) << "the retries scheduled";
    EXPECT_EQ(browser_mock.timeout_interval, 5U) << "the seconds before the retry";
    EXPECT_EQ(browser_mock.timeout_function, kiosk_browser_load_address) << "what the retry runs: load";
    EXPECT_EQ(browser_mock.timeout_data, &browser_mock.view_object) << "the view the retry loads into";
    EXPECT_STREQ(browser_mock.notices, "STATUS=load failed: refused\n") << "the status: the error";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "kiosk-browser: load of http://x failed: refused, retrying every 5 s\n") << "stderr";
}

/* A cancel's code in another domain is another error. */
TEST_F(KioskBrowser, AnotherDomainsErrorIsLoggedAndRetried) {
    GError other_domain = {77, WEBKIT_NETWORK_ERROR_CANCELLED, const_cast<char*>("other")};
    gboolean handled = TRUE;

    const streams::Written written = streams::capture(dir_, [&handled, &other_domain] {
        handled = kiosk_browser_on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED,
                                               const_cast<char*>("http://x"), &other_domain);
    });

    EXPECT_EQ(handled, FALSE) << "whether the failure was handled, which leaves WebKit's own handling to run";
    EXPECT_EQ(*kiosk_browser_logged, TRUE) << "logged, so the next failure is not logged again";
    EXPECT_EQ(browser_mock.timeout_count, 1U) << "the retries scheduled";
    EXPECT_STREQ(browser_mock.notices, "STATUS=load failed: other\n") << "the status: the error";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "kiosk-browser: load of http://x failed: other, retrying every 5 s\n") << "stderr";
}

TEST_F(KioskBrowser, AFailureAlreadyLoggedIsNotLoggedAgain) {
    GError refused = {WEBKIT_NETWORK_ERROR, WEBKIT_NETWORK_ERROR_FAILED, const_cast<char*>("refused")};
    *kiosk_browser_logged = TRUE;

    const streams::Written written = streams::capture(dir_, [&refused] {
        (void)kiosk_browser_on_load_failed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED,
                                           const_cast<char*>("http://x"), &refused);
    });

    EXPECT_EQ(browser_mock.timeout_count, 1U) << "the retries scheduled";
    EXPECT_STREQ(browser_mock.notices, "STATUS=load failed: refused\n") << "the status: the error";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr, where a failure was logged already";
}

TEST_F(KioskBrowser, AStartedLoadClearsTheFailure) {
    browser_mock.title = "Page";
    *kiosk_browser_failed = TRUE;
    *kiosk_browser_logged = TRUE;

    const streams::Written written =
        streams::capture(dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_STARTED); });

    EXPECT_EQ(*kiosk_browser_failed, FALSE) << "failed, for the load now under way";
    EXPECT_EQ(*kiosk_browser_logged, TRUE) << "logged, which only a load that finishes clears";
    EXPECT_STREQ(browser_mock.notices, "") << "the status sent, where nothing has loaded yet";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AFinishedLoadSendsLoadedAndItsTitle) {
    browser_mock.title = "Page";
    *kiosk_browser_logged = TRUE;

    const streams::Written written =
        streams::capture(dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED); });

    EXPECT_EQ(*kiosk_browser_logged, FALSE) << "logged, so the next failure is logged again";
    EXPECT_STREQ(browser_mock.notices, "STATUS=loaded Page\n") << "the status: loaded, and the title";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AFailedLoadsFinishSendsNothing) {
    browser_mock.title = "Page";
    *kiosk_browser_failed = TRUE;
    *kiosk_browser_logged = TRUE;

    const streams::Written written =
        streams::capture(dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED); });

    EXPECT_EQ(*kiosk_browser_logged, TRUE) << "logged, where the load failed";
    EXPECT_STREQ(browser_mock.notices, "") << "the status sent, where the page shown is the last one";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AFinishWithNoTitleSendsNothing) {
    *kiosk_browser_logged = TRUE;

    const streams::Written written =
        streams::capture(dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED); });

    EXPECT_EQ(*kiosk_browser_logged, TRUE) << "logged, where no page has a title";
    EXPECT_STREQ(browser_mock.notices, "") << "the status sent";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AFinishWithAnEmptyTitleSendsNothing) {
    browser_mock.title = "";
    *kiosk_browser_logged = TRUE;

    const streams::Written written =
        streams::capture(dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_FINISHED); });

    EXPECT_EQ(*kiosk_browser_logged, TRUE) << "logged, where the page's title is empty";
    EXPECT_STREQ(browser_mock.notices, "") << "the status sent";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, ARedirectSendsNothing) {
    browser_mock.title = "Page";

    const streams::Written written = streams::capture(
        dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_REDIRECTED); });

    EXPECT_STREQ(browser_mock.notices, "") << "the status sent, which only a finish sends";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, ACommitSendsNothing) {
    browser_mock.title = "Page";

    const streams::Written written =
        streams::capture(dir_, [] { kiosk_browser_on_load_changed(&browser_mock.view_object, WEBKIT_LOAD_COMMITTED); });

    EXPECT_STREQ(browser_mock.notices, "") << "the status sent, which only a finish sends";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AskRunsAScriptWhoseAnswerGoesToOnAnswer) {
    gboolean kept = FALSE;

    const streams::Written written =
        streams::capture(dir_, [&kept] { kept = kiosk_browser_ask(&browser_mock.view_object); });

    EXPECT_EQ(kept, G_SOURCE_CONTINUE) << "what ask tells its timeout source: run again";
    EXPECT_STREQ(browser_mock.script_run, "0") << "the script run in the page";
    EXPECT_EQ(browser_mock.script_callback, kiosk_browser_on_answer_address) << "where its outcome goes: on_answer";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, NoAnswerPetsNoWatchdog) {
    const streams::Written written = streams::capture(
        dir_, [] { kiosk_browser_on_answer(reinterpret_cast<GObject*>(&browser_mock.view_object), nullptr, nullptr); });

    EXPECT_STREQ(browser_mock.notices, "") << "what was sent to the service manager, where the page did not answer";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AnAnswerPetsTheWatchdog) {
    browser_mock.answers = true;

    const streams::Written written = streams::capture(
        dir_, [] { kiosk_browser_on_answer(reinterpret_cast<GObject*>(&browser_mock.view_object), nullptr, nullptr); });

    EXPECT_STREQ(browser_mock.notices, "WATCHDOG=1\n") << "what was sent to the service manager";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, Tty2IsNotVt1) {
    gboolean front = TRUE;

    const streams::Written written =
        streams::capture(dir_, [this, &front] { front = kiosk_browser_on_vt1(active_fd_); });

    EXPECT_EQ(front, FALSE) << "whether vt1 is in front, where the file reads tty2";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, Tty1IsVt1) {
    put_active("tty1\n");
    gboolean front = FALSE;

    const streams::Written written =
        streams::capture(dir_, [this, &front] { front = kiosk_browser_on_vt1(active_fd_); });

    EXPECT_EQ(front, TRUE) << "whether vt1 is in front, where the file reads tty1";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, Tty12IsNotVt1) {
    put_active("tty12\n");
    gboolean front = TRUE;

    const streams::Written written =
        streams::capture(dir_, [this, &front] { front = kiosk_browser_on_vt1(active_fd_); });

    EXPECT_EQ(front, FALSE) << "whether vt1 is in front, where the file reads tty12";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, ATruncatedNameIsNotVt1) {
    put_active("tty");
    gboolean front = TRUE;

    const streams::Written written =
        streams::capture(dir_, [this, &front] { front = kiosk_browser_on_vt1(active_fd_); });

    EXPECT_EQ(front, FALSE) << "whether vt1 is in front, where the file reads tty and no number";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, AFileThatCannotBeReadCountsAsVt1) {
    gboolean front = FALSE;

    const streams::Written written = streams::capture(dir_, [&front] { front = kiosk_browser_on_vt1(-1); });

    EXPECT_EQ(front, TRUE) << "whether vt1 is in front, where the file cannot be read";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBrowser, ASwitchToVt1KeepsThePage) {
    put_active("tty1\n");
    gboolean kept = FALSE;

    const streams::Written written =
        streams::capture(dir_, [this, &kept] { kept = kiosk_browser_on_switch(active_fd_, G_IO_PRI, nullptr); });

    EXPECT_EQ(kept, G_SOURCE_CONTINUE) << "what on_switch tells its source: watch on";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

/* The program's start where another console is in front, and vt1 comes to the front at the third poll. */
class KioskBrowserWaitsForVt1 : public KioskBrowser {
  protected:
    void SetUp() override {
        KioskBrowser::SetUp();
        if (HasFatalFailure())
            return;
        browser_mock.poll_switches_at = 3;
    }
};

TEST_F(KioskBrowserWaitsForVt1, WaitingForVt1PetsTheWatchdogAtEachPoll) {
    const Ran ran = run_captured({"kiosk-browser", "http://localhost:8080"});

    EXPECT_EQ(ran.status, 0) << "main's status, once its main loop ends";
    EXPECT_EQ(browser_mock.poll_calls, 3U) << "the polls before vt1 came to the front, at the third";
    EXPECT_STREQ(browser_mock.notices, "WATCHDOG=1\nWATCHDOG=1\nWATCHDOG=1\n") << "the watchdog, pet at each poll";
    EXPECT_EQ(ran.written.out, "") << "stdout";
    EXPECT_EQ(ran.written.err, "") << "stderr";
}

TEST_F(KioskBrowserWaitsForVt1, AfterTheWaitLoadsTheUrlWithDamagePropagationOff) {
    (void)run_captured({"kiosk-browser", "http://localhost:8080"});

    EXPECT_STREQ(*kiosk_browser_url, "http://localhost:8080") << "url: the argument";
    EXPECT_STREQ(browser_mock.loaded_uri, "http://localhost:8080") << "the page the view was asked to load";
    EXPECT_TRUE(browser_mock.feature_disabled) << "whether PropagateDamagingInformation was switched off";
    EXPECT_EQ(browser_mock.view_settings, &browser_mock.settings_object) << "the settings the view was made with";
    EXPECT_EQ(browser_mock.view_settings, browser_mock.switched_settings)
        << "the view's settings are the ones switched";
}

TEST_F(KioskBrowserWaitsForVt1, AfterTheWaitMakesTheViewOnAnEphemeralNetworkSession) {
    (void)run_captured({"kiosk-browser", "http://localhost:8080"});

    EXPECT_EQ(browser_mock.view_session, &browser_mock.session_object) << "the session the view was made with";
}

TEST_F(KioskBrowserWaitsForVt1, AfterTheWaitConnectsTheThreeHandlersInOrder) {
    (void)run_captured({"kiosk-browser", "http://localhost:8080"});

    EXPECT_EQ(browser_mock.connected_count, 3U) << "the handlers connected";
    EXPECT_STREQ(browser_mock.connected_names[0], "load-failed") << "the first signal connected";
    EXPECT_EQ(browser_mock.connected[0], kiosk_browser_on_load_failed_address) << "its handler: on_load_failed";
    EXPECT_STREQ(browser_mock.connected_names[1], "load-changed") << "the second signal connected";
    EXPECT_EQ(browser_mock.connected[1], kiosk_browser_on_load_changed_address) << "its handler: on_load_changed";
    EXPECT_STREQ(browser_mock.connected_names[2], "web-process-terminated") << "the third signal connected";
    EXPECT_EQ(browser_mock.connected[2], kiosk_browser_on_terminated_address) << "its handler: on_terminated";
}

TEST_F(KioskBrowserWaitsForVt1, AfterTheWaitAsksEveryFiveSecondsAndWatchesTheSwitch) {
    (void)run_captured({"kiosk-browser", "http://localhost:8080"});

    EXPECT_EQ(browser_mock.timeout_function, kiosk_browser_ask_address) << "what the timeout runs: ask";
    EXPECT_EQ(browser_mock.timeout_interval, 5U) << "the seconds between asks";
    EXPECT_EQ(browser_mock.timeout_data, &browser_mock.view_object) << "the view asked";
    EXPECT_EQ(browser_mock.fd_function, kiosk_browser_on_switch_address) << "what a console switch runs: on_switch";
    EXPECT_GE(browser_mock.fd_added, 0) << "the descriptor watched for a switch";
    EXPECT_EQ(browser_mock.loops_run, 1U) << "the main loops run";
}

TEST_F(KioskBrowser, Vt1AtTheStartRunsThePageAtOnce) {
    put_active("tty1\n");

    const Ran ran = run_captured({"kiosk-browser", "http://x"});

    EXPECT_EQ(ran.status, 0) << "main's status, once its main loop ends";
    EXPECT_EQ(browser_mock.poll_calls, 0U) << "the polls, where vt1 was in front at the start";
    EXPECT_EQ(browser_mock.loops_run, 1U) << "the main loops run";
    EXPECT_EQ(ran.written.out, "") << "stdout";
    EXPECT_EQ(ran.written.err, "") << "stderr";
}

TEST_F(KioskBrowser, NoSwitchFileRunsThePageAndWatchesNothing) {
    browser_mock.active_exists = false;

    const Ran ran = run_captured({"kiosk-browser", "http://x"});

    EXPECT_EQ(ran.status, 0) << "main's status, once its main loop ends";
    EXPECT_EQ(browser_mock.poll_calls, 0U) << "the polls, where the switch file does not exist";
    EXPECT_EQ(browser_mock.loops_run, 1U) << "the main loops run";
    EXPECT_EQ(browser_mock.fd_added, -1) << "the descriptor watched for a switch: none";
    EXPECT_EQ(ran.written.out, "") << "stdout";
    EXPECT_EQ(ran.written.err, "") << "stderr";
}

class KioskBrowserMainDeathTest : public KioskBrowser {};

TEST_F(KioskBrowserMainDeathTest, MainWithNoArgumentsVectorAborts) {
    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_browser_main(2, nullptr); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("main", "argv != NULL"))
        << "stderr: main's assertion that it has an arguments vector";
}

class KioskBrowserDeathTest;

/* A way the program exits, how it ends (its status and what it writes to stderr, with nothing on stdout), and the
 * scenario it acts in: the console switch file's text, or nullptr for the fixture's, and whether WebKit has the
 * damage feature. */
struct Exit {
    const char* name;
    void (*const act)(KioskBrowserDeathTest&);
    int32_t status;
    std::string err;
    const char* active;
    bool damage_feature;
};

class KioskBrowserDeathTest : public KioskBrowser, public testing::WithParamInterface<Exit> {
  public:
    static void die(KioskBrowserDeathTest&) { kiosk_browser_die("why"); }

    static void the_web_process_crashes(KioskBrowserDeathTest&) {
        kiosk_browser_on_terminated(&browser_mock.view_object, WEBKIT_WEB_PROCESS_CRASHED);
    }

    static void switch_away(KioskBrowserDeathTest& test) {
        (void)kiosk_browser_on_switch(test.active_fd_, G_IO_PRI, nullptr);
    }

    static void run_with_no_url(KioskBrowserDeathTest&) { (void)run_main({"kiosk-browser"}); }

    static void run_with_two_arguments(KioskBrowserDeathTest&) {
        (void)run_main({"kiosk-browser", "http://x", "extra"});
    }

    static void run_with_a_url(KioskBrowserDeathTest&) { (void)run_main({"kiosk-browser", "http://x"}); }
};

TEST_P(KioskBrowserDeathTest, EndsWithItsStatusAndReason) {
    const Exit& ending = GetParam();
    if (ending.active != nullptr)
        put_active(ending.active);
    browser_mock.has_damage_feature = ending.damage_feature;

    const streams::Ended ended = streams::capture_in_child(dir_, [this, &ending] { ending.act(*this); });

    EXPECT_EQ(ended.exit_code, ending.status) << "the status the program exited with";
    EXPECT_EQ(ended.written.err, ending.err) << "stderr: the reason";
    EXPECT_EQ(ended.written.out, "") << "stdout";
}

const auto EACH_EXIT =
    testing::Values(Exit{"die", KioskBrowserDeathTest::die, 1, "kiosk-browser: why\n", nullptr, true},
                    Exit{"terminated", KioskBrowserDeathTest::the_web_process_crashes, 1,
                         "kiosk-browser: the web process ended\n", nullptr, true},
                    Exit{"switch_away", KioskBrowserDeathTest::switch_away, 0, "", nullptr, true},
                    Exit{"usage_argc_1", KioskBrowserDeathTest::run_with_no_url, 1, USAGE, nullptr, true},
                    Exit{"usage_argc_3", KioskBrowserDeathTest::run_with_two_arguments, 1, USAGE, nullptr, true},
                    Exit{"no_damage_feature", KioskBrowserDeathTest::run_with_a_url, 1,
                         "kiosk-browser: this WebKit has no PropagateDamagingInformation\n", "tty1\n", false});

INSTANTIATE_TEST_SUITE_P(EachExit, KioskBrowserDeathTest, EACH_EXIT, row_name<Exit>);

}  // namespace
