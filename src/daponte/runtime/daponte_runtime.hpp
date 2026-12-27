// daponte_runtime.hpp: support code for Da Ponte-generated C++. No heap, no STL.
#pragma once
#include <math.h>
#include <stddef.h>
#include <stdint.h>

// Called when generated code hits an impossible situation (division by zero, index out of range).
// The default does nothing and lets the caller continue with a safe value; firmware should define
// DAPONTE_FAULT_HANDLER to stop the motors instead. The handler is a global function (firmware defines it at file
// scope), so it is declared outside the namespace.
#ifdef DAPONTE_FAULT_HANDLER
void DAPONTE_FAULT_HANDLER(const char* what);
#endif

namespace daponte {

#ifdef DAPONTE_FAULT_HANDLER
inline void fault(const char* what) { ::DAPONTE_FAULT_HANDLER(what); }
#else
inline void fault(const char*) {}
#endif

template <typename T>
struct List {
    const T* data;
    size_t len;
};

// Option<T>: `has` says whether `value` holds anything (spec 5.4).
template <typename T>
struct Option {
    bool has;
    T value;
};

// Result<T, E>: `ok` says whether `value` (success) or `error` (failure) is meaningful.
template <typename T, typename E>
struct Result {
    bool ok;
    T value;
    E error;
};

template <typename T, size_t N>
struct Array {
    T items[N];
    operator List<T>() const { return List<T>{items, N}; }
};

template <typename T>
inline T at(List<T> list, int64_t i) {
    if (i < 0 || (uint64_t)i >= (uint64_t)list.len) {
        fault("list index out of range");
        return list.len > 0 ? list.data[0] : T{};
    }
    return list.data[i];
}

// Int arithmetic (spec 5.1): overflow is checked, never silently wrapped.
inline int64_t iadd(int64_t a, int64_t b) {
    int64_t r;
    if (__builtin_add_overflow(a, b, &r)) { fault("Int overflow"); return 0; }
    return r;
}
inline int64_t isub(int64_t a, int64_t b) {
    int64_t r;
    if (__builtin_sub_overflow(a, b, &r)) { fault("Int overflow"); return 0; }
    return r;
}
inline int64_t imul(int64_t a, int64_t b) {
    int64_t r;
    if (__builtin_mul_overflow(a, b, &r)) { fault("Int overflow"); return 0; }
    return r;
}
inline int64_t ineg(int64_t a) { return isub(0, a); }
inline int64_t iabs(int64_t a) { return a < 0 ? ineg(a) : a; }
// bits of an Int: a shift counts 0 to 63; shift_left is checked like every Int operation, shift_right keeps the sign
inline int64_t ishl(int64_t a, int64_t n) {
    if (n < 0 || n > 63) { fault("shift out of range"); return 0; }
    int64_t r = a;
    for (int64_t k = 0; k < n; ++k) r = imul(r, 2);
    return r;
}
inline int64_t ishr(int64_t a, int64_t n) {
    if (n < 0 || n > 63) { fault("shift out of range"); return 0; }
    return a >= 0 ? (a >> n) : ~((~a) >> n);
}
inline int64_t ipow(int64_t a, int64_t n) {
    int64_t r = 1;
    for (int64_t k = 0; k < n; ++k) r = imul(r, a);
    return r;
}
// double -> Int conversions; out-of-range values fault instead of being undefined behaviour
inline int64_t to_int(double x) {
    if (!(x >= -9223372036854775808.0 && x < 9223372036854775808.0)) { fault("Int overflow"); return 0; }
    return (int64_t)x;
}
inline int64_t iround(double x) { return to_int(round(x)); }  // halves away from zero, exactly (not floor(x + 0.5))
inline int64_t ifloor(double x) { return to_int(floor(x)); }
inline int64_t iceil(double x) { return to_int(ceil(x)); }

// Floored remainder (the divisor's sign), as Da Ponte's `%`: -10 % 360 is 350, unlike C++'s % and fmod.
inline int64_t imod(int64_t a, int64_t b) {
    if (b == 0) {
        fault("remainder of a division by zero");
        return 0;
    }
    int64_t r = a % b;
    return (r != 0 && ((r < 0) != (b < 0))) ? r + b : r;
}
inline double mod(double a, double b) {
    if (b == 0.0) {
        fault("remainder of a division by zero");
        return 0.0;
    }
    double r = fmod(a, b);
    return (r != 0.0 && ((r < 0) != (b < 0))) ? r + b : r;
}
inline double div(double a, double b) {
    if (b == 0.0) {
        fault("division by zero");
        return 0.0;
    }
    return a / b;
}

// max(a, b) and min(a, b) of two values, in the type of the result
template <typename T>
inline T vmax(T a, T b) { return a > b ? a : b; }
template <typename T>
inline T vmin(T a, T b) { return a < b ? a : b; }

// The functions of numbers, faulting where the host stops (an argument outside the domain, a result that is not
// finite) and giving 0 rather than handing a NaN or an infinity to the controller's output.
inline double finite_or_fault(double r, const char* what) {
    if (!isfinite(r)) {
        fault(what);
        return 0.0;
    }
    return r;
}
inline double fsqrt(double x) {
    if (x < 0.0) {
        fault("sqrt of a negative value");
        return 0.0;
    }
    return sqrt(x);
}
inline double fpow(double x, double k) {
    if ((x == 0.0 && k < 0.0) || (x < 0.0 && k != floor(k))) {
        fault("power with no finite real result");
        return 0.0;
    }
    return finite_or_fault(pow(x, k), "power produced a non-finite result");
}
inline double ftan(double x) {
    if (fabs(cos(x)) < 1e-12) {
        fault("tan of an odd multiple of 90 deg is infinite");
        return 0.0;
    }
    return tan(x);
}
inline double fasin(double x) {
    if (fabs(x) > 1.0) {
        fault("asin: the argument must be between -1 and 1");
        return 0.0;
    }
    return asin(x);
}
inline double facos(double x) {
    if (fabs(x) > 1.0) {
        fault("acos: the argument must be between -1 and 1");
        return 0.0;
    }
    return acos(x);
}
inline double fexp(double x) { return finite_or_fault(exp(x), "exp produced a non-finite result"); }
inline double fln(double x) {
    if (x <= 0.0) {
        fault("ln: the argument must be positive");
        return 0.0;
    }
    return log(x);
}
inline double flog10(double x) {
    if (x <= 0.0) {
        fault("log10: the argument must be positive");
        return 0.0;
    }
    return log10(x);
}

}  // namespace daponte
