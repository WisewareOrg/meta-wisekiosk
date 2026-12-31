/**
 * The standard streams of the C unit tests: what the code under test writes to stdout and stderr, read back, from a
 * call that returns or from one run in a child process that it may end.
 *
 * A call that may end the process goes through `capture_in_child`: a sanitizer's report then shows in the child's
 * stderr even where its exit status is the code's own. GoogleTest's death-test macros are not used, since their
 * expansion holds a `goto` (JPL Rule 11), an unchecked `fprintf` and `fflush` (Rule 14) and conditions with side
 * effects (Rule 19). A suite that forks is named with GoogleTest's `DeathTest` suffix, whose suites run first, so every
 * fork comes before a later test could start a thread. An `exit` reached in process would end the binary as a pass,
 * which the Makefile's `check` finds through GoogleTest's `TEST_PREMATURE_EXIT_FILE`.
 */
#ifndef TESTING_STREAMS_HPP
#define TESTING_STREAMS_HPP

#include <fcntl.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <optional>
#include <stdexcept>
#include <string>
#include <system_error>
#include <utility>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

namespace streams {

/** What a call wrote to each stream. */
struct Written {
    std::string out;  ///< The bytes written to stdout.
    std::string err;  ///< The bytes written to stderr.
};

/**
 * What a failed assertion writes to stderr, matched on glibc's message from the function's name to the word failed,
 * which quotes the asserted expression, and not on the file and line before it, which an edit above the assertion
 * would change.
 * @param function The function the assertion is in.
 * @param expression The asserted expression, as the assertion's source spells it.
 * @return A matcher of stderr.
 */
inline testing::Matcher<const std::string&> failed_assertion_in(const std::string& function,
                                                                const std::string& expression) {
    return testing::HasSubstr(function + ": Assertion `" + expression + "' failed.");
}

/**
 * Read a file whole.
 * @param path The file.
 * @return Its bytes; a file that does not exist reads as empty.
 */
inline std::string read_file(const std::string& path) {
    std::ifstream file(path, std::ios::binary);

    return std::string(std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>());
}

/**
 * Read the file a stream was sent to, whole.
 * @param path The file.
 * @return Its bytes.
 * @throws std::runtime_error The file does not exist: the stream was never sent.
 */
inline std::string read_sent(const std::string& path) {
    const bool sent = std::filesystem::exists(path);

    if (!sent)
        throw std::runtime_error(path + ": the stream was never sent");
    return read_file(path);
}

/**
 * Remove the files `stdout` and `stderr` in a directory, so that only a send can make them.
 * @param dir The directory.
 */
inline void remove_streams_in(const std::string& dir) {
    (void)std::filesystem::remove(dir + "/stdout");
    (void)std::filesystem::remove(dir + "/stderr");
}

/**
 * Point a descriptor at a file, replacing what the file held.
 * @param fd The descriptor.
 * @param path The file.
 */
inline void send_to(int32_t fd, const std::string& path) {
    const int32_t file = open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);

    if (file < 0)
        throw std::system_error(errno, std::generic_category(), path);
    const int32_t duplicated = dup2(file, fd);
    const int32_t closed = close(file);

    if (duplicated != fd || closed != 0)
        throw std::system_error(errno, std::generic_category(), path);
}

/**
 * In a destructor, which cannot throw: report a call that failed as a failure of the test, with the call's errno.
 * @param held Whether the call succeeded.
 * @param what What the call did.
 * @param fd The descriptor it did it to.
 */
inline void fail_unless(bool held, const char* what, int32_t fd) {
    const int32_t error = errno;

    if (!held)
        ADD_FAILURE() << what << " descriptor " << fd << ": " << std::strerror(error);
}

/**
 * Flush a stream and save a copy of its descriptor.
 * @param stream The stream.
 * @param fd Its descriptor.
 * @return The copy.
 */
inline int32_t flush_and_save_copy(std::FILE* stream, int32_t fd) {
    const int32_t flushed = std::fflush(stream);

    if (flushed != 0)
        throw std::system_error(errno, std::generic_category(), "fflush");
    const int32_t saved = dup(fd);

    if (saved < 0)
        throw std::system_error(errno, std::generic_category(), "dup");
    return saved;
}

/** Sends one standard stream to a file for its lifetime, and gives its descriptor back when it ends. */
class Sent {
  public:
    /**
     * @param stream The stream.
     * @param fd Its descriptor.
     * @param path The file it goes to.
     */
    Sent(std::FILE* stream, int32_t fd, const std::string& path)
        : stream_(stream), fd_(fd), saved_(flush_and_save_copy(stream, fd)) {
        try {
            send_to(fd_, path);
        } catch (...) {
            const int32_t closed = close(saved_);

            fail_unless(closed == 0, "closing the saved copy of", fd_);
            throw;
        }
    }

    Sent(const Sent&) = delete;
    Sent& operator=(const Sent&) = delete;

    ~Sent() {
        const int32_t flushed = std::fflush(stream_);

        fail_unless(flushed == 0, "flushing the stream of", fd_);
        const int32_t restored = dup2(saved_, fd_);

        fail_unless(restored == fd_, "restoring", fd_);
        const int32_t closed = close(saved_);

        fail_unless(closed == 0, "closing the saved copy of", fd_);
    }

  private:
    std::FILE* const stream_;
    const int32_t fd_;
    const int32_t saved_;
};

/** Sends stdout and stderr to files for its lifetime, and gives each descriptor back when it ends, stderr first. */
class Redirected {
  public:
    /**
     * @param out_path The file stdout goes to.
     * @param err_path The file stderr goes to.
     */
    Redirected(const std::string& out_path, const std::string& err_path)
        : out_(stdout, STDOUT_FILENO, out_path), err_(stderr, STDERR_FILENO, err_path) {}

  private:
    const Sent out_;
    const Sent err_;
};

/**
 * Run a call that returns, with stdout and stderr sent to files in a directory.
 * @param dir The directory, which receives the files `stdout` and `stderr`.
 * @param call The call.
 * @return What the call wrote to each stream.
 */
template <typename Call>
Written capture(const std::string& dir, Call call) {
    const std::string out_path = dir + "/stdout";
    const std::string err_path = dir + "/stderr";

    remove_streams_in(dir);
    {
        const Redirected redirected(out_path, err_path);

        call();
    }
    return Written{read_sent(out_path), read_sent(err_path)};
}

/** How a call run in a child process ended, and what it wrote to each stream. */
struct Ended {
    std::optional<int32_t> exit_code;  ///< The status it exited with; none where a signal ended it or it returned.
    std::optional<int32_t> signal;     ///< The signal that ended it; none where it exited or returned.
    Written written;                   ///< What it wrote to stdout and stderr.
};

/** The byte the child writes on its report pipe when its call returned. */
constexpr uint8_t RETURNED = 'R';
/** The byte the child writes on its report pipe when its call threw. */
constexpr uint8_t THREW = 'T';

/** The child's report pipe. */
struct Pipe {
    int32_t read_end;   ///< The parent's end.
    int32_t write_end;  ///< The child's end.
};

/**
 * Flush every stdio stream, so the child starts with no byte of the parent's buffered, and open the report pipe.
 * @return The pipe.
 */
inline Pipe flush_all_and_open_pipe() {
    const int32_t flushed = std::fflush(nullptr);

    if (flushed != 0)
        throw std::system_error(errno, std::generic_category(), "fflush");
    int32_t ends[2] = {-1, -1};
    const int32_t piped = pipe2(ends, O_CLOEXEC);

    if (piped != 0)
        throw std::system_error(errno, std::generic_category(), "pipe2");
    return Pipe{ends[0], ends[1]};
}

/** In the child: end it by SIGKILL, which the parent reads as the helper's own failure. */
[[noreturn]] inline void kill_child() noexcept {
    (void)raise(SIGKILL);
    _exit(EXIT_FAILURE);
}

/**
 * In the child: send stdout and stderr to the files `stdout` and `stderr` in a directory.
 * @param dir The directory.
 * @return Whether both were sent.
 */
inline bool sent_to_files_in(const std::string& dir) noexcept {
    try {
        send_to(STDOUT_FILENO, dir + "/stdout");
        send_to(STDERR_FILENO, dir + "/stderr");
    } catch (...) {
        return false;
    }
    return true;
}

/**
 * In the child: run the call, which may end the process.
 * @param call The call.
 * @return The report of a call that returned: RETURNED, or THREW where it threw.
 */
template <typename Call>
uint8_t outcome_of(Call& call) noexcept {
    try {
        call();
    } catch (...) {
        return THREW;
    }
    return RETURNED;
}

/**
 * In the child: write the report on the pipe and exit 0, or end by SIGKILL where the report cannot be written.
 * @param report The pipe's write end.
 * @param outcome The report.
 */
[[noreturn]] inline void report_and_exit(int32_t report, uint8_t outcome) noexcept {
    const ssize_t reported = write(report, &outcome, 1);

    if (reported != 1)
        kill_child();
    _exit(0);
}

/**
 * In the child: send its streams to the files in a directory, run the call, and report a return or a throw.
 * @param dir The directory.
 * @param call The call.
 * @param report The pipe's write end.
 */
template <typename Call>
[[noreturn]] void run_in_child(const std::string& dir, Call& call, int32_t report) noexcept {
    const bool sent = sent_to_files_in(dir);

    if (!sent)
        kill_child();
    report_and_exit(report, outcome_of(call));
}

/**
 * In the parent: close the pipe's write end, then read the child's report, at most one byte, and close the read end.
 * @param pipe The pipe.
 * @return The report, or none where the child wrote none.
 */
inline std::optional<uint8_t> read_report_and_close(const Pipe& pipe) {
    const int32_t write_closed = close(pipe.write_end);
    uint8_t byte = 0;
    const ssize_t got = read(pipe.read_end, &byte, 1);
    const int32_t read_closed = close(pipe.read_end);

    if (write_closed != 0 || got < 0 || read_closed != 0)
        throw std::system_error(errno, std::generic_category(), "the report pipe");
    return got == 1 ? std::optional<uint8_t>(byte) : std::nullopt;
}

/**
 * In the parent: wait for the child to end.
 * @param child The child.
 * @return Its wait status.
 */
inline int32_t wait_for_status(pid_t child) {
    int32_t status = 0;
    const pid_t waited = waitpid(child, &status, 0);

    if (waited != child)
        throw std::system_error(errno, std::generic_category(), "waitpid");
    return status;
}

/**
 * How a child that wrote no report ended: by an exit, or by a signal other than SIGKILL, which is the helper's own.
 * @param status Its wait status, from `wait_for_status`, which waits without WUNTRACED or WCONTINUED, so it is an exit
 * or a signal death.
 * @param written What it wrote to each stream.
 * @return How it ended.
 * @throws std::runtime_error It was killed by SIGKILL, the helper's own.
 */
inline Ended ended_unreported(int32_t status, Written written) {
    if (WIFEXITED(status))
        return Ended{WEXITSTATUS(status), std::nullopt, std::move(written)};

    const int32_t by = WTERMSIG(status);

    if (by == SIGKILL)
        throw std::runtime_error("the child sent no stream or no report");
    return Ended{std::nullopt, by, std::move(written)};
}

/**
 * How the child ended: a call that returned has neither status nor signal, and one that threw, the only other report,
 * is the test's defect.
 * @param report Its report, or none.
 * @param status Its wait status.
 * @param written What it wrote to each stream.
 * @return How it ended.
 * @throws std::runtime_error The call threw.
 */
inline Ended ended_as(const std::optional<uint8_t>& report, int32_t status, Written written) {
    const bool returned = report == std::optional<uint8_t>(RETURNED);
    const bool reported = report.has_value();

    if (returned)
        return Ended{std::nullopt, std::nullopt, std::move(written)};
    if (reported)
        throw std::runtime_error("the call threw");
    return ended_unreported(status, std::move(written));
}

/**
 * In the parent: read the child's report, wait for it to end, and read the files it wrote.
 * @param child The child.
 * @param pipe The report pipe.
 * @param dir The directory that received the files `stdout` and `stderr`.
 * @return How it ended, and what it wrote to each stream.
 */
inline Ended wait_for_child(pid_t child, const Pipe& pipe, const std::string& dir) {
    const std::optional<uint8_t> report = read_report_and_close(pipe);
    const int32_t status = wait_for_status(child);

    return ended_as(report, status, Written{read_sent(dir + "/stdout"), read_sent(dir + "/stderr")});
}

/**
 * Run a call that may end the process in a child process, GoogleTest's fast death-test style, with stdout and stderr
 * sent to files in a directory, and read how it ended once the child has.
 * @param dir The directory, which receives the files `stdout` and `stderr`.
 * @param call The call.
 * @return How it ended, and what it wrote to each stream.
 */
template <typename Call>
Ended capture_in_child(const std::string& dir, Call call) {
    remove_streams_in(dir);
    const Pipe pipe = flush_all_and_open_pipe();
    const pid_t child = fork();

    if (child < 0)
        throw std::system_error(errno, std::generic_category(), "fork");
    if (child == 0)
        run_in_child(dir, call, pipe.write_end);
    return wait_for_child(child, pipe, dir);
}

}  // namespace streams

#endif
