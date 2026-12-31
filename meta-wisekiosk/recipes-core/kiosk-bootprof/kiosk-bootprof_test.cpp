/* Unit tests for files/kiosk-bootprof.c, linked through kiosk-bootprof_test_exports.c. The sampler's OS calls are
 * mocks that open, in place of the fixed /proc and /sys paths, scratch files the test writes, and fail the call the
 * test names. A path that returns runs in process with both streams captured; a failed assertion runs in a child
 * process (streams::capture_in_child), which it ends by SIGABRT, with stderr naming the function that asserted and the
 * expression asserted.
 */
#include <fcntl.h>
#include <stdlib.h>
#include <unistd.h>

#include <csignal>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <numeric>
#include <optional>
#include <string>
#include <system_error>
#include <vector>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "kiosk-bootprof_mock.h"
#include "kiosk-bootprof_test_exports.h"
#include "rows.hpp"
#include "streams.hpp"

namespace {

using testing::_;
using testing::AllOf;
using testing::ElementsAre;
using testing::Eq;
using testing::Field;
using testing::HasSubstr;
using testing::Lt;

const std::string GOOD_STAT = "cpu  1 2 3 4 5 6 7 8 9 10\ncpu0 1 2 3 4 5 6 7 8 9 10\n";
const std::string GOOD_DISK = "  11 12 13 14 15 16 17 18 19 20 21\n";
const std::string GOOD_LOAD = "0.10 0.20 0.30 1/234 5678\n";
const std::string GOOD_MODULES = "mod_a 1 0 - Live 0x0\nmod_b 2 1 mod_a Live 0x1\n";

/* The sampler at its start, with every source a scratch file that parses and boot id boot-1. Each test has its own
 * scratch directory. */
class KioskBootprof : public testing::Test {
  protected:
    void SetUp() override {
        std::string pattern = testing::TempDir() + "kiosk-bootprof-XXXXXX";

        ASSERT_NE(mkdtemp(pattern.data()), nullptr) << "the scratch directory under " << testing::TempDir();
        dir_ = pattern;
        mock_reset();
        kiosk_bootprof_reset();
        put("stat", GOOD_STAT);
        put("disk", GOOD_DISK);
        put("load", GOOD_LOAD);
        put("modules", GOOD_MODULES);
        put("bootid", "boot-1\n");
        sources_[SRC_STAT] = path("stat");
        sources_[SRC_DISK] = path("disk");
        sources_[SRC_LOAD] = path("load");
        sources_[SRC_MODULES] = path("modules");
        sources_[SRC_BOOTID] = path("bootid");
        for (size_t i = 0; i < SRC_COUNT; i++)
            bootprof_mock.source_path[i] = sources_[i].c_str();
    }

    void TearDown() override {
        for (const int32_t fd : opened_) {
            const int32_t closed = close(fd);

            EXPECT_EQ(closed, 0) << "closing a descriptor on a scratch file";
        }
        (void)std::filesystem::remove_all(dir_);
    }

    std::string path(const std::string& name) const { return dir_ + "/" + name; }

    /* Write a scratch file, replacing what it held. */
    void put(const std::string& name, const std::string& text) const {
        std::ofstream file(path(name), std::ios::binary | std::ios::trunc);

        (void)(file << text);
        file.close();
        if (file.fail())
            throw std::system_error(errno, std::generic_category(), path(name));
    }

    std::string contents(const std::string& name) const { return streams::read_file(path(name)); }

    /* Open a path, failing the test if it does not open; the descriptor is closed at teardown. */
    int32_t open_and_keep(const std::string& where, int32_t flags) {
        const int fd = open(where.c_str(), flags);

        if (fd < 0)
            throw std::system_error(errno, std::generic_category(), where);
        opened_.push_back(fd);
        return fd;
    }

    /* Open a scratch file with its offset at its end, as a reader that read it last leaves it. */
    int32_t open_at_end(const std::string& name) {
        const int32_t fd = open_and_keep(path(name), O_RDONLY | O_CLOEXEC);
        const off_t end = lseek(fd, 0, SEEK_END);

        if (end < 0)
            throw std::system_error(errno, std::generic_category(), path(name));
        return fd;
    }

    /* A source's descriptor: a scratch file holding text, open at its end, or none. */
    int32_t source(const std::string& name, const std::optional<std::string>& text) {
        if (!text)
            return -1;
        put(name, *text);
        return open_at_end(name);
    }

    std::string dir_;
    std::string sources_[SRC_COUNT];
    std::vector<int32_t> opened_;
};

TEST_F(KioskBootprof, ASignalAsksTheSamplerToStop) {
    kiosk_bootprof_on_signal(SIGTERM);

    EXPECT_EQ(*kiosk_bootprof_stop_now, 1) << "stop_now, which ends the sampling loop";
}

TEST_F(KioskBootprof, TheClockReadsInNanoseconds) {
    bootprof_mock.clock_now_ns = 5 * 1000000000ULL + 7;

    const uint64_t now = kiosk_bootprof_now_ns();

    EXPECT_EQ(now, 5 * 1000000000ULL + 7) << "the monotonic time, from 5 s and 7 ns";
}

/* A text, how many values are wanted, and the values parsed. */
struct Parse {
    const char* name;
    const char* text;
    uint32_t want;
    std::vector<uint64_t> values;
};

class KioskBootprofParse : public testing::TestWithParam<Parse> {};

/* What no row parses, so a slot that still holds it was not written. */
constexpr uint64_t SENTINEL = 0xA5A5A5A5A5A5A5A5ULL;

/* What parse_ulls leaves in out: the values it parsed, then the sentinels it did not overwrite. */
std::vector<uint64_t> written(const Parse& row) {
    std::vector<uint64_t> out = row.values;

    out.resize(row.want, SENTINEL);
    return out;
}

TEST_P(KioskBootprofParse, ParsesTheLeadingDecimals) {
    const Parse& row = GetParam();
    std::vector<uint64_t> out(row.want, SENTINEL);

    const bool parsed = kiosk_bootprof_parse_ulls(row.text, out.data(), row.want);

    EXPECT_EQ(parsed, row.values.size() == row.want) << "whether every value wanted was parsed";
    EXPECT_EQ(out, written(row)) << "the values parsed, in order, and nothing written past them";
}

const auto EACH_PARSE_TEXT =
    testing::Values(Parse{"three_values", "1 2 3", 3, {1, 2, 3}},
                    Parse{"tabs_and_blanks", " \t 7\t8", 2, {7, 8}},
                    Parse{"stops_at_want", "1 2", 1, {1}},
                    Parse{"stops_at_a_letter", "1 x", 3, {1}},
                    Parse{"stops_at_a_sign", "1 -", 3, {1}},
                    Parse{"stops_at_the_end", "1 ", 3, {1}},
                    Parse{"empty", "", 3, {}},
                    Parse{"digits_then_a_letter", "12x 3", 3, {12}},
                    Parse{"uint64_max", "18446744073709551615", 1, {UINT64_MAX}},
                    Parse{"past_uint64_max", "18446744073709551616", 1, {UINT64_MAX}},
                    Parse{"past_uint64_max_then_another", "99999999999999999999999 4", 2, {UINT64_MAX, 4}});

INSTANTIATE_TEST_SUITE_P(EachText, KioskBootprofParse, EACH_PARSE_TEXT, row_name<Parse>);

class KioskBootprofReread;

/* Where reread reads from, the buffer's size, and what reread gives. */
struct Reread {
    const char* name;
    int32_t (*const descriptor)(KioskBootprofReread&);
    size_t cap;
    testing::Matcher<ssize_t> length;
    testing::Matcher<const std::string&> text;
};

class KioskBootprofReread : public KioskBootprof, public testing::WithParamInterface<Reread> {
  public:
    static int32_t the_stat_file_at_its_end(KioskBootprofReread& test) { return test.open_at_end("stat"); }

    static int32_t no_descriptor(KioskBootprofReread&) { return -1; }

    static int32_t a_directory(KioskBootprofReread& test) {
        return test.open_and_keep(test.dir_, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    }
};

TEST_P(KioskBootprofReread, ReadsTheFileFromItsStart) {
    const Reread& row = GetParam();
    const int32_t fd = row.descriptor(*this);
    std::vector<char> buf(row.cap, '\0');

    const ssize_t length = kiosk_bootprof_reread(fd, buf.data(), row.cap);

    EXPECT_THAT(length, row.length) << "the length read";
    EXPECT_THAT(std::string(buf.data()), row.text) << "the text read";
}

const auto EACH_DESCRIPTOR =
    testing::Values(Reread{"fills_the_buffer", KioskBootprofReread::the_stat_file_at_its_end, 16, Eq(15), _},
                    Reread{"small_buffer", KioskBootprofReread::the_stat_file_at_its_end, 4, Eq(3), Eq("cpu")},
                    Reread{"no_descriptor", KioskBootprofReread::no_descriptor, 16, Lt(0), _},
                    Reread{"a_directory", KioskBootprofReread::a_directory, 16, Lt(0), _});

INSTANTIATE_TEST_SUITE_P(EachDescriptor, KioskBootprofReread, EACH_DESCRIPTOR, row_name<Reread>);

/* A source's text, or none, and what its reader gives: its status, and the fields it parsed. */
struct Reading {
    const char* name;
    std::optional<std::string> text;
    testing::Matcher<int32_t> status;
    testing::Matcher<const std::vector<uint64_t>&> fields;
};

class KioskBootprofReadCpu : public KioskBootprof, public testing::WithParamInterface<Reading> {};

TEST_P(KioskBootprofReadCpu, ParsesTheCpuLine) {
    const Reading& row = GetParam();
    *kiosk_bootprof_fd_stat = source("stat", row.text);
    std::vector<uint64_t> fields(kiosk_bootprof_ncpu, 0);

    const int32_t status = kiosk_bootprof_read_cpu(fields.data());

    EXPECT_THAT(status, row.status) << "read_cpu's status";
    EXPECT_THAT(fields, row.fields) << "the cpu line's fields";
}

const auto EACH_CPU_TEXT = testing::Values(Reading{"the_cpu_line", GOOD_STAT, Eq(0), ElementsAre(1, 2, 3, 4, 5, 6, 7)},
                                           Reading{"not_the_cpu_line", "intr 1 2 3\n", Lt(0), _},
                                           Reading{"too_few_fields", "cpu  1 2 3\n", Lt(0), _},
                                           Reading{"no_descriptor", std::nullopt, Lt(0), _});

INSTANTIATE_TEST_SUITE_P(EachText, KioskBootprofReadCpu, EACH_CPU_TEXT, row_name<Reading>);

class KioskBootprofReadDisk : public KioskBootprof, public testing::WithParamInterface<Reading> {};

TEST_P(KioskBootprofReadDisk, ParsesTheDisksStatLine) {
    const Reading& row = GetParam();
    *kiosk_bootprof_fd_disk = source("disk", row.text);
    std::vector<uint64_t> fields(kiosk_bootprof_ndisk, 0);

    const int32_t status = kiosk_bootprof_read_disk(fields.data());

    EXPECT_THAT(status, row.status) << "read_disk's status";
    EXPECT_THAT(fields, row.fields) << "the disk's fields";
}

const auto EACH_DISK_TEXT =
    testing::Values(Reading{"the_stat_line", GOOD_DISK, Eq(0), ElementsAre(11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21)},
                    Reading{"too_few_fields", "1 2 3\n", Lt(0), _},
                    Reading{"no_descriptor", std::nullopt, Lt(0), _});

INSTANTIATE_TEST_SUITE_P(EachText, KioskBootprofReadDisk, EACH_DISK_TEXT, row_name<Reading>);

class KioskBootprofReadLoad : public KioskBootprof, public testing::WithParamInterface<Reading> {};

TEST_P(KioskBootprofReadLoad, ParsesTheFourthField) {
    const Reading& row = GetParam();
    *kiosk_bootprof_fd_load = source("load", row.text);
    uint32_t nrun = 0;
    uint32_t nproc = 0;

    const int32_t status = kiosk_bootprof_read_load(&nrun, &nproc);

    EXPECT_THAT(status, row.status) << "read_load's status";
    EXPECT_THAT((std::vector<uint64_t>{nrun, nproc}), row.fields) << "the runnable tasks, then the tasks";
}

const auto EACH_LOAD_TEXT =
    testing::Values(Reading{"the_load_line", GOOD_LOAD, Eq(0), ElementsAre(1, 234)},
                    Reading{"too_few_fields", "0.1 0.2\n", Lt(0), _},
                    Reading{"a_letter", "0.1 0.2 0.3 x/9\n", Lt(0), _},
                    Reading{"the_character_below_0", "0.1 0.2 0.3 #/9\n", Lt(0), _},
                    Reading{"the_character_above_9", "0.1 0.2 0.3 :/9\n", Lt(0), _},
                    Reading{"no_slash", "0.1 0.2 0.3 1 9\n", Lt(0), _},
                    Reading{"no_newline", "0.1 0.2 0.3 1/9", Eq(0), ElementsAre(1, 9)},
                    Reading{"a_NUL_before_the_field", std::string("0.1 0.2\0 0.3 1/9\n", 16), Lt(0), _},
                    Reading{"no_descriptor", std::nullopt, Lt(0), _});

INSTANTIATE_TEST_SUITE_P(EachText, KioskBootprofReadLoad, EACH_LOAD_TEXT, row_name<Reading>);

/* A module the table holds, and when it was first seen. */
struct Module {
    std::string name;
    uint64_t first_ns;
};

/* The text of /proc/modules, or none, the time of the scan, and the table after it. */
struct Scan {
    const char* name;
    std::optional<std::string> text;
    uint64_t now;
    uint32_t count;
    std::vector<Module> modules;
    int32_t overflow;
};

class KioskBootprofModules : public KioskBootprof, public testing::WithParamInterface<Scan> {
  protected:
    /* Each module's name field, its name then NUL to the field's end, and its first time, from the table. */
    static std::vector<std::pair<std::string, uint64_t>> held(const std::vector<Module>& modules) {
        std::vector<std::pair<std::string, uint64_t>> got;

        const size_t count = modules.size();

        for (size_t i = 0; i < count; i++) {
            uint64_t first_ns = 0;
            const char* field = kiosk_bootprof_module(static_cast<uint32_t>(i), &first_ns);

            got.push_back({std::string(field, kiosk_bootprof_modname), first_ns});
        }
        return got;
    }

    /* The same, as the modules expected. */
    static std::vector<std::pair<std::string, uint64_t>> expected(const std::vector<Module>& modules) {
        std::vector<std::pair<std::string, uint64_t>> want;

        for (const Module& module : modules) {
            std::string field = module.name;

            field.resize(kiosk_bootprof_modname, '\0');
            want.push_back({field, module.first_ns});
        }
        return want;
    }
};

TEST_P(KioskBootprofModules, NotesEachModuleTheFirstTimeItIsSeen) {
    const Scan& row = GetParam();
    *kiosk_bootprof_fd_mods = source("modules", row.text);

    kiosk_bootprof_scan_modules(row.now);

    EXPECT_EQ(*kiosk_bootprof_n_mods, row.count) << "the modules in the table";
    EXPECT_EQ(held(row.modules), expected(row.modules)) << "the leading modules' name fields and first times";
    EXPECT_EQ(*kiosk_bootprof_mods_overflow, row.overflow) << "whether a module was seen with the table full";
}

const std::string NAMES =
    "alpha 1 0 - Live 0x0\n\n beta\nalphabet 1\nalpha 2\nthisnameislongerthanthirtytwocharacters 1\ngamma";

/* More modules than the table holds, one a line. */
std::string more_than_the_table() {
    std::string text;
    const size_t lines = static_cast<size_t>(kiosk_bootprof_max_mods) + 2U;

    for (size_t i = 0; i < lines; i++) {
        char line[16];

        (void)std::snprintf(line, sizeof line, "m%06u\n", static_cast<uint32_t>(i));
        text += line;
    }
    return text;
}

const auto EACH_MODULES_TEXT = testing::Values(
    Scan{"no_module_file", std::nullopt, 1, 0, {}, 0},
    Scan{"empty", "", 2, 0, {}, 0},
    Scan{"names", NAMES, 3, 3, {{"alpha", 3}, {"alphabet", 3}, {"gamma", 3}}, 0},
    Scan{"ends_at_a_NUL_in_a_name", std::string("alpha\nab\0cd\n", 12), 5, 2, {{"alpha", 5}, {"ab", 5}}, 0},
    Scan{"empty_lines", "\n\n\n", 6, 0, {}, 0},
    Scan{"more_than_the_table", more_than_the_table(), 5, kiosk_bootprof_max_mods, {}, 1});

INSTANTIATE_TEST_SUITE_P(EachText, KioskBootprofModules, EACH_MODULES_TEXT, row_name<Scan>);

TEST_F(KioskBootprofModules, AModuleSeenAgainKeepsItsFirstTime) {
    *kiosk_bootprof_fd_mods = source("modules", NAMES);
    kiosk_bootprof_scan_modules(3);
    put("modules", "alpha\ndelta\n");
    const std::vector<Module> modules = {{"alpha", 3}, {"alphabet", 3}, {"gamma", 3}, {"delta", 4}};

    kiosk_bootprof_scan_modules(4);

    EXPECT_EQ(*kiosk_bootprof_n_mods, 4U) << "the modules in the table: the three seen first, and delta";
    EXPECT_EQ(held(modules), expected(modules)) << "the modules' name fields and first times";
}

TEST_F(KioskBootprof, FlushWritesAProfileOfNoSamples) {
    const std::string out = path("flush");
    *kiosk_bootprof_out_path = out.c_str();
    *kiosk_bootprof_dev_name = "sda";
    bool flushed = false;

    const streams::Written written = streams::capture(dir_, [&flushed] { flushed = kiosk_bootprof_flush_output(); });

    EXPECT_TRUE(flushed) << "whether the profile was all written";
    const std::string profile = contents("flush.boot-1.txt");
    EXPECT_THAT(profile, HasSubstr("# dev=sda interval=1000 samples=0 late=0 self_cpu_us=")) << "the header";
    EXPECT_THAT(profile, HasSubstr("first_sample_s=0.000\n# up user nice")) << "the header's first time and columns";
    EXPECT_THAT(profile, HasSubstr("#M count=0 overflow=0\n")) << "the module count";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBootprof, FlushNamesAProfileWithAnEmptyBootIdUnknown) {
    const std::string out = path("flush");
    *kiosk_bootprof_out_path = out.c_str();
    put("bootid", "");
    bool flushed = false;

    const streams::Written written = streams::capture(dir_, [&flushed] { flushed = kiosk_bootprof_flush_output(); });

    EXPECT_TRUE(flushed) << "whether the profile was all written";
    const std::string profile = contents("flush.unknown.txt");
    EXPECT_THAT(profile, testing::StartsWith("#")) << "flush.unknown.txt, which starts with the header";
    EXPECT_THAT(profile, HasSubstr("samples=0")) << "flush.unknown.txt's sample count";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBootprof, FlushNamesAProfileWithNoBootIdUnknown) {
    const std::string out = path("flush");
    *kiosk_bootprof_out_path = out.c_str();
    bootprof_mock.source_path[SRC_BOOTID] = nullptr;
    bool flushed = false;

    const streams::Written written = streams::capture(dir_, [&flushed] { flushed = kiosk_bootprof_flush_output(); });

    EXPECT_TRUE(flushed) << "whether the profile was all written";
    EXPECT_THAT(contents("flush.unknown.txt"), HasSubstr("samples=0")) << "flush.unknown.txt's sample count";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

TEST_F(KioskBootprof, FlushWritesEachSampleAndModule) {
    const std::string out = path("flush");
    *kiosk_bootprof_out_path = out.c_str();
    put("bootid", "ab\ncd");
    std::vector<uint64_t> cpu(kiosk_bootprof_ncpu);
    std::vector<uint64_t> disk(kiosk_bootprof_ndisk);
    std::iota(cpu.begin(), cpu.end(), 10U);
    std::iota(disk.begin(), disk.end(), 100U);
    kiosk_bootprof_put_sample(0, 1500000000ULL, cpu.data(), disk.data(), 3, 44);
    *kiosk_bootprof_n_samples = 1;
    kiosk_bootprof_put_module(0, "mod_a", 2500000000ULL);
    *kiosk_bootprof_n_mods = 1;
    *kiosk_bootprof_mods_overflow = 1;
    bool flushed = false;

    const streams::Written written = streams::capture(dir_, [&flushed] { flushed = kiosk_bootprof_flush_output(); });

    EXPECT_TRUE(flushed) << "whether the profile was all written";
    const std::string profile = contents("flush.ab.txt");
    EXPECT_THAT(profile, HasSubstr("samples=1 late=0")) << "the header's counts";
    EXPECT_THAT(profile, HasSubstr("first_sample_s=1.500\n")) << "the header's first time";
    EXPECT_THAT(profile, HasSubstr("\n1.50 10 11 12 13 14 15 16 100 103 104 107 108 109 3 44\n#M count=1 overflow=1\n"
                                   "#M 2.50 mod_a\n"))
        << "the sample line, then the module lines";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, "") << "stderr";
}

class KioskBootprofFlushFailure;

/* A way the profile is not all written, flush_output's status, what it writes to stderr, and the writes made. */
struct FlushFailure {
    const char* name;
    void (*const arrange)(KioskBootprofFlushFailure&);
    bool status;
    std::string err;
    uint32_t writes;
};

/* The profile goes to the scratch file flush, named with its boot id. */
class KioskBootprofFlushFailure : public KioskBootprof, public testing::WithParamInterface<FlushFailure> {
  public:
    static void an_uncreatable_path(KioskBootprofFlushFailure&) {
        *kiosk_bootprof_out_path = "/nonexistent-directory/out";
    }

    /* 505 bytes, so the name with its boot id does not fit, though the name cut to fit would open. */
    static void a_name_too_long(KioskBootprofFlushFailure& test) {
        test.out_ = test.dir_ + "/";
        if (test.out_.size() < 298)
            test.out_.resize(298, '/');
        test.out_.resize(505, 'f');
        *kiosk_bootprof_out_path = test.out_.c_str();
    }

    static void fsync_fails(KioskBootprofFlushFailure&) { bootprof_mock.fsync_fails = true; }

    static void close_fails(KioskBootprofFlushFailure&) { bootprof_mock.close_fails = true; }

    static void the_header_write_fails(KioskBootprofFlushFailure&) { fail_write(1); }

    static void the_sample_write_fails(KioskBootprofFlushFailure&) { fail_write(2); }

    static void the_module_count_write_fails(KioskBootprofFlushFailure&) { fail_write(3); }

    static void the_module_line_write_fails(KioskBootprofFlushFailure&) { fail_write(4); }

  protected:
    void SetUp() override {
        KioskBootprof::SetUp();
        if (HasFatalFailure())
            return;
        out_ = path("flush");
        *kiosk_bootprof_out_path = out_.c_str();
    }

    /* One sample and one module, so the profile is four writes, and the one at this count fails. */
    static void fail_write(uint32_t at) {
        *kiosk_bootprof_n_samples = 1;
        kiosk_bootprof_put_module(0, "mod_a", 0);
        *kiosk_bootprof_n_mods = 1;
        bootprof_mock.write_fail_at = at;
    }

    std::string out_;
};

TEST_P(KioskBootprofFlushFailure, ReportsTheProfileNotAllWritten) {
    const FlushFailure& row = GetParam();
    row.arrange(*this);
    bool flushed = !row.status;

    const streams::Written written = streams::capture(dir_, [&flushed] { flushed = kiosk_bootprof_flush_output(); });

    EXPECT_EQ(flushed, row.status) << "whether the profile was all written";
    EXPECT_EQ(bootprof_mock.write_calls, row.writes) << "the writes made before the fault ended them";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, row.err) << "stderr";
}

const auto EACH_FLUSH_FAULT = testing::Values(
    FlushFailure{"uncreatable", KioskBootprofFlushFailure::an_uncreatable_path, false, "", 0},
    FlushFailure{"name_too_long", KioskBootprofFlushFailure::a_name_too_long, false, "", 0},
    FlushFailure{"fsync", KioskBootprofFlushFailure::fsync_fails, false, "", 2},
    FlushFailure{"close", KioskBootprofFlushFailure::close_fails, false, "", 2},
    FlushFailure{"header_write", KioskBootprofFlushFailure::the_header_write_fails, false, "", 1},
    FlushFailure{"sample_write", KioskBootprofFlushFailure::the_sample_write_fails, false, "", 4},
    FlushFailure{"module_count_write", KioskBootprofFlushFailure::the_module_count_write_fails, false, "", 3},
    FlushFailure{"module_line_write", KioskBootprofFlushFailure::the_module_line_write_fails, false, "", 4});

INSTANTIATE_TEST_SUITE_P(EachFault, KioskBootprofFlushFailure, EACH_FLUSH_FAULT, row_name<FlushFailure>);

class KioskBootprofMain;

/* What the sampler holds after a run, and the profile run.boot-1.txt it wrote. */
struct After {
    uint32_t samples;
    uint32_t late;
    uint32_t modules;
    uint32_t interval;
    uint32_t reads;
    sig_atomic_t stop;
    std::string profile;
};

/* How the run differs from the good one, the arguments after argv[0], main's status, what it writes to stderr, and
 * what it leaves. */
struct Invocation {
    const char* name;
    void (*const arrange)(KioskBootprofMain&);
    std::vector<const char*> args;
    int32_t status;
    std::string err;
    testing::Matcher<const After&> after;
};

/* Each run starts in its scratch directory, so a relative output path lands there. */
class KioskBootprofMain : public KioskBootprof, public testing::WithParamInterface<Invocation> {
  public:
    static void as_set_up(KioskBootprofMain&) {}

    static void no_stat_source(KioskBootprofMain&) { bootprof_mock.source_path[SRC_STAT] = nullptr; }

    static void no_disk_source(KioskBootprofMain&) { bootprof_mock.source_path[SRC_DISK] = nullptr; }

    static void no_load_source(KioskBootprofMain&) { bootprof_mock.source_path[SRC_LOAD] = nullptr; }

    static void the_stat_line_nonsense(KioskBootprofMain& test) { test.put("stat", "nonsense\n"); }

    static void the_disk_line_short(KioskBootprofMain& test) { test.put("disk", "1 2\n"); }

    static void the_load_line_short(KioskBootprofMain& test) { test.put("load", "0\n"); }

    static void no_module_source(KioskBootprofMain&) { bootprof_mock.source_path[SRC_MODULES] = nullptr; }

    static void a_signal_at_the_third_sleep(KioskBootprofMain&) { bootprof_mock.sleep_stop_at = 3; }

    static void a_clock_moving_400_ms_a_read_and_a_signal_at_the_sixth_sleep(KioskBootprofMain&) {
        bootprof_mock.clock_step_ns = 400000000ULL;
        bootprof_mock.sleep_stop_at = 6;
    }

    static void stopped_before_the_start(KioskBootprofMain&) { *kiosk_bootprof_stop_now = 1; }

    static void the_fourth_read_fails(KioskBootprofMain&) { bootprof_mock.read_fail_at = 4; }

    static void the_fifth_read_fails(KioskBootprofMain&) { bootprof_mock.read_fail_at = 5; }

    static void the_sixth_read_fails(KioskBootprofMain&) { bootprof_mock.read_fail_at = 6; }

    static void the_seventh_read_fails(KioskBootprofMain&) { bootprof_mock.read_fail_at = 7; }

    static void the_first_lseek_fails(KioskBootprofMain&) { bootprof_mock.lseek_fail_at = 1; }

  protected:
    void SetUp() override {
        start_ = std::filesystem::current_path();
        KioskBootprof::SetUp();
        if (HasFatalFailure())
            return;
        std::filesystem::current_path(dir_);
    }

    void TearDown() override {
        std::filesystem::current_path(start_);
        KioskBootprof::TearDown();
    }

    After after() const {
        return After{*kiosk_bootprof_n_samples,   *kiosk_bootprof_n_late,   *kiosk_bootprof_n_mods,
                     *kiosk_bootprof_interval_ms, bootprof_mock.read_calls, *kiosk_bootprof_stop_now,
                     contents("run.boot-1.txt")};
    }

    std::filesystem::path start_;
};

TEST_P(KioskBootprofMain, EndsWithItsStatusAndReason) {
    const Invocation& row = GetParam();
    row.arrange(*this);
    std::vector<const char*> argv = {"kiosk-bootprof"};
    (void)argv.insert(argv.end(), row.args.begin(), row.args.end());
    int32_t status = -1;

    const streams::Written written = streams::capture(dir_, [&status, &argv] {
        status = kiosk_bootprof_main(static_cast<int>(argv.size()), const_cast<char**>(argv.data()));
    });

    EXPECT_EQ(status, row.status) << "main's status";
    EXPECT_THAT(after(), row.after) << "what the sampler holds after the run";
    EXPECT_EQ(written.out, "") << "stdout";
    EXPECT_EQ(written.err, row.err) << "stderr";
}

const std::string OPEN_FAILED = "kiosk-bootprof: open failed (/sys/block/sda/stat): No such file or directory\n";
/* A device name too long for the disk path's buffer. */
const std::string LONG_DEV(299, 'd');

const auto START_ERRORS = testing::Values(
    Invocation{"no_stat", KioskBootprofMain::no_stat_source, {"1", "10", "m", "sda"}, 1, OPEN_FAILED, _},
    Invocation{"no_disk", KioskBootprofMain::no_disk_source, {"1", "10", "m", "sda"}, 1, OPEN_FAILED, _},
    Invocation{"no_load", KioskBootprofMain::no_load_source, {"1", "10", "m", "sda"}, 1, OPEN_FAILED, _},
    Invocation{"stat_does_not_parse",
               KioskBootprofMain::the_stat_line_nonsense,
               {},
               1,
               "kiosk-bootprof: /proc/stat cpu line did not parse 7 fields\n",
               _},
    Invocation{"disk_does_not_parse",
               KioskBootprofMain::the_disk_line_short,
               {"1"},
               1,
               "kiosk-bootprof: /sys/block/mmcblk0/stat did not parse 11 fields\n",
               _},
    Invocation{"load_does_not_parse",
               KioskBootprofMain::the_load_line_short,
               {"1", "0"},
               1,
               "kiosk-bootprof: /proc/loadavg field 4 did not parse\n",
               _},
    Invocation{"device_name_too_long",
               KioskBootprofMain::as_set_up,
               {"0", "1000", "m", LONG_DEV.c_str()},
               1,
               "kiosk-bootprof: the device name is too long: " + LONG_DEV + "\n",
               Field("reads", &After::reads, 0U)},
    Invocation{"profile_not_written",
               KioskBootprofMain::as_set_up,
               {"0", "1000", "/data/boot-cpu-io"},
               1,
               "kiosk-bootprof: the profile was not all written to /data/boot-cpu-io\n",
               Field("samples", &After::samples, 1U)});

INSTANTIATE_TEST_SUITE_P(StartErrors, KioskBootprofMain, START_ERRORS, row_name<Invocation>);

const auto RUNS = testing::Values(
    Invocation{"arguments_not_numbers_read_as_zero",
               KioskBootprofMain::as_set_up,
               {"bad", "bad", "run", "sda"},
               0,
               "",
               AllOf(Field("samples", &After::samples, 1U), Field("interval", &After::interval, 1000U))},
    Invocation{
        "one_sample_then_the_duration_stops_it",
        KioskBootprofMain::as_set_up,
        {"0", "0", "run", "sda"},
        0,
        "",
        AllOf(Field("samples", &After::samples, 1U),
              Field("interval", &After::interval, 1000U),
              Field("modules", &After::modules, 2U),
              Field("profile", &After::profile, HasSubstr("# dev=sda interval=1000 samples=1 late=0")),
              Field("profile", &After::profile, HasSubstr("#M count=2 overflow=0\n#M 0.00 mod_a\n#M 0.00 mod_b\n")))},
    Invocation{
        "stopped_by_a_signal_on_a_frozen_clock",
        KioskBootprofMain::a_signal_at_the_third_sleep,
        {"100", "50", "run"},
        0,
        "",
        AllOf(Field("samples", &After::samples, 3U), Field("late", &After::late, 0U), Field("stop", &After::stop, 1))},
    Invocation{"every_sample_late_on_a_moving_clock",
               KioskBootprofMain::a_clock_moving_400_ms_a_read_and_a_signal_at_the_sixth_sleep,
               {"100", "1", "run", "sda"},
               0,
               "",
               AllOf(Field("samples", &After::samples, 6U),
                     Field("late", &After::late, 6U),
                     Field("profile", &After::profile, HasSubstr("samples=6 late=6")))},
    Invocation{"no_module_file",
               KioskBootprofMain::no_module_source,
               {"0", "1000", "run", "sda"},
               0,
               "",
               Field("modules", &After::modules, 0U)},
    Invocation{"stopped_before_the_first_sample",
               KioskBootprofMain::stopped_before_the_start,
               {"100", "1000", "run", "sda"},
               0,
               "",
               Field("samples", &After::samples, 0U)},
    Invocation{"the_sample_buffer_fills",
               KioskBootprofMain::as_set_up,
               {"100000", "1", "run", "sda"},
               0,
               "",
               Field("samples", &After::samples, kiosk_bootprof_max_samples)});

INSTANTIATE_TEST_SUITE_P(Runs, KioskBootprofMain, RUNS, row_name<Invocation>);

const auto SOURCE_FAILURES =
    testing::Values(Invocation{"the_cpu_read_fails",
                               KioskBootprofMain::the_fourth_read_fails,
                               {"100", "1000", "run", "sda"},
                               0,
                               "",
                               Field("samples", &After::samples, 0U)},
                    Invocation{"the_disk_read_fails",
                               KioskBootprofMain::the_fifth_read_fails,
                               {"100", "1000", "run", "sda"},
                               0,
                               "",
                               Field("samples", &After::samples, 0U)},
                    Invocation{"the_load_read_fails",
                               KioskBootprofMain::the_sixth_read_fails,
                               {"100", "1000", "run", "sda"},
                               0,
                               "",
                               Field("samples", &After::samples, 0U)},
                    Invocation{"the_module_read_fails",
                               KioskBootprofMain::the_seventh_read_fails,
                               {"0", "1000", "run", "sda"},
                               0,
                               "",
                               AllOf(Field("samples", &After::samples, 1U), Field("modules", &After::modules, 0U))},
                    Invocation{"the_first_lseek_fails",
                               KioskBootprofMain::the_first_lseek_fails,
                               {"0", "1000", "run", "sda"},
                               1,
                               "kiosk-bootprof: /proc/stat cpu line did not parse 7 fields\n",
                               _});

INSTANTIATE_TEST_SUITE_P(SourceFailures, KioskBootprofMain, SOURCE_FAILURES, row_name<Invocation>);

/* A function's assertion, run on the input that breaks it: the call aborts, and stderr names the function and the
 * expression asserted. */
class KioskBootprofDeathTest : public KioskBootprof {};

TEST_F(KioskBootprofDeathTest, RereadOfANoByteBufferAborts) {
    char buf[1] = {'\0'};
    const int32_t fd = open_at_end("stat");

    const streams::Ended ended = streams::capture_in_child(dir_, [&] { (void)kiosk_bootprof_reread(fd, buf, 0); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("reread", "cap >= 1"))
        << "stderr: reread's assertion that the buffer holds a byte";
}

TEST_F(KioskBootprofDeathTest, ARereadOfMoreThanItAskedAborts) {
    std::vector<char> buf(16, '\0');
    bootprof_mock.read_claims = static_cast<ssize_t>(buf.size());
    const int32_t fd = open_at_end("stat");

    const streams::Ended ended =
        streams::capture_in_child(dir_, [&] { (void)kiosk_bootprof_reread(fd, buf.data(), buf.size()); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("reread", "(size_t)n < cap"))
        << "stderr: reread's assertion that the bytes read leave room for the terminator";
}

TEST_F(KioskBootprofDeathTest, ReadCpuIntoNoBufferAborts) {
    *kiosk_bootprof_fd_stat = open_at_end("stat");

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_bootprof_read_cpu(nullptr); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("read_cpu", "out != NULL"))
        << "stderr: read_cpu's assertion that it has a buffer to fill";
}

TEST_F(KioskBootprofDeathTest, ABootIdReadPastItsBufferAborts) {
    bootprof_mock.read_claims = kiosk_bootprof_bootid;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_bootprof_flush_output(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("read_bootid", "n < BOOTID"))
        << "stderr: read_bootid's assertion that the bytes read fit its buffer";
}

TEST_F(KioskBootprofDeathTest, AHeaderLongerThanALineAborts) {
    const std::string out = path("flush");
    const std::string long_name(kiosk_bootprof_line, 'd');
    *kiosk_bootprof_dev_name = long_name.c_str();
    *kiosk_bootprof_out_path = out.c_str();

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_bootprof_flush_output(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("put_line", "len >= 0 && len < LINE"))
        << "stderr: put_line's assertion that the line was formatted and fits";
}

TEST_F(KioskBootprofDeathTest, AFailedFormatAborts) {
    const std::string out = path("flush");
    *kiosk_bootprof_out_path = out.c_str();
    bootprof_mock.snprintf_fail_at = 2;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_bootprof_flush_output(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("put_line", "len >= 0 && len < LINE"))
        << "stderr: put_line's assertion that the line was formatted and fits";
}

TEST_F(KioskBootprofDeathTest, NoOutputPathAborts) {
    *kiosk_bootprof_out_path = nullptr;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_bootprof_flush_output(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("flush_output", "out_path != NULL"))
        << "stderr: flush_output's assertion that it has an output path";
}

TEST_F(KioskBootprofDeathTest, SamplingOnAZeroIntervalAborts) {
    *kiosk_bootprof_fd_stat = open_at_end("stat");
    *kiosk_bootprof_fd_disk = open_at_end("disk");
    *kiosk_bootprof_fd_load = open_at_end("load");
    *kiosk_bootprof_interval_ms = 0;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { kiosk_bootprof_sample_all(); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("sample_all", "interval_ms > 0U"))
        << "stderr: sample_all's assertion that the interval is not zero";
}

TEST_F(KioskBootprofDeathTest, ALateCountAboveTheSamplesTakenAborts) {
    const std::string out = path("run");
    std::vector<const char*> argv = {"kiosk-bootprof", "100", "1", out.c_str(), "sda"};
    bootprof_mock.clock_step_ns = 400000000ULL;
    bootprof_mock.sleep_stop_at = 6;
    /* sample_all starts its late count from n_late, which is 0 at entry once per process, so presetting it is the way
     * to reach the assertion that late is below the samples taken. */
    *kiosk_bootprof_n_late = 1;

    const streams::Ended ended = streams::capture_in_child(
        dir_, [&] { (void)kiosk_bootprof_main(static_cast<int>(argv.size()), const_cast<char**>(argv.data())); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("sample_all", "late < count"))
        << "stderr: sample_all's assertion that fewer samples are late than were taken";
}

TEST_F(KioskBootprofDeathTest, ScanningAPastFullTableAborts) {
    *kiosk_bootprof_fd_mods = open_at_end("modules");
    *kiosk_bootprof_n_mods = kiosk_bootprof_max_mods + 1;

    const streams::Ended ended = streams::capture_in_child(dir_, [] { kiosk_bootprof_scan_modules(0); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("scan_modules", "n_mods <= MAX_MODS"))
        << "stderr: scan_modules's assertion that the table is not past full";
}

TEST_F(KioskBootprofDeathTest, MainWithNoArgumentsVectorAborts) {
    const streams::Ended ended = streams::capture_in_child(dir_, [] { (void)kiosk_bootprof_main(2, nullptr); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("main", "argv != NULL"))
        << "stderr: main's assertion that it has an arguments vector";
}

/* Which of read_load's two counts is no place to store to. */
struct NoCount {
    const char* name;
    bool nrun_null;
    bool nproc_null;
};

class KioskBootprofReadLoadDeathTest : public KioskBootprof, public testing::WithParamInterface<NoCount> {};

TEST_P(KioskBootprofReadLoadDeathTest, AReadIntoNoCountAborts) {
    const NoCount& row = GetParam();
    *kiosk_bootprof_fd_load = open_at_end("load");
    uint32_t nrun = 0;
    uint32_t nproc = 0;
    uint32_t* const into_nrun = row.nrun_null ? nullptr : &nrun;
    uint32_t* const into_nproc = row.nproc_null ? nullptr : &nproc;

    const streams::Ended ended =
        streams::capture_in_child(dir_, [&] { (void)kiosk_bootprof_read_load(into_nrun, into_nproc); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err, streams::failed_assertion_in("read_load", "nrun != NULL && nproc != NULL"))
        << "stderr: read_load's assertion that both counts have a place to go";
}

const auto EACH_COUNT = testing::Values(NoCount{"no_nrun", true, false}, NoCount{"no_nproc", false, true});

INSTANTIATE_TEST_SUITE_P(EachCount, KioskBootprofReadLoadDeathTest, EACH_COUNT, row_name<NoCount>);

/* A module name cut to this many characters, and how many modules the table holds already. */
struct UnfitModule {
    const char* name;
    size_t len;
    uint32_t n_mods;
};

class KioskBootprofNoteModuleDeathTest : public KioskBootprof, public testing::WithParamInterface<UnfitModule> {};

TEST_P(KioskBootprofNoteModuleDeathTest, ANoteOfAnUnfitModuleAborts) {
    const UnfitModule& row = GetParam();
    const std::string name(31, 'n');
    *kiosk_bootprof_n_mods = row.n_mods;

    const streams::Ended ended =
        streams::capture_in_child(dir_, [&] { kiosk_bootprof_note_module(name.c_str(), row.len, 0); });

    EXPECT_EQ(ended.signal, SIGABRT) << "the signal that ended the call: an abort";
    EXPECT_THAT(ended.written.err,
                streams::failed_assertion_in("note_module", "len > 0 && len < MODNAME && count <= MAX_MODS"))
        << "stderr: note_module's assertion that the name fits and the table has room";
}

const auto EACH_OPERAND = testing::Values(UnfitModule{"empty_name", 0, 0},
                                          UnfitModule{"name_at_MODNAME", 32, 0},
                                          UnfitModule{"table_past_full", 5, 513});

INSTANTIATE_TEST_SUITE_P(EachOperand, KioskBootprofNoteModuleDeathTest, EACH_OPERAND, row_name<UnfitModule>);

}  // namespace
