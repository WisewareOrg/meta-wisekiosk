/** The case runner the C unit tests share: each case runs in a child process, and the runner judges how it ended. */
#ifndef TESTING_CASE_H
#define TESTING_CASE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/** How a case must end. A NULL stream means the stream must be empty. */
struct case_expected {
    bool exits;       ///< true: the code under test calls exit; false: the body returns.
    int32_t status;   ///< The exit status, when exits.
    const char* out;  ///< The child's stdout, exactly.
    const char* err;  ///< The child's stderr, exactly.
};

/**
 * Make the scratch directory and the report page the children write; the first call of main.
 * @param unit The unit's name, which names the scratch directory and the run's summary.
 */
void case_setup(const char* unit);

/**
 * A path in the scratch directory, the same for the same name until case_finish.
 * @param name The file's name; the empty name gives the directory itself, with a trailing slash.
 * @return The path.
 */
const char* case_path(const char* name);

/**
 * Write a scratch file, replacing what it held.
 * @param name The file's name.
 * @param text What it holds.
 */
void case_put(const char* name, const char* text);

/**
 * Write a scratch file that may hold a NUL, replacing what it held.
 * @param name The file's name.
 * @param bytes What it holds.
 * @param size How many bytes.
 */
void case_put_bytes(const char* name, const char* bytes, size_t size);

/**
 * Read a scratch file, as text: out ends with a NUL, and a missing file reads as empty.
 * @param name The file's name.
 * @param out Receives at most cap - 1 bytes and the NUL.
 * @param cap The size of out, at least 1.
 * @return How many bytes were read.
 */
size_t case_read(const char* name, char* out, size_t cap);

/**
 * Inside a case, record a check that did not hold and print it to the case's stderr.
 * @param held Whether the check held.
 * @param file The test's file.
 * @param line The check's line.
 * @param text The check, as written.
 */
void case_check(bool held, const char* file, int32_t line, const char* text);

/** Check a condition inside a case; a check that does not hold fails the case. */
#define CHECK(condition) case_check((condition), __FILE__, __LINE__, #condition)

/**
 * Run body(row) in a child, and fail the run unless the child ended as expected with no failed CHECK.
 * @param name The case's name, printed when it fails.
 * @param body The case.
 * @param row The row of the case's table, or 0.
 * @param expected How the case must end.
 */
void case_assert(const char* name, void (*const body)(size_t row), size_t row, struct case_expected expected);

/**
 * Remove the scratch directory.
 * @return main's status: 0 only if every case passed.
 */
int32_t case_finish(void);

#endif
