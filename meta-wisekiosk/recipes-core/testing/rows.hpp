/** The rows of the C unit tests' parameterised tables. */
#ifndef TESTING_ROWS_HPP
#define TESTING_ROWS_HPP

#include <string>

#include <gtest/gtest.h>

/**
 * A row's test name: the name generator each table's instantiation names, with its row type.
 * @param info The row, and its index in the table.
 * @return The row's name field.
 */
template <typename Row>
std::string row_name(const testing::TestParamInfo<Row>& info) {
    return info.param.name;
}

#endif
