#include <cassert>
namespace Fw { void SwAssert(int line); }
#define FW_ASSERT(cond) ((cond) ? static_cast<void>(0) : Fw::SwAssert(__LINE__))
typedef const int *IntPtr;
int a1(const int *p) { assert(p); return *p; }                                // P1
int a2(const int *p) { assert(p != nullptr); return *p; }                     // P2
int f1(const int *p) { FW_ASSERT(p); return *p; }                             // P3
int f2(const int *p) { FW_ASSERT(p != nullptr); return *p; }                  // P4
int f3(unsigned count) { FW_ASSERT(count); return static_cast<int>(count); }  // P5
int f4(IntPtr q) { FW_ASSERT(q); return *q; }                                 // P6
