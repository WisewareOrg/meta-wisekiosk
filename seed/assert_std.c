#include <assert.h>
#include <stddef.h>
int cmp(const int *p) { assert(p != NULL); return *p; }                 /* C1 comparison */
int lgc(const int *p, int n) { assert(p != NULL && n > 0); return n; }  /* C2 logical */
int ptr(const int *p) { assert(p); return *p; }                         /* C3 pointer */
int num(unsigned count) { assert(count); return (int)count; }           /* C4 integer */
