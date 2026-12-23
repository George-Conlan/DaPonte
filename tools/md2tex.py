"""Turn DAPONTE_SYNTAX_GUIDE.md into a LaTeX article (the subset the guide uses: headings, paragraphs, lists, tables,
code blocks, inline code, bold, links)."""
import re
import sys
from pathlib import Path

src, out = Path(sys.argv[1]), Path(sys.argv[2])
lines = src.read_text(encoding="utf-8").splitlines()

UNI = {"±": r"$\pm$", "≈": r"$\approx$", "·": r"$\cdot$", "…": r"\ldots{}"}


def esc(t: str) -> str:
    rep = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&", "#": r"\#",
           "^": r"\textasciicircum{}", "_": r"\_", "%": r"\%", "~": r"\textasciitilde{}", "<": r"\textless{}",
           ">": r"\textgreater{}", "|": r"\textbar{}"}
    o = "".join(rep.get(c, c) for c in t)
    for k, v in UNI.items():
        o = o.replace(k, v)
    return o


def code(t: str) -> str:
    return r"\texttt{" + esc(t).replace("-", "-{}") + "}"


def inline(t: str) -> str:
    t = t.replace(r"\|", "|")
    parts = re.split(r"(`[^`]+`)", t)
    o = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 1:
            o.append(code(p[1:-1]))
            continue
        p = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", p)  # links: keep the text
        bits = re.split(r"(\*\*[^*]+\*\*)", p)
        for b in bits:
            if b.startswith("**") and b.endswith("**"):
                o.append(r"\textbf{" + esc(b[2:-2]) + "}")
            else:
                for k, e in enumerate(re.split(r"\*([^*\s][^*]*)\*", b)):
                    o.append(r"\emph{" + esc(e) + "}" if k % 2 else esc(e))
    return "".join(o)


def cells(row: str) -> list:
    row = row.strip().strip("|")
    parts, cur, i = [], "", 0
    while i < len(row):
        if row[i] == "\\" and i + 1 < len(row) and row[i + 1] == "|":
            cur += r"\|"
            i += 2
            continue
        if row[i] == "|":
            parts.append(cur.strip())
            cur = ""
        else:
            cur += row[i]
        i += 1
    parts.append(cur.strip())
    return parts


body = []
title = ""
i = 0
in_list = 0  # nesting depth of itemize


def close_lists(to=0):
    global in_list
    while in_list > to:
        body.append(r"\end{itemize}")
        in_list -= 1


while i < len(lines):
    ln = lines[i]
    if ln.startswith("# "):
        title = ln[2:]
        i += 1
        continue
    if ln.strip() == "**Contents**":  # replaced by \tableofcontents
        i += 1
        while i < len(lines) and (not lines[i].strip() or re.match(r"\d+\. ", lines[i])):
            i += 1
        continue
    if ln.strip() == "---":
        i += 1
        continue
    if ln.startswith("```"):
        close_lists()
        lang = ln[3:].strip()
        i += 1
        block = []
        while not lines[i].startswith("```"):
            block.append(lines[i])
            i += 1
        i += 1
        style = "daponte" if lang == "daponte" else "plain"
        body.append(r"\begin{lstlisting}[style=" + style + "]")
        body += block
        body.append(r"\end{lstlisting}")
        continue
    if ln.startswith("## "):
        close_lists()
        body.append(r"\needspace{10\baselineskip}")
        body.append(r"\section{" + inline(re.sub(r"^\d+\.\s*", "", ln[3:])) + "}")
        i += 1
        continue
    if ln.startswith("### "):
        close_lists()
        body.append(r"\subsection*{" + inline(ln[4:]) + "}")
        i += 1
        continue
    if ln.startswith("|"):
        close_lists()
        rows = []
        while i < len(lines) and lines[i].startswith("|"):
            if not re.match(r"^\|[\s\-|:]+\|$", lines[i]):
                rows.append(cells(lines[i]))
            i += 1
        n = len(rows[0])
        spec = "l" * (n - 1) + "X" if n > 1 else "X"
        if n == 3:
            spec = ">{\\raggedright\\arraybackslash}p{0.3\\linewidth}>{\\raggedright\\arraybackslash}X" \
                   ">{\\raggedright\\arraybackslash}p{0.3\\linewidth}"
        elif n == 2:
            spec = ">{\\raggedright\\arraybackslash}p{0.36\\linewidth}>{\\raggedright\\arraybackslash}X"
        body.append(r"\begin{center}\small")
        body.append(r"\begin{tabularx}{\linewidth}{" + spec + "}")
        body.append(r"\toprule")
        body.append(" & ".join(r"\textbf{" + inline(c) + "}" for c in rows[0]) + r" \\")
        body.append(r"\midrule")
        for r in rows[1:]:
            body.append(" & ".join(inline(c) for c in r) + r" \\")
        body.append(r"\bottomrule")
        body.append(r"\end{tabularx}")
        body.append(r"\end{center}")
        continue
    m = re.match(r"^(\s*)- (.*)$", ln)
    if m:
        depth = len(m.group(1)) // 2 + 1
        while in_list < depth:
            body.append(r"\begin{itemize}")
            in_list += 1
        close_lists(depth)
        text = m.group(2)
        i += 1
        while i < len(lines) and lines[i].startswith(" " * (2 * depth)) and not re.match(r"^\s*- ", lines[i]):
            text += " " + lines[i].strip()
            i += 1
        body.append(r"\item " + inline(text))
        continue
    if not ln.strip():
        close_lists()
        body.append("")
        i += 1
        continue
    close_lists()
    para = [ln]
    i += 1
    while i < len(lines) and lines[i].strip() and not re.match(r"^(#|```|\||\s*- )", lines[i]):
        para.append(lines[i])
        i += 1
    body.append(inline(" ".join(para)))
close_lists()

doc = r"""\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage[margin=2.2cm]{geometry}
\usepackage{xcolor}
\usepackage{listings}
\usepackage{tabularx}
\usepackage{array}
\usepackage{booktabs}
\usepackage{enumitem}
\usepackage{needspace}
\usepackage[hidelinks]{hyperref}
\setlist{itemsep=2pt,topsep=4pt}
\setlength{\parindent}{0pt}
\setlength{\parskip}{6pt}
\definecolor{kw}{HTML}{1F4E9A}
\definecolor{cm}{HTML}{5F7F5F}
\definecolor{st}{HTML}{9A3A1F}
\definecolor{bg}{HTML}{F6F7F9}
\lstdefinelanguage{Da Ponte}{
  morekeywords={module,import,export,const,var,fn,record,enum,as,return,if,else,for,match,true,false,none,choose,
                in,tol,minimizing,maximizing,subject},
  morecomment=[l]{//},
  morestring=[b]",
  sensitive=true}
\lstdefinestyle{base}{basicstyle=\ttfamily\small,backgroundcolor=\color{bg},frame=single,rulecolor=\color{bg},
  framesep=4pt,xleftmargin=4pt,xrightmargin=4pt,breaklines=true,columns=fullflexible,keepspaces=true,
  showstringspaces=false,upquote=true,
  literate={±}{{$\pm$}}1 {·}{{$\cdot$}}1 {…}{{\ldots}}1}
\lstdefinestyle{daponte}{style=base,language=Da Ponte,keywordstyle=\color{kw}\bfseries,commentstyle=\color{cm}\itshape,
  stringstyle=\color{st},moredelim=[s][\color{kw}]{@}{\ }}
\lstdefinestyle{plain}{style=base}
\title{""" + esc(title) + r"""}
\author{}
\date{}
\begin{document}
\maketitle
{\setlength{\parskip}{0pt}\tableofcontents}
\bigskip
""" + "\n".join(body) + "\n\\end{document}\n"
out.write_text(doc, encoding="utf-8")
print("wrote", out)
