"""Recursive-descent parser for the declaration grammar of spec Section 5.5.

Expression precedence, loosest to tightest (spec 5.5, plus revision 0.5's ±):

    ||  ->  &&  ->  == !=  ->  < <= > >=  ->  ±  ->  + -  ->  * /  ->  unary  ->  ^  ->  postfix
"""

from __future__ import annotations

from . import units
from .diagnostics import Diagnostic, Severity, DaPonteError
from .lexer import Token, tokenize
from .source import SourceFile, Span
from .syntax import (
    Annotation, Arg, ArrayLit, Assign, Binary, Block, BoolLit, Call, Choose, Const, Decl, EnumDecl, Expr,
    Field, Fn, ForStmt, FrameDecl, IfExpr, IfStmt, Import, Index, LocalConst, ReturnStmt, BreakStmt, ContinueStmt, WhileStmt, Match, MatchArm, Member, Module, Name,
    NoneLit, NumberLit, Param, Pattern, QuantityLit, RecordDecl, TextLit, Toleranced, TParam, TypeExpr, Unary,
    Variant, CallStmt,
)


_CONTEXTUAL = {"tol", "in", "to", "minimizing", "maximizing", "subject", "with"}


MOST_NESTED = 1000  # brackets inside brackets, or signs in a row (item 179a)


def syntax_help(message: str, found: str) -> str:
    """The right syntax, with an example, for a common mistake that a syntax error names (`found` is the token it
    stopped at); "" when there is nothing better to say. compiler/src/checker.dp gives the same help."""
    if message.startswith("expected a declaration"):
        if found in ("def", "function", "func", "fun"):
            return "declare a function with fn: fn area(w: Length, h: Length) -> Area = w * h;"
        if found in ("let", "val"):
            return "declare a constant with const: const width = 40 mm;"
        if found in ("struct", "class", "type"):
            return "declare a record with its fields: record Plate { width: Length; height: Length; }"
        if found in ("assert", "test", "check"):
            return 'a check is a constant in a @test module: export const fits = test.expect(gap > 2 mm, "too tight");'
        if found == "for":
            return "a for loop goes inside a function body; at module level, build a list: const xs = [i * 2 for i in 0..4];"
        if found == "if":
            return "at module level, an if gives a value: const top = if a > b { a } else { b };"
    if message.startswith("expected '->', found"):
        return "the result type follows ->: fn area(w: Length, h: Length) -> Area = w * h;"
    if message == "expected ':', found " + repr(found) and found in (")", ",", ";", "}"):
        return "each parameter and field names its type after a colon: fn f(x: Length) or record P { x: Length; }"
    if message == "expected ')', found '='":
        return "a named argument uses a colon: Plate(width: 40 mm, height: 20 mm)"
    if message == "expected ';', found ','":
        return "end each field or statement with ';': record P { x: Length; y: Length; }"
    if message == "expected ';', found '{'":
        return "build a record with its fields named in parentheses: P(x: 1 mm, y: 2 mm)"
    if message.startswith("expected loop variable, found"):
        return "a for loop needs no parentheses: for i in 0..n { ... } or for x in xs { ... }"
    if message.startswith("expected 'in' after the loop variable"):
        return "a for loop runs over a range or a list: for i in 0..n { ... } or for x in xs { ... }"
    if message.startswith("expected package or module name") and found[:1] == '"':
        return "an import names a module, not a file: import self.geometry as geometry; for src/geometry.dp of this package, or import std.cad as cad; for a standard module"
    if message == "expected an expression, found '*'":
        return "a power is written with ^: x ^ 3, and sqrt(x) is the square root"
    if message == "expected an expression, found 'for'":
        return "a list built by a loop puts the value first: [i * 2 for i in 0..n]"
    if message == "expected an expression, found '='":
        return "there is no += or -=: write total = total + x;"
    if message.endswith("found an expression whose value would be lost"):
        if found == "elif":
            return "write else if: if a { ... } else if b { ... } else { ... }"
        return "a block body gives its result with return: return x + 1;"
    return ""


def parse_source(source: SourceFile) -> Module:
    p = Parser(source)
    mod = p.parse_file()
    mod.warnings = p.detached_docs()  # type: ignore[attr-defined]
    return mod


def parse_expression(source: SourceFile) -> Expr:
    p = Parser(source)
    p.too_deep()
    e = p.expr()
    p.expect("EOF")
    return e


BUILTIN_CONSTANTS = {"pi": 3.141592653589793, "tau": 6.283185307179586}


def builtin_constants(toks: list) -> dict:
    """The built-in constants a file can use: pi and tau, each unless the file names it itself (a constant, variable,
    function, parameter, loop variable or field called pi, or any `pi:`), so a file that declares its own keeps it."""
    out = dict(BUILTIN_CONSTANTS)
    for k, t in enumerate(toks):
        if t.kind != "IDENT" or t.text not in out:
            continue
        before = toks[k - 1] if k else None
        after = toks[k + 1] if k + 1 < len(toks) else None
        if ((before is not None and before.kind == "KEYWORD" and before.text in ("const", "var", "fn", "for"))
                or (before is not None and before.text == "as")
                or (after is not None and after.kind == "PUNCT" and after.text == ":")):
            del out[t.text]
    return out


class Parser:
    def __init__(self, source: SourceFile) -> None:
        self.source = source
        self.toks = tokenize(source)
        self.i = 0
        self._docs_used: set[int] = set()  # ids of tokens whose `///` text was attached to a declaration
        self.constants = builtin_constants(self.toks)

    def _take_doc(self, node, tok: Token):
        """Attach the `///` text before `tok` (if any) to a declaration, field or variant."""
        node.doc = tok.doc or ""
        if tok.doc is not None:
            self._docs_used.add(id(tok))
        return node

    def detached_docs(self) -> list:
        """`///` comments that document nothing (spec 17.4: doc comments belong to declarations)."""
        from .diagnostics import Diagnostic, Severity
        return [Diagnostic("DOC_COMMENT_DETACHED", Severity.WARNING,
                           "this /// doc comment is not followed by a declaration, field or variant, so it documents "
                           "nothing", t.span, help="use // for an ordinary comment, or move it right above a declaration")
                for t in self.toks if t.doc is not None and id(t) not in self._docs_used]

    # ------------------------------------------------------------ helpers

    @property
    def tok(self) -> Token:
        return self.toks[self.i]

    def peek(self, k: int = 1) -> Token:
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def advance(self) -> Token:
        t = self.toks[self.i]
        if t.kind != "EOF":
            self.i += 1
        return t

    def at(self, kind: str, text: str | None = None) -> bool:
        return self.tok.is_(kind, text)

    def at_p(self, text: str) -> bool:
        return self.tok.is_("PUNCT", text)

    def at_kw(self, text: str) -> bool:
        return self.tok.is_("KEYWORD", text)

    def at_word(self, text: str) -> bool:
        """Contextual keyword (lexed as an identifier)."""
        return self.tok.is_("IDENT", text)

    def accept_p(self, text: str) -> Token | None:
        if self.at_p(text):
            return self.advance()
        return None

    def error(self, msg: str, tok: Token | None = None, code: str = "SYNTAX_ERROR") -> DaPonteError:
        t = tok or self.tok
        found = "end of file" if t.kind == "EOF" else repr(t.text)
        message = msg.replace("{found}", found)
        return DaPonteError(
            Diagnostic(code, Severity.ERROR, message, t.span,
                       help=syntax_help(message, "" if t.kind == "EOF" else t.text) or None)
        )

    def expect(self, kind: str, text: str | None = None) -> Token:
        if self.tok.is_(kind, text):
            return self.advance()
        want = text if text else kind.lower()
        raise self.error(f"expected {want!r}, found {{found}}")

    def expect_p(self, text: str) -> Token:
        return self.expect("PUNCT", text)

    def ident(self, what: str = "identifier") -> Token:
        if self.at("IDENT"):
            return self.advance()
        raise self.error(f"expected {what}, found {{found}}")

    def span_from(self, start: Span) -> Span:
        prev = self.toks[self.i - 1] if self.i > 0 else self.tok
        return Span(self.source, start.start, max(start.end, prev.span.end))

    # ------------------------------------------------------------ file & modules

    def too_deep(self) -> None:
        """Brackets nested, or signs in a row, more than MOST_NESTED deep: refused before parsing, so neither
        compiler runs out of stack on it (item 179a)."""
        depth = run = 0
        for t in self.toks:
            if t.kind == "PUNCT" and t.text in ("(", "[", "{"):
                depth += 1
                if depth > MOST_NESTED:
                    raise self.error(f"brackets nest more than {MOST_NESTED} deep here", t)
            elif t.kind == "PUNCT" and t.text in (")", "]", "}"):
                depth -= 1
            run = run + 1 if t.kind == "PUNCT" and t.text in ("-", "!") else 0
            if run > MOST_NESTED:
                raise self.error(f"more than {MOST_NESTED} signs in a row here", t)

    def parse_file(self) -> Module:
        self.too_deep()
        mod = self.module_decl()
        if not self.at("EOF"):
            raise self.error(
                "each file contains exactly one root module; found {found} after it"
            )
        return mod

    def module_decl(self) -> Module:
        first = self.tok
        start = self.tok.span
        exported = bool(self.at_kw("export") and self.advance())
        annotations = []
        while self.at_p("@"):
            annotations.append(self.annotation())
        if not self.at_kw("module"):
            if annotations:
                raise self.error("an annotation must precede a module declaration; found {found}")
            raise self.error("expected 'module', found {found}")
        self.advance()
        name = self.ident("module name")
        self.expect_p("{")
        decls: list[Decl] = []
        while not self.at_p("}"):
            if self.at("EOF"):
                raise self.error("unclosed module body: expected '}', found {found}")
            decls.append(self.declaration())
        self.expect_p("}")
        return self._take_doc(Module(self.span_from(start), name.text, name.span, exported, annotations, decls), first)

    def word(self, what: str = "name"):
        """An identifier or a reserved word: annotation names and import paths may use either
        (`@record`, `std.record`), because nothing else can appear there."""
        if self.tok.kind in ("IDENT", "KEYWORD"):
            return self.advance()
        return self.ident(what)

    def annotation(self) -> Annotation:
        start = self.expect_p("@").span
        parts = [self.word("annotation name").text]
        while self.at_p(".") and self.peek().kind in ("IDENT", "KEYWORD"):
            self.advance()
            parts.append(self.advance().text)
        name = ".".join(parts)
        args: list[Arg] = []
        if self.accept_p("("):
            args = self.call_args(require_named=True)
        return Annotation(self.span_from(start), name, args)

    def qualified_name(self) -> str:
        parts = [self.ident().text]
        while self.at_p(".") and self.peek().kind == "IDENT":
            self.advance()
            parts.append(self.advance().text)
        return ".".join(parts)

    def declaration(self) -> Decl:
        first = self.tok
        if self.at_p("@") or self.at_kw("module") or (
                self.at_kw("export") and (self.peek().is_("PUNCT", "@") or self.peek().is_("KEYWORD", "module"))):
            return self.module_decl()
        return self._take_doc(self._declaration(), first)

    def _declaration(self) -> Decl:
        start = self.tok.span
        if self.at_p("@") or self.at_kw("module"):
            return self.module_decl()
        exported = False
        if self.at_kw("export"):
            if self.peek().is_("PUNCT", "@") or self.peek().is_("KEYWORD", "module"):
                return self.module_decl()
            self.advance()
            exported = True
        if self.at_kw("import"):
            return self.import_decl(start, exported)
        if self.at_kw("const"):
            return self.const_decl(start, exported)
        if self.at_kw("fn"):
            return self.fn_decl(start, exported)
        if (self.at_word("frame") or self.at_word("clock")) and self.peek().kind == "IDENT":
            what = self.advance().text
            name = self.ident(f"{what} name")
            self.expect_p(";")
            return FrameDecl(self.span_from(start), name.text, name.span, exported, what)
        if self.at_kw("record"):
            return self.record_decl(start, exported)
        if self.at_kw("enum"):
            return self.enum_decl(start, exported)
        if self.at_kw("var"):
            raise self.error("'var' is only allowed inside function bodies: modules hold constants, not "
                             "changing state (spec 5.1); use 'const' here", code="VAR_NOT_ALLOWED")
        raise self.error("expected a declaration (module, import, const, fn, record, enum, frame), found {found}")

    def import_decl(self, start: Span, exported: bool) -> Import:
        self.advance()
        first = self.tok
        last = self.word("package or module name")
        path = [last.text]
        while self.accept_p("."):
            last = self.word()
            path.append(last.text)
        alias_tok = None
        if self.at_kw("as"):
            self.advance()
            alias_tok = self.ident("import alias")
        elif last.kind == "KEYWORD":
            from .diagnostics import Diagnostic, Severity, DaPonteError
            raise DaPonteError(Diagnostic("SYNTAX_ERROR", Severity.ERROR,
                                        f"'{'.'.join(path)}' ends in the reserved word '{last.text}', which cannot "
                                        "name the import", last.span,
                                        help=f"give it a name: import {'.'.join(path)} as {last.text[:3]};"))
        self.expect_p(";")
        alias = alias_tok.text if alias_tok else path[-1]
        alias_span = alias_tok.span if alias_tok else first.span
        return Import(self.span_from(start), alias, alias_span, exported, path)

    def const_decl(self, start: Span, exported: bool) -> Const:
        self.advance()
        name = self.ident("constant name")
        type_expr = None
        if self.accept_p(":"):
            type_expr = self.type_expr()
        self.expect_p("=")
        value = self.expr()
        self.expect_p(";")
        return Const(self.span_from(start), name.text, name.span, exported, type_expr, value)

    def record_decl(self, start: Span, exported: bool) -> RecordDecl:
        self.advance()
        name = self.ident("record name")
        tparams = self.generic_params()
        self.expect_p("{")
        fields: list[Field] = []
        members: list[Fn] = []
        while not self.at_p("}"):
            ftok = self.tok
            fstart = self.tok.span
            if self.at_kw("fn"):  # a computed member: fn name(self) -> T = expr;  or  { ... }
                if tparams:
                    raise self.error("a generic record cannot have computed members yet: write a function instead")
                members.append(self._take_doc(self.record_member(name, exported), ftok))
                continue
            fname = self.ident("field name")
            self.expect_p(":")
            ftype = self.type_expr()
            self.expect_p(";")
            fields.append(self._take_doc(Field(self.span_from(fstart), fname.text, ftype), ftok))
        self.expect_p("}")
        return RecordDecl(self.span_from(start), name.text, name.span, exported, fields, tparams, members)

    def record_member(self, record, exported: bool) -> Fn:
        """`fn name(self) -> T` inside a record: a value computed from the record when it is read as r.name, which
        may `require` (a member that only some records can give, such as a screw's critical speed)."""
        start = self.tok.span
        self.advance()
        name = self.ident("member name")
        self.expect_p("(")
        me = self.ident("self")
        if me.text != "self":
            raise self.error("a computed member takes only `self`: fn " + name.text + "(self) -> ...", me)
        self.expect_p(")")
        self.expect_p("->")
        ret = self.type_expr()
        if self.accept_p("="):
            body: Expr | Block = self.expr()
            self.expect_p(";")
        elif self.at_p("{"):
            body = self.block()
        else:
            raise self.error("expected '=' or '{' to begin the member's body, found {found}")
        own = TypeExpr(record.span, record.text, [], {})
        return Fn(self.span_from(start), name.text, name.span, exported, [Param(me.span, "self", own, None)], ret, body,
                  [])

    def enum_decl(self, start: Span, exported: bool) -> EnumDecl:
        self.advance()
        name = self.ident("enum name")
        self.expect_p("{")
        variants: list[Variant] = []
        while not self.at_p("}"):
            v = self.ident("variant name")
            fields: list[Field] = []
            if self.accept_p("("):  # a variant with data: its fields, written like a record's
                while not self.at_p(")"):
                    fstart = self.tok.span
                    fname = self.ident("field name")
                    self.expect_p(":")
                    ftype = self.type_expr()  # read first: the field's span includes its type, as a record field's does
                    fields.append(Field(self.span_from(fstart), fname.text, ftype))
                    if not self.accept_p(","):
                        break
                self.expect_p(")")
                if not fields:
                    raise self.error("a variant with parentheses needs at least one field, e.g. "
                                     f"{v.text}(value: Float); a variant without data has no parentheses",
                                     self.toks[self.i - 1])
            variants.append(self._take_doc(Variant(self.span_from(v.span), v.text, fields), v))
            if not self.accept_p(","):
                break
        self.expect_p("}")
        if not variants:
            raise self.error("an enum needs at least one variant", self.toks[self.i - 1])
        return EnumDecl(self.span_from(start), name.text, name.span, exported, variants)

    def fn_decl(self, start: Span, exported: bool) -> Fn:
        self.advance()
        name = self.ident("function name")
        tparams = self.generic_params()
        self.expect_p("(")
        params: list[Param] = []
        while not self.at_p(")"):
            pstart = self.tok.span
            pname = self.ident("parameter name")
            self.expect_p(":")
            ptype = self.type_expr()
            default = None
            if self.accept_p("="):
                default = self.expr()
            params.append(Param(self.span_from(pstart), pname.text, ptype, default))
            if not self.accept_p(","):
                break
        self.expect_p(")")
        self.expect_p("->")
        ret = self.type_expr()
        if self.accept_p("="):
            body: Expr | Block = self.expr()
            self.expect_p(";")
        elif self.at_p("{"):
            body = self.block()
        elif self.accept_p(";"):
            body = None  # an operation of an @interface module; the checker rejects it anywhere else
        else:
            raise self.error("expected '=' or '{' to begin the function body, found {found}")
        return Fn(self.span_from(start), name.text, name.span, exported, params, ret, body, tparams)

    def generic_params(self) -> list[TParam]:
        """<T, Q: quantity, F: frame> after a function or record name (spec 5.6)."""
        out: list[TParam] = []
        if not self.accept_p("<"):
            return out
        while not self.at_p(">"):
            t = self.ident("a type parameter name, e.g. T")
            bound = "any"
            if self.accept_p(":"):
                b = self.ident("a bound: quantity or frame")
                if b.text not in ("quantity", "frame"):
                    raise self.error(f"unknown bound '{b.text}'; write `{t.text}: quantity`, `{t.text}: frame`, "
                                     f"or just `{t.text}` for any type", b)
                bound = b.text
            out.append(TParam(self.span_from(t.span), t.text, bound))
            if not self.accept_p(","):
                break
        self.expect_p(">")
        if not out:
            raise self.error("empty <>: name at least one type parameter, e.g. <T>")
        return out

    def block(self) -> Block:
        """A function body: statements, usually ending with `return expr;`. A `return` may also come earlier, inside
        an `if` or a loop; the checker makes sure every path ends in one."""
        start = self.expect_p("{").span
        stmts = self.statements()
        self.expect_p("}")
        result = None
        if stmts and isinstance(stmts[-1], ReturnStmt):
            result = stmts.pop().value
        return Block(self.span_from(start), stmts, result)

    def statements(self) -> list:
        """Statements up to the closing '}' (not consumed)."""
        stmts: list = []
        while not self.at_p("}"):
            if self.at("EOF"):
                raise self.error("unclosed block: expected '}', found {found}")
            s = self.tok.span
            if self.at_kw("const") or self.at_kw("var"):
                mutable = self.advance().text == "var"
                name = self.ident("local name")
                t = self.type_expr() if self.accept_p(":") else None
                self.expect_p("=")
                v = self.expr()
                self.expect_p(";")
                stmts.append(LocalConst(self.span_from(s), name.text, t, v, mutable))
            elif self.at_kw("return"):
                self.advance()
                v = self.expr()
                self.expect_p(";")
                stmts.append(ReturnStmt(self.span_from(s), v))
            elif self.at_kw("break") or self.at_kw("continue"):
                word = self.advance().text
                self.expect_p(";")
                stmts.append((BreakStmt if word == "break" else ContinueStmt)(self.span_from(s)))
            elif self.at_kw("fn"):
                # a function local to this body: it sees the parameters and constants declared before it
                stmts.append(self.fn_decl(s, False))
            elif self.at_kw("for"):
                stmts.append(self.for_stmt())
            elif self.at_kw("while"):
                self.advance()
                cond = self.expr()
                body = self.nested_block()
                stmts.append(WhileStmt(self.span_from(s), cond, body))
            elif self.at_kw("if"):
                stmts.append(self.if_stmt())
            elif self.at("IDENT") and self.tok.text == "require" and self.peek().is_("PUNCT", "("):
                stmts.append(self.require_stmt())
            elif self.at("IDENT") and self.peek().is_("PUNCT", "="):
                name = self.advance()
                self.advance()
                v = self.expr()
                self.expect_p(";")
                stmts.append(Assign(self.span_from(s), name.text, name.span, v))
            elif self.at("IDENT"):
                e = self.expr()
                if not isinstance(e, Call):
                    raise self.error("expected a statement (const, var, fn, assignment, for, while, if, require, "
                                     "return or a call), found an expression whose value would be lost",
                                     self.toks[self.i - 1])
                self.expect_p(";")
                stmts.append(CallStmt(self.span_from(s), e))
            else:
                raise self.error("expected a statement (const, var, fn, assignment, for, while, if, require, return "
                                 "or a call), found {found}")
        return stmts

    def nested_block(self) -> list:
        self.expect_p("{")
        stmts = self.statements()
        self.expect_p("}")
        return stmts

    def map_literal(self, start, first_key):
        """The rest of `[key: value, key: value]`, after its first key."""
        from .syntax import MapLit

        entries = []
        key = first_key
        while True:
            self.expect_p(":")
            entries.append((key, self.expr()))
            if not self.accept_p(",") or self.at_p("]"):
                break
            key = self.expr()
        self.expect_p("]")
        return MapLit(self.span_from(start), entries)

    def comprehension(self, start, elem):
        """The rest of `[elem for x in xs if cond]` (or `in lo..hi`), after its first expression. More `for`s nest:
        `[x for row in grid for x in row]` is the inner lists joined, the first `for` outermost."""
        from .syntax import Comprehension

        loops = []
        starts = []
        while self.tok.is_("KEYWORD", "for"):
            starts.append(self.advance().span)
            var = self.ident("loop variable")
            if not self.at_word("in"):
                raise self.error("expected 'in' after the loop variable, found {found}")
            self.advance()
            first = self.additive()
            low = high = items = None
            if self.accept_p(".."):
                low, high = first, self.additive()
            else:
                items = first
            cond = None
            if self.tok.is_("KEYWORD", "if"):
                self.advance()
                cond = self.expr()
            loops.append((var, low, high, items, cond))
        self.expect_p("]")
        out = elem
        for k in range(len(loops) - 1, -1, -1):  # an inner loop's place runs from its `for` to the `]`
            var, low, high, items, cond = loops[k]
            out = Comprehension(self.span_from(start if k == 0 else starts[k]), out, var.text, var.span, low, high,
                                items, cond, k < len(loops) - 1)
        return out

    def for_stmt(self) -> ForStmt:
        start = self.advance().span
        var = self.ident("loop variable")
        if not self.at_word("in"):
            raise self.error("expected 'in' after the loop variable, found {found}")
        self.advance()
        first = self.additive()
        if self.accept_p(".."):
            high = self.additive()
            body = self.nested_block()
            return ForStmt(self.span_from(start), var.text, var.span, first, high, None, body)
        body = self.nested_block()
        return ForStmt(self.span_from(start), var.text, var.span, None, None, first, body)

    def require_stmt(self):
        from .syntax import Require, TextLit

        s = self.tok.span
        self.advance()
        self.expect_p("(")
        cond = self.expr()
        self.expect_p(",")
        why = self.expr()
        code, code_span = None, None
        if self.accept_p(","):
            name = self.ident("code")
            if name.text != "code":
                raise self.error("require takes a condition, a reason and optionally code: \"SOME_CODE\"")
            self.expect_p(":")
            lit = self.expr()
            if not isinstance(lit, TextLit):
                raise self.error("code: is a diagnostic code in quotes")
            code, code_span = lit.value, lit.span
        self.expect_p(")")
        self.expect_p(";")
        return Require(self.span_from(s), cond, why, code, code_span)

    def if_stmt(self) -> IfStmt:
        start = self.advance().span
        cond = self.expr()
        then = self.nested_block()
        otherwise = None
        if self.at_kw("else"):
            self.advance()
            otherwise = [self.if_stmt()] if self.at_kw("if") else self.nested_block()
        return IfStmt(self.span_from(start), cond, then, otherwise)

    def type_expr(self) -> TypeExpr:
        start = self.tok.span
        if self.at_p("["):  # a quantity type written as its unit: [W/m^2/K]
            self.advance()
            u = self.composite_unit()
            self.expect_p("]")
            span = self.span_from(start)
            # the unit kept as the type's argument, a quantity of 1 (as the compiler written in Da Ponte keeps it)
            return TypeExpr(span, "[" + u.text + "]", [QuantityLit(span, 1.0, u)], {})
        if self.at_kw("fn"):  # a function's type: fn(Length, Angle) -> Length, kept as its parameters then its result
            self.advance()
            self.expect_p("(")
            parts: list = []
            while not self.at_p(")"):
                parts.append(self.type_expr())
                if not self.accept_p(","):
                    break
            self.expect_p(")")
            self.expect_p("->")
            parts.append(self.type_expr())
            return TypeExpr(self.span_from(start), "fn", parts, {})
        name = self.qualified_name()
        args: list[TypeExpr | Expr] = []
        named: dict[str, str] = {}
        if self.accept_p("<"):
            while True:
                if self.at("IDENT") and self.peek().is_("PUNCT", ":"):
                    key = self.advance().text
                    self.advance()
                    named[key] = self.ident(f"a value for {key}:").text
                elif self.at("NUMBER") or self.at_p("-"):
                    args.append(self.additive())
                else:
                    args.append(self.type_expr())
                if not self.accept_p(","):
                    break
            self.expect_p(">")
        return TypeExpr(self.span_from(start), name, args, named)

    # ------------------------------------------------------------ expressions

    def expr(self) -> Expr:
        return self.or_expr()

    def _binary_level(self, ops: tuple[str, ...], next_level) -> Expr:
        left = next_level()
        while self.tok.kind == "PUNCT" and self.tok.text in ops:
            op = self.advance().text
            right = next_level()
            left = Binary(left.span.to(right.span), op, left, right)
        return left

    def or_expr(self) -> Expr:
        return self._binary_level(("||",), self.and_expr)

    def and_expr(self) -> Expr:
        return self._binary_level(("&&",), self.equality)

    def equality(self) -> Expr:
        return self._binary_level(("==", "!="), self.comparison)

    def comparison(self) -> Expr:
        left = self.tolerance()
        if self.tok.kind == "PUNCT" and self.tok.text in ("<", "<=", ">", ">="):
            op = self.advance().text
            right = self.tolerance()
            left = Binary(left.span.to(right.span), op, left, right)
            if self.tok.kind == "PUNCT" and self.tok.text in ("<", "<=", ">", ">="):
                raise self.error("chained comparisons are not allowed; combine with && instead")
        return left

    def tolerance(self) -> Expr:
        e = self.additive()
        if self.at_p("±"):
            self.advance()
            dev = self.additive()
            if self.at_p("±"):
                raise self.error(
                    "`±` applies to everything to its left, so a second `±` is ambiguous; "
                    "parenthesize each toleranced term, e.g. (100 mm ± 0.1 mm) + (50 mm ± 0.2 mm)"
                )
            return Toleranced(e.span.to(dev.span), e, dev, dev, True)
        if self.at_word("tol"):
            tol_tok = self.advance()
            if (
                isinstance(e, Binary) and e.op == "-"
                and isinstance(e.left, Binary) and e.left.op == "+"
            ):
                return Toleranced(e.span.to(tol_tok.span), e.left.left, e.right, e.left.right, False)
            raise self.error(
                "asymmetric tolerance must have the form `nominal + upper - lower tol`", tol_tok
            )
        return e

    def additive(self) -> Expr:
        return self._binary_level(("+", "-"), self.multiplicative)

    def multiplicative(self) -> Expr:
        return self._binary_level(("*", "/", "%"), self.unary)

    def unary(self) -> Expr:
        if self.at_p("-") or self.at_p("!"):
            t = self.advance()
            operand = self.unary()
            return Unary(t.span.to(operand.span), t.text, operand)
        return self.power()

    def power(self) -> Expr:
        base = self.postfix()
        if self.at_p("^"):
            self.advance()
            exp = self.unary()  # right-associative
            return Binary(base.span.to(exp.span), "^", base, exp)
        return base

    def postfix(self) -> Expr:
        e = self.primary()
        while True:
            if self.at_p("."):
                self.advance()
                attr = self.ident("member name")
                e = Member(e.span.to(attr.span), e, attr.text, attr.span)
            elif self.at_p("("):
                self.advance()
                args = self.call_args()
                e = Call(self.span_from(e.span), e, args)
            elif self.at_p("["):
                self.advance()
                idx = self.expr()
                self.expect_p("]")
                e = Index(self.span_from(e.span), e, idx)
            else:
                return e

    def call_args(self, require_named: bool = False) -> list[Arg]:
        """Parse arguments after '(' up to and including ')'."""
        args: list[Arg] = []
        seen_named = False
        while not self.at_p(")"):
            start = self.tok.span
            name = None
            if self.at("IDENT") and self.peek().is_("PUNCT", ":"):
                name = self.advance().text
                self.advance()
                seen_named = True
            elif require_named:
                raise self.error("annotation arguments must be named (name: value); found {found}")
            elif seen_named:
                raise self.error("a positional argument cannot follow a named argument")
            value = self.expr()
            args.append(Arg(name, value, self.span_from(start)))
            if not self.accept_p(","):
                break
        self.expect_p(")")
        return args

    def primary(self) -> Expr:
        t = self.tok
        if t.kind == "NUMBER":
            self.advance()
            return self.maybe_unit(t)
        if t.kind == "STRING":
            self.advance()
            return TextLit(t.span, str(t.value))
        if t.is_("KEYWORD", "true") or t.is_("KEYWORD", "false"):
            self.advance()
            return BoolLit(t.span, t.text == "true")
        if t.is_("KEYWORD", "choose"):
            return self.choose()
        if t.is_("KEYWORD", "if"):
            return self.if_expr()
        if t.is_("KEYWORD", "match"):
            return self.match_expr()
        if t.is_("KEYWORD", "none"):
            self.advance()
            return NoneLit(t.span)
        if t.kind == "IDENT":
            self.advance()
            if t.text in self.constants:  # pi and tau, unless the file names them itself
                return NumberLit(t.span, self.constants[t.text])
            return Name(t.span, t.text)
        if self.at_p("("):
            self.advance()
            e = self.expr()
            self.expect_p(")")
            return e
        if self.at_p("["):
            start = self.advance().span
            if self.accept_p(":"):  # [:] is the empty map
                self.expect_p("]")
                from .syntax import MapLit

                return MapLit(self.span_from(start), [])
            items = []
            while not self.at_p("]"):
                items.append(self.expr())
                if len(items) == 1 and self.tok.is_("KEYWORD", "for"):
                    return self.comprehension(start, items[0])
                if len(items) == 1 and self.at_p(":"):
                    return self.map_literal(start, items[0])
                if not self.accept_p(","):
                    break
            self.expect_p("]")
            return ArrayLit(self.span_from(start), items)
        raise self.error("expected an expression, found {found}")

    def maybe_unit(self, num: Token) -> Expr:
        value = float(num.value)  # type: ignore[arg-type]  # quantities are always real-valued
        nxt = self.tok
        if nxt.kind == "IDENT" and units.is_unit_symbol(nxt.text):
            self.advance()
            u = units.lookup(nxt.text)
            assert u is not None
            return QuantityLit(num.span.to(nxt.span), value, u)
        if nxt.is_("PUNCT", "["):
            self.advance()
            u = self.composite_unit()
            close = self.expect_p("]")
            return QuantityLit(num.span.to(close.span), value, u)
        if nxt.kind == "IDENT" and nxt.text not in _CONTEXTUAL:
            # A number is never followed by a name except as a unit.
            raise self.error(f"unknown unit {nxt.text!r}", nxt, code="UNIT_UNKNOWN")
        return NumberLit(num.span, num.value)  # type: ignore[arg-type]

    def composite_unit(self) -> units.Unit:
        parts: list[tuple[units.Unit, int]] = []
        sign = 1
        if self.tok.kind == "NUMBER" and self.tok.text == "1":  # [1/K], [1/s]: a reciprocal unit
            self.advance()
            self.expect_p("/")
            sign = -1
        while True:
            t = self.ident("unit symbol")
            u = units.lookup(t.text)
            if u is None:
                raise self.error(f"unknown unit {t.text!r}", t, code="UNIT_UNKNOWN")
            exp = 1
            if self.accept_p("^"):
                neg = bool(self.accept_p("-"))
                n = self.expect("NUMBER")
                if abs(float(n.value)) > 12:  # type: ignore[arg-type]
                    raise self.error("a unit exponent must be between -12 and 12", n)
                if float(n.value) != int(float(n.value)):  # type: ignore[arg-type]
                    raise self.error("unit exponents must be integers", n)
                if float(n.value) == 0:  # type: ignore[arg-type]
                    raise self.error("a unit exponent of 0 cancels the unit: write the number alone", n)  # 179h-3
                exp = int(float(n.value)) * (-1 if neg else 1)  # type: ignore[arg-type]
            parts.append((u, exp * sign))
            if self.accept_p("*"):
                sign = 1
            elif self.accept_p("/"):
                sign = -1
            else:
                break
        return units.compose(parts)

    def if_expr(self) -> IfExpr:
        start = self.advance().span
        cond = self.expr()
        self.expect_p("{")
        then = self.expr()
        self.expect_p("}")
        if not self.at_kw("else"):
            raise self.error("an `if` expression needs an `else` branch (it must always produce a value); "
                             "found {found}")
        self.advance()
        if self.at_kw("if"):
            otherwise: Expr = self.if_expr()
        else:
            self.expect_p("{")
            otherwise = self.expr()
            self.expect_p("}")
        return IfExpr(self.span_from(start), cond, then, otherwise)

    def match_expr(self) -> Match:
        start = self.advance().span
        subject = self.expr()
        self.expect_p("{")
        arms = []
        while not self.at_p("}"):
            pat = self.pattern()
            if not self.accept_p("=>"):
                raise self.error("expected '=>' after the pattern, found {found}")
            body = self.expr()
            arms.append(MatchArm(pat.span.to(body.span), pat, body))
            if not self.accept_p(","):
                break
        self.expect_p("}")
        if not arms:
            raise self.error("a match needs at least one arm, e.g. `some(x) => x, none => 0 mm`")
        return Match(self.span_from(start), subject, arms)

    def pattern(self) -> Pattern:
        t = self.tok
        if t.is_("KEYWORD", "none"):
            self.advance()
            return Pattern(t.span, "none")
        if t.kind == "IDENT" and t.text == "_":
            self.advance()
            return Pattern(t.span, "wild")
        if t.kind == "IDENT" and t.text in ("some", "ok", "err") and self.peek().is_("PUNCT", "("):
            self.advance()
            self.advance()
            sub = self.inner_pattern()
            self.expect_p(")")
            bind = sub.bind if sub.kind == "bind" else None
            return Pattern(self.span_from(t.span), t.text, bind, sub.bind_span, sub=sub)
        if t.kind == "IDENT":
            e: Expr = Name(t.span, self.advance().text)  # Enum.variant, or module.Enum.variant
            while self.at_p("."):
                self.advance()
                attr = self.ident("variant name")
                e = Member(e.span.to(attr.span), e, attr.text, attr.span)
            if isinstance(e, Member):
                if not self.accept_p("("):
                    return Pattern(e.span, "variant", variant=e)
                fields: list = []
                while not self.at_p(")"):
                    fname = self.ident("field name")
                    if self.accept_p(":"):
                        sub = self.inner_pattern()
                    else:  # `left` alone binds the field `left` to the name left
                        sub = Pattern(fname.span, "bind", fname.text, fname.span)
                    fields.append((fname.text, fname.span, sub))
                    if not self.accept_p(","):
                        break
                self.expect_p(")")
                return Pattern(self.span_from(t.span), "variant", variant=e, fields=fields)
        raise self.error("expected a pattern: some(x), none, ok(x), err(e), Enum.variant or _; found {found}", t)

    def inner_pattern(self) -> Pattern:
        """What goes inside some(...), ok(...) or err(...): a name to bind, or any pattern."""
        t = self.tok
        if (t.kind == "IDENT" and t.text != "_"
                and not self.peek().is_("PUNCT", ".") and not self.peek().is_("PUNCT", "(")):
            self.advance()
            return Pattern(t.span, "bind", t.text, t.span)
        return self.pattern()

    def choose(self) -> Choose:
        start = self.advance().span
        if not self.at_word("in"):
            raise self.error("expected 'in' after 'choose', found {found}")
        self.advance()
        low = high = None
        options = None
        if self.at_p("["):
            arr = self.primary()
            assert isinstance(arr, ArrayLit)
            options = arr.items
        else:
            low = self.additive()
            self.expect_p("..")
            high = self.additive()
        direction = objective = None
        if self.at_word("minimizing") or self.at_word("maximizing"):
            direction = self.advance().text
            objective = self.expr()
        constraints: list[Expr] = []
        if self.at_word("subject"):
            self.advance()
            if not self.at_word("to"):
                raise self.error("expected 'to' after 'subject', found {found}")
            self.advance()
            self.expect_p("[")
            while not self.at_p("]"):
                constraints.append(self.expr())
                if not self.accept_p(","):
                    break
            self.expect_p("]")
        settings: list[Arg] = []
        if self.at_word("with"):
            self.advance()
            self.expect_p("(")
            settings = self.call_args(require_named=True)
        return Choose(self.span_from(start), low, high, options, direction, objective,
                      constraints, settings)
