#ifndef ASSERT_H_SEED
#define ASSERT_H_SEED
#include <assert.h>
#include <stddef.h>
static inline int deref(const int *p) { assert(p != NULL); return *p; } /* H1 comparison in a header a C unit includes */
#endif
