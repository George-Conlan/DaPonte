"""The names generated code cannot use (device C++, Java, JavaScript and the firmware around them)."""

from __future__ import annotations

# Words the code a backend writes cannot use as a name: the keywords of C++, Java and JavaScript, and the names the
# generated code itself leans on (the runtime's namespaces, a board's setup and loop, main). The same list in every
# backend and in both compilers (compiler/src/device.dp), so a name is written the same way in each.
RESERVED = frozenset("""
alignas alignof and and_eq asm auto bitand bitor bool break case catch char char8_t char16_t char32_t class compl
concept const consteval constexpr constinit const_cast continue co_await co_return co_yield decltype default delete
do double dynamic_cast else enum explicit export extern false float for friend goto if inline int long mutable
namespace new noexcept not not_eq nullptr operator or or_eq private protected public register reinterpret_cast
requires return short signed sizeof static static_assert static_cast struct switch template this thread_local throw
true try typedef typeid typename union unsigned using virtual void volatile wchar_t while xor xor_eq
int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t size_t NULL
abstract assert boolean byte extends final finally implements import instanceof interface native package strictfp
super synchronized throws transient var record yield sealed permits
arguments await debugger eval function in let null typeof undefined with NaN Infinity
main setup loop std daponte daponte_gen DaPonte Math Object String Number BigInt Array
""".split())


def safe_name(name: str) -> str:
    """A name as the generated code writes it: with an underscore after it when it is one of RESERVED (a function
    `double` is `double_` in C++, Java and JavaScript)."""
    return name + "_" if name in RESERVED else name
