#include <assert.h>
#include <stddef.h>
typedef int *int_ptr;
int cmp(const int *p) { assert(p != NULL); return *p; }
int lgc(const int *p, int n) { assert(p != NULL && n > 0); return n; }
int ptr(const int *p) { assert(p); return *p; }
int num(unsigned count) { assert(count); return (int)count; }
int tdf(int_ptr q) { assert(q); return *q; }
int qual(int *const r) { assert(r); return *r; }
