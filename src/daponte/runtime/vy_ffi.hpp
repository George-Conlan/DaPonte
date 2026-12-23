// How Da Ponte calls a C function whose header it has (roadmap item 178j): the C signature is read from the header by
// the C++ compiler, and each C parameter is given a part by its type, left to right:
//
//   const T* then an integer   an array input: one Da Ponte Array<Scalar> or Array<Int>, as a pointer and a count
//   const char*                a Text input (UTF-8)
//   T* (T a number, not const) an output: the C function writes one number there
//   T** then size_t*           an array output: the C function allocates the array and writes its count
//   T*** then size_t** and size_t*   an output of arrays (Gmsh's maps): the arrays, their counts, and how many
//   char**                     a Text output: the C function allocates the text
//   any other pointer          an address input: an Int (0 is NULL), for a library's handles
//   a number or bool           a number input
//
// The Da Ponte inputs fill the input parts in order. The results are the C function's value (if it gives one) and
// then the outputs, in order: one result is given as it is, several as the fields of a Da Ponte record. An array or
// text the C function allocated is released by the module's free function (`free:`), or by free().
//
// Both the native compiler's programs (vy_host.hpp) and the evaluators' libraries (native_ffi.py, cffi.dp) call through
// vy_ffi::call, so a C function gives the same values to each. Inputs and results are plain C++: double,
// int64_t, bool, std::string (UTF-8), std::vector<double>, std::vector<int64_t>, and a std::vector of those
// vectors for an output of arrays.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

namespace vy_ffi {

enum Part { NUMBER_IN, TEXT_IN, ADDRESS_IN, ARRAY_IN, COUNT_IN, NUMBER_OUT, ARRAY_OUT, COUNT_OUT, TEXT_OUT, ARRAYS_OUT, COUNTS_OUT, ARRAYS_COUNT_OUT };

template <class F> struct traits;
template <class R, class... A> struct traits<R (*)(A...)> {
    using result = R;
    using params = std::tuple<A...>;
    static constexpr std::size_t n = sizeof...(A);
};

template <class P> using pointee = std::remove_pointer_t<P>;
template <class P> constexpr bool is_char = std::is_same_v<std::remove_cv_t<P>, char>;
template <class P> constexpr bool number = std::is_arithmetic_v<P> && !is_char<P>;

template <class P> constexpr bool text_in = std::is_pointer_v<P> && is_char<pointee<P>> && std::is_const_v<pointee<P>>;
template <class P> constexpr bool text_out = std::is_pointer_v<P> && std::is_pointer_v<pointee<P>> && std::is_same_v<pointee<pointee<P>>, char>;
template <class P> constexpr bool number_out = std::is_pointer_v<P> && number<pointee<P>> && !std::is_const_v<pointee<P>>;
template <class P> constexpr bool const_array = std::is_pointer_v<P> && number<std::remove_cv_t<pointee<P>>> && std::is_const_v<pointee<P>>;
template <class P> constexpr bool array_ptr_out = std::is_pointer_v<P> && std::is_pointer_v<pointee<P>> && number<pointee<pointee<P>>> && !std::is_const_v<pointee<pointee<P>>>;
template <class P> constexpr bool arrays_ptr_out = std::is_pointer_v<P> && array_ptr_out<pointee<P>>;
template <class P> constexpr bool counts_ptr_out = std::is_pointer_v<P> && std::is_pointer_v<pointee<P>> && std::is_integral_v<pointee<pointee<P>>> && !std::is_const_v<pointee<pointee<P>>>;

// The part of each C parameter, worked out once per C function.
template <class Params> struct parts {
    static constexpr std::size_t n = std::tuple_size_v<Params>;
    template <std::size_t K> using P = std::tuple_element_t<K, Params>;
    template <std::size_t K> static constexpr bool next_is_count_in() {
        if constexpr (K + 1 < n) return std::is_integral_v<P<K + 1>> && !std::is_same_v<P<K + 1>, bool>; else return false;
    }
    template <std::size_t K> static constexpr bool next_is_count_out() {
        if constexpr (K + 1 < n) return std::is_pointer_v<P<K + 1>> && std::is_integral_v<pointee<P<K + 1>>> && !std::is_const_v<pointee<P<K + 1>>>; else return false;
    }
    template <std::size_t K> static constexpr Part own() {
        using T = P<K>;
        if constexpr (text_in<T>) return TEXT_IN;
        else if constexpr (text_out<T>) return TEXT_OUT;
        else if constexpr (arrays_ptr_out<T>) {
            if constexpr (K + 2 < n) { if constexpr (counts_ptr_out<P<K + 1>> && next_is_count_out<K + 1>()) return ARRAYS_OUT; else return ADDRESS_IN; }
            else return ADDRESS_IN;
        }
        else if constexpr (array_ptr_out<T>) { if constexpr (next_is_count_out<K>()) return ARRAY_OUT; else return ADDRESS_IN; }
        else if constexpr (number_out<T>) return NUMBER_OUT;
        else if constexpr (const_array<T>) { if constexpr (next_is_count_in<K>()) return ARRAY_IN; else return ADDRESS_IN; }
        else if constexpr (std::is_pointer_v<T>) return ADDRESS_IN;
        else return NUMBER_IN;
    }
    template <std::size_t K> static constexpr Part part() {
        if constexpr (K > 0) {
            constexpr Part before = own<K - 1>();
            if constexpr (before == ARRAY_IN) return COUNT_IN;
            else if constexpr (before == ARRAY_OUT) return COUNT_OUT;
            else if constexpr (before == ARRAYS_OUT) return COUNTS_OUT;
            else if constexpr (K > 1) { if constexpr (own<K - 2>() == ARRAYS_OUT) return ARRAYS_COUNT_OUT; else return own<K>(); }
            else return own<K>();
        } else return own<K>();
    }
    // Which Da Ponte input a C parameter takes (counted over the input parts that take one).
    template <std::size_t K> static constexpr std::size_t input() {
        std::size_t j = 0;
        if constexpr (K > 0) j = input<K - 1>() + (takes<K - 1>() ? 1 : 0);
        return j;
    }
    template <std::size_t K> static constexpr bool takes() {
        constexpr Part p = part<K>();
        return p == NUMBER_IN || p == TEXT_IN || p == ADDRESS_IN || p == ARRAY_IN;
    }
    template <std::size_t... K> static constexpr std::size_t inputs(std::index_sequence<K...>) { return (0 + ... + (takes<K>() ? 1 : 0)); }
    static constexpr std::size_t input_count = inputs(std::make_index_sequence<n>{});
};

// What holds a C argument while the call is made.
template <class P, Part part> struct hold { P value{}; P arg() { return value; } };
template <class P> struct hold<P, ARRAY_IN> {
    std::vector<std::remove_cv_t<pointee<P>>> value;
    P arg() { return value.data(); }
};
template <class P> struct hold<P, TEXT_IN> { std::string value; P arg() { return value.c_str(); } };
template <class P> struct hold<P, NUMBER_OUT> { pointee<P> value{}; P arg() { return &value; } };
template <class P> struct hold<P, ARRAY_OUT> { pointee<P> value = nullptr; P arg() { return &value; } };
template <class P> struct hold<P, COUNT_OUT> { pointee<P> value{}; P arg() { return &value; } };
template <class P> struct hold<P, TEXT_OUT> { char* value = nullptr; P arg() { return &value; } };
template <class P> struct hold<P, ARRAYS_OUT> { pointee<P> value = nullptr; P arg() { return &value; } };
template <class P> struct hold<P, COUNTS_OUT> { pointee<P> value = nullptr; P arg() { return &value; } };
template <class P> struct hold<P, ARRAYS_COUNT_OUT> { pointee<P> value{}; P arg() { return &value; } };

template <class T> struct as_daponte { using type = std::conditional_t<std::is_same_v<T, bool>, bool, std::conditional_t<std::is_floating_point_v<T>, double, int64_t>>; };

template <class P, Part part, class In> void set(hold<P, part>& h, const In& in) {
    if constexpr (part == NUMBER_IN) {
        if constexpr (std::is_arithmetic_v<In>) h.value = static_cast<P>(in);
        else static_assert(sizeof(In) == 0, "a C number is given something else");
    } else if constexpr (part == ADDRESS_IN) {
        if constexpr (std::is_integral_v<In>) h.value = reinterpret_cast<P>(static_cast<std::intptr_t>(in));
        else static_assert(sizeof(In) == 0, "a C pointer (an address) is given something other than an Int");
    } else if constexpr (part == TEXT_IN) {
        if constexpr (std::is_same_v<In, std::string>) h.value = in;
        else static_assert(sizeof(In) == 0, "a C text is given something other than Text");
    } else if constexpr (part == ARRAY_IN) {
        if constexpr (std::is_same_v<In, std::vector<double>> || std::is_same_v<In, std::vector<int64_t>>) {
            h.value.clear();
            for (auto x : in) h.value.push_back(static_cast<std::remove_cv_t<pointee<P>>>(x));
        } else static_assert(sizeof(In) == 0, "a C array is given something other than an Array");
    }
}

using Free = void (*)(void*);

template <class Params, std::size_t K, class Holds>
auto result_of_part(Holds& holds, Free release) {
    using Ps = parts<Params>;
    using P = std::tuple_element_t<K, Params>;
    constexpr Part part = Ps::template part<K>();
    if constexpr (part == NUMBER_OUT) {
        return std::tuple<typename as_daponte<pointee<P>>::type>(static_cast<typename as_daponte<pointee<P>>::type>(std::get<K>(holds).value));
    } else if constexpr (part == ARRAY_OUT) {
        using E = typename as_daponte<pointee<pointee<P>>>::type;
        auto* data = std::get<K>(holds).value;
        std::size_t count = static_cast<std::size_t>(std::get<K + 1>(holds).value);
        std::vector<E> out;
        for (std::size_t i = 0; i < count && data; ++i) out.push_back(static_cast<E>(data[i]));
        if (data) release(const_cast<void*>(static_cast<const void*>(data)));
        return std::tuple<std::vector<E>>(std::move(out));
    } else if constexpr (part == ARRAYS_OUT) {
        using E = typename as_daponte<pointee<pointee<pointee<P>>>>::type;
        auto** data = std::get<K>(holds).value;
        auto* counts = std::get<K + 1>(holds).value;
        std::size_t count = static_cast<std::size_t>(std::get<K + 2>(holds).value);
        std::vector<std::vector<E>> out;
        for (std::size_t i = 0; i < count && data && counts; ++i) {
            std::vector<E> one;
            for (std::size_t j = 0; j < static_cast<std::size_t>(counts[i]) && data[i]; ++j) one.push_back(static_cast<E>(data[i][j]));
            if (data[i]) release(const_cast<void*>(static_cast<const void*>(data[i])));
            out.push_back(std::move(one));
        }
        if (data) release(static_cast<void*>(data));
        if (counts) release(static_cast<void*>(counts));
        return std::tuple<std::vector<std::vector<E>>>(std::move(out));
    } else if constexpr (part == TEXT_OUT) {
        char* s = std::get<K>(holds).value;
        std::string out = s ? std::string(s) : std::string();
        if (s) release(s);
        return std::tuple<std::string>(std::move(out));
    } else {
        return std::tuple<>();
    }
}

template <class R> auto result_value(R r) {
    if constexpr (std::is_same_v<R, const char*> || std::is_same_v<R, char*>) return std::tuple<std::string>(r ? std::string(r) : std::string());
    else if constexpr (std::is_pointer_v<R>) return std::tuple<int64_t>(static_cast<int64_t>(reinterpret_cast<std::intptr_t>(r)));
    else return std::tuple<typename as_daponte<R>::type>(static_cast<typename as_daponte<R>::type>(r));
}

template <class F, class... In, std::size_t... K>
auto call_with(F f, Free release, std::index_sequence<K...>, const In&... in) {
    using Params = typename traits<F>::params;
    using Ps = parts<Params>;
    static_assert(Ps::input_count == sizeof...(In), "the Da Ponte function takes a different number of inputs than the C function");
    std::tuple<hold<std::tuple_element_t<K, Params>, Ps::template part<K>()>...> holds;
    auto given = std::forward_as_tuple(in...);
    (void)given;
    ([&] {
        constexpr Part part = Ps::template part<K>();
        if constexpr (part == NUMBER_IN || part == TEXT_IN || part == ADDRESS_IN || part == ARRAY_IN)
            set(std::get<K>(holds), std::get<Ps::template input<K>()>(given));
    }(), ...);
    ([&] {
        if constexpr (Ps::template part<K>() == COUNT_IN) {
            using C = std::tuple_element_t<K, Params>;
            std::get<K>(holds).value = static_cast<C>(std::get<K - 1>(holds).value.size());
        }
    }(), ...);
    using R = typename traits<F>::result;
    if constexpr (std::is_void_v<R>) {
        f(std::get<K>(holds).arg()...);
        return std::tuple_cat(result_of_part<Params, K>(holds, release)...);
    } else {
        R r = f(std::get<K>(holds).arg()...);
        return std::tuple_cat(result_value(r), result_of_part<Params, K>(holds, release)...);
    }
}

inline void release_with_free(void* p) { std::free(p); }

/// The C function f called with Da Ponte inputs: a tuple of its results (its value, then its outputs).
template <class F, class... In> auto call(F f, Free release, const In&... in) {
    return call_with(f, release ? release : &release_with_free, std::make_index_sequence<traits<F>::n>{}, in...);
}

// ---- The evaluators' side. The Python evaluator (native_ffi.py) gives inputs and takes results as bytes, each
// number in 8 bytes (a double, or an int64_t), a Bool in 1, a Text or an array as its count (8 bytes) and then its
// bytes or numbers. The evaluator in Da Ponte (cffi.dp, through io.call_library) gives and takes the same values as
// text, numbers separated by spaces: a Scalar with 17 digits (read back exactly), an Int, a Bool as 0 or 1, a Text
// as its count of characters and each character's number, an array as its count and its items.
inline void put_utf8(std::string& s, uint32_t c) {
    if (c < 0x80) s += static_cast<char>(c);
    else if (c < 0x800) { s += static_cast<char>(0xC0 | (c >> 6)); s += static_cast<char>(0x80 | (c & 0x3F)); }
    else if (c < 0x10000) { s += static_cast<char>(0xE0 | (c >> 12)); s += static_cast<char>(0x80 | ((c >> 6) & 0x3F)); s += static_cast<char>(0x80 | (c & 0x3F)); }
    else { s += static_cast<char>(0xF0 | (c >> 18)); s += static_cast<char>(0x80 | ((c >> 12) & 0x3F)); s += static_cast<char>(0x80 | ((c >> 6) & 0x3F)); s += static_cast<char>(0x80 | (c & 0x3F)); }
}

// The characters of UTF-8 text (a byte that does not start one is U+FFFD, as Python's errors="replace" gives it).
inline std::vector<uint32_t> code_points(const std::string& s) {
    std::vector<uint32_t> out;
    std::size_t i = 0;
    while (i < s.size()) {
        unsigned char b = static_cast<unsigned char>(s[i]);
        int more = b < 0x80 ? 0 : (b >> 5) == 6 ? 1 : (b >> 4) == 14 ? 2 : (b >> 3) == 30 ? 3 : -1;
        uint32_t c = more == 0 ? b : more == 1 ? (b & 0x1F) : more == 2 ? (b & 0x0F) : (b & 0x07);
        bool whole = more >= 0;
        for (int k = 1; whole && k <= more; ++k) {
            if (i + k >= s.size() || (static_cast<unsigned char>(s[i + k]) >> 6) != 2) whole = false;
            else c = (c << 6) | (static_cast<unsigned char>(s[i + k]) & 0x3F);
        }
        if (whole) { out.push_back(c); i += more + 1; } else { out.push_back(0xFFFD); i += 1; }
    }
    return out;
}

template <bool AS_TEXT> struct ReaderAs {
    const char* p;
    template <class T> T take() { T x; std::memcpy(&x, p, sizeof x); p += sizeof x; return x; }
    double real() {
        if constexpr (AS_TEXT) { char* end; double x = std::strtod(p, &end); p = end; return x; }
        else return take<double>();
    }
    int64_t integer() {
        if constexpr (AS_TEXT) { char* end; long long x = std::strtoll(p, &end, 10); p = end; return static_cast<int64_t>(x); }
        else return take<int64_t>();
    }
    bool boolean() {
        if constexpr (AS_TEXT) return integer() != 0;
        else return take<unsigned char>() != 0;
    }
    std::string text() {
        int64_t n = integer();
        if constexpr (AS_TEXT) { std::string s; for (int64_t k = 0; k < n; ++k) put_utf8(s, static_cast<uint32_t>(integer())); return s; }
        else { std::string s(p, static_cast<std::size_t>(n)); p += n; return s; }
    }
    std::vector<double> reals() { std::vector<double> v(static_cast<std::size_t>(integer())); for (auto& x : v) x = real(); return v; }
    std::vector<int64_t> integers() { std::vector<int64_t> v(static_cast<std::size_t>(integer())); for (auto& x : v) x = integer(); return v; }
};
using Reader = ReaderAs<false>;
using TextReader = ReaderAs<true>;

template <bool AS_TEXT> struct WriterAs {
    std::string out;
    template <class T> void put(T x) { out.append(reinterpret_cast<const char*>(&x), sizeof x); }
    void put_real(double x) {
        if constexpr (AS_TEXT) { char b[40]; std::snprintf(b, sizeof b, "%.17g ", x); out += b; }
        else put<double>(x);
    }
    void put_integer(int64_t x) {
        if constexpr (AS_TEXT) { out += std::to_string(x); out += ' '; }
        else put<int64_t>(x);
    }
    void put_text(const std::string& x) {
        if constexpr (AS_TEXT) { auto cs = code_points(x); put_integer(static_cast<int64_t>(cs.size())); for (auto c : cs) put_integer(c); }
        else { put<int64_t>(static_cast<int64_t>(x.size())); out += x; }
    }
    template <class X> void real(const X& x) {
        if constexpr (std::is_arithmetic_v<X>) put_real(static_cast<double>(x));
        else static_assert(sizeof(X) == 0, "the C function gives something other than a number where its Da Ponte declaration has a Scalar");
    }
    template <class X> void integer(const X& x) {
        if constexpr (std::is_arithmetic_v<X>) put_integer(static_cast<int64_t>(x));
        else static_assert(sizeof(X) == 0, "the C function gives something other than a number where its Da Ponte declaration has an Int");
    }
    template <class X> void boolean(const X& x) {
        if constexpr (std::is_arithmetic_v<X>) { if constexpr (AS_TEXT) put_integer(x ? 1 : 0); else put<unsigned char>(x ? 1 : 0); }
        else static_assert(sizeof(X) == 0, "the C function gives something other than a number where its Da Ponte declaration has a Bool");
    }
    template <class X> void text(const X& x) {
        if constexpr (std::is_same_v<X, std::string>) put_text(x);
        else static_assert(sizeof(X) == 0, "the C function gives something other than text where its Da Ponte declaration has a Text");
    }
    template <class X> void reals(const X& x) {
        if constexpr (std::is_same_v<X, std::vector<double>> || std::is_same_v<X, std::vector<int64_t>>) { put_integer(static_cast<int64_t>(x.size())); for (auto v : x) put_real(static_cast<double>(v)); }
        else static_assert(sizeof(X) == 0, "the C function gives something other than an array where its Da Ponte declaration has an Array<Scalar>");
    }
    template <class X> void real_arrays(const X& x) {
        if constexpr (std::is_same_v<X, std::vector<std::vector<double>>> || std::is_same_v<X, std::vector<std::vector<int64_t>>>) { put_integer(static_cast<int64_t>(x.size())); for (const auto& v : x) reals(v); }
        else static_assert(sizeof(X) == 0, "the C function gives something other than arrays where its Da Ponte declaration has an Array<Array<Scalar>>");
    }
    template <class X> void integer_arrays(const X& x) {
        if constexpr (std::is_same_v<X, std::vector<std::vector<double>>> || std::is_same_v<X, std::vector<std::vector<int64_t>>>) { put_integer(static_cast<int64_t>(x.size())); for (const auto& v : x) integers(v); }
        else static_assert(sizeof(X) == 0, "the C function gives something other than arrays where its Da Ponte declaration has an Array<Array<Int>>");
    }
    template <class X> void integers(const X& x) {
        if constexpr (std::is_same_v<X, std::vector<double>> || std::is_same_v<X, std::vector<int64_t>>) { put_integer(static_cast<int64_t>(x.size())); for (auto v : x) put_integer(static_cast<int64_t>(v)); }
        else static_assert(sizeof(X) == 0, "the C function gives something other than an array where its Da Ponte declaration has an Array<Int>");
    }
    char* done(std::size_t* n) {
        *n = out.size();
        char* p = static_cast<char*>(std::malloc(out.size() + 1));
        std::memcpy(p, out.data(), out.size());
        p[out.size()] = '\0';
        return p;
    }
};
using Writer = WriterAs<false>;
using TextWriter = WriterAs<true>;

}  // namespace vy_ffi
