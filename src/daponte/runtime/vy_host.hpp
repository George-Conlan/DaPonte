// vy_host.hpp: support code for programs Da Ponte compiles for the host (C++17). Generated; do not edit.
#pragma once
#ifdef _WIN32  // processes for io.run; the macros Windows defines that a generated name could meet are taken back
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#undef near
#undef far
#undef TEXT
#undef ERROR
#undef IN
#undef OUT
#undef OPTIONAL
#undef DELETE
#undef CONST
#undef VOID
#else
#include <fcntl.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
#include <dlfcn.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
#endif
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
#include <thread>
#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <charconv>
#include <cinttypes>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace vy {

using Text = std::u32string;

// The shared handle behind lists, maps and enum values. A Da Ponte program is one thread (the one helper thread,
// watch_process's, touches no value), so with GCC's library the count is a plain integer, not an atomic one:
// copying the records a compiler passes at every step then costs an add, not a locked add (on Windows GCC's
// shared_ptr always locks). With clang's library it is the standard shared_ptr.
#if defined(__GLIBCXX__)
template <typename T> using rc = std::__shared_ptr<T, __gnu_cxx::_S_single>;
template <typename T, typename... A> inline rc<T> make_rc(A&&... a) {
    return std::__make_shared<T, __gnu_cxx::_S_single>(std::forward<A>(a)...);
}
#else
template <typename T> using rc = std::shared_ptr<T>;
template <typename T, typename... A> inline rc<T> make_rc(A&&... a) { return std::make_shared<T>(std::forward<A>(a)...); }
#endif

// The functions of numbers (sin, cos, exp, ln, x^y ...): the same results as the evaluator's, to the last bit. On
// Windows they are the Microsoft C runtime's (ucrtbase.dll), which Python uses; MinGW's own (x87 fsin and fcos)
// differ in the last digits, e.g. cos(90 deg). Elsewhere both use the C library's.
namespace m {
#ifdef _WIN32
using F1 = double (*)(double);
using F2 = double (*)(double, double);
inline FARPROC crt_fn(const char* name) {
    static HMODULE crt = LoadLibraryA("ucrtbase.dll");
    return crt ? GetProcAddress(crt, name) : nullptr;
}
inline F1 crt1(const char* name, F1 fallback) { FARPROC f = crt_fn(name); return f ? reinterpret_cast<F1>(reinterpret_cast<void*>(f)) : fallback; }
inline F2 crt2(const char* name, F2 fallback) { FARPROC f = crt_fn(name); return f ? reinterpret_cast<F2>(reinterpret_cast<void*>(f)) : fallback; }
inline double c_sin(double x) { return std::sin(x); }
inline double c_cos(double x) { return std::cos(x); }
inline double c_tan(double x) { return std::tan(x); }
inline double c_asin(double x) { return std::asin(x); }
inline double c_acos(double x) { return std::acos(x); }
inline double c_atan(double x) { return std::atan(x); }
inline double c_exp(double x) { return std::exp(x); }
inline double c_log(double x) { return std::log(x); }
inline double c_log10(double x) { return std::log10(x); }
inline double c_cbrt(double x) { return std::cbrt(x); }
inline double c_atan2(double y, double x) { return std::atan2(y, x); }
inline double c_pow(double x, double y) { return std::pow(x, y); }
inline double sin(double x) { static F1 f = crt1("sin", c_sin); return f(x); }
inline double cos(double x) { static F1 f = crt1("cos", c_cos); return f(x); }
inline double tan(double x) { static F1 f = crt1("tan", c_tan); return f(x); }
inline double asin(double x) { static F1 f = crt1("asin", c_asin); return f(x); }
inline double acos(double x) { static F1 f = crt1("acos", c_acos); return f(x); }
inline double atan(double x) { static F1 f = crt1("atan", c_atan); return f(x); }
inline double exp(double x) { static F1 f = crt1("exp", c_exp); return f(x); }
inline double log(double x) { static F1 f = crt1("log", c_log); return f(x); }
inline double log10(double x) { static F1 f = crt1("log10", c_log10); return f(x); }
inline double cbrt(double x) { static F1 f = crt1("cbrt", c_cbrt); return f(x); }
inline double atan2(double y, double x) { static F2 f = crt2("atan2", c_atan2); return f(y, x); }
inline double pow(double x, double y) { static F2 f = crt2("pow", c_pow); return f(x, y); }
#else
inline double sin(double x) { return std::sin(x); }
inline double cos(double x) { return std::cos(x); }
inline double tan(double x) { return std::tan(x); }
inline double asin(double x) { return std::asin(x); }
inline double acos(double x) { return std::acos(x); }
inline double atan(double x) { return std::atan(x); }
inline double exp(double x) { return std::exp(x); }
inline double log(double x) { return std::log(x); }
inline double log10(double x) { return std::log10(x); }
inline double cbrt(double x) { return std::cbrt(x); }
inline double atan2(double y, double x) { return std::atan2(y, x); }
inline double pow(double x, double y) { return std::pow(x, y); }
#endif
}  // namespace m

// A list is a value, as in Da Ponte, but copying one is cheap: it is a shared handle to its items, and the first
// change to a list something else also holds makes a private copy (copy on write). So a record of lists and
// maps, passed and returned at every step of a compiler, costs a few counters, not a copy of everything.
template <typename T> class List {
    rc<std::vector<T>> p_;
    static const std::vector<T>& none() { static const std::vector<T> e; return e; }
    std::vector<T>& own() {
        if (!p_) p_ = make_rc<std::vector<T>>();
        else if (p_.use_count() > 1) p_ = make_rc<std::vector<T>>(*p_);
        return *p_;
    }
public:
    List() = default;
    List(std::initializer_list<T> xs) : p_(make_rc<std::vector<T>>(xs)) {}
    const std::vector<T>& vec() const { return p_ ? *p_ : none(); }
    size_t size() const { return vec().size(); }
    bool empty() const { return vec().empty(); }
    // the vector's own const_reference: `const T&`, but a plain bool for a list of Bool, whose vector packs its
    // bits and has no bool to refer to (a `const bool&` to its temporary dangled)
    typename std::vector<T>::const_reference operator[](size_t i) const { return vec()[i]; }
    typename std::vector<T>::const_iterator begin() const { return vec().begin(); }
    typename std::vector<T>::const_iterator end() const { return vec().end(); }
    void push_back(T x) { own().push_back(std::move(x)); }
    void extend(const List& b) {
        if (b.empty()) return;
        if (b.p_ == p_) { std::vector<T> c(b.vec()); own().insert(own().end(), c.begin(), c.end()); }
        else { std::vector<T>& v = own(); v.insert(v.end(), b.begin(), b.end()); }
    }
    std::vector<T>& mut() { return own(); }
};

// ---- UTF-8, for files, the console and the command line
inline std::string utf8(const Text& t) {
    std::string s;
    s.reserve(t.size());
    for (char32_t c : t) {
        if (c < 0x80) s += (char)c;
        else if (c < 0x800) { s += (char)(0xC0 | (c >> 6)); s += (char)(0x80 | (c & 0x3F)); }
        else if (c < 0x10000) { s += (char)(0xE0 | (c >> 12)); s += (char)(0x80 | ((c >> 6) & 0x3F)); s += (char)(0x80 | (c & 0x3F)); }
        else { s += (char)(0xF0 | (c >> 18)); s += (char)(0x80 | ((c >> 12) & 0x3F)); s += (char)(0x80 | ((c >> 6) & 0x3F)); s += (char)(0x80 | (c & 0x3F)); }
    }
    return s;
}
inline bool from_utf8(const std::string& s, Text& out) {
    out.clear();
    out.reserve(s.size());
    size_t i = 0, n = s.size();
    while (i < n) {
        unsigned char b = (unsigned char)s[i];
        char32_t c; int more;
        if (b < 0x80) { c = b; more = 0; }
        else if ((b & 0xE0) == 0xC0) { c = b & 0x1F; more = 1; }
        else if ((b & 0xF0) == 0xE0) { c = b & 0x0F; more = 2; }
        else if ((b & 0xF8) == 0xF0) { c = b & 0x07; more = 3; }
        else return false;
        for (int k = 1; k <= more; ++k) {
            if (i + k >= n) return false;
            unsigned char x = (unsigned char)s[i + k];
            if ((x & 0xC0) != 0x80) return false;
            c = (c << 6) | (x & 0x3F);
        }
        static const char32_t least[4] = {0, 0x80, 0x800, 0x10000};
        if (c < least[more] || c > 0x10FFFF || (c >= 0xD800 && c <= 0xDFFF)) return false;
        out += c;
        i += more + 1;
    }
    return true;
}
inline Text text_of_utf8(const std::string& s) {
    Text t;
    if (!from_utf8(s, t)) { t.clear(); for (unsigned char c : s) t += (char32_t)c; }
    return t;
}

// ---- A C function's result (vy_ffi.hpp gives double, int64_t, bool, std::string or a std::vector of numbers)
template <typename T> struct is_list : std::false_type {};
template <typename E> struct is_list<List<E>> : std::true_type {};
template <typename T, typename X> T from_c(const X& x) {
    if constexpr (std::is_same_v<T, Text>) {
        static_assert(std::is_same_v<X, std::string>, "the C function gives something other than text where its Da Ponte declaration has a Text");
        return text_of_utf8(x);
    } else if constexpr (is_list<T>::value) {
        using E = std::decay_t<decltype(std::declval<T>()[0])>;
        T out;
        for (const auto& v : x) out.push_back(from_c<E>(v));  // a number, or (for an output of arrays) an array
        return out;
    } else {
        static_assert(std::is_arithmetic_v<X>, "the C function gives something other than a number where its Da Ponte declaration has a number");
        return static_cast<T>(x);
    }
}

// ---- stopping with a diagnostic, as `daponte run` does
[[noreturn]] inline void fail(const char* code, const std::string& msg) {
    std::fflush(stdout);
    std::fprintf(stderr, "error[%s]: %s\n", code, msg.c_str());
    std::fflush(stderr);
    std::exit(1);
}
// A program that runs out of stack (recursion too deep) stops with the diagnostic `daponte run` gives at its call
// budget, not with the system's crash: a handler with stack of its own to run on, set up before main.
#define VY_STACK_MESSAGE "error[EVAL_BUDGET_EXCEEDED]: the call depth ran out of stack (unbounded recursion?)\n"
#ifdef _WIN32
inline LONG CALLBACK stack_overflow(PEXCEPTION_POINTERS info) {
    if (info->ExceptionRecord->ExceptionCode != EXCEPTION_STACK_OVERFLOW) return EXCEPTION_CONTINUE_SEARCH;
    std::fflush(stdout);
    DWORD n = 0;
    WriteFile(GetStdHandle(STD_ERROR_HANDLE), VY_STACK_MESSAGE, (DWORD)(sizeof VY_STACK_MESSAGE - 1), &n, nullptr);
    TerminateProcess(GetCurrentProcess(), 1);
    return EXCEPTION_CONTINUE_SEARCH;
}
inline bool watch_stack() {
    ULONG keep = 64 * 1024;  // what the handler runs on once the stack is spent
    SetThreadStackGuarantee(&keep);
    AddVectoredExceptionHandler(1, stack_overflow);
    return true;
}
#else
inline void stack_overflow(int) {
    ssize_t n = ::write(2, VY_STACK_MESSAGE, sizeof VY_STACK_MESSAGE - 1);
    (void)n;
    _exit(1);
}
inline bool watch_stack() {
    static char spare[64 * 1024];
    stack_t s{};
    s.ss_sp = spare;
    s.ss_size = sizeof spare;
    sigaltstack(&s, nullptr);
    struct sigaction a{};
    a.sa_handler = stack_overflow;
    a.sa_flags = SA_ONSTACK;
    sigaction(SIGSEGV, &a, nullptr);
    return true;
}
#endif
inline const bool stack_watched = watch_stack();
[[noreturn]] inline void unreachable() { fail("INTERNAL_ERROR", "a match fell through (the checker proved it could not)"); }
inline std::string num_g(double x) { char b[64]; std::snprintf(b, sizeof b, "%g", x); return b; }

// ---- Int: 64 bits, overflow checked
inline int64_t iadd(int64_t a, int64_t b) { int64_t r; if (__builtin_add_overflow(a, b, &r)) fail("INT_OVERFLOW", "Int overflow: the result does not fit in 64 bits"); return r; }
inline int64_t isub(int64_t a, int64_t b) { int64_t r; if (__builtin_sub_overflow(a, b, &r)) fail("INT_OVERFLOW", "Int overflow: the result does not fit in 64 bits"); return r; }
inline int64_t imul(int64_t a, int64_t b) { int64_t r; if (__builtin_mul_overflow(a, b, &r)) fail("INT_OVERFLOW", "Int overflow: the result does not fit in 64 bits"); return r; }
inline int64_t ineg(int64_t a) { return isub(0, a); }
inline int64_t iabs(int64_t a) { return a < 0 ? ineg(a) : a; }
inline int64_t ishl(int64_t a, int64_t n) { if (n < 0 || n > 63) fail("INDEX_OUT_OF_RANGE", "shift_left() shifts by 0 to 63 bits"); int64_t r = a; for (int64_t k = 0; k < n; ++k) r = imul(r, 2); return r; }
inline int64_t ishr(int64_t a, int64_t n) { if (n < 0 || n > 63) fail("INDEX_OUT_OF_RANGE", "shift_right() shifts by 0 to 63 bits"); return a >= 0 ? (a >> n) : ~((~a) >> n); }
inline int64_t ipow(int64_t a, int64_t n) { int64_t r = 1; for (int64_t k = 0; k < n; ++k) r = imul(r, a); return r; }
inline int64_t to_int(double x) {
    if (!(x >= -9223372036854775808.0 && x < 9223372036854775808.0)) fail("INT_OVERFLOW", "Int overflow: the result does not fit in 64 bits");
    return (int64_t)x;
}
inline int64_t iround(double x) { return to_int(std::round(x)); }  // halves away from zero, exactly (not floor(x + 0.5))
inline int64_t ifloor(double x) { return to_int(std::floor(x)); }
inline int64_t iceil(double x) { return to_int(std::ceil(x)); }
inline int64_t imod(int64_t a, int64_t b) {
    if (b == 0) fail("NUMERIC_DIVISION_BY_ZERO", "remainder of a division by zero");
    int64_t r = a % b;
    return (r != 0 && ((r < 0) != (b < 0))) ? r + b : r;
}
inline double mod(double a, double b) {
    if (b == 0.0) fail("NUMERIC_DIVISION_BY_ZERO", "remainder of a division by zero");
    double r = std::fmod(a, b);
    return (r != 0.0 && ((r < 0) != (b < 0))) ? r + b : r;
}
// ---- numbers: what the evaluator refuses, refused with its code (a result that is not finite, an argument
// outside a function's domain), never an inf or a nan handed on
// ([limits] ieee_floats = 1 defines VY_IEEE_FLOATS: then numbers follow IEEE, an inf or a nan handed on, for a
// program ported from code that relies on them)
#ifdef VY_IEEE_FLOATS
inline double fin(double x) { return x; }
#else
inline double fin(double x) {
    if (!std::isfinite(x)) fail("NUMERIC_NONFINITE", "result is not a finite number");
    return x;
}
#endif
inline double div(double a, double b) {
    if (b == 0.0) fail("NUMERIC_DIVISION_BY_ZERO", "division by zero");
    return fin(a / b);
}
#ifdef VY_IEEE_FLOATS
inline double fadd(double a, double b) { return a + b; }
inline double fsub(double a, double b) { return a - b; }
inline double fmul(double a, double b) { return a * b; }
inline double fpow(double x, double k) { return m::pow(x, k); }
inline double fsqrt(double x) { return std::sqrt(x); }
inline double ftan(double x) { return m::tan(x); }
inline double fasin(double x) { return m::asin(x); }
inline double facos(double x) { return m::acos(x); }
inline double fexp(double x) { return m::exp(x); }
inline double fln(double x) { return m::log(x); }
inline double flog10(double x) { return m::log10(x); }
#else
inline double fadd(double a, double b) { return fin(a + b); }
inline double fsub(double a, double b) { return fin(a - b); }
inline double fmul(double a, double b) { return fin(a * b); }
inline double fpow(double x, double k) {
    if (x == 0.0 && k < 0.0) fail("NUMERIC_NONFINITE", "power produced a non-finite result");
    if (x < 0.0 && k != std::floor(k)) fail("NUMERIC_NONFINITE", "power of a negative value has no real result");
    double r = m::pow(x, k);
    if (!std::isfinite(r)) fail("NUMERIC_NONFINITE", "power produced a non-finite result");
    return r;
}
inline double fsqrt(double x) {
    if (x < 0.0) fail("NUMERIC_NONFINITE", "sqrt of a negative value");
    return std::sqrt(x);
}
inline double ftan(double x) {
    if (std::fabs(m::cos(x)) < 1e-12) fail("NUMERIC_DOMAIN", "tan of " + num_g(x * 180.0 / 3.141592653589793) + " deg is infinite");
    return fin(m::tan(x));
}
inline double fasin(double x) {
    if (std::fabs(x) > 1.0) fail("NUMERIC_DOMAIN", "asin(" + num_g(x) + "): the argument must be between -1 and 1");
    return m::asin(x);
}
inline double facos(double x) {
    if (std::fabs(x) > 1.0) fail("NUMERIC_DOMAIN", "acos(" + num_g(x) + "): the argument must be between -1 and 1");
    return m::acos(x);
}
inline double fexp(double x) { return fin(m::exp(x)); }
inline double fln(double x) {
    if (x <= 0.0) fail("NUMERIC_DOMAIN", "ln(" + num_g(x) + "): the argument must be positive");
    return m::log(x);
}
inline double flog10(double x) {
    if (x <= 0.0) fail("NUMERIC_DOMAIN", "log10(" + num_g(x) + "): the argument must be positive");
    return m::log10(x);
}
#endif

// ---- Result
template <typename T, typename E> struct Res {
    bool ok;
    std::optional<T> v;
    std::optional<E> e;
    static Res Ok(T x) { return Res{true, std::move(x), std::nullopt}; }
    static Res Err(E x) { return Res{false, std::nullopt, std::move(x)}; }
};

// ---- lists
template <typename T> inline typename std::vector<T>::const_reference at(const List<T>& xs, int64_t i) {
    if (i < 0 || (uint64_t)i >= (uint64_t)xs.size())
        fail("INDEX_OUT_OF_RANGE", "index " + std::to_string(i) + " is outside 0.." + std::to_string((int64_t)xs.size() - 1));
    return xs[(size_t)i];
}
template <typename T> inline List<T> concat(const List<T>& a, const List<T>& b) { List<T> r(a); r.extend(b); return r; }
template <typename T> inline void append(List<T>& a, const List<T>& b) { a.extend(b); }
template <typename T> inline int64_t len(const List<T>& xs) { return (int64_t)xs.size(); }
inline int64_t len(const Text& t) { return (int64_t)t.size(); }
template <typename T> inline std::optional<T> first(const List<T>& xs) { if (xs.empty()) return std::nullopt; return xs[0]; }
template <typename T> inline std::optional<T> get(const List<T>& xs, int64_t i) {
    if (i < 0 || (uint64_t)i >= (uint64_t)xs.size()) return std::nullopt;
    return xs[(size_t)i];
}
inline bool any(const List<bool>& xs) { for (bool b : xs) if (b) return true; return false; }
inline bool all(const List<bool>& xs) { for (bool b : xs) if (!b) return false; return true; }
template <typename T> inline T sum(const List<T>& xs) { T s = T{}; for (const T& x : xs) s = s + x; return s; }
inline int64_t sum(const List<int64_t>& xs) { int64_t s = 0; for (int64_t x : xs) s = iadd(s, x); return s; }
template <typename T> inline T pick(const List<T>& xs, bool smallest, const char* name) {
    if (xs.empty()) fail("EMPTY_LIST", std::string(name) + "() of an empty list has no value");
    T p = xs[0];
    for (size_t i = 1; i < xs.size(); ++i) if (smallest ? xs[i] < p : xs[i] > p) p = xs[i];
    return p;
}

// ---- maps: entries in the order they were first put, looked up by key
// A map is a value, but one that is passed on and changed at every step of a compiler, with the older map still
// held by whoever passed it. So it is a tree whose nodes are never changed: putting a key makes new nodes from
// the root down to that key (a few dozen for a million entries) and shares every other node with the older map.
// Each entry remembers when its key was first put, which is the order keys() and values() give.
template <typename K, typename V> struct MapNode {
    K k;
    V v;
    uint64_t seq;
    int h;
    rc<const MapNode> l, r;
};
template <typename K, typename V> class Map {
public:
    using P = rc<const MapNode<K, V>>;
private:
    P root_;
    uint64_t next_ = 0;
    size_t size_ = 0;
    static int height(const P& n) { return n ? n->h : 0; }
    static P make(const K& k, const V& v, uint64_t seq, P l, P r) {
        auto n = make_rc<MapNode<K, V>>();
        n->k = k; n->v = v; n->seq = seq;
        n->h = 1 + (height(l) > height(r) ? height(l) : height(r));
        n->l = std::move(l); n->r = std::move(r);
        return n;
    }
    // a node over two subtrees whose heights differ by at most two: one rotation keeps the tree balanced
    static P balance(const K& k, const V& v, uint64_t seq, const P& l, const P& r) {
        int hl = height(l), hr = height(r);
        if (hl > hr + 1) {
            if (height(l->l) >= height(l->r)) return make(l->k, l->v, l->seq, l->l, make(k, v, seq, l->r, r));
            const P& m = l->r;
            return make(m->k, m->v, m->seq, make(l->k, l->v, l->seq, l->l, m->l), make(k, v, seq, m->r, r));
        }
        if (hr > hl + 1) {
            if (height(r->r) >= height(r->l)) return make(r->k, r->v, r->seq, make(k, v, seq, l, r->l), r->r);
            const P& m = r->l;
            return make(m->k, m->v, m->seq, make(k, v, seq, l, m->l), make(r->k, r->v, r->seq, m->r, r->r));
        }
        return make(k, v, seq, l, r);
    }
    static P with(const P& n, const K& k, const V& v, uint64_t seq, bool& added) {
        if (!n) { added = true; return make(k, v, seq, nullptr, nullptr); }
        if (k < n->k) return balance(n->k, n->v, n->seq, with(n->l, k, v, seq, added), n->r);
        if (n->k < k) return balance(n->k, n->v, n->seq, n->l, with(n->r, k, v, seq, added));
        return make(k, v, n->seq, n->l, n->r);  // a key already there keeps its place
    }
    static void walk(const P& n, std::vector<const MapNode<K, V>*>& out) {
        if (!n) return;
        walk(n->l, out); out.push_back(n.get()); walk(n->r, out);
    }
public:
    const MapNode<K, V>* find(const K& k) const {
        const MapNode<K, V>* n = root_.get();
        while (n) {
            if (k < n->k) n = n->l.get();
            else if (n->k < k) n = n->r.get();
            else return n;
        }
        return nullptr;
    }
    void set(const K& k, const V& v) {
        bool added = false;
        root_ = with(root_, k, v, next_, added);
        if (added) { ++next_; ++size_; }
    }
    size_t size() const { return size_; }
    // the entries in the order their keys were first put
    std::vector<const MapNode<K, V>*> entries() const {
        std::vector<const MapNode<K, V>*> out;
        out.reserve(size_);
        walk(root_, out);
        std::sort(out.begin(), out.end(), [](const MapNode<K, V>* a, const MapNode<K, V>* b) { return a->seq < b->seq; });
        return out;
    }
};
template <typename K, typename V> inline Map<K, V> make_map(List<std::pair<K, V>> entries) {
    Map<K, V> m;
    for (const auto& kv : entries) {
        if (m.find(kv.first)) fail("DUPLICATE_DECLARATION", "a key is given twice in this map");
        m.set(kv.first, kv.second);
    }
    return m;
}
template <typename K, typename V> inline void put_in(Map<K, V>& m, const K& k, const V& v) { m.set(k, v); }
template <typename K, typename V> inline void remove_in(Map<K, V>& m, const K& k) {
    if (!m.find(k)) return;
    Map<K, V> rest;  // taking a key out is rare: the others are put again, in their order
    for (const MapNode<K, V>* e : m.entries()) if (e->k < k || k < e->k) rest.set(e->k, e->v);
    m = rest;
}
template <typename K, typename V> inline Map<K, V> put(Map<K, V> m, const K& k, const V& v) { put_in(m, k, v); return m; }
template <typename K, typename V> inline Map<K, V> remove(Map<K, V> m, const K& k) { remove_in(m, k); return m; }
template <typename K, typename V> inline std::optional<V> get(const Map<K, V>& m, const K& k) {
    const MapNode<K, V>* n = m.find(k);
    if (!n) return std::nullopt;
    return n->v;
}
template <typename K, typename V> inline bool has(const Map<K, V>& m, const K& k) { return m.find(k) != nullptr; }
template <typename K, typename V> inline List<K> keys(const Map<K, V>& m) { List<K> r; for (const MapNode<K, V>* e : m.entries()) r.push_back(e->k); return r; }
template <typename K, typename V> inline List<V> values(const Map<K, V>& m) { List<V> r; for (const MapNode<K, V>* e : m.entries()) r.push_back(e->v); return r; }
template <typename K, typename V> inline int64_t len(const Map<K, V>& m) { return (int64_t)m.size(); }

// ---- text
inline Text char_at(const Text& t, int64_t i) {
    if (i < 0 || (uint64_t)i >= (uint64_t)t.size())
        fail("INDEX_OUT_OF_RANGE", "index " + std::to_string(i) + " is outside 0.." + std::to_string((int64_t)t.size() - 1));
    return Text(1, t[(size_t)i]);
}
inline int64_t code(const Text& c) {
    if (c.size() != 1) fail("TEXT_INVALID", "code() takes one character, found " + std::to_string(c.size()));
    return (int64_t)c[0];
}
inline Text chr(int64_t n) {
    if (n < 0 || n > 0x10FFFF || (n >= 0xD800 && n <= 0xDFFF)) fail("TEXT_INVALID", "char(): " + std::to_string(n) + " is not a character's number");
    return Text(1, (char32_t)n);
}
inline Text slice(const Text& t, int64_t a, int64_t b) {
    if (!(0 <= a && a <= b && b <= (int64_t)t.size()))
        fail("INDEX_OUT_OF_RANGE", "slice(" + std::to_string(a) + ", " + std::to_string(b) + ") is outside the text's 0.." + std::to_string(t.size()));
    return t.substr((size_t)a, (size_t)(b - a));
}
inline std::optional<int64_t> find(const Text& t, const Text& part, int64_t start = 0) {
    if (start < 0 || start > (int64_t)t.size())
        fail("INDEX_OUT_OF_RANGE", "find() from " + std::to_string(start) + " is outside the text's 0.." + std::to_string(t.size()));
    size_t at = t.find(part, (size_t)start);
    if (at == Text::npos) return std::nullopt;
    return (int64_t)at;
}
inline bool starts_with(const Text& t, const Text& p) { return t.size() >= p.size() && t.compare(0, p.size(), p) == 0; }
inline bool ends_with(const Text& t, const Text& s) { return t.size() >= s.size() && t.compare(t.size() - s.size(), s.size(), s) == 0; }
inline List<Text> split(const Text& t, const Text& sep) {
    if (sep.empty()) fail("TEXT_INVALID", "split() needs a separator that is not empty");
    List<Text> out;
    size_t from = 0;
    for (;;) {
        size_t at = t.find(sep, from);
        if (at == Text::npos) { out.push_back(t.substr(from)); return out; }
        out.push_back(t.substr(from, at - from));
        from = at + sep.size();
    }
}
inline Text join(const List<Text>& parts, const Text& sep) {
    Text out;
    for (size_t i = 0; i < parts.size(); ++i) { if (i) out += sep; out += parts[i]; }
    return out;
}
inline Text trim(const Text& t) {
    auto ws = [](char32_t c) { return c == U' ' || c == U'\t' || c == U'\r' || c == U'\n'; };
    size_t a = 0, b = t.size();
    while (a < b && ws(t[a])) ++a;
    while (b > a && ws(t[b - 1])) --b;
    return t.substr(a, b - a);
}
inline Text ascii(const std::string& s) { return Text(s.begin(), s.end()); }
inline bool all_digits(const Text& t, size_t from, size_t to) {
    if (from >= to) return false;
    for (size_t i = from; i < to; ++i) if (t[i] < U'0' || t[i] > U'9') return false;
    return true;
}
inline std::optional<int64_t> parse_int(const Text& t) {
    size_t i = 0;
    bool neg = false;
    if (!t.empty() && (t[0] == U'+' || t[0] == U'-')) { neg = t[0] == U'-'; i = 1; }
    if (!all_digits(t, i, t.size())) return std::nullopt;
    uint64_t lim = neg ? 9223372036854775808ULL : 9223372036854775807ULL, v = 0;
    for (; i < t.size(); ++i) {
        uint64_t d = (uint64_t)(t[i] - U'0');
        if (v > (lim - d) / 10) return std::nullopt;
        v = v * 10 + d;
    }
    return neg ? (int64_t)(0 - v) : (int64_t)v;
}
inline std::optional<double> parse_number(const Text& t) {
    // [+-]? ( digits ( . digits? )? | . digits ) ( [eE] [+-]? digits )?
    size_t i = 0, n = t.size();
    if (i < n && (t[i] == U'+' || t[i] == U'-')) ++i;
    size_t d0 = i;
    while (i < n && t[i] >= U'0' && t[i] <= U'9') ++i;
    bool lead = i > d0, frac = false;
    if (i < n && t[i] == U'.') {
        ++i;
        size_t f0 = i;
        while (i < n && t[i] >= U'0' && t[i] <= U'9') ++i;
        frac = i > f0;
        if (!lead && !frac) return std::nullopt;
    } else if (!lead) return std::nullopt;
    if (i < n && (t[i] == U'e' || t[i] == U'E')) {
        ++i;
        if (i < n && (t[i] == U'+' || t[i] == U'-')) ++i;
        size_t e0 = i;
        while (i < n && t[i] >= U'0' && t[i] <= U'9') ++i;
        if (i == e0) return std::nullopt;
    }
    if (i != n) return std::nullopt;
    std::string s;
    for (char32_t c : t) s += (char)c;
    errno = 0;
    double x = std::strtod(s.c_str(), nullptr);
    if (!std::isfinite(x)) return std::nullopt;
    return x;
}
// text(x): Int digits; a Scalar with up to 6 significant digits and a tidy exponent ("1e-5")
inline Text text_int(int64_t n) { return ascii(std::to_string(n)); }
inline Text text_num(double x) {
    if (x == 0) return U"0";
    char b[64];
    std::snprintf(b, sizeof b, "%.6g", x);
    std::string s(b);
    size_t e = s.find('e');
    if (e != std::string::npos) {
        int ex = std::atoi(s.c_str() + e + 1);
        s = s.substr(0, e) + "e" + std::to_string(ex);
    }
    if (s == "inf" || s == "-inf" || s == "nan" || s == "-nan") return ascii(s == "-nan" ? "nan" : s);
    return ascii(s);
}
// text(x, significant: n): n significant digits, the exponent written as text(x) writes it
inline Text text_sig(double x, int64_t n) {
    if (x == 0) return U"0";
    char b[64];
    std::snprintf(b, sizeof b, "%.*g", (int)n, x);
    std::string s(b);
    size_t e = s.find('e');
    if (e != std::string::npos) {
        int ex = std::atoi(s.c_str() + e + 1);
        s = s.substr(0, e) + "e" + std::to_string(ex);
    }
    if (s == "-nan") s = "nan";
    return ascii(s);
}
// text(x, digits: n): n digits after the point, never "-0"
inline Text text_fixed(double x, int64_t n) {
    if (x == 0) x = 0.0;
    int size = std::snprintf(nullptr, 0, "%.*f", (int)n, x);
    std::string s((size_t)size + 1, '\0');
    std::snprintf(&s[0], s.size(), "%.*f", (int)n, x);
    s.resize((size_t)size);
    if (!s.empty() && s[0] == '-' && std::strtod(s.c_str(), nullptr) == 0.0) s = s.substr(1);
    if (s == "nan" || s == "-nan") s = "nan";
    return ascii(s);
}
inline Text text_bool(bool b) { return b ? U"true" : U"false"; }
// text(x, exact: true): the shortest decimal that reads back as x, written as Python's repr writes it
inline Text text_exact(double x) {
    if (std::isnan(x)) return U"nan";
    if (std::isinf(x)) return x > 0 ? U"inf" : U"-inf";
    char b[64];
    auto r = std::to_chars(b, b + sizeof b, x, std::chars_format::scientific);
    std::string sci(b, r.ptr);                // d.ddde+XX, the shortest digits
    bool neg = sci[0] == '-';
    if (neg) sci = sci.substr(1);
    size_t e = sci.find('e');
    std::string mant = sci.substr(0, e);
    int ex = std::atoi(sci.c_str() + e + 1);
    std::string digits;
    for (char c : mant) if (c != '.') digits += c;
    while (digits.size() > 1 && digits.back() == '0') digits.pop_back();
    std::string out;
    if (ex >= -4 && ex < 16) {               // Python's repr: plain notation from 1e-4 up to 1e16
        int point = ex + 1;                   // digits before the decimal point
        if (point <= 0) out = "0." + std::string((size_t)(-point), '0') + digits;
        else if ((size_t)point >= digits.size()) out = digits + std::string((size_t)point - digits.size(), '0') + ".0";
        else out = digits.substr(0, (size_t)point) + "." + digits.substr((size_t)point);
    } else {
        out = digits.substr(0, 1);
        if (digits.size() > 1) out += "." + digits.substr(1);
        char eb[16];
        std::snprintf(eb, sizeof eb, "e%c%02d", ex < 0 ? '-' : '+', ex < 0 ? -ex : ex);
        out += eb;
    }
    return ascii((neg ? "-" : "") + out);
}
inline Text text_exact(int64_t n) { return text_int(n); }

// ---- the command line, as text: on Windows from its UTF-16 command line (argv is in the legacy code page)
#ifdef _WIN32
extern "C" __declspec(dllimport) wchar_t* __stdcall GetCommandLineW();
extern "C" __declspec(dllimport) wchar_t** __stdcall CommandLineToArgvW(const wchar_t*, int*);
extern "C" __declspec(dllimport) void* __stdcall LocalFree(void*);
#endif
inline List<Text> arguments(int argc, char** argv) {
    List<Text> args;
#ifdef _WIN32
    (void)argv;
    int n = 0;
    wchar_t** w = CommandLineToArgvW(GetCommandLineW(), &n);
    for (int i = 1; w && i < n; ++i) {
        Text t;
        for (const wchar_t* p = w[i]; *p; ++p) {
            char32_t c = (char32_t)(uint16_t)*p;
            if (c >= 0xD800 && c <= 0xDBFF && p[1] >= 0xDC00 && p[1] <= 0xDFFF) { c = 0x10000 + ((c - 0xD800) << 10) + ((char32_t)(uint16_t)p[1] - 0xDC00); ++p; }
            t += c;
        }
        args.push_back(t);
    }
    if (w) LocalFree(w);
    (void)argc;
#else
    for (int i = 1; i < argc; ++i) args.push_back(text_of_utf8(argv[i]));
#endif
    return args;
}

// ---- files and the console (std.io)
inline Text io_reason(const Text& path) { return path + U": " + ascii(std::strerror(errno)); }
inline Res<Text, Text> read_text(const Text& path) {
    std::FILE* f = std::fopen(utf8(path).c_str(), "rb");
    if (!f) return Res<Text, Text>::Err(io_reason(path));
    std::string bytes;
    char buf[65536];
    size_t n;
    while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) bytes.append(buf, n);
    std::fclose(f);
    Text t;
    if (!from_utf8(bytes, t)) return Res<Text, Text>::Err(path + U": not UTF-8 text");
    return Res<Text, Text>::Ok(t);
}
inline Res<int64_t, Text> write_text(const Text& path, const Text& contents) {
    std::FILE* f = std::fopen(utf8(path).c_str(), "wb");
    if (!f) return Res<int64_t, Text>::Err(io_reason(path));
    std::string bytes = utf8(contents);
    std::fwrite(bytes.data(), 1, bytes.size(), f);
    std::fclose(f);
    return Res<int64_t, Text>::Ok((int64_t)contents.size());
}
// a file's bytes, each 0 to 255
inline Res<List<int64_t>, Text> read_bytes(const Text& path) {
    std::FILE* f = std::fopen(utf8(path).c_str(), "rb");
    if (!f) return Res<List<int64_t>, Text>::Err(io_reason(path));
    List<int64_t> out;
    unsigned char buf[65536];
    size_t n;
    while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) for (size_t k = 0; k < n; k++) out.mut().push_back((int64_t)buf[k]);
    std::fclose(f);
    return Res<List<int64_t>, Text>::Ok(out);
}
// a file of bytes, each 0 to 255
inline Res<int64_t, Text> write_bytes(const Text& path, const List<int64_t>& data) {
    std::string bytes;
    for (int64_t x : data) {
        if (x < 0 || x > 255) return Res<int64_t, Text>::Err(path + U": " + text_of_utf8(std::to_string(x)) + U" is not a byte (0 to 255)");
        bytes.push_back((char)(unsigned char)x);
    }
    std::FILE* f = std::fopen(utf8(path).c_str(), "wb");
    if (!f) return Res<int64_t, Text>::Err(io_reason(path));
    std::fwrite(bytes.data(), 1, bytes.size(), f);
    std::fclose(f);
    return Res<int64_t, Text>::Ok((int64_t)data.size());
}
inline Res<List<Text>, Text> list_dir(const Text& path) {
    std::error_code ec;
    List<Text> names;
    for (auto it = std::filesystem::directory_iterator(std::filesystem::u8path(utf8(path)), ec);
         !ec && it != std::filesystem::directory_iterator(); it.increment(ec))
        names.push_back(text_of_utf8(it->path().filename().u8string()));
    if (ec) return Res<List<Text>, Text>::Err(path + U": " + text_of_utf8(ec.message()));
    std::sort(names.mut().begin(), names.mut().end());
    return Res<List<Text>, Text>::Ok(names);
}
// a folder and any missing parents; one already there is fine. 1 when this call made the folder, 0 when it was
// there: of two programs making the same folder at once, only one is told 1.
inline Res<int64_t, Text> make_dir(const Text& path) {
    std::error_code ec;
    auto p = std::filesystem::u8path(utf8(path));
    if (!p.has_filename() && p.has_relative_path()) p = p.parent_path();  // "a/b/" is the folder a/b
    if (p.has_parent_path()) std::filesystem::create_directories(p.parent_path(), ec);
    ec.clear();
    bool made = std::filesystem::create_directory(p, ec);
    std::error_code there;
    if (!made && !std::filesystem::is_directory(p, there)) return Res<int64_t, Text>::Err(path + U": " + ascii(ec ? ec.message() : std::string("could not be made")));
    return Res<int64_t, Text>::Ok(made ? 1 : 0);
}
// a file; one not there is fine
inline Res<int64_t, Text> remove(const Text& path) {
    std::error_code ec;
    auto p = std::filesystem::u8path(utf8(path));
    if (std::filesystem::is_directory(p, ec)) return Res<int64_t, Text>::Err(path + U": a folder, not a file");
    std::filesystem::remove(p, ec);
    if (ec) return Res<int64_t, Text>::Err(path + U": " + ascii(ec.message()));
    return Res<int64_t, Text>::Ok(0);
}
// a file or folder moved to a new path (a file already there is replaced)
inline Res<int64_t, Text> rename(const Text& path, const Text& to) {
    std::error_code ec;
    std::filesystem::rename(std::filesystem::u8path(utf8(path)), std::filesystem::u8path(utf8(to)), ec);
    if (ec) return Res<int64_t, Text>::Err(path + U": " + ascii(ec.message()));
    return Res<int64_t, Text>::Ok(0);
}
// a function of a library built for Da Ponte, `char* f(const char* in, size_t* n)`, called with a text (UTF-8): what
// it gives (n bytes of UTF-8), released by the library's vy_ffi_release. A library is loaded once, the folders
// searched for the libraries it needs; PATH, which a library may change (Gmsh shortens it), is put back after.
inline Res<Text, Text> call_library(const Text& library, const Text& function, const Text& input, const List<Text>& folders) {
    using Fn = char* (*)(const char*, size_t*);
    using Release = void (*)(void*);
    static std::map<std::string, void*> loaded;
    const std::string path = utf8(library);
    void* handle = nullptr;
    auto at = loaded.find(path);
    if (at != loaded.end()) handle = at->second;
    else {
#ifdef _WIN32
        for (const Text& d : folders) {
            std::error_code ec;
            auto p = std::filesystem::u8path(utf8(d));
            if (std::filesystem::is_directory(p, ec)) AddDllDirectory(p.wstring().c_str());
        }
        handle = reinterpret_cast<void*>(LoadLibraryExW(std::filesystem::u8path(path).wstring().c_str(), nullptr,
                                                        LOAD_LIBRARY_SEARCH_DEFAULT_DIRS | LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR));
        if (!handle) return Res<Text, Text>::Err(library + U": cannot be loaded (Windows error " + text_of_utf8(std::to_string(GetLastError())) + U")");
#else
        (void)folders;  // found by the library's own search path (-rpath), which it is built with
        handle = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
        if (!handle) { const char* why = dlerror(); return Res<Text, Text>::Err(library + U": " + text_of_utf8(why ? why : "cannot be loaded")); }
#endif
        loaded[path] = handle;
    }
#ifdef _WIN32
    auto f = reinterpret_cast<Fn>(reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(handle), utf8(function).c_str())));
    auto release = reinterpret_cast<Release>(reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(handle), "vy_ffi_release")));
    DWORD need = GetEnvironmentVariableW(L"PATH", nullptr, 0);
    std::wstring saved(need, L'\0');
    if (need) saved.resize(GetEnvironmentVariableW(L"PATH", &saved[0], need));
#else
    auto f = reinterpret_cast<Fn>(dlsym(handle, utf8(function).c_str()));
    auto release = reinterpret_cast<Release>(dlsym(handle, "vy_ffi_release"));
    const char* was = std::getenv("PATH");
    const bool had = was != nullptr;
    const std::string saved = had ? std::string(was) : std::string();
#endif
    if (!f) return Res<Text, Text>::Err(library + U" has no " + function);
    const std::string in = utf8(input);
    size_t n = 0;
    char* out = f(in.c_str(), &n);
#ifdef _WIN32
    SetEnvironmentVariableW(L"PATH", need ? saved.c_str() : nullptr);
#else
    if (had) setenv("PATH", saved.c_str(), 1); else unsetenv("PATH");
#endif
    const std::string got = out ? std::string(out, n) : std::string();
    if (out) { if (release) release(out); else std::free(out); }
    return Res<Text, Text>::Ok(text_of_utf8(got));
}
// a file copied to a new path (a file already there is replaced)
inline Res<int64_t, Text> copy(const Text& path, const Text& to) {
    std::error_code ec;
    auto p = std::filesystem::u8path(utf8(path));
    if (std::filesystem::is_directory(p, ec)) return Res<int64_t, Text>::Err(path + U": a folder, not a file");
    std::filesystem::copy_file(p, std::filesystem::u8path(utf8(to)), std::filesystem::copy_options::overwrite_existing, ec);
    if (ec) return Res<int64_t, Text>::Err(path + U": " + ascii(ec.message()));
    return Res<int64_t, Text>::Ok(0);
}
// a second name for a file (a hard link); err when the system cannot make one there
inline Res<int64_t, Text> link(const Text& path, const Text& to) {
    std::error_code ec;
    std::filesystem::create_hard_link(std::filesystem::u8path(utf8(path)), std::filesystem::u8path(utf8(to)), ec);
    if (ec) return Res<int64_t, Text>::Err(path + U": " + ascii(ec.message()));
    return Res<int64_t, Text>::Ok(0);
}
// a file's size in bytes
inline Res<int64_t, Text> size(const Text& path) {
    std::error_code ec;
    auto p = std::filesystem::u8path(utf8(path));
    if (std::filesystem::is_directory(p, ec)) return Res<int64_t, Text>::Err(path + U": a folder, not a file");
    auto n = std::filesystem::file_size(p, ec);
    if (ec) return Res<int64_t, Text>::Err(path + U": " + ascii(ec.message()));
    return Res<int64_t, Text>::Ok(static_cast<int64_t>(n));
}
// a folder and everything in it; one not there is fine
inline Res<int64_t, Text> remove_tree(const Text& path) {
    std::error_code ec;
    auto p = std::filesystem::u8path(utf8(path));
    if (std::filesystem::exists(p, ec) && !std::filesystem::is_directory(p, ec)) return Res<int64_t, Text>::Err(path + U": a file, not a folder");
    std::filesystem::remove_all(p, ec);
    if (ec) {
        // read-only files too (git writes its objects read-only, and Windows will not delete those)
        std::error_code walk;
        for (auto it = std::filesystem::recursive_directory_iterator(p, walk); !walk && it != std::filesystem::recursive_directory_iterator(); it.increment(walk)) {
            std::error_code ignored;
            std::filesystem::permissions(it->path(), std::filesystem::perms::owner_write, std::filesystem::perm_options::add, ignored);
        }
        ec.clear();
        std::filesystem::remove_all(p, ec);
    }
    if (ec) return Res<int64_t, Text>::Err(path + U": " + ascii(ec.message()));
    return Res<int64_t, Text>::Ok(0);
}
// the time now in UTC, ISO 8601 to the second: 2026-12-10T18:04:05+00:00
inline Text utc_now() {
    std::time_t t = std::time(nullptr);
    std::tm g{};
#ifdef _WIN32
    gmtime_s(&g, &t);
#else
    gmtime_r(&t, &g);
#endif
    char buf[40];
    std::strftime(buf, sizeof buf, "%Y-%m-%dT%H:%M:%S+00:00", &g);
    return ascii(buf);
}
// the folder the program was started in, as a whole path
inline Text working_folder() {
    std::error_code ec;
    auto p = std::filesystem::current_path(ec);
    return ec ? Text() : text_of_utf8(p.u8string());
}
// the folder the running program's executable is in, as a whole path
inline Text program_folder() {
    std::filesystem::path p;
#ifdef _WIN32
    std::wstring buf(32768, L'\0');
    DWORD n = GetModuleFileNameW(nullptr, buf.data(), (DWORD)buf.size());
    buf.resize(n);
    p = std::filesystem::path(buf);
#elif defined(__APPLE__)
    uint32_t size = 0;
    _NSGetExecutablePath(nullptr, &size);
    std::string buf(size, '\0');
    if (_NSGetExecutablePath(buf.data(), &size) == 0) p = std::filesystem::path(buf.c_str());
#else
    std::error_code ec;
    p = std::filesystem::read_symlink("/proc/self/exe", ec);
#endif
    std::error_code ec2;
    auto whole = std::filesystem::weakly_canonical(p, ec2);
    return text_of_utf8((ec2 ? p : whole).parent_path().u8string());
}
// the environment variable `name`, "" when it is not set (read as UTF-16 on Windows, UTF-8 elsewhere)
inline Text env(const Text& name) {
#ifdef _WIN32
    std::wstring w;
    for (char32_t c : name) {
        if (c >= 0x10000) { c -= 0x10000; w += (wchar_t)(0xD800 + (c >> 10)); w += (wchar_t)(0xDC00 + (c & 0x3FF)); }
        else w += (wchar_t)c;
    }
    const wchar_t* v = _wgetenv(w.c_str());
    Text out;
    for (size_t i = 0; v && v[i]; i++) {
        char32_t c = (char32_t)v[i];
        if (c >= 0xD800 && c < 0xDC00 && v[i + 1] >= 0xDC00 && v[i + 1] < 0xE000) { c = 0x10000 + ((c - 0xD800) << 10) + ((char32_t)v[i + 1] - 0xDC00); i++; }
        out += c;
    }
    return out;
#else
    const char* v = std::getenv(utf8(name).c_str());
    return v ? text_of_utf8(v) : Text();
#endif
}
inline bool exists(const Text& path) { std::error_code ec; return std::filesystem::exists(std::filesystem::u8path(utf8(path)), ec); }
#ifdef _WIN32
// A Windows console shows UTF-8 (⌀, ×, °) only when told to: told once, and put back at the end.
struct ConsoleUtf8 {
    UINT was = 0;
    ConsoleUtf8() {
        DWORD mode;
        if (GetConsoleMode(GetStdHandle(STD_OUTPUT_HANDLE), &mode) || GetConsoleMode(GetStdHandle(STD_ERROR_HANDLE), &mode)) was = GetConsoleOutputCP();
        if (was != 0 && was != CP_UTF8) SetConsoleOutputCP(CP_UTF8);
    }
    ~ConsoleUtf8() { if (was != 0 && was != CP_UTF8) SetConsoleOutputCP(was); }
};
inline ConsoleUtf8 console_utf8;
#endif
inline int64_t print(const Text& line) { std::string s = utf8(line) + "\n"; std::fwrite(s.data(), 1, s.size(), stdout); std::fflush(stdout); return (int64_t)line.size(); }
inline int64_t print_error(const Text& line) { std::string s = utf8(line) + "\n"; std::fwrite(s.data(), 1, s.size(), stderr); std::fflush(stderr); return (int64_t)line.size(); }

// ---- running another program (std.io.run, item 178i). Its input, output and errors go through files, not pipes,
// so nothing waits on a pipe left open; at the time limit it is stopped with everything it started (a job object on
// Windows, its process group elsewhere). The messages are the Python evaluator's.
inline Text lenient_utf8(const std::string& s) {  // a byte that is not UTF-8 is read as U+FFFD, one per byte
    Text out;
    size_t i = 0, n = s.size();
    while (i < n) {
        unsigned char c = (unsigned char)s[i];
        size_t len = c < 0x80 ? 1 : (c >> 5) == 0x6 ? 2 : (c >> 4) == 0xE ? 3 : (c >> 3) == 0x1E ? 4 : 0;
        bool fine = len > 0 && i + len <= n;
        char32_t cp = len == 1 ? c : len == 2 ? (c & 0x1F) : len == 3 ? (c & 0x0F) : (c & 0x07);
        for (size_t k = 1; fine && k < len; ++k) {
            unsigned char d = (unsigned char)s[i + k];
            if ((d >> 6) != 0x2) fine = false; else cp = (cp << 6) | (d & 0x3F);
        }
        if (fine && ((len == 2 && cp < 0x80) || (len == 3 && (cp < 0x800 || (cp >= 0xD800 && cp <= 0xDFFF))) ||
                     (len == 4 && (cp < 0x10000 || cp > 0x10FFFF)))) fine = false;
        if (fine) { out += cp; i += len; } else { out += (char32_t)0xFFFD; i += 1; }
    }
    return out;
}
inline std::string file_bytes(const std::filesystem::path& p) {
    std::string bytes;
    std::FILE* f = std::fopen(p.string().c_str(), "rb");
    if (!f) return bytes;
    char buf[65536];
    size_t n;
    while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) bytes.append(buf, n);
    std::fclose(f);
    return bytes;
}
// the standard input read as bytes (on Windows too, so a line end and a byte count are what was sent)
inline std::FILE* input_bytes() {
#ifdef _WIN32
    static bool set = (_setmode(_fileno(stdin), _O_BINARY), true);
    (void)set;
#endif
    return stdin;
}
// a line of the standard input, without its line end; err at its end
inline Res<Text, Text> read_line() {
    std::FILE* in = input_bytes();
    std::string s;
    int c = std::fgetc(in);
    if (c == EOF) return Res<Text, Text>::Err(ascii("the end of the input"));
    while (c != EOF && c != '\n') { s.push_back((char)c); c = std::fgetc(in); }
    if (!s.empty() && s.back() == '\r') s.pop_back();
    return Res<Text, Text>::Ok(lenient_utf8(s));
}
// that many bytes of the standard input, as UTF-8 text; err when it ends first
inline Res<Text, Text> read_input(int64_t count) {
    std::FILE* in = input_bytes();
    std::string s(count > 0 ? (size_t)count : 0, '\0');
    size_t got = count > 0 ? std::fread(&s[0], 1, s.size(), in) : 0;
    if (got < s.size()) return Res<Text, Text>::Err(ascii("the end of the input"));
    return Res<Text, Text>::Ok(lenient_utf8(s));
}
// text on the standard output as it is: no line end added, and none turned into "\r\n"
inline int64_t write(const Text& text) {
    std::string s = utf8(text);
    std::fflush(stdout);
#ifdef _WIN32
    int was = _setmode(_fileno(stdout), _O_BINARY);
#endif
    std::fwrite(s.data(), 1, s.size(), stdout);
    std::fflush(stdout);
#ifdef _WIN32
    _setmode(_fileno(stdout), was);
#endif
    return (int64_t)text.size();
}
// the program ends (exit 0) when process `id` does: an editor that started a language server, checked every 3 s
inline bool process_alive(int64_t id) {
#ifdef _WIN32
    HANDLE h = OpenProcess(0x1000, FALSE, (DWORD)id);  // PROCESS_QUERY_LIMITED_INFORMATION
    if (!h) return false;
    DWORD code = 0;
    BOOL ok = GetExitCodeProcess(h, &code);
    CloseHandle(h);
    return ok && code == 259;  // STILL_ACTIVE
#else
    return kill((pid_t)id, 0) == 0 || errno == EPERM;
#endif
}
inline int64_t watch_process(int64_t id) {
    std::thread([id]() {
        while (process_alive(id)) std::this_thread::sleep_for(std::chrono::seconds(3));
        std::fflush(stdout);
        std::_Exit(0);
    }).detach();
    return 0;
}
// io.sleep: the program waits that long, in seconds (a negative time is a failure the checker cannot see).
inline int64_t sleep(double s) {
    if (!(s >= 0)) vy::fail("IO_FAILED", "io.sleep needs a time of zero or more");
    std::this_thread::sleep_for(std::chrono::duration<double>(s));
    return 0;
}
struct RunOut { int64_t status = 0; Text output, errors; };
#ifdef _WIN32
inline std::wstring wide_of(const Text& t) {
    std::string u = utf8(t);
    if (u.empty()) return std::wstring();
    int n = MultiByteToWideChar(CP_UTF8, 0, u.data(), (int)u.size(), nullptr, 0);
    std::wstring w((size_t)n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, u.data(), (int)u.size(), &w[0], n);
    return w;
}
inline std::wstring quoted_arg(const std::wstring& a) {  // as the C runtime splits a command line back into words
    if (!a.empty() && a.find_first_of(L" \t\n\v\"") == std::wstring::npos) return a;
    std::wstring q = L"\"";
    for (size_t i = 0;; ++i) {
        size_t slashes = 0;
        while (i < a.size() && a[i] == L'\\') { ++i; ++slashes; }
        if (i == a.size()) { q.append(slashes * 2, L'\\'); break; }
        if (a[i] == L'"') { q.append(slashes * 2 + 1, L'\\'); q.push_back(L'"'); }
        else { q.append(slashes, L'\\'); q.push_back(a[i]); }
    }
    q.push_back(L'"');
    return q;
}
inline bool run_program(const Text& program, const List<Text>& args, const std::filesystem::path& dir, double limit,
                        RunOut& got, Text& why, const Text& folder) {
    SECURITY_ATTRIBUTES sa{sizeof sa, nullptr, TRUE};
    HANDLE hin = CreateFileW((dir / "in").wstring().c_str(), GENERIC_READ, FILE_SHARE_READ, &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    HANDLE hout = CreateFileW((dir / "out").wstring().c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    HANDLE herr = CreateFileW((dir / "err").wstring().c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    STARTUPINFOW si{};
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = hin; si.hStdOutput = hout; si.hStdError = herr;
    std::wstring cmd = quoted_arg(wide_of(program));
    for (const Text& a : args) cmd += L" " + quoted_arg(wide_of(a));
    HANDLE job = CreateJobObjectW(nullptr, nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION info{};
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info, sizeof info);
    PROCESS_INFORMATION pi{};
    std::wstring where = wide_of(folder);  // the folder it runs in: this one when none is given
    BOOL started = CreateProcessW(nullptr, &cmd[0], nullptr, nullptr, TRUE, CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP,
                                  nullptr, where.empty() ? nullptr : where.c_str(), &si, &pi);
    CloseHandle(hin); CloseHandle(hout); CloseHandle(herr);
    if (!started) { CloseHandle(job); why = program + U": cannot be started"; return false; }
    AssignProcessToJobObject(job, pi.hProcess);
    ResumeThread(pi.hThread);
    double ms = limit * 1000.0;
    DWORD wait = WaitForSingleObject(pi.hProcess, ms >= 4294967294.0 ? INFINITE - 1 : (DWORD)ms);
    bool stopped = wait == WAIT_TIMEOUT;
    if (stopped) {  // every process in the job stopped, and waited for until none is left (each lets go of its files)
        TerminateJobObject(job, 1);
        WaitForSingleObject(pi.hProcess, 30000);
        JOBOBJECT_BASIC_ACCOUNTING_INFORMATION acct{};
        for (int k = 0; k < 1500 && QueryInformationJobObject(job, JobObjectBasicAccountingInformation, &acct, sizeof acct, nullptr)
                        && acct.ActiveProcesses > 0; ++k) Sleep(20);
    }
    DWORD code = 0;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess); CloseHandle(job);
    if (stopped) { why = program + U": did not finish within its time limit, and was stopped"; return false; }
    got.status = (int64_t)code;
    return true;
}
#else
inline bool run_program(const Text& program, const List<Text>& args, const std::filesystem::path& dir, double limit,
                        RunOut& got, Text& why, const Text& folder) {
    std::string where = utf8(folder);
    int fin = ::open((dir / "in").c_str(), O_RDONLY);
    int fout = ::open((dir / "out").c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0600);
    int ferr = ::open((dir / "err").c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0600);
    int report[2];
    if (pipe(report) != 0) { why = program + U": cannot be started"; return false; }
    fcntl(report[1], F_SETFD, FD_CLOEXEC);
    std::vector<std::string> words{utf8(program)};
    for (const Text& a : args) words.push_back(utf8(a));
    std::vector<char*> argv;
    for (auto& w : words) argv.push_back(&w[0]);
    argv.push_back(nullptr);
    pid_t pid = fork();
    if (pid == 0) {
        setpgid(0, 0);
        dup2(fin, 0); dup2(fout, 1); dup2(ferr, 2);
        if (where.empty() || chdir(where.c_str()) == 0) execvp(argv[0], argv.data());
        int e = errno;
        (void)!::write(report[1], &e, sizeof e);
        _exit(127);
    }
    close(fin); close(fout); close(ferr); close(report[1]);
    int e = 0;
    bool failed = pid < 0 || ::read(report[0], &e, sizeof e) > 0;
    close(report[0]);
    if (failed) { if (pid > 0) waitpid(pid, nullptr, 0); why = program + U": cannot be started"; return false; }
    int status = 0;
    double waited = 0.0;
    for (;;) {
        pid_t done = waitpid(pid, &status, WNOHANG);
        if (done == pid) break;
        if (waited >= limit) {
            kill(-pid, SIGKILL);
            waitpid(pid, &status, 0);
            why = program + U": did not finish within its time limit, and was stopped";
            return false;
        }
        usleep(5000);
        waited += 0.005;
    }
    got.status = WIFEXITED(status) ? (int64_t)WEXITSTATUS(status) : WIFSIGNALED(status) ? -(int64_t)WTERMSIG(status) : 0;
    return true;
}
#endif
template <typename R>
inline Res<R, Text> run(const Text& program, const List<Text>& args, const Text& input, double limit, const Text& folder = Text()) {
    if (!(limit > 0)) return Res<R, Text>::Err(program + U": the time limit must be longer than nothing");
    static std::atomic<int> counter{0};  // io.run_each runs several at once: each its own folder
    std::error_code ec;
    std::filesystem::path dir = std::filesystem::temp_directory_path(ec) /
        ("daponte-run-" + std::to_string((long long)std::chrono::steady_clock::now().time_since_epoch().count()) + "-" + std::to_string(++counter));
    std::filesystem::create_directories(dir, ec);
    {
        std::string bytes = utf8(input);
        std::FILE* f = std::fopen((dir / "in").string().c_str(), "wb");
        if (f) { std::fwrite(bytes.data(), 1, bytes.size(), f); std::fclose(f); }
    }
    RunOut got;
    Text why;
    bool fine = run_program(program, args, dir, limit, got, why, folder);
    if (fine) { got.output = lenient_utf8(file_bytes(dir / "out")); got.errors = lenient_utf8(file_bytes(dir / "err")); }
    std::filesystem::remove_all(dir, ec);
    if (!fine) return Res<R, Text>::Err(why);
    return Res<R, Text>::Ok(R{got.status, got.output, got.errors});
}

// one program run once for each list of arguments, at most `jobs` at a time (std.io.run_each): the results in the
// lists' order, each as io.run gives it. The threads only read the lists (by reference: a list's shared handle
// counts its holders without atomics) and each run writes only its own slot.
template <typename R>
inline List<Res<R, Text>> run_each(const Text& program, const List<List<Text>>& runs, double limit, int64_t jobs) {
    const size_t n = runs.size();
    std::vector<std::optional<Res<R, Text>>> got(n);
    std::atomic<size_t> next{0};
    auto work = [&]() {
        for (;;) {
            const size_t k = next.fetch_add(1);
            if (k >= n) return;
            got[k] = run<R>(program, runs[k], Text(), limit);
        }
    };
    const size_t width = std::min(n, (size_t)(jobs < 1 ? 1 : jobs));
    if (width <= 1) work();
    else {
        std::vector<std::thread> threads;
        for (size_t t = 0; t < width; ++t) threads.emplace_back(work);
        for (std::thread& t : threads) t.join();
    }
    List<Res<R, Text>> out;
    for (auto& g : got) out.push_back(std::move(*g));
    return out;
}

// another program run with this program's own input, output and errors, waited for: its exit status
inline Res<int64_t, Text> run_attached(const Text& program, const List<Text>& args, const Text& folder = Text()) {
    std::fflush(stdout); std::fflush(stderr);
#ifdef _WIN32
    std::wstring cmd = quoted_arg(wide_of(program));
    for (const Text& a : args) cmd += L" " + quoted_arg(wide_of(a));
    STARTUPINFOW si{};
    si.cb = sizeof si;
    PROCESS_INFORMATION pi{};
    std::wstring where = wide_of(folder);
    if (!CreateProcessW(nullptr, &cmd[0], nullptr, nullptr, TRUE, 0, nullptr, where.empty() ? nullptr : where.c_str(), &si, &pi))
        return Res<int64_t, Text>::Err(program + U": cannot be started");
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    return Res<int64_t, Text>::Ok((int64_t)code);
#else
    std::string where = utf8(folder);
    std::vector<std::string> words{utf8(program)};
    for (const Text& a : args) words.push_back(utf8(a));
    std::vector<char*> argv;
    for (auto& w : words) argv.push_back(&w[0]);
    argv.push_back(nullptr);
    int report[2];
    if (pipe(report) != 0) return Res<int64_t, Text>::Err(program + U": cannot be started");
    fcntl(report[1], F_SETFD, FD_CLOEXEC);
    pid_t pid = fork();
    if (pid == 0) {
        if (where.empty() || chdir(where.c_str()) == 0) execvp(argv[0], argv.data());
        int e = errno;
        (void)!::write(report[1], &e, sizeof e);
        _exit(127);
    }
    close(report[1]);
    int e = 0;
    bool failed = pid < 0 || ::read(report[0], &e, sizeof e) > 0;
    close(report[0]);
    int status = 0;
    if (pid > 0) waitpid(pid, &status, 0);
    if (failed) return Res<int64_t, Text>::Err(program + U": cannot be started");
    return Res<int64_t, Text>::Ok(WIFEXITED(status) ? (int64_t)WEXITSTATUS(status) : 128 + (WIFSIGNALED(status) ? (int64_t)WTERMSIG(status) : 0));
#endif
}

// ---- one canonical form for any value, to compare a program's constants with the Python evaluator's
inline std::string show(double x) { return utf8(text_exact(x)); }
inline std::string show(int64_t n) { return std::to_string(n); }
inline std::string show(bool b) { return b ? "true" : "false"; }
inline std::string show(const Text& t) {
    std::string s = "\"";
    for (char32_t c : t) {
        if (c == U'"') s += "\\\"";
        else if (c == U'\\') s += "\\\\";
        else if (c == U'\n') s += "\\n";
        else s += utf8(Text(1, c));
    }
    return s + "\"";
}
template <typename T> std::string show(const List<T>& xs) {
    std::string s = "[";
    for (size_t i = 0; i < xs.size(); ++i) { if (i) s += ", "; s += show(xs[i]); }
    return s + "]";
}
template <typename T> std::string show(const std::optional<T>& o) { return o ? "some(" + show(*o) + ")" : std::string("none"); }
template <typename T, typename E> std::string show(const Res<T, E>& r) { return r.ok ? "ok(" + show(*r.v) + ")" : "err(" + show(*r.e) + ")"; }
template <typename K, typename V> std::string show(const Map<K, V>& m) {
    std::string s = "[";
    const auto items = m.entries();
    for (size_t i = 0; i < items.size(); ++i) { if (i) s += ", "; s += show(items[i]->k) + ": " + show(items[i]->v); }
    return s + (items.empty() ? ":]" : "]");
}

}  // namespace vy
