#include <cassert>
namespace Fw { void SwAssert(int line); }
#define FW_ASSERT(cond) ((cond) ? static_cast<void>(0) : Fw::SwAssert(__LINE__))
int a1(const int *p) { assert(p); return *p; }
int a2(const int *p) { assert(p != nullptr); return *p; }
int f1(const int *p) { FW_ASSERT(p); return *p; }
int f2(const int *p) { FW_ASSERT(p != nullptr); return *p; }
