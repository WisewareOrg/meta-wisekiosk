/** The standard streams of the C unit tests: what the code under test writes to stdout and stderr, read back. */
#ifndef TESTING_STREAMS_HPP
#define TESTING_STREAMS_HPP

#include <fcntl.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>
#include <system_error>

#include <gmock/gmock.h>

namespace streams {

/** What a call wrote to each stream. */
struct Written {
    std::string out;  ///< The bytes written to stdout.
    std::string err;  ///< The bytes written to stderr.
};

/**
 * What a failed assertion writes to stderr, matched on the function that asserted: glibc's message names the file
 * and its line too, which an edit above the assertion would change.
 * @param function The function the assertion is in.
 * @return A matcher of stderr.
 */
inline testing::Matcher<const std::string&> failed_assertion_in(const std::string& function) {
    return testing::HasSubstr(function + ": Assertion");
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
 * Point a descriptor at a file, replacing what the file held.
 * @param fd The descriptor.
 * @param path The file.
 */
inline void send_to(int fd, const std::string& path) {
    const int file = open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);

    if (file < 0 || dup2(file, fd) != fd || close(file) != 0)
        throw std::system_error(errno, std::generic_category(), path);
}

/**
 * Send stdout to a file: the first act of a death test's statement, so the test reads after the child has exited
 * what it wrote. What stdout's buffer held is flushed to the stream before.
 * @param path The file.
 */
inline void send_stdout_to(const std::string& path) {
    (void)std::fflush(stdout);
    send_to(STDOUT_FILENO, path);
}

/** Sends stdout and stderr to files for its lifetime, and gives each descriptor back when it ends. */
class Redirected {
  public:
    /**
     * @param out_path The file stdout goes to.
     * @param err_path The file stderr goes to.
     */
    Redirected(const std::string& out_path, const std::string& err_path)
        : saved_out_(dup(STDOUT_FILENO)), saved_err_(dup(STDERR_FILENO)) {
        if (saved_out_ < 0 || saved_err_ < 0)
            throw std::system_error(errno, std::generic_category(), "dup");
        (void)std::fflush(stdout);
        (void)std::fflush(stderr);
        send_to(STDOUT_FILENO, out_path);
        send_to(STDERR_FILENO, err_path);
    }

    Redirected(const Redirected&) = delete;
    Redirected& operator=(const Redirected&) = delete;

    ~Redirected() {
        (void)std::fflush(stdout);
        (void)std::fflush(stderr);
        (void)dup2(saved_out_, STDOUT_FILENO);
        (void)dup2(saved_err_, STDERR_FILENO);
        (void)close(saved_out_);
        (void)close(saved_err_);
    }

  private:
    const int saved_out_;
    const int saved_err_;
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

    {
        const Redirected redirected(out_path, err_path);

        call();
    }
    return Written{read_file(out_path), read_file(err_path)};
}

}  // namespace streams

#endif
