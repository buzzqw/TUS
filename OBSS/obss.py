#!/usr/bin/env python3
#=======================================================================================
# obss.py - Build, Markdown, wiki e GitHub Pages per OBSS in un unico file Python
#
# Porting di:
#   - Latex2MarkDown.java      -> sezione "CONVERTITORE LATEX -> MARKDOWN"
#   - latex2markdown.sh        -> sezione "POST-PROCESSING MARKDOWN"
#   - pages.py                 -> sezione "MARKDOWN SEPARATI E SITO PAGES"
#   - obsv2_wiki_script.js     -> sezione "WIKI GITHUB"
#   - ddn.sh / kdp.sh          -> sezione "BUILD LATEX" + main
#
# Autore: Andres Zanzani
# Licenza: GPL-3.0-or-later (porting di Latex2MarkDown.java, stesso autore)
#
# I frammenti di testo del manuale incorporati nelle regole di post-processing
# restano sotto licenza CC BY-SA 4.0, come il resto del manuale OBSS.
#=======================================================================================

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

#==============================================================================
# CONVERTITORE LATEX -> MARKDOWN (porting di Latex2MarkDown.java)
#==============================================================================

_JAVA_TRIM_CHARS = "".join(chr(i) for i in range(33))


def jtrim(s: str) -> str:
    """Equivalente di String.trim() Java: rimuove i caratteri <= U+0020."""
    return s.strip(_JAVA_TRIM_CHARS)


def _sub(pattern: str, repl, s: str, flags: int = 0) -> str:
    return re.sub(pattern, repl, s, flags=flags)


def _java_split(text: str, sep_re: str) -> list[str]:
    """String.split(regex) Java: scarta le stringhe vuote finali."""
    if text == "":
        return [""]
    parts = re.split(sep_re, text)
    while parts and parts[-1] == "":
        parts.pop()
    return parts


def _fate_points(_count: str) -> str:
    # Il Java chiama generateFatePoints("$1") e va sempre in NumberFormatException
    # -> restituisce sempre "• • •". Comportamento preservato per output identico.
    return "• • •"


def _generate_fate_points(count: str) -> str:
    try:
        n = int(count)
    except ValueError:
        return "• • •"
    return jtrim("• " * n)


def clean_box_content(content: str) -> str:
    if content is None:
        return ""

    content = _sub(r"\\emph\{([^}]+)\}", r"*\1*", content)
    content = _sub(r"\\textit\{([^}]+)\}", r"*\1*", content)
    content = _sub(r"\\textbf\{([^}]+)\}", r"**\1**", content)
    content = _sub(r"\\textsc\{([^}]+)\}", r"\1", content)
    content = _sub(r"\\texttt\{([^}]+)\}", r"`\1`", content)

    content = convert_command(content, "textcolor", 2, 1, lambda x: x)
    content = _sub(r"\\color\{[^}]*\}", "", content)
    content = _sub(r"\\hyperref\[[^\]]*\]\{([^}]*)\}", r"\1", content)
    content = _sub(r"(?m)^.*\\bfseries.*\n?", "", content)
    content = content.replace("\\texttimes{}", "").replace("\\texttimes", "")
    content = _sub(r"\\fa[A-Za-z]+", "", content)

    content = _sub(r"\\begin\{center\}([\s\S]*?)\\end\{center\}", r"\1", content)

    content = _sub(r"%[^\n]*", "", content)

    content = _sub(r"\\(?:smallskip|medskip|bigskip)\s*", "", content)
    content = _sub(r"\\vspace\{[^}]*\}\s*", "", content)
    content = _sub(r"\\hspace\{[^}]*\}\s*", "", content)

    content = content.replace(r"\FatePoint", "•")
    content = _sub(r"\\FatePoints\{([0-9]+)\}", _fate_points, content)

    content = _sub(r"^\{", "", content)
    content = _sub(r"\}$", "", content)
    content = _sub(r"(?<!\\)\{([^}]*)\}(?!\})", r"\1", content)

    content = _sub(r"[ \t]+", " ", content)
    content = _sub(r"\n[ \t]*\n", "\n\n", content)
    content = _sub(r"\n[ \t]+", "\n", content)
    content = _sub(r"[ \t]+\n", "\n", content)
    content = _sub(r"\n{3,}", "\n\n", content)

    return jtrim(content)


def process_colorboxes(content: str) -> str:
    processed = content
    search_start = 0
    marker = r"\noindent\colorbox{OBSSgold!10}{"

    while True:
        colorbox_start = processed.find(marker, search_start)
        if colorbox_start == -1:
            break

        content_start = colorbox_start + len(marker)
        brace_count = 1
        pos = content_start
        content_end = -1

        while pos < len(processed) and brace_count > 0:
            ch = processed[pos]
            if ch == "{":
                brace_count += 1
            elif ch == "}":
                brace_count -= 1
            pos += 1

        if brace_count == 0:
            content_end = pos - 1
            colorbox_content = processed[content_start:content_end]

            smallskip_pos = processed.find(r"\smallskip", content_end)
            replace_end = (smallskip_pos + len(r"\smallskip")
                           if smallskip_pos != -1 else content_end + 1)

            bullet_list = []
            for m in re.finditer(r"\\item\[\\textbf\{([^}]+)\}\]:\s*([^\n]+)",
                                 colorbox_content):
                label = m.group(1)
                value = jtrim(m.group(2))
                value = _sub(r"\\[a-zA-Z]+(?:\{[^}]*\})?", "", value)
                value = jtrim(_sub(r"\s+", " ", value))
                bullet_list.append(f"* **{label}**: {value}\n")

            bullets = "".join(bullet_list)
            processed = processed[:colorbox_start] + bullets + processed[replace_end:]
            search_start = colorbox_start + len(bullets)
        else:
            search_start = content_start

    return processed


def convert_command(content: str, name: str, nargs: int, keep: int, wrap) -> str:
    """Converte \\name{...}{...} gestendo graffe annidate e mantenendo l'argomento keep."""
    token = "\\" + name
    out: list[str] = []
    i = 0
    while True:
        pos = content.find(token, i)
        if pos == -1:
            out.append(content[i:])
            break
        out.append(content[i:pos])
        j = pos + len(token)
        args: list[str] = []
        ok = True
        for _ in range(nargs):
            while j < len(content) and content[j] in " \t\n,":
                j += 1
            if j >= len(content) or content[j] != "{":
                ok = False
                break
            j += 1
            start = j
            depth = 1
            while j < len(content) and depth > 0:
                if content[j] == "{":
                    depth += 1
                elif content[j] == "}":
                    depth -= 1
                j += 1
            if depth != 0:
                ok = False
                break
            args.append(content[start:j - 1])
        if not ok:
            out.append(content[pos:pos + len(token)])
            i = pos + len(token)
            continue
        kept = convert_command(args[keep], name, nargs, keep, wrap)
        out.append(wrap(kept))
        i = j
    return "".join(out)


def convert_textbf_to_markdown(content: str) -> str:
    return convert_command(content, "textbf", 1, 0,
                           lambda s: f"**{s}**" if jtrim(s) else "")


def create_table_separator(header_line: str) -> str:
    columns = _java_split(header_line, r"\|")
    column_count = 0
    for i, col in enumerate(columns):
        if jtrim(col) or (i > 0 and i < len(columns) - 1):
            column_count += 1
    return "|" + " --- |" * column_count


def create_markdown_tables(content: str) -> str:
    lines = _java_split(content, r"\n") if content != "" else [""]
    result: list[str] = []
    in_table = False
    header_added = False

    def result_text() -> str:
        return "".join(result)

    for i, raw_line in enumerate(lines):
        line = jtrim(raw_line)

        if "|" in line and not line.startswith(">") and not line.startswith("###"):
            pipe_count = line.count("|")
            is_row = pipe_count >= 1 and (
                re.fullmatch(r".*\*\*[^*]+\*\*.*\|.*", line) is not None
                or re.fullmatch(r".*[A-Za-z0-9()±\-+.]+.*\|.*", line) is not None
                or re.fullmatch(r"^\|.*\|$", line) is not None
                or re.fullmatch(r".*\d+.*\|.*", line) is not None
                or re.fullmatch(r".*\([^)]+\).*\|.*", line) is not None
            )

            if is_row:
                if not in_table:
                    in_table = True
                    header_added = False
                    current = result_text()
                    if current and not current.endswith("\n\n"):
                        result.append("\n")

                if not line.startswith("|"):
                    line = "| " + line
                if not line.endswith("|"):
                    line = line + " |"

                result.append(line)
                result.append("\n")

                if not header_added and "**" in line:
                    result.append(create_table_separator(line))
                    result.append("\n")
                    header_added = True
            else:
                if in_table:
                    in_table = False
                    header_added = False
                    result.append("\n")
                result.append(line)
                result.append("\n")
        else:
            if in_table and line != "":
                in_table = False
                header_added = False
                result.append("\n")
            result.append(raw_line)
            result.append("\n")

    return result_text()


def cleanup_artifacts(content: str) -> str:
    content = _sub(r"\\textbf(?:\s|$)", "", content)
    content = _sub(r"\*\*\s*\*\*", "", content)
    content = _sub(r"\*\*\*\*", "", content)

    content = _sub(r"(?m)^([A-Z][^*\n]*?)\*\*:", r"**\1**:", content)
    content = _sub(r"(?m)^[ \t]*([A-Z][^*\n]*?)\*\*:", r"**\1**:", content)
    content = _sub(r"(?m)^[ \t]*([A-Z][^*\n]*?)\*\*[ \t]*$", r"**\1**", content)
    content = _sub(r"(?m)^[ \t]*([A-Z][^*\n]*?)\*\*[ \t]", r"**\1** ", content)

    content = _sub(r"\*\*([^*]+):\*\*:", r"**\1**:", content)
    content = _sub(r"(?m)^[ \t]*\}[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\[noitemsep.*\][ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\{\\subsubsection\}\{[^}\n]*\}\{[^}\n]*\}\{[^}\n]*\}[ \t]*$", "", content)

    content = _sub(r"(?m)^[ \t]*\{[ \t]*\}[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\{[ \t]*\*\*[^}\n]*\*\*[ \t]*\}[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\{[ \t]*[^}\n]*\}[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*%%[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*%[^\n]*$", "", content)
    content = _sub(r"(?m)^[ \t]*>[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]+$", "", content)

    content = _sub(r"(?m)^[ \t]*\{[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\}[ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\}\}[ \t]*$", "", content)
    content = _sub(r"\}$", "", content)
    content = _sub(r"(?<=\))\}\s*$", "", content)
    content = _sub(r"\}\}", "", content)

    content = _sub(r"(?m)^[ \t]*\[noitemsep.*?\][ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\[topsep.*?\][ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\[parsep.*?\][ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\[partopsep.*?\][ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\[leftmargin.*?\][ \t]*$", "", content)
    content = _sub(r"(?m)^[ \t]*\[labelwidth.*?\][ \t]*$", "", content)

    content = _sub(r"(---\s*\n\s*){2,}", "---\n\n", content)
    content = _sub(r"(?m)^[ \t]*\|[ \t]*---[ \t]*\|.*\n(?=[ \t]*\|[ \t]*[0-9]+)", "", content)

    document_end = content.find(r"\end{document}")
    if document_end != -1:
        content = content[:document_end]

    content = _sub(r"\\TotalBox\{[^}]+\}.*?(?=\\TotalBox|$)", "", content, flags=re.S)
    content = _sub(r"\\TotalBox\{[^}]+\}", "", content)
    content = _sub(r"\\printbibliography", "", content)
    content = _sub(r"\\tikz\[remember picture,overlay\].*?;", "", content, flags=re.S)
    content = _sub(r"\\begin\{textblock\*\}.*?\\end\{textblock\*\}", "", content, flags=re.S)
    content = _sub(r"\\fa[A-Za-z]+", "", content)

    return content


def normalize_itemize(content: str) -> str:
    r"""Converte \item in '- ' e compatta le righe vuote solo dentro itemize.

    Necessario perché nel .tex esistono anche liste markdown già pronte ('- ...')
    in cui le righe vuote vanno preservate.
    """
    begin = r"\begin{itemize}"
    end = r"\end{itemize}"

    def normalize_block(block: str) -> str:
        block = re.sub(r"(?m)^[ \t]*\\item(?![ \t]*\[)\s*", "- ", block)
        block = re.sub(r"(?m)^-[ \t]*\n[ \t]*", "- ", block)
        while True:
            compacted = re.sub(r"(?m)^(- .*)\n\n(?=- )", r"\1\n", block)
            if compacted == block:
                break
            block = compacted
        return block

    out: list[str] = []
    pos = 0
    while True:
        start = content.find(begin, pos)
        if start == -1:
            out.append(content[pos:])
            break
        out.append(content[pos:start])

        depth = 0
        i = start
        while True:
            nb = content.find(begin, i)
            ne = content.find(end, i)
            if ne == -1:
                i = len(content)
                break
            if nb != -1 and nb < ne:
                depth += 1
                i = nb + len(begin)
            else:
                depth -= 1
                i = ne + len(end)
                if depth == 0:
                    break

        out.append(normalize_block(content[start:i]))
        pos = i

    return "".join(out)


def convert_latex_to_markdown(content: str) -> str:
    content = re.sub(r"\r\n?", "\n", content)

    document_start = content.find(r"\begin{document}")
    if document_start != -1:
        content = content[document_start + len(r"\begin{document}"):]
    document_end = content.find(r"\end{document}")
    if document_end != -1:
        content = content[:document_end]

    content = _sub(r"\\multirow\{[^}]*\}\*?\{([^}]*)\}", r"\1", content)

    def multicol_textbf(m: re.Match) -> str:
        col_span = int(m.group(1))
        repl = m.group(2) + r"\textbf{" + m.group(3) + "}" + m.group(4)
        return repl + " & " * (col_span - 1)

    content = re.sub(
        r"\\multicolumn\{([0-9]+)\}\{[^}]*\}\{([^\\]*)\\textbf\{([^}]+)\}([^\\]*)\}",
        multicol_textbf, content)

    def multicol_simple(m: re.Match) -> str:
        col_span = int(m.group(1))
        return m.group(2) + " & " * (col_span - 1)

    content = re.sub(r"\\multicolumn\{([0-9]+)\}\{[^}]*\}\{([^}]+)\}",
                     multicol_simple, content)

    content = _sub(r"\\pagebreak(?:\s*~)?", "\n\n---\n\n", content)
    content = _sub(r"\\newpage(?:\s*~)?", "\n\n---\n\n", content)
    content = _sub(r"([^\n\s])\s*\n\s*---\s*\n", r"\1\n\n---\n\n", content)
    content = _sub(r"\n\s*---\s*\n([^\n\s])", r"\n\n---\n\n\1", content)
    content = _sub(r"([^\n])---", r"\1\n\n---", content)
    content = _sub(r"---([^\n])", r"---\n\n\1", content)

    content = _sub(r"(?m)^[ \t]*%.*$", "", content)

    content = _sub(r"\\incantesimo\{([^}]+)\}(?:\\label\{[^}]+\})?",
                   r"\n\n### \1\n", content, flags=re.S)
    content = _sub(r"\\feat\{([^}]+)\}(?:\\label\{[^}]+\})?",
                   r"\n\n## \1\n", content, flags=re.S)
    content = _sub(
        r"\\smallskip\\noindent\\rule\{[^}]+\}\{[^}]+\}[^\n]*\\textbf\{([^}]+)\}[^\n]*",
        r"\n\n## \1\n", content, flags=re.S)

    content = _sub(r"\\rule\{[^}]*\}\{[^}]*\}", "", content)
    content = _sub(r"\\noindent\\rule\{[^}]*\}\{[^}]*\}", "", content)
    content = _sub(r"\\index(?:\[[^\]]*\])?\{[^}]+\}", "", content)
    content = _sub(r"\\hypertarget\{[^}]+\}\{\}", "", content)
    content = _sub(r"\\pdfbookmark\[[^\]]*\]\{[^}]+\}\{[^}]+\}", "", content)
    content = _sub(r"\\label\{[^}]+\}", "", content)
    content = _sub(r"\\hypertarget\{[^}]+\}\{([^}]*)\}", r"\1", content)
    content = _sub(r"\\hypertarget\{[^}]+\}", "", content)
    content = _sub(r"\\definecolor\{[^}]*\}\{[^}]*\}\{[^}]*\}", "", content)
    content = _sub(r"\\addcontentsline\{[^}]*\}\{[^}]*\}\{[^}]*\}", "", content)
    content = _sub(r"\\(?:begin|end)\{multicoltab\}(?:\{[^}]*\})?", "", content)
    content = _sub(r"\\(?:auto|paren|text)?cite\{[^}]*\}", "", content)
    content = _sub(r"\\nocite\{[^}]*\}", "", content)
    content = _sub(r"\\&", "&", content)

    content = process_colorboxes(content)
    content = convert_textbf_to_markdown(content)

    content = _sub(r"\\begin\{figure\}.*?\\end\{figure\}", "", content, flags=re.S)
    content = _sub(r"\\begin\{center\}.*?\\end\{center\}", "", content, flags=re.S)
    content = _sub(r"\\begin\{wrapfigure\}[^}]*\}.*?\\end\{wrapfigure\}", "", content, flags=re.S)
    content = _sub(r"\\begin\{minipage\}[^}]*\}.*?\\end\{minipage\}", "", content, flags=re.S)
    content = _sub(r"\\includegraphics(?:\[[^\]]*\])?\{[^}]*\}", "", content)
    content = _sub(r"\\hspace\{[^}]*\}", "", content)
    content = _sub(r"\\hspace", "", content)

    content = _sub(
        r"\\titlespacing\*\{\\subsubsection\}\{[^}]*\}\{[^}]*\}\{[^}]*\}\s*\\subsubsection\*\{([^}]*)\}"
        r"(?:\\index(?:\[[^\]]*\])?\{[^}]+\})*(?:\s*\\emph\{[^}]*\})*"
        r"(?:\s*\\textbf\{[^}]*\})*(?:\\index(?:\[[^\]]*\])?\{[^}]+\})*"
        r"(?:\\label\{[^}]+\})*",
        r"### \1", content)
    content = _sub(
        r"\\titlespacing\*\{\\subsection\}\{[^}]*\}\{[^}]*\}\{[^}]*\}\s*\\subsection\*\{([^}]*)\}",
        r"## \1", content)
    content = _sub(
        r"\\titlespacing\*\{\\section\}\{[^}]*\}\{[^}]*\}\{[^}]*\}\s*\\section\*\{([^}]*)\}",
        r"# \1", content)

    content = _sub(r"\\section\*?\{([^}]*)\}", r"# \1", content)
    content = _sub(r"\\subsection\*?\{([^}]*)\}", r"## \1", content)
    content = _sub(r"\\subsubsection\*?\{([^}]*)\}", r"### \1", content)

    content = _sub(r"\\(?:vfill|smallskip|medskip|bigskip|noindent)", "", content)
    content = _sub(r"\\titlespacing\*\{[^}]+\}\{[^}]*\}\{[^}]*\}\{[^}]*\}", "", content)
    content = _sub(r"\\stepcounter\{[^}]+\}", "", content)
    content = _sub(r"\\newcounter\{[^}]+\}", "", content)
    content = _sub(r"\\setlength\{[^}]+\}\{[^}]+\}", "", content)
    content = _sub(r"\\setlength\{\\itemsep\}\{[^}]+\}", "", content)
    content = _sub(r"\\columnbreak", "", content)
    content = _sub(r"\\small\{?", "", content)
    content = _sub(r"\\normalsize", "", content)
    content = _sub(r"\\arraybackslash", "", content)
    content = _sub(r"\\centering", "", content)
    content = _sub(r"\\st\{[^}]*\}", r"\\st", content)
    content = _sub(r"\\st\{([^}]*)\}", r"~~\1~~", content)
    content = _sub(r"\\thispagestyle\{[^}]*\}", "", content)
    content = _sub(r"\\pagenumbering\{[^}]*\}", "", content)
    content = _sub(r"\\setcounter\{[^}]+\}\{[^}]+\}", "", content)
    content = _sub(r"\\cleardoublepage", "", content)
    content = _sub(r"\\fontsize\{[^}]+\}\{[^}]+\}\\selectfont", "", content)
    content = _sub(r"\\def\s*\\versione\s*\{[^}]+\}", "", content)
    content = _sub(r"\\versione", "1.0.0", content)
    content = _sub(r"\\today", "", content)
    content = _sub(r"\\vspace\{[^}]*\}", "", content)
    content = _sub(r"\\vspace", "", content)
    content = _sub(r"\\tableofcontents\{\}", "", content)

    content = _sub(r"\\resizebox\{[^}]*\}\{[^}]*\}\{([^}]*)\}", r"\1", content)

    content = _sub(r"\([0-9.]+cm,[0-9.]+cm\)", "", content)
    content = _sub(r"\{[0-9.]+(?:cm|textwidth|linewidth|hsize)\}", "", content)
    content = _sub(r"\{[0-9.]+\}", "", content)
    content = _sub(r"\{[0-9.]+cm\}\{[0-9.]+cm\}\{", "", content)

    content = _sub(r"\{[llrcX|>\\{}\-<.=0-9hsize]+\}", "", content)
    content = _sub(r"\{[lrc]+\}", "", content)
    content = _sub(r"\{\\linewidth\}\{[^}]+\}", "", content)

    content = _sub(r"\[roundcorner=[^\]]*\]", "", content)

    def narratore(m: re.Match) -> str:
        title = m.group(1)
        body = clean_box_content(m.group(2))
        final_title = jtrim(title) if title is not None and jtrim(title) else "Narratore"
        return "\n>>> **" + final_title + "**: " + body + "\n"

    content = re.sub(r"\\begin\{narratore\}(?:\[([^\]]+)\])?([\s\S]*?)\\end\{narratore\}",
                     narratore, content, flags=re.S)

    def giocatore(m: re.Match) -> str:
        title = m.group(1)
        body = clean_box_content(m.group(2))
        final_title = jtrim(title) if title is not None and jtrim(title) else "Giocatore"
        return "\n>> **" + final_title + "**: " + body + "\n"

    content = re.sub(r"\\begin\{giocatore\}(?:\[([^\]]+)\])?([\s\S]*?)\\end\{giocatore\}",
                     giocatore, content, flags=re.S)

    def enfasi(m: re.Match) -> str:
        return "\n> " + clean_box_content(m.group(1)) + "\n"

    content = re.sub(r"\\begin\{enfasi\}([\s\S]*?)\\end\{enfasi\}", enfasi, content, flags=re.S)

    def tcolorbox_nested(m: re.Match) -> str:
        title = jtrim(m.group(1))
        body = clean_box_content(m.group(2))
        return "\n>> **" + title + "**: " + body + "\n"

    content = re.sub(
        r"\\begin\{changemargin\}\{[^}]*\}\{[^}]*\}\\begin\{tcolorbox\}"
        r"\[title\s*=\s*([^\]]+)\]([\s\S]*?)\\end\{tcolorbox\}\\end\{changemargin\}",
        tcolorbox_nested, content, flags=re.S)

    content = normalize_itemize(content)

    content = _sub(r"\\begin\{description\}(?:\[[^\]]*\])?", "", content)
    content = _sub(r"\\end\{description\}", "", content)
    content = _sub(
        r"\\begin\{(?:multicols|flushleft|flushright|changemargin|itemize|mdframed|textblock\*)"
        r"(?:[^}]*)?\}", "", content)
    content = _sub(
        r"\\end\{(?:multicols|flushleft|flushright|changemargin|itemize|mdframed|textblock\*)\}",
        "", content)

    def tcolorbox_title(m: re.Match) -> str:
        title = jtrim(m.group(1))
        body = clean_box_content(m.group(2))
        return "\n>> **" + title + "**: " + body + "\n"

    content = re.sub(
        r"\\begin\{tcolorbox\}\[title\s*=\s*([^\]]+)\]([\s\S]*?)\\end\{tcolorbox\}",
        tcolorbox_title, content, flags=re.S)

    def tcolorbox_simple(m: re.Match) -> str:
        title = m.group(1)
        body = clean_box_content(m.group(2))
        if title is not None and title != "":
            return "\n>> **" + title + "**: " + body + "\n"
        return "\n>> " + body + "\n"

    content = re.sub(
        r"\\begin\{tcolorbox\}(?:\[[^\]]*\])?(?:\{([^}]*)\})?([\s\S]*?)\\end\{tcolorbox\}",
        tcolorbox_simple, content, flags=re.S)

    content = _sub(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", "", content, flags=re.S)
    content = _sub(r"\\tikz\[[^\]]*\][^;]*;", "", content)
    content = _sub(r"\\node\[[^\]]*\][^;]*;", "", content)

    content = _sub(r"\\OBSSseparator", "\n\n---\n\n", content)
    content = _sub(r"\\FatePoint", "•", content)
    content = _sub(r"\\FatePoints\{([0-9]+)\}", _fate_points, content)

    content = _sub(r"\\(?:obssgrey|obsspurple|obssblue|obssgreen|obsscoral|OBSSgold)", "", content)
    content = _sub(r"\\obsssetcolor\{[^}]*\}", "", content)
    content = _sub(r"\\arrayrulecolor\{[^}]*\}", "", content)
    content = _sub(r"\\setlength\{\\arrayrulewidth\}\{[^}]*\}", "", content)
    content = _sub(r"\\rowcolors\{[^}]*\}\{[^}]*\}\{[^}]*\}", "", content)
    content = convert_command(content, "colorbox", 2, 1, lambda x: x)

    content = _sub(r"\\(?:Huge|LARGE|Large|large)\s*", "", content)
    content = _sub(r"\\(?:huge|LARGE|Large|large)\{([^}]*)\}", r"\1", content)
    content = _sub(r"\\color\{[^}]*\}", "", content)
    content = _sub(r"\\hyperref\[[^\]]*\]\{([^}]*)\}", r"\1", content)
    content = _sub(r"(?m)^.*\\bfseries.*\n?", "", content)
    content = content.replace("\\texttimes{}", "").replace("\\texttimes", "")
    content = convert_command(content, "textcolor", 2, 1, lambda x: x)
    # \rowcolor (singolare) non era gestito dal convertitore originale: va rimosso
    # PRIMA della creazione delle tabelle, altrimenti la riga non viene riconosciuta.
    content = _sub(r"\\rowcolor\{[^}]*\}", "", content)

    item_pattern = re.compile(r"\\item\s*\[\s*\\textbf\{([^}]*)\}\s*\]")

    def item_repl(m: re.Match) -> str:
        start = m.start()
        line_start = content.rfind("\n", 0, start) + 1
        line_end = content.find("\n", start)
        if line_end == -1:
            line_end = len(content)
        current_line = content[line_start:line_end]
        if jtrim(current_line).startswith("* **"):
            return m.group(0)
        label = m.group(1)
        if label.endswith(":"):
            label = label[:-1]
        return "- **" + label + "**:"

    content = item_pattern.sub(item_repl, content)

    content = normalize_itemize(content)
    content = _sub(r"\\item\s*\[\s*\*\*([^*]+)\*\*:?\s*\]", r"- **\1**:", content)
    content = _sub(r"(?m)^[ \t]*\\item[ \t]*(?:\n[ \t]*)?", "- ", content)
    for param in ("leftmargin", "noitemsep", "topsep", "parsep",
                  "partopsep", "labelwidth"):
        content = _sub(r"(?m)^[ \t]*\[" + param + r"[^\]]*\][ \t]*$", "", content)

    content = convert_command(content, "hyperlink", 2, 1, lambda x: x)
    content = _sub(r"\\pageref\{[^}]+\}", "", content)
    content = convert_command(content, "href", 2, 0, lambda x: x)
    content = _sub(r"\\hyperlink\{([^}]*)\}", r"\1", content)
    content = _sub(r"\\href\{([^}]*)\}", r"\1", content)

    content = _sub(r"(?m)^[ \t]*\t+[ \t]*-", "-", content)
    content = _sub(r"(?m)^[ \t]{4,}-", "-", content)

    content = convert_command(content, "textit", 1, 0, lambda x: f"*{x}*")
    content = convert_command(content, "emph", 1, 0, lambda x: f"*{x}*")
    content = convert_command(content, "textsc", 1, 0, lambda x: x)
    content = convert_command(content, "texttt", 1, 0, lambda x: f"`{x}`")

    content = _sub(r"\\begin\{(?:tabular\*?|tabularx|xltabular)(?:[^}]*)?\}", "", content)
    content = _sub(r"\\end\{(?:tabular\*?|tabularx|xltabular)\}", "", content)
    content = _sub(r"\\(?:toprule|midrule|bottomrule|hline)", "", content)
    content = _sub(r"\\cmidrule(?:\([^)]*\))?(?:\[[^\]]+\])?\{[^}]+\}", "", content)

    content = _sub(r"\\multicolumn\{[^}]*\}\{[^}]*\}\{[^}]*\}", "LEFTOVER_MULTICOLUMN", content)
    content = _sub(r"\\multicolumn\{[^}]*\}", "LEFTOVER_MULTICOLUMN2", content)
    content = _sub(r"\\multirow\{[^}]*\}\*?\{[^}]*\}", "LEFTOVER_MULTIROW", content)

    content = _sub(r"\s*&\s*", " | ", content)
    content = _sub(r"&\s*\\\\", " |\n", content)
    content = _sub(r"\s*\\\\\s*", " |\n", content)
    content = _sub(r"\\\\", "\n", content)

    content = create_markdown_tables(content)
    content = cleanup_artifacts(content)

    content = _sub(r"\n{3,}", "\n\n", content)
    return jtrim(content)


#==============================================================================
# POST-PROCESSING MARKDOWN (regole sed tradotte in un motore Python)
#==============================================================================

import base64

class Rule:
    __slots__ = ("a1","a2","neg","cmd","pattern","repl","flags","text","block","state","remaining")
    def __init__(self, a1=None, a2=None, neg=False, cmd="", pattern="", repl="", flags="", text="", block=None):
        self.a1=a1; self.a2=a2; self.neg=neg; self.cmd=cmd
        self.pattern=pattern; self.repl=repl; self.flags=flags
        self.text=text; self.block=block
        self.state=0; self.remaining=0

def bre_to_py(p):
    p=p.replace("[[:space:]]", "[ \\t\\n\\r\\f\\v]")
    out=[]; i=0; n=len(p)
    while i<n:
        c=p[i]
        if c=="\\" and i+1<n:
            d=p[i+1]
            if d in "()": out.append(d)
            elif d in "{}": out.append(d)
            elif d in "+?|": out.append(d)
            elif d=="n": out.append("\n")
            elif d=="t": out.append("\t")
            elif d in "<>": out.append(r"\b")
            elif d.isdigit(): out.append("\\"+d)
            elif d=="/": out.append("/")
            else: out.append("\\"+d)
            i+=2
        elif c in "(){}|+?":
            out.append("\\"+c); i+=1
        elif c=="[":
            j=i+1
            if j<n and p[j]=="^": j+=1
            if j<n and p[j]=="]": j+=1
            while j<n and p[j]!="]":
                if p[j]=="\\": j+=1
                j+=1
            out.append(p[i:j+1]); i=j+1
        else:
            out.append(c); i+=1
    return "".join(out)

def make_repl(repl):
    parts=[]; i=0; n=len(repl)
    while i<n:
        c=repl[i]
        if c=="\\" and i+1<n:
            d=repl[i+1]
            if d.isdigit(): parts.append(("g",int(d)))
            elif d=="n": parts.append(("l","\n"))
            elif d=="t": parts.append(("l","\t"))
            elif d=="&": parts.append(("l","&"))
            elif d=="\\": parts.append(("l","\\"))
            elif d=="/": parts.append(("l","/"))
            else: parts.append(("l",d))
            i+=2
        elif c=="&": parts.append(("g",0)); i+=1
        else: parts.append(("l",c)); i+=1
    def f(m):
        out=[]
        for t,v in parts:
            if t=="l": out.append(v)
            else:
                g=m.group(v)
                out.append(g if g is not None else "")
        return "".join(out)
    return f

def _expand_text(t):
    out=[]; i=0; n=len(t)
    while i<n:
        c=t[i]
        if c=="\\" and i+1<n:
            d=t[i+1]
            if d=="n": out.append("\n")
            elif d=="t": out.append("\t")
            elif d=="\\": out.append("\\")
            else: out.append(d)
            i+=2
        else:
            out.append(c); i+=1
    return "".join(out)

def parse_program(prog):
    n=len(prog)
    def skip(pos):
        while pos<n and prog[pos] in " \t;\n": pos+=1
        return pos
    def read_delim(pos, d):
        buf=[]
        while pos<n:
            c=prog[pos]
            if c=="\\":
                buf.append(c)
                if pos+1<n:
                    buf.append(prog[pos+1]); pos+=2
                else:
                    pos+=1
                continue
            if c==d: return "".join(buf), pos+1
            buf.append(c); pos+=1
        return "".join(buf), pos
    def parse_list(pos, stop):
        rules=[]
        while True:
            pos=skip(pos)
            if pos>=n: break
            if prog[pos]=="}":
                pos+=1; break
            if prog[pos]=="#":
                while pos<n and prog[pos]!="\n": pos+=1
                continue
            a1=a2=None; neg=False
            if prog[pos]=="/":
                pat,pos=read_delim(pos+1,"/"); a1=("re",pat)
                if pos<n and prog[pos]==",":
                    pos+=1
                    if pos<n and prog[pos]=="+":
                        pos+=1; j=pos
                        while j<n and prog[j].isdigit(): j+=1
                        a2=("+", int(prog[pos:j] or 0)); pos=j
                    elif pos<n and prog[pos]=="/":
                        p2,pos=read_delim(pos+1,"/"); a2=("re",p2)
            if pos<n and prog[pos]=="!": neg=True; pos+=1
            if pos>=n: break
            cmd=prog[pos]; pos+=1
            if cmd=="s":
                d=prog[pos]; pos+=1
                pat,pos=read_delim(pos,d)
                rep,pos=read_delim(pos,d)
                flags=""
                while pos<n and prog[pos] not in ";\n}":
                    flags+=prog[pos]; pos+=1
                rules.append(Rule(a1,a2,neg,"s",pattern=pat,repl=rep,flags=flags))
            elif cmd in "dDpPnN":
                rules.append(Rule(a1,a2,neg,cmd))
            elif cmd in "ac":
                if pos<n and prog[pos]=="\\":
                    pos+=1
                    if pos<n and prog[pos]=="\\" and (pos+1>=n or prog[pos+1]=="\n"):
                        pos+=1
                        if pos<n and prog[pos]=="\n": pos+=1
                        text=""
                    else:
                        if pos<n and prog[pos]=="\n": pos+=1
                        j=pos
                        while j<n and prog[j]!="\n": j+=1
                        text=prog[pos:j]; pos=j
                else:
                    j=pos
                    while j<n and prog[j]!="\n": j+=1
                    text=prog[pos:j]; pos=j
                rules.append(Rule(a1,a2,neg,cmd,text=_expand_text(text)))
            elif cmd=="{":
                block,pos=parse_list(pos, True)
                rules.append(Rule(a1,a2,neg,"{",block=block))
            else:
                raise ValueError("comando sed non supportato: %r" % cmd)
        return rules, pos
    return parse_list(0, False)[0]

def _match_re(pat, text):
    return re.search(bre_to_py(pat), text) is not None

def _select(rule, ps):
    if rule.a1 is None:
        ok=True
    elif rule.a2 is None:
        ok=_match_re(rule.a1[1], ps)
    elif rule.state==0:
        if not _match_re(rule.a1[1], ps):
            return False
        rule.state=1
        if rule.a2[0]=="+": rule.remaining=rule.a2[1]
        ok=True
    else:
        ok=True
        if rule.a2[0]=="+":
            if rule.remaining>0:
                rule.remaining-=1
                if rule.remaining==0: rule.state=0
            else:
                rule.state=0
        else:
            if _match_re(rule.a2[1], ps): rule.state=0
    return ok != rule.neg

class _State:
    __slots__=("lines","idx","out","appended","deleted","eof")
    def __init__(self, lines): self.lines=lines; self.idx=0; self.out=[]; self.appended=[]; self.deleted=False; self.eof=False

def _exec(rules, ps, st):
    for rule in rules:
        if not _select(rule, ps): continue
        c=rule.cmd
        if c=="d": st.deleted=True; return ps
        if c=="s":
            py=bre_to_py(rule.pattern)
            cnt=0 if "g" in rule.flags else 1
            ps=re.sub(py, make_repl(rule.repl), ps, count=cnt)
        elif c=="a": st.appended.append(rule.text)
        elif c=="c": ps=rule.text
        elif c=="n":
            st.out.append(ps)
            if st.idx>=len(st.lines): st.eof=True; return ps
            ps=st.lines[st.idx]; st.idx+=1
        elif c=="N":
            if st.idx>=len(st.lines): st.eof=True; return ps
            ps=ps+"\n"+st.lines[st.idx]; st.idx+=1
        elif c=="{":
            ps=_exec(rule.block, ps, st)
            if st.deleted: return ps
    return ps

def apply_sed(program, text):
    rules=parse_program(program)
    if text=="": lines=[]
    else:
        lines=text.split("\n")
        if lines and lines[-1]=="": lines.pop()
    st=_State(lines)
    while st.idx<len(st.lines):
        ps=st.lines[st.idx]; st.idx+=1
        st.deleted=False; st.appended=[]
        ps=_exec(rules, ps, st)
        if st.eof:
            st.out.append(ps); st.out.extend(st.appended); break
        if not st.deleted:
            st.out.append(ps); st.out.extend(st.appended)
    return "\n".join(st.out)+"\n" if st.out else ""


# Regole di post-processing estratte da latex2markdown.sh (una per lingua),
# incorporate come base64 per non dover dipendere da sed a runtime.
_SED_PROGRAMS = {
    "it": "cy9cXGNsaW5le1tefV0qfS8vZwovT2xkIEJlbGwgU2Nob29sIFN5c3RlbS9jKipPbGQgQmVsbCBTY2hvb2wgU3lzdGVtIC0gT0JTUyAtIEZhbnRhc3kgQWR2ZW50dXJlIEdhbWUqKgpzL0QgfCBEL0RcJkQvZwpzLyhwYWdcLiApLy9nCnMvXFxjbWlkcnVsZShscikvL2cKcy8lYm94IG5hcnJhdG9yZS8vZwovfCBcKlwqQ01cKlwqIHwgXCpcKlBNXCpcKiB8IFwqXCpDTVwqXCogfCBcKlwqUE1cKlwqIHwgXCpcKkNNXCpcKiB8IFwqXCpQTVwqXCogfC9hfC0tLXwtLS18LS0tfC0tLXwtLS18LS0tfAovfCBcKlwqZFxcJVwqXCogfCBcKlwqTWV0ZW9cKlwqIHwgXCpcKkNsaW1hIEZyZWRkb1wqXCogfCBcKlwqQ2xpbWEgVGVtcGVyYXRvIHtcKlwqXCp9IHwgXCpcKkRlc2VydG9cKlwqIHwvYXwtLS18LS0tfC0tLXwtLS18LS0tfApzL3wgXCpcKk1pbmF0b3JlXCpcKiB8IFwqXCpNYXRlcmlhbGUgZGEgU2NhdmFyZSAoMSBtaW51dG8pXCpcKiB8ICB8IHwvfCAqKk1pbmF0b3JlKiogfCAqKk1hdGVyaWFsZSBkYSBTY2F2YXJlICgxIG1pbnV0bykqKiB8ICB8LwovfCBMaXZlbGxvIFBHIHwgTWluaW1hIHwgUGVyaWNvbG9zYSB8IE1vcnRhbGUgfC9hfC0tLXwtLS18LS0tfC0tLXwKcy97MVxcdGV4dHdpZHRofXttbGxsbWN9Ly9nCi97MVxcdGV4dHdpZHRofXskLywvXltbOnNwYWNlOl1dKj57fXBbWzpzcGFjZTpdXSokL2QKL3wgXCpcKlRpcG8gZGkgbW92aW1lbnRvXCpcKiB8IFwqXCpNb3ZpbWVudG9cKlwqIHwgIHwgfC97TjtzL3wgXCpcKlRpcG8gZGkgbW92aW1lbnRvXCpcKiB8IFwqXCpNb3ZpbWVudG9cKlwqIHwgIHwgfFxufCAtLS0gfCAtLS0gfCAtLS0gfC98ICoqVGlwbyBkaSBtb3ZpbWVudG8qKiB8ICoqTW92aW1lbnRvKiogfCAgfCB8XG58IC0tLSB8IC0tLSB8IC0tLSB8LS0tfC87fQovfCBcKlwqWmFtcGUgQ3JlYXR1cmFcKlwqIHwgXCpcKkNkQ1wqXCogfC9hfC0tLXwtLS18Ci98IFwqXCpMaXZlbGxvXCpcKiB8IFwqXCpQWFwqXCogfCBcKlwqTGl2ZWxsb1wqXCogfCBcKlwqUFhcKlwqIHwvYXwtLS18LS0tfC0tLXwtLS18Ci97QHt9bGxAICUgQHt9IHJlbW92ZXMgZXh0cmEgcGFkZGluZy9kCi98IFwqXCpMaXZlbGxvXCpcKiB8IFwqXCpSaWNjaGV6emEgKG1vKVwqXCogfCBcKlwqTGl2ZWxsb1wqXCogfCBcKlwqUmljY2hlenphIChtbylcKlwqIHwvYXwtLS18LS0tfC0tLXwtLS18Ci9eey4qdGV4dHdpZHRoLio+L2QKL3wgXCpcKlRlc29yaSBkYSB0YW5hIG8gbmFzY29uZGlnbGkgZGkgY3JlYXR1cmVcKlwqIHwgIHwgIHwgIHwgIHwgIHwgIHwgfC97TjtzL3wgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwvfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfC0tLXwvO30KL3wgXCpcKlRlc29yaSBJbmRpdmlkdWFsaSwgcGljY29sZSB0YW5lLCB6YWluaSBlIGJvcnNlXCpcKiB8ICB8ICB8ICB8ICB8ICB8ICB8IHwve047cy98IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8L3wgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwtLS18Lzt9Ci98IFwqXCpWYWxcLiB0aXJhdG9cKlwqIHwgXCpcKkNhcmF0dFwuXCpcKiB8IFwqXCpWYWxcLiB0aXJhdG9cKlwqIHwgXCpcKkNhcmF0dFwuXCpcKiB8L2F8LS0tfC0tLXwtLS18LS0tfAovXltbOnNwYWNlOl1dKj57fXAkLywvXltbOnNwYWNlOl1dKj57fXAkL3svXltbOnNwYWNlOl1dKj57fXAkL2Q7L15bWzpzcGFjZTpdXSo+e1xyYWdnZWRyaWdodH1YJC9kO30Kcy98IFwqXCo0ZDZcKlwqIHwgXCpcKkdlbW1lXCpcKiB8IFwqXCo0ZDZcKlwqIHwgXCpcKkdlbW1lXCpcKiB8XG58IDQgfCBRdWFyem8gfCAxNiB8IFRvcGF6aW8gfC98IFwqXCo0ZDZcKlwqIHwgXCpcKkdlbW1lXCpcKiB8IFwqXCo0ZDZcKlwqIHwgXCpcKkdlbW1lXCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfFxufCA0IHwgUXVhcnpvIHwgMTYgfCBUb3BhemlvIHwvCi98IFwqXCo0ZDZcKlwqIHwgXCpcKkJvbnVzIG1hZ2ljb1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKkNhcGFjaXTDoCBTcGVjaWFsZSBBcm1hdHVyZVwvU2N1ZGkgVGlwbyAxXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqQW11bGV0aSwgQ29sbGFuZSBlIEdpb2llbGxpIFRpcG8gMVwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKkFtdWxldGksIENvbGxhbmUgZSBHaW9pZWxsaSBUaXBvIDJcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpDaW50dXJlLCBFbG1pLCBTdGl2YWxpIGUgR3VhbnRpXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqQmFjY2hldHRhXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCozZDZcKlwqIHwgXCpcKkJhc3RvbmVcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpWZXJnYVwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKlBvemlvbmUgVGlwbyAxXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqUG96aW9uZSBUaXBvIDJcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpQb3ppb25lIFRpcG8gM1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKkFuZWxsaSBUaXBvIDFcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpBbmVsbGkgVGlwbyAyXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqQ2FwcGVsbGksIE1hbnRlbGxpLCBPY2NoaWFsaSwgVHVuaWNoZVwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqM2Q2XCpcKiB8IFwqXCpSYXJpdMOgIFBlcmdhbWVuYVwqXCogfCBcKlwqUGFnaW5lIGRlbGxhIFBlcmdhbWVuYVwqXCogfC9hXHwtLS18LS0tfC0tLXwKL3wgXCpcKjNkNlwqXCogfCBcKlwqTGl2ZWxsbyBJbmNhbnRlc2ltb1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqM2Q2XCpcKiB8IFwqXCpNYW51YWxpXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCozZDZcKlwqIHwgXCpcKlRvbWlcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpPZ2dldHRpIG1hZ2ljaSB2YXJpIDFcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpPZ2dldHRpIG1hZ2ljaSB2YXJpIDJcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpPZ2dldHRpIG1hZ2ljaSB2YXJpIDNcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpPZ2dldHRpIG1hZ2ljaSB2YXJpIDRcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpPZ2dldHRvIE1hZ2ljb1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqZDEwMFwqXCogfCBcKlwqQ29udGllbmVcKlwqIHwvYVx8LS0tfC0tLXwKL3wgZFxcJSB8IE5lbWljbyBwcmVzY2VsdG8gfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKlRhbGVudG9cKlwqIHwgXCpcKjFkMTAwXCpcKiB8IFwqXCpUYWxlbnRvXCpcKiB8L2FcfC0tLXwtLS18LS0tfC0tLXwKL3wgXCpcKmQxMFwqXCogfCBcKlwqVGlwbyBkaSBEYW5ub1wqXCogfCBcKlwqR2VtbWFcKlwqIHwvYVx8LS0tfC0tLXwtLS18Ci98IFwqXCpkMTAwXCpcKiB8IFwqXCpDb250ZW51dGlcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKkRpc3RhbnphIGRhbGwnb3JpZ2luZVwqXCogfCBcKlwqRGFubm9cKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKmQxMDBcKlwqIHwgXCpcKkVmZmV0dG9cKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjNkNlwqXCogfCBcKlwqRWZmZXR0b1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqM2Q2XCpcKiB8IFwqXCpTZmVyYSBkaVwuXC5cLlwqXCogfCBcKlwqSW5jYW50ZXNpbW9cKlwqIHwvYVx8LS0tfC0tLXwtLS18Ci98IFwqXCpGYWNjaWFcKlwqIHwgXCpcKkNvc3RvXCpcKiB8IFwqXCpFZmZldHRvXCpcKiB8L2FcfC0tLXwtLS18LS0tfAovfCAzZDYgfCBHb2xlbSB8IFRlbXBvIHwgQ29zdG8gfC9hXHwtLS18LS0tfC0tLXwtLS18Ci98IFwqXCpcXCVcKlwqIHwgXCpcKk1hbGVkaXppb25lXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCpcXCVcKlwqIHwgXCpcKlNpdHVhemlvbmVcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKlxcJVwqXCogfCBcKlwqSW5jb252ZW5pZW50ZVwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqR1NcKlwqIHwgXCpcKlBYXCpcKiB8IFwqXCpHU1wqXCogfCBcKlwqUFhcKlwqIHwgXCpcKkdTXCpcKiB8IFwqXCpQWFwqXCogfC9hXHwtLS18LS0tfC0tLXwtLS18LS0tfC0tLXwKL3wgXFwjIHwgMWQ4IHwgMWQ4IHwgMWQ4IHwvYVx8LS0tfC0tLXwtLS18LS0tfAovfCBcKlwqZDEwXCpcKiB8IFwqXCpDb21wb3J0YW1lbnRvXCpcKiB8L2FcfC0tLXwtLS18Ci9cXHNldGxlbmd0aFxcaXRlbXNlcHswZW19L2QKL1xcbWFrZWJveFxbMlwuNWNtXF1cW2xcXS9kCi98IFwqXCoxZDEwMFwqXCogfCBcKlwqQ2FwYWNpdMOgIFNwZWNpYWxlIEFybWF0dXJlXC9TY3VkaSBUaXBvIDJcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjRkNlwqXCogfCBcKlwqR2VtbWVcKlwqIHwgXCpcKjRkNlwqXCogfCBcKlwqR2VtbWVcKlwqIHwvYVx8LS0tfC0tLXwtLS18LS0tfAovfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfC97bjsvXltbOnNwYWNlOl1dKiQvZDt9Ci9cXGNsaW5lLywrMWQKcy98IDEgfCBQZXIgMSBnaW9ybm8gbm9uIHNlaSBwacO5IGluIGdyYWRvIGRpIGNhbmFsaXp6YXJlIGVuZXJnaWUgbWFnaWNoZVwuIE5vbiBwdW9pIGxhbmNpYXJlIGluY2FudGVzaW1pIHNlIG5vbiBmYWNlbmRvIHVuIHN1Y2Nlc3NvIG1hZ2ljbyBjcml0aWNvIG5lbGxhIFByb3ZhIGRpIE1hZ2lhIHwvfDNkNnxFZmZldHRvfFxufC0tLXwtLS18XG58IDEgfCBQZXIgMSBnaW9ybm8gbm9uIHNlaSBwacO5IGluIGdyYWRvIGRpIGNhbmFsaXp6YXJlIGVuZXJnaWUgbWFnaWNoZS4gTm9uIHB1b2kgbGFuY2lhcmUgaW5jYW50ZXNpbWkgc2Ugbm9uIGZhY2VuZG8gdW4gc3VjY2Vzc28gbWFnaWNvIGNyaXRpY28gbmVsbGEgUHJvdmEgZGkgTWFnaWEgfC8Kcy8jIyMgQ2FwcGVsbGksIE1hbnRlbGxpLCBPY2NoaWFsaSwgVHVuaWNoZVxcaHlwZXJ0YXJnZXR7T2NjaGlhbGl9e09jY2hpYWxpfVxcaHlwZXJ0YXJnZXR7Q2FwcGVsbGl9e0NhcHBlbGxpfS8jIyMgQ2FwcGVsbGksIE1hbnRlbGxpLCBPY2NoaWFsaSwgVHVuaWNoZS8Kcy9cXGh5cGVydGFyZ2V0e29nZ2V0dGltYWxlZGV0dGlpZH17XCpcKmlkZW50aWZpY2F0aVwqXCp9L1wqXCppZGVudGlmaWNhdGlcKlwqLwpzL1xcaHlwZXJ0YXJnZXR7dmlzaW9uZWNyZXB1c2NvbGFyZX17dmlzaW9uZSBjcmVwdXNjb2xhcmV9L3Zpc2lvbmUgY3JlcHVzY29sYXJlLwpzL1xcaHlwZXJ0YXJnZXR7W159XSp9e1woW159XSpcKX0vXDEvZwovezBcLjUwXFx0ZXh0d2lkdGh9L2QKL3tscHswXC4wNTVcXHRleHR3aWR0aH1wezBcLjA2XFx0ZXh0d2lkdGh9cHswXC4wN1xcdGV4dHdpZHRoL2QKL1xcYmVnaW57YWRqdXN0Ym94fXttYXggd2lkdGg9MFwuNVxcdGV4dHdpZHRofS9kCi98IHs+e1xyYWdnZWRyaWdodH1wezBcLjE1XFx0ZXh0d2lkdGh9fD57XHJhZ2dlZHJpZ2h0fXB7MFwuMVxcdGV4dHdpZHRofT57XHJhZ2dlZHJpZ2h0fXB7MFwuMTVcXHRleHR3aWR0aH18PntccmFnZ2VkcmlnaHR9cHswXC4xXFx0ZXh0d2lkdGggfC9kCi98IFwqXCpDb3N0b1wqXCogfCBcKlwqT2dnZXR0b1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqXFwjXCpcKiB8IFwqXCpFZmZldHRvXCpcKiB8L2FcfC0tLXwtLS18Ci98IEFtYmllbnRlOi8sL3wgT3JnYW5penphemlvbmU6L3tzL3wgXCguKlwpIHwvXDEvZzsgL3wgLS0tIHwvZDsgL14tLS0kL2Q7fSA7IC9eQW1iaWVudGU6L2FcXApzLyBcXGVtcGggLyAvZwovXCpcKkNhdGVnb3JpYSBUZXNvcm9cKlwqOi97TjtzL1woXCpcKkNhdGVnb3JpYSBUZXNvcm9cKlwqOi4qXClcblwoXCpcKkRlc2NyaXppb25lXCpcKlwpL1wxXG5cblwyLzt9CnMvXFxyZXNpemVib3h7MFwuNVxcbGluZXdpZHRoKzFcLjhjbXshfXsvL2cKL1xcZW5ke2VudW1lcmF0ZX0vZAovXFxiZWdpbntlbnVtZXJhdGV9XFtsZWZ0bWFyZ2luPVwqXF0vZApzL1xcZW1waCwgYWx0cmUgZW50aXTDoC9lc3NlcmksIGFsdHJlIGVudGl0w6AvZwpzL2FzcGV0dGF0aXZlIGRpIHF1ZXN0aSBcXGVtcGgvYXNwZXR0YXRpdmUgZGkgcXVlc3RpIGVzc2VyaS9nCi98IEFtYmllbnRlOi8sL3wgT3JnYW5penphemlvbmU6L3sKICAgICMgUmltdW92aSBsZSBwaXBlIGUgY29udmVydGkgaW4gdGVzdG8gbm9ybWFsZQogICAgcy9efFtbOnNwYWNlOl1dKlwoW158XSpcKVtbOnNwYWNlOl1dKnwkL1wxLwogICAgIyBSaW11b3ZpIGxlIGxpbmVlIHNlcGFyYXRyaWNpCiAgICAvXltbOnNwYWNlOl1dKi0tLVtbOnNwYWNlOl1dKiQvZAogICAgIyBBZ2dpdW5naSB1bmEgbGluZWEgdnVvdGEgZG9wbyBvZ25pIGVsZW1lbnRvIGNvbnZlcnRpdG8KICAgIC9eQW1iaWVudGU6L2FcXAogICAgL15Pcmdhbml6emF6aW9uZTovYVxcCn0Kcy98IDggfCAxIHwgMiB8L3xUaXJvfGRpfERhZG98XG58LS0tfC0tLXwtLS18XG58IDggfCAxIHwgMiB8LwpzL3wgNyB8IHwgMyB8L3wgNyB8ICoqWCoqIHwgMyB8LwpzL3wgNiB8IDUgfCA0IHwvfCA2IHwgNSB8IDQgfC8KL3wgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8L3tOO3MvfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHxcbnwgMyB8IFplcGggfCAxMSB8IE1lciB8L3wgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfFxufCAzIHwgWmVwaCB8IDExIHwgTWVyIHwvO30KL3wgXCpcKjJkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfCBcKlwqMmQ2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8L3tOO3MvfCBcKlwqMmQ2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCoyZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHxcbnwgMiB8IC0gKHNhbHRhKSB8IDggfCByZW4gfC98IFwqXCoyZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjJkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfFxufC0tLXwtLS18LS0tfC0tLXxcbnwgMiB8IC0gKHNhbHRhKSB8IDggfCByZW4gfC87fQovfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfC97TjtzL3wgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHxcbnwgMyB8IGdyaW0gfCA5IHwgZGFuIHwgMTUgfCByZXRoIHwvfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfFxufC0tLXwtLS18LS0tfC0tLXwtLS18LS0tfFxufCAzIHwgZ3JpbSB8IDkgfCBkYW4gfCAxNSB8IHJldGggfC87fQovfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfC97TjtzL3wgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHxcbnwgMyB8IFphcmEgfCA5IHwgR3dlbiB8IDE1IHwgT3JhIHwvfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfFxufC0tLXwtLS18LS0tfC0tLXwtLS18LS0tfFxufCAzIHwgWmFyYSB8IDkgfCBHd2VuIHwgMTUgfCBPcmEgfC87fQovfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfC97TjtzL3wgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHxcbnwgMyB8IG5ldGggfCA5IHwgYW5hIHwgMTUgfCByaWVsIHwvfCBcKlwqM2Q2XCpcKiB8IFwqXCpTaWxsYWJhXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlNpbGxhYmFcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU2lsbGFiYVwqXCogfFxufC0tLXwtLS18LS0tfC0tLXwtLS18LS0tfFxufCAzIHwgbmV0aCB8IDkgfCBhbmEgfCAxNSB8IHJpZWwgfC87fQovfCBcKlwqMmQxMFwqXCogfCBcKlwqUHJlZmlzc29cKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlByZWZpc3NvXCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpQcmVmaXNzb1wqXCogfC97TjtzL3wgXCpcKjJkMTBcKlwqIHwgXCpcKlByZWZpc3NvXCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpQcmVmaXNzb1wqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqUHJlZmlzc29cKlwqIHxcbnwgMiB8IEZvbmRhIHwgOSB8IEZvcnRlIHwgMTYgfCBUZXJyYSB8L3wgXCpcKjJkMTBcKlwqIHwgXCpcKlByZWZpc3NvXCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpQcmVmaXNzb1wqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqUHJlZmlzc29cKlwqIHxcbnwtLS18LS0tfC0tLXwtLS18LS0tfC0tLXxcbnwgMiB8IEZvbmRhIHwgOSB8IEZvcnRlIHwgMTYgfCBUZXJyYSB8Lzt9Ci98IFwqXCoyZDEwXCpcKiB8IFwqXCpTdWZmaXNzb1wqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqU3VmZmlzc29cKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlN1ZmZpc3NvXCpcKiB8L3tOO3MvfCBcKlwqMmQxMFwqXCogfCBcKlwqU3VmZmlzc29cKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlN1ZmZpc3NvXCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpTdWZmaXNzb1wqXCogfFxufCAyIHwgYWJpc3NvIHwgOSB8IGxhbmRlIHwgMTYgfCByb2NjYSB8L3wgXCpcKjJkMTBcKlwqIHwgXCpcKlN1ZmZpc3NvXCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpTdWZmaXNzb1wqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqU3VmZmlzc29cKlwqIHxcbnwtLS18LS0tfC0tLXwtLS18LS0tfC0tLXxcbnwgMiB8IGFiaXNzbyB8IDkgfCBsYW5kZSB8IDE2IHwgcm9jY2EgfC87fQovfCBcKlwqMmQxMlwqXCogfCBcKlwqSW5pemlhbGVcKlwqIHwgXCpcKjJkMTJcKlwqIHwgXCpcKkZpbmFsZVwqXCogfC97TjtzL3wgXCpcKjJkMTJcKlwqIHwgXCpcKkluaXppYWxlXCpcKiB8IFwqXCoyZDEyXCpcKiB8IFwqXCpGaW5hbGVcKlwqIHxcbnwgMiB8IEFlbCB8IDIgfCBhZGlyIHwvfCBcKlwqMmQxMlwqXCogfCBcKlwqSW5pemlhbGVcKlwqIHwgXCpcKjJkMTJcKlwqIHwgXCpcKkZpbmFsZVwqXCogfFxufC0tLXwtLS18LS0tfC0tLXxcbnwgMiB8IEFlbCB8IDIgfCBhZGlyIHwvO30KL3wgXCpcKjJkMTJcKlwqIHwgXCpcKkluaXppYWxlXCpcKiB8IFwqXCoyZDEyXCpcKiB8IFwqXCpGaW5hbGVcKlwqIHwve047cy98IFwqXCoyZDEyXCpcKiB8IFwqXCpJbml6aWFsZVwqXCogfCBcKlwqMmQxMlwqXCogfCBcKlwqRmluYWxlXCpcKiB8XG58IDIgfCBCYWwgfCAyIHwgZGFuIHwvfCBcKlwqMmQxMlwqXCogfCBcKlwqSW5pemlhbGVcKlwqIHwgXCpcKjJkMTJcKlwqIHwgXCpcKkZpbmFsZVwqXCogfFxufC0tLXwtLS18LS0tfC0tLXxcbnwgMiB8IEJhbCB8IDIgfCBkYW4gfC87fQovfSAlY2hpdXNpIHNtYWxsL2QKcy9cKlwqXFxoeXBlcmxpbmt7XChbXn1dKlwpXCpcKn0vXDEvZwpzL3tcKlwqT2xkIEJlbGwgU2Nob29sIFN5c3RlbVwqXCp9ICAge1wqXCooXFxcdGV4dGJme09CU1NcKlwqfSkgICB7IHtGYW50YXN5IEFkdmVudHVyZSBHYW1lL1wqXCpPbGQgQmVsbCBTY2hvb2wgU3lzdGVtXCpcKiAgXCpcKk9CU1NcKlwqICBGYW50YXN5IEFkdmVudHVyZSBHYW1lL2cKcy9cXHRleHRiZntMaXZlbGxvIGluY1wuIDErXCpcKn0vTGl2ZWxsbyBpbmMuIDErKiovZwpzL1xcdGV4dGJme3BhcnRlY2lwYXRpdmFcKlwqL3BhcnRlY2lwYXRpdmEqKi9nCnMjfCB7XFx0ZXh0d2lkdGh9e3w+e1xccmFnZ2VkcmlnaHR9bHxjfGN8Y3xjfH0gfCN8ICoqUHJvZmVzc2lvbmUqKiB8ICoqMSBwdW50byoqIHwgKioyIHB1bnRpKiogfCAqKjIgcHVudGkqKiB8ICoqMyBwdW50aSoqIHwjCi98IFwqXCpQcm9mZXNzaW9uZVwqXCogfCBcKlwqMSBwdW50b1wqXCogfCBcKlwqMiBwdW50aVwqXCogfCBcKlwqMiBwdW50aVwqXCogfCBcKlwqMyBwdW50aVwqXCogfC97bjtzL3wgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwvfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfC87fQovfCBcKlwqVmFudGFnZ2lvIFwvIFN2YW50YWdnaW9cKlwqIHwgXCpcKlByb3ZlXCpcKiB8IHwve247cy98IC0tLSB8IC0tLSB8L3wgLS0tIHwgLS0tIHwtLS18Lzt9Ci98IEEgfCBHIHwgRCB8L3tuO247cy98IEIgfCB8IEUgfC98IEIgfCAqKlgqKnwgRSB8Lzt9CnMvXFxvZ2dldHRvbWFnaWNve1woW159XSpcKX0vIyMjIFwxL2cKcy9cXG1vc3Ryb3tcKFtefV0qXCl9LyMjIyBcMS9nCi8lYm94IG5hcnJhdG9yZS9kCi9cXGVuZHtlbnVtZXJhdGV9L2QKL1xcYmVnaW57ZW51bWVyYXRlfVxbbGVmdG1hcmdpbj1cKlxdL2QKcy9UdXR0byBjacOyIGNoZSBub24gdmllbmUgZG9uYXRvIHZhIHBlcmR1dG8uIChEb21pbmlxdWUgTGFwaWVycmUpLz4gVHV0dG8gY2nDsiBjaGUgbm9uIHZpZW5lIGRvbmF0byB2YSBwZXJkdXRvLiAoRG9taW5pcXVlIExhcGllcnJlKS9nCnMvRScgdW4gZGlyaXR0byBuYXR1cmFsZSBzYXppYXJzaSBsJ2FuaW1hIGNvbiBsYSB2ZW5kZXR0YVwuIChBdHRpbGEpLz4gRScgdW4gZGlyaXR0byBuYXR1cmFsZSBzYXppYXJzaSBsJ2FuaW1hIGNvbiBsYSB2ZW5kZXR0YS4gKEF0dGlsYSkvCnMvRXN0IFN1bGFydXMgT3RoIE1pdGhhcy8+IEVzdCBTdWxhcnVzIE90aCBNaXRoYXMvCnMvXFxoeXBlcnRhcmdldHt2aXNpb25lY3JlcHVzY29sYXJlfXt2aXNpb25lIGNyZXB1c2NvbGFyZX0vdmlzaW9uZSBjcmVwdXNjb2xhcmUvCg==",
    "en": "cy9cXGNsaW5le1tefV0qfS8vZwovT2xkIEJlbGwgU2Nob29sIFN5c3RlbS9jKipPbGQgQmVsbCBTY2hvb2wgU3lzdGVtIC0gT0JTUyAtIEZhbnRhc3kgQWR2ZW50dXJlIEdhbWUqKgpzL0QgfCBEL0RcJkQvZwpzLyhwYWdcLiApLy9nCnMvXFxjbWlkcnVsZShscikvL2cKcy8lYm94IG5hcnJhdG9yZS8vZwpzLydcXCpcXCovJyBcXCpcXCovZwpzL1xcaHNraXAgMFwuNWNtLy9nCi98IFwqXCpDTVwqXCogfCBcKlwqUE1cKlwqIHwgXCpcKkNNXCpcKiB8IFwqXCpQTVwqXCogfCBcKlwqQ01cKlwqIHwgXCpcKlBNXCpcKiB8L2F8LS0tfC0tLXwtLS18LS0tfC0tLXwtLS18CnMvXFx0ZXh0YmYvL2cKcy97UHJvZmVzc2lvblwqXCp9L1Byb2Zlc3Npb25cKlwqL2cKcy97XFx0ZXh0d2lkdGh9e0B7fVhAe31YQHt9WEB7fVhAe31YQC8vZwovfCBcKlwqZFxcJVwqXCogfCBcKlwqV2VhdGhlclwqXCogfCBcKlwqQ29sZCBDbGltYXRlXCpcKiB8IFwqXCpUZW1wZXJhdGUgQ2xpbWF0ZSB7XCpcKlwqfSB8IFwqXCpEZXNlcnRcKlwqIHwvYXwtLS18LS0tfC0tLXwtLS18LS0tfApzL3wgXCpcKk1pbmVyXCpcKiB8IFwqXCpNYXRlcmlhbCB0byBEaWcgKDEgbWludXRlKVwqXCogfCAgfCB8L3wgKipNaW5lcioqIHwgKipNYXRlcmlhbCB0byBEaWcgKDEgbWludXRlKSoqIHwgIHwvCi98IENoYXJhY3RlciBMZXZlbCB8IE1pbmltYWwgfCBEYW5nZXJvdXMgfCBEZWFkbHkgfC9hfC0tLXwtLS18LS0tfC0tLXwKL3sxXFx0ZXh0d2lkdGh9eyQvLC9eW1s6c3BhY2U6XV0qPnt9cFtbOnNwYWNlOl1dKiQvZAovXltbOnNwYWNlOl1dKj57fXAkL2Q7IC9eW1s6c3BhY2U6XV0qPntccmFnZ2VkcmlnaHR9WCQvZAovfCBcKlwqTW92ZW1lbnQgdHlwZVwqXCogfCBcKlwqTW92ZW1lbnRcKlwqIHwgIHwgfC97TjtzL3wgLS0tIHwgLS0tIHwgLS0tIHwvfCAtLS0gfCAtLS0gfCAtLS0gfC0tLXwvO30KL3wgXCpcKkNyZWF0dXJlIExlZ3NcKlwqIHwgXCpcKkNkQ1wqXCogfC9hfC0tLXwtLS18Ci98IFwqXCpMZXZlbFwqXCogfCBcKlwqWFBcKlwqIHwgXCpcKkxldmVsXCpcKiB8IFwqXCpYUFwqXCogfC9hfC0tLXwtLS18LS0tfC0tLXwKL3tAe31sbEAgJSBAe30gcmVtb3ZlcyBleHRyYSBwYWRkaW5nL2QKL3wgXCpcKkxldmVsXCpcKiB8IFwqXCpXZWFsdGggKGdwKVwqXCogfCBcKlwqTGV2ZWxcKlwqIHwgXCpcKldlYWx0aCAoZ3ApXCpcKiB8L2N8IExldmVsIHwgV2VhbHRoIChncCkgfCBMZXZlbCB8IFdlYWx0aCAoZ3ApIHxcbnwtLS18LS0tfC0tLXwtLS18Ci9eey4qdGV4dHdpZHRoLio+L2QKL3wgXCpcKlRyZWFzdXJlcyBmcm9tIGxhaXJzIG9yIGhpZGVvdXRzIG9mIGNyZWF0dXJlc1wqXCogfCAgfCAgfCAgfCAgfCAgfCAgfCB8L3tOO3MvfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfC98IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8LS0tfC87fQovfCBcKlwqSW5kaXZpZHVhbCBUcmVhc3VyZXMsIHNtYWxsIGxhaXJzLCBiYWNrcGFja3MgYW5kIGJhZ3NcKlwqIHwgIHwgIHwgIHwgIHwgIHwgIHwgfC97TjtzL3wgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwgLS0tIHwvfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfC0tLXwvO30KL3wgXCpcKlJvbGwgdmFsdWVcKlwqIHwgXCpcKkFiaWxpdHlcKlwqIHwgXCpcKlJvbGwgdmFsdWVcKlwqIHwgXCpcKkFiaWxpdHlcKlwqIHwvYXwtLS18LS0tfC0tLXwtLS18Ci9eezFcXHRleHR3aWR0aH17bWxsbG1jfSQvZAovXltbOnNwYWNlOl1dKj57XHJhZ2dlZHJpZ2h0fVgkL2QKL3wgXCpcKjRkNlwqXCogfCBcKlwqR2Vtc1wqXCogfCBcKlwqNGQ2XCpcKiB8IFwqXCpHZW1zXCpcKiB8L2FcfC0tLXwtLS18LS0tfC0tLXwKL3wgXCpcKjRkNlwqXCogfCBcKlwqTWFnaWMgYm9udXNcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpTcGVjaWFsIEFiaWxpdHkgQXJtb3JcL1NoaWVsZHMgVHlwZSAxXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqQW11bGV0cywgTmVja2xhY2VzIGFuZCBKZXdlbHJ5IFR5cGUgMVwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKkFtdWxldHMsIE5lY2tsYWNlcyBhbmQgSmV3ZWxyeSBUeXBlIDJcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpCZWx0cywgSGVsbWV0cywgQm9vdHMgYW5kIEdsb3Zlc1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKldhbmRcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjNkNlwqXCogfCBcKlwqU3RhZmZcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpSb2RcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpQb3Rpb24gVHlwZSAxXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqUG90aW9uIFR5cGUgMlwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKlBvdGlvbiBUeXBlIDNcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpSaW5ncyBUeXBlIDFcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpSaW5ncyBUeXBlIDJcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjFkMTAwXCpcKiB8IFwqXCpIYXRzLCBDbG9ha3MsIEdsYXNzZXMsIFJvYmVzXCpcKiB8L2FcfC0tLXwtLS18Ci9cXGh5cGVydGFyZ2V0e0dsYXNzZXN9e0dsYXNzZXN9XFxoeXBlcnRhcmdldHtIYXRzfXtIYXRzfS9kCi98IFwqXCozZDZcKlwqIHwgXCpcKlNjcm9sbCBSYXJpdHlcKlwqIHwgXCpcKlBhZ2VzIG9uIFNjcm9sbFwqXCogfC9hXHwtLS18LS0tfC0tLXwKL3wgXCpcKjNkNlwqXCogfCBcKlwqU3BlbGwgTGV2ZWxcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKjNkNlwqXCogfCBcKlwqTWFudWFsc1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqM2Q2XCpcKiB8IFwqXCpUb21lc1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKk1pc2NlbGxhbmVvdXMgbWFnaWMgaXRlbXMgMVwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKk1pc2NlbGxhbmVvdXMgbWFnaWMgaXRlbXMgMlwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKk1pc2NlbGxhbmVvdXMgbWFnaWMgaXRlbXMgM1wqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKk1pc2NlbGxhbmVvdXMgbWFnaWMgaXRlbXMgNFwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqMWQxMDBcKlwqIHwgXCpcKk1hZ2ljIEl0ZW1cKlwqIHwvYVx8LS0tfC0tLXwKL3wgZFxcJSB8IENob3NlbiBlbmVteSB8L2FcfC0tLXwtLS18Ci98IFwqXCoxZDEwMFwqXCogfCBcKlwqRmVhdFwqXCogfCBcKlwqMWQxMDBcKlwqIHwgXCpcKkZlYXRcKlwqIHwvYVx8LS0tfC0tLXwtLS18LS0tfAovfCBcKlwqZDEwXCpcKiB8IFwqXCpEYW1hZ2UgVHlwZVwqXCogfCBcKlwqR2VtXCpcKiB8L2FcfC0tLXwtLS18LS0tfAovfCBcKlwqZDEwMFwqXCogfCBcKlwqQ29udGVudHNcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKkRpc3RhbmNlIGZyb20gb3JpZ2luXCpcKiB8IFwqXCpEYW1hZ2VcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKmQxMDBcKlwqIHwgXCpcKkVmZmVjdFwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqM2Q2XCpcKiB8IFwqXCpCZWFkIG9mXC5cLlwuXCpcKiB8IFwqXCpTcGVsbFwqXCogfC9hXHwtLS18LS0tfC0tLXwKL3wgXCpcKkZhY2VcKlwqIHwgXCpcKkNvc3RcKlwqIHwgXCpcKkVmZmVjdFwqXCogfC9hXHwtLS18LS0tfC0tLXwKL3wgM2Q2IHwgR29sZW0gfCBUaW1lIHwgQ29zdCB8L2FcfC0tLXwtLS18LS0tfC0tLXwKL3wgXCpcKlxcJVwqXCogfCBcKlwqQ3Vyc2VcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKlxcJVwqXCogfCBcKlwqU2l0dWF0aW9uXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCpcXCVcKlwqIHwgXCpcKkRyYXdiYWNrXCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCpDUlwqXCogfCBcKlwqWFBcKlwqIHwgXCpcKkNSXCpcKiB8IFwqXCpYUFwqXCogfCBcKlwqQ1JcKlwqIHwgXCpcKlhQXCpcKiB8L2FcfC0tLXwtLS18LS0tfC0tLXwtLS18LS0tfAovfCBcKlwqZDEwXCpcKiB8IFwqXCpCZWhhdmlvclwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqM2Q2XCpcKiB8IFwqXCpFZmZlY3RcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXFwjIHwgMWQ4IHwgMWQ4IHwgMWQ4IHwvYVx8LS0tfC0tLXwtLS18LS0tfAovXFxtYWtlYm94XFsyXC41Y21cXVxbbFxdL2QKL1xcc2V0bGVuZ3RoXFxpdGVtc2VwezBlbX0vZAovXFxlbmR7YWRqdXN0Ym94fS9kCi98IHs+e1xyYWdnZWRyaWdodH1wezBcLjE1XFx0ZXh0d2lkdGh9fD57XHJhZ2dlZHJpZ2h0fXB7MFwuMVxcdGV4dHdpZHRofT57XHJhZ2dlZHJpZ2h0fXB7MFwuMTVcXHRleHR3aWR0aH18PntccmFnZ2VkcmlnaHR9cHswXC4xXFx0ZXh0d2lkdGggfC9kCi98IFwqXCoxZDEwMFwqXCogfCBcKlwqU3BlY2lhbCBBYmlsaXR5IEFybW9yXC9TaGllbGRzIFR5cGUgMlwqXCogfC9hXHwtLS18LS0tfAovfCBcKlwqZDEwMFwqXCogfCBcKlwqQ29udGFpbnNcKlwqIHwvYVx8LS0tfC0tLXwKL3wgXCpcKk1QXCpcKiB8IFwqXCpNUFwqXCogfCBcKlwqTVBcKlwqIHwgXCpcKk1QXCpcKiB8IFwqXCpNUFwqXCogfCBcKlwqTVBcKlwqIHwvYVx8LS0tfC0tLXwtLS18LS0tfC0tLXwtLS18Ci98IC0tLSB8IC0tLSB8IC0tLSB8IC0tLSB8L3tuOy9eW1s6c3BhY2U6XV0qJC9kO30KL1xcY2xpbmUvLCsxZApzL3wgMSB8IEZvciAxIGRheSB5b3UgYXJlIG5vIGxvbmdlciBhYmxlIHRvIGNoYW5uZWwgbWFnaWNhbCBlbmVyZ2llc1wuIFlvdSBjYW5ub3QgY2FzdCBzcGVsbHMgdW5sZXNzIG1ha2luZyBhIG1hZ2ljIGNyaXRpY2FsIHN1Y2Nlc3MgaW4gdGhlIE1hZ2ljIENoZWNrIHwvfDNkNnxFZmZlY3R8XG58LS0tfC0tLXxcbnwgMSB8IEZvciAxIGRheSB5b3UgYXJlIG5vIGxvbmdlciBhYmxlIHRvIGNoYW5uZWwgbWFnaWNhbCBlbmVyZ2llcy4gWW91IGNhbm5vdCBjYXN0IHNwZWxscyB1bmxlc3MgbWFraW5nIGEgbWFnaWMgY3JpdGljYWwgc3VjY2VzcyBpbiB0aGUgTWFnaWMgQ2hlY2sgfC8Kcy9cXGh5cGVydGFyZ2V0e2N1cnNlZGl0ZW1zaWR9e1wqXCppZGVudGlmaWVkXCpcKn0vXCpcKmlkZW50aWZpZWRcKlwqLwpzL1xcaHlwZXJ0YXJnZXR7dmlzaW9uZWNyZXB1c2NvbGFyZX17dHdpbGlnaHQgdmlzaW9ufS90d2lsaWdodCB2aXNpb24vCnMvXFxoeXBlcnRhcmdldHtIdW50ZXIncyBsZW5zfXtIdW50ZXIncyBsZW5zfS9IdW50ZXIncyBsZW5zLwovezBcLjUwXFx0ZXh0d2lkdGh9L2QKL3tscHswXC4wNTVcXHRleHR3aWR0aH1wezBcLjA2XFx0ZXh0d2lkdGh9cHswXC4wN1xcdGV4dHdpZHRoL2QKL1xcYmVnaW57YWRqdXN0Ym94fXttYXggd2lkdGg9MFwuNVxcdGV4dHdpZHRofS9kCi98IHs+e1xyYWdnZWRyaWdodH1wezBcLjE1XFx0ZXh0d2lkdGh9fD57XHJhZ2dlZHJpZ2h0fXB7MFwuMVxcdGV4dHdpZHRofT57XHJhZ2dlZHJpZ2h0fXB7MFwuMTVcXHRleHR3aWR0aH18PntccmFnZ2VkcmlnaHR9cHswXC4xXFx0ZXh0d2lkdGggfC9kCi98IEVudmlyb25tZW50Oi8sL3wgT3JnYW5pemF0aW9uOi97cy98IFwoLipcKSB8L1wxL2c7IC98IC0tLSB8L2Q7IC9eLS0tJC9kO30gOyAvXkVudmlyb25tZW50Oi9hXFwKL3wgXCpcKlxcI1wqXCogfCBcKlwqRWZmZWN0XCpcKiB8L2FcfC0tLXwtLS18Ci98IFwqXCpDb3N0XCpcKiB8IFwqXCpJdGVtXCpcKiB8L2FcfC0tLXwtLS18CnMvXCpcKlxcZW1waFwqXCovL2cKcy8gXFxlbXBoIC8gL2cKL1wqXCpUcmVhc3VyZSBDYXRlZ29yeVwqXCo6L3tOO3MvXChcKlwqVHJlYXN1cmUgQ2F0ZWdvcnlcKlwqOi4qXClcblwoXCpcKkRlc2NyaXB0aW9uXCpcKlwpL1wxXG5cblwyLzt9CnMvXFxyZXNpemVib3h7MFwuNVxcbGluZXdpZHRoKzFcLjRjbXshfXsvL2cKL1xcZW5ke2VudW1lcmF0ZX0vZAovXFxiZWdpbntlbnVtZXJhdGV9XFtsZWZ0bWFyZ2luPVwqXF0vZAovfCBFbnZpcm9ubWVudDovLC98IE9yZ2FuaXphdGlvbjovewogICAgIyBSaW11b3ZpIGxlIHBpcGUgZSBjb252ZXJ0aSBpbiB0ZXN0byBub3JtYWxlCiAgICBzL158W1s6c3BhY2U6XV0qXChbXnxdKlwpW1s6c3BhY2U6XV0qfCQvXDEvCiAgICAjIFJpbXVvdmkgbGUgbGluZWUgc2VwYXJhdHJpY2kKICAgIC9eW1s6c3BhY2U6XV0qLS0tW1s6c3BhY2U6XV0qJC9kCiAgICAjIEFnZ2l1bmdpIHVuYSBsaW5lYSB2dW90YSBkb3BvIG9nbmkgZWxlbWVudG8gY29udmVydGl0bwogICAgL15FbnZpcm9ubWVudDovYVxcCiAgICAvXk9yZ2FuaXphdGlvbjovYVxcCn0KL3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwve047cy98IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58IDMgfCBaZXBoIHwgMTEgfCBNZXIgfC98IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfFxufCAzIHwgWmVwaCB8IDExIHwgTWVyIHwvO30KL3wgXCpcKjJkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjJkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwve047cy98IFwqXCoyZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCoyZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58IDIgfCAtIChza2lwKSB8IDggfCByZW4gfC98IFwqXCoyZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCoyZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfFxufCAyIHwgLSAoc2tpcCkgfCA4IHwgcmVuIHwvO30KL3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwve047cy98IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58IDMgfCBncmltIHwgOSB8IGRhbiB8IDE1IHwgcmV0aCB8L3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHxcbnwtLS18LS0tfC0tLXwtLS18LS0tfC0tLXxcbnwgMyB8IGdyaW0gfCA5IHwgZGFuIHwgMTUgfCByZXRoIHwvO30KL3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwve047cy98IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58IDMgfCBaYXJhIHwgOSB8IEd3ZW4gfCAxNSB8IE9yYSB8L3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHxcbnwtLS18LS0tfC0tLXwtLS18LS0tfC0tLXxcbnwgMyB8IFphcmEgfCA5IHwgR3dlbiB8IDE1IHwgT3JhIHwvO30KL3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwve047cy98IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8IFwqXCozZDZcKlwqIHwgXCpcKlN5bGxhYmxlXCpcKiB8XG58IDMgfCBuZXRoIHwgOSB8IGFuYSB8IDE1IHwgcmllbCB8L3wgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHwgXCpcKjNkNlwqXCogfCBcKlwqU3lsbGFibGVcKlwqIHxcbnwtLS18LS0tfC0tLXwtLS18LS0tfC0tLXxcbnwgMyB8IG5ldGggfCA5IHwgYW5hIHwgMTUgfCByaWVsIHwvO30KL3wgXCpcKjJkMTBcKlwqIHwgXCpcKlByZWZpeFwqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqUHJlZml4XCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpQcmVmaXhcKlwqIHwve047cy98IFwqXCoyZDEwXCpcKiB8IFwqXCpQcmVmaXhcKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlByZWZpeFwqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqUHJlZml4XCpcKiB8XG58IDIgfCBEZWVwIHwgOSB8IEZvcnQgfCAxNiB8IEVhcnRoIHwvfCBcKlwqMmQxMFwqXCogfCBcKlwqUHJlZml4XCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpQcmVmaXhcKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlByZWZpeFwqXCogfFxufC0tLXwtLS18LS0tfC0tLXwtLS18LS0tfFxufCAyIHwgRGVlcCB8IDkgfCBGb3J0IHwgMTYgfCBFYXJ0aCB8Lzt9Ci98IFwqXCoyZDEwXCpcKiB8IFwqXCpTdWZmaXhcKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlN1ZmZpeFwqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqU3VmZml4XCpcKiB8L3tOO3MvfCBcKlwqMmQxMFwqXCogfCBcKlwqU3VmZml4XCpcKiB8IFwqXCoyZDEwXCpcKiB8IFwqXCpTdWZmaXhcKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlN1ZmZpeFwqXCogfFxufCAyIHwgYWJ5c3MgfCA5IHwgbGFuZHMgfCAxNiB8IHJvY2sgfC98IFwqXCoyZDEwXCpcKiB8IFwqXCpTdWZmaXhcKlwqIHwgXCpcKjJkMTBcKlwqIHwgXCpcKlN1ZmZpeFwqXCogfCBcKlwqMmQxMFwqXCogfCBcKlwqU3VmZml4XCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfC0tLXwtLS18XG58IDIgfCBhYnlzcyB8IDkgfCBsYW5kcyB8IDE2IHwgcm9jayB8Lzt9Ci98IFwqXCoyZDEyXCpcKiB8IFwqXCpJbml0aWFsXCpcKiB8IFwqXCoyZDEyXCpcKiB8IFwqXCpGaW5hbFwqXCogfC97TjtzL3wgXCpcKjJkMTJcKlwqIHwgXCpcKkluaXRpYWxcKlwqIHwgXCpcKjJkMTJcKlwqIHwgXCpcKkZpbmFsXCpcKiB8XG58IDIgfCBBZWwgfCAyIHwgYWRpciB8L3wgXCpcKjJkMTJcKlwqIHwgXCpcKkluaXRpYWxcKlwqIHwgXCpcKjJkMTJcKlwqIHwgXCpcKkZpbmFsXCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfFxufCAyIHwgQWVsIHwgMiB8IGFkaXIgfC87fQovfCBcKlwqMmQxMlwqXCogfCBcKlwqSW5pdGlhbFwqXCogfCBcKlwqMmQxMlwqXCogfCBcKlwqRmluYWxcKlwqIHwve047cy98IFwqXCoyZDEyXCpcKiB8IFwqXCpJbml0aWFsXCpcKiB8IFwqXCoyZDEyXCpcKiB8IFwqXCpGaW5hbFwqXCogfFxufCAyIHwgQmFsIHwgMiB8IGRhbiB8L3wgXCpcKjJkMTJcKlwqIHwgXCpcKkluaXRpYWxcKlwqIHwgXCpcKjJkMTJcKlwqIHwgXCpcKkZpbmFsXCpcKiB8XG58LS0tfC0tLXwtLS18LS0tfFxufCAyIHwgQmFsIHwgMiB8IGRhbiB8Lzt9Ci99ICVjbG9zZSBzbWFsbC9kCi8lYm94IG5hcnJhdG9yZS9kCi9cXGVuZHtlbnVtZXJhdGV9L2QKL1xcYmVnaW57ZW51bWVyYXRlfVxbbGVmdG1hcmdpbj1cKlxdL2QKcy9cXGh5cGVydGFyZ2V0e1tefV0qfXtcKFtefV0qXCl9L1wxL2cKcy9cKlwqXFxoeXBlcmxpbmt7XChbXn1dKlwpXCpcKn0vXDEvZwpzL1xcaHlwZXJsaW5re3RhZ2xpYWVkaW1lbnNpb25pfS9zaXplL2cKc3x7XCpcKk9sZCBCZWxsIFNjaG9vbCBTeXN0ZW1cKlwqfSAgIHtcKlwqKFxcXHRleHRiZntPQlNTXCpcKn0pICAgeyB7RmFudGFzeSBBZHZlbnR1cmUgR2FtZXxcKlwqT2xkIEJlbGwgU2Nob29sIFN5c3RlbVwqXCogXCpcKk9CU1NcKlwqIEZhbnRhc3kgQWR2ZW50dXJlIEdhbWV8ZwpzL1xcdGV4dGJme1NwZWxsIGxldmVsIDErXCpcKn0vU3BlbGwgbGV2ZWwgMSsqKi9nCnMvXFx0ZXh0YmZ7cGFydGljaXBhdG9yeVwqXCovcGFydGljaXBhdG9yeSoqL2cKcyN8IHtcXHRleHR3aWR0aH17fD57XFxyYWdnZWRyaWdodH1sfGN8Y3xjfGN8fSB8I3wgKipQcm9mZXNzaW9uKiogfCAqKjFwdCoqIHwgKioycHRzKiogfCAqKjJwdHMqKiB8ICoqM3B0cyoqIHwjCi98IFwqXCpQcm9mZXNzaW9uXCpcKiB8IFwqXCoxcHRcKlwqIHwgXCpcKjJwdHNcKlwqIHwgXCpcKjJwdHNcKlwqIHwgXCpcKjNwdHNcKlwqIHwve047TjtzL3wgXCpcKlByb2Zlc3Npb25cKlwqIHwgXCpcKjFwdFwqXCogfCBcKlwqMnB0c1wqXCogfCBcKlwqMnB0c1wqXCogfCBcKlwqM3B0c1wqXCogfFxufCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfFxufCBcKlwqUHJvZmVzc2lvblwqXCogfCBcKlwqMXB0XCpcKiB8IFwqXCoycHRzXCpcKiB8IFwqXCoycHRzXCpcKiB8IFwqXCozcHRzXCpcKiB8L3wgXCpcKlByb2Zlc3Npb25cKlwqIHwgXCpcKjFwdFwqXCogfCBcKlwqMnB0c1wqXCogfCBcKlwqMnB0c1wqXCogfCBcKlwqM3B0c1wqXCogfFxufCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfCAtLS0gfC87fQpzL1xcb2dnZXR0b21hZ2ljb3tcKFtefV0qXCl9LyMjIyBcMS9nCnMvXFxtb3N0cm97XChbXn1dKlwpfS8jIyMgXDEvZwo=",
}


def awk_clean(text: str) -> str:
    """Riproduce i due awk finali di latex2markdown.sh."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    # 1) riga vuota prima dei separatori ---
    out: list[str] = []
    prev = ""
    for line in lines:
        if line == "---":
            if prev != "" and prev.strip(" \t") != "":
                out.append("")
            out.append(line)
        else:
            out.append(line)
        prev = line

    # 2) al massimo due righe vuote consecutive
    final: list[str] = []
    empty = 0
    for line in out:
        if line == "":
            empty += 1
        else:
            empty = 0
        if not (line == "" and empty > 2):
            final.append(line)

    return "\n".join(final) + ("\n" if final else "")


def postprocess_markdown(text: str, lang: str) -> str:
    program = base64.b64decode(_SED_PROGRAMS[lang]).decode("utf-8")
    return awk_clean(apply_sed(program, text))


#==============================================================================
# CONFIGURAZIONE
#==============================================================================

import concurrent.futures
import fcntl
import json
import tempfile
import time
import urllib.error
import urllib.request

SCRIPT_VERSION = "6.0"

FILE1 = os.environ.get("FILE1", "OBSSv2.tex")
FILE2 = os.environ.get("FILE2", "OBSSv2-eng.tex")
SECTIONS_DIR = "sezioni"
ASSETS_DIR = "per versione"
BUILD_ROOT = os.environ.get("BUILD_ROOT", "/dev/shm/obss-build")
COVER_MARKER = os.environ.get("COVER_MARKER", "Fantasy Adventure Game")
TOKEN_FILE = ".token"
LOCK_FILE = ".obss.lock"
WIKI_DIR = "wiki-temp"
SITE_ROOT = "temp_obss_deploy"

REPO_OWNER = os.environ.get("REPO_OWNER", "buzzqw")
REPO_NAME = os.environ.get("REPO_NAME", "TUS")
PAGES_REPO = os.environ.get("PAGES_REPO", "OBSS-Pages")
API_URL = "https://api.github.com"

BASE1 = FILE1[:-4] if FILE1.endswith(".tex") else FILE1
BASE2 = FILE2[:-4] if FILE2.endswith(".tex") else FILE2
NOIMAGE_TEX = f"{BASE1}-noimage.tex"
NOCOVER_TEX = f"{BASE1}-nocopertina.tex"

AUTO_YES = False
DO_GIT = True
DO_PUSH = True
DO_MD = True
DO_SPLIT = True
DO_WIKI = False
DO_PAGES = False
DO_RELEASE = False
WIKI_CLEAN = False
PAGES_PUSH = True
KDP_ONLY = False
KEEP_VARIANTS = False
JOBS = int(os.environ.get("JOBS", "4"))

RED = "\033[1;31m"; GREEN = "\033[1;32m"; YELLOW = "\033[1;33m"
BLUE = "\033[1;36m"; MAGENTA = "\033[1;35m"; NC = "\033[0m"

GITHUB_TOKEN = ""
OP_COUNT = 0
TEMP_FILES: list[str] = []
TEMP_DIRS: list[str] = []
START_TIME = time.time()


def redact(text: str) -> str:
    return text.replace(GITHUB_TOKEN, "***") if GITHUB_TOKEN else text


def log_info(msg: str) -> None:
    global OP_COUNT; OP_COUNT += 1
    print(f"{BLUE}[{time.strftime('%H:%M:%S')}] ℹ️  {msg}{NC}", file=sys.stderr)


def log_success(msg: str) -> None:
    global OP_COUNT; OP_COUNT += 1
    print(f"{GREEN}[{time.strftime('%H:%M:%S')}] ✅ {msg}{NC}", file=sys.stderr)


def log_warning(msg: str) -> None:
    global OP_COUNT; OP_COUNT += 1
    print(f"{YELLOW}[{time.strftime('%H:%M:%S')}] ⚠️  {msg}{NC}", file=sys.stderr)


def log_error(msg: str) -> None:
    global OP_COUNT; OP_COUNT += 1
    print(f"{RED}[{time.strftime('%H:%M:%S')}] ❌ {msg}{NC}", file=sys.stderr)


def log_step(msg: str) -> None:
    global OP_COUNT; OP_COUNT += 1
    print(f"{MAGENTA}[{time.strftime('%H:%M:%S')}] 📋 {msg}{NC}", file=sys.stderr)


def show_header() -> None:
    print(f"{MAGENTA}{'═' * 80}{NC}", flush=True)
    print(f"  📚 BUILD OBSS v{SCRIPT_VERSION} — LaTeX, Markdown, KDP, wiki, Pages", flush=True)
    print(f"{MAGENTA}{'═' * 80}{NC}", flush=True)


def show_section(title: str) -> None:
    print(f"\n{YELLOW}{'─' * 80}\n  {title}\n{'─' * 80}{NC}", flush=True)


def usage() -> None:
    print("""Uso: ./ddn.sh [opzioni]

Opzioni:
  -y, --yes            Non chiedere conferme
  -j, --jobs N         Compilazioni parallele (default: 4)
      --kdp-only       Solo versione senza copertina (KDP)
      --no-git         Non esegue operazioni git
      --no-push        Commit senza push
      --no-md          Salta LaTeX -> Markdown
      --no-split       Salta markdown-separati/
      --release        Crea la release senza chiedere
      --wiki           Aggiorna la wiki senza chiedere
      --wiki-clean     Svuota e ricostruisce la wiki
      --pages          Pubblica GitHub Pages senza chiedere
      --pages-build    Genera il sito senza pubblicarlo
      --keep-variants  Non elimina i .tex generati
      --version        Mostra la versione
  -h, --help           Questo messaggio

Senza opzioni chiede: commit, wiki, GitHub Pages e release.""")


def parse_args(argv: list[str]) -> None:
    global AUTO_YES, DO_GIT, DO_PUSH, DO_MD, DO_SPLIT, DO_WIKI, DO_PAGES
    global DO_RELEASE, WIKI_CLEAN, PAGES_PUSH, KDP_ONLY, KEEP_VARIANTS, JOBS
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-y", "--yes"): AUTO_YES = True
        elif a in ("-j", "--jobs"):
            i += 1
            try: JOBS = int(argv[i])
            except (ValueError, IndexError): raise SystemExit("JOBS non valido")
        elif a == "--kdp-only": KDP_ONLY = True; DO_GIT = False; DO_RELEASE = False
        elif a == "--no-git": DO_GIT = False
        elif a == "--no-push": DO_PUSH = False
        elif a == "--no-md": DO_MD = False
        elif a == "--no-split": DO_SPLIT = False
        elif a == "--release": DO_RELEASE = True
        elif a == "--wiki": DO_WIKI = True
        elif a == "--wiki-clean": DO_WIKI = True; WIKI_CLEAN = True
        elif a == "--pages": DO_PAGES = True; PAGES_PUSH = True
        elif a == "--pages-build": DO_PAGES = True; PAGES_PUSH = False
        elif a == "--keep-variants": KEEP_VARIANTS = True
        elif a == "--version":
            print(f"obss.py {SCRIPT_VERSION}"); raise SystemExit(0)
        elif a in ("-h", "--help"): usage(); raise SystemExit(0)
        else: usage(); raise SystemExit(f"Opzione sconosciuta: {a}")
        i += 1
    if JOBS < 1:
        raise SystemExit("JOBS non valido")


def run(cmd: list[str], cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          text=True, capture_output=True, check=check)


def ask_yes(prompt: str) -> bool:
    if AUTO_YES:
        return True
    if not sys.stdin.isatty():
        log_info(f"Non interattivo: risposta negativa a '{prompt}'")
        return False
    try:
        ans = input(f"{prompt} [s/N]: ")
    except EOFError:
        return False
    return ans.strip().lower() in ("s", "si", "sì", "y", "yes")


#==============================================================================
# PREFLIGHT
#==============================================================================

def acquire_lock() -> None:
    global LOCK_FD
    LOCK_FD = open(LOCK_FILE, "w")
    try:
        fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(f"ERRORE: un'altra build è in corso ({LOCK_FILE})")
    log_info("Lock acquisito")


def load_token() -> None:
    global GITHUB_TOKEN
    GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
    if GITHUB_TOKEN:
        log_info("Token GitHub da ambiente")
        return
    if Path(TOKEN_FILE).is_file():
        m = re.search(r"^githubtoken=(.+)$", Path(TOKEN_FILE).read_text(encoding="utf-8"), re.M)
        if m:
            GITHUB_TOKEN = m.group(1).strip()
            log_success("Token GitHub caricato")
            return
    log_warning("Token GitHub assente: push/release/wiki disabilitati")


def check_tools() -> None:
    missing = [c for c in ("latexmk", "git") if shutil.which(c) is None]
    if missing:
        raise SystemExit(f"ERRORE: comandi mancanti: {', '.join(missing)}")
    log_success("latexmk e git disponibili")
    if shutil.which("qpdf") is None:
        log_warning("qpdf non disponibile: salto linearizzazione")
    if shutil.which("pdfinfo") is None:
        log_warning("pdfinfo non disponibile: salto controlli formato")


def ensure_gitignore() -> None:
    entries = [".token", ".obss.lock", "*-nocopertina.tex", "*-noimage.tex",
               "wiki-temp/", "temp_obss_deploy/", "obss_deploy_*.zip"]
    gi = Path(".gitignore")
    existing = gi.read_text(encoding="utf-8") if gi.is_file() else ""
    add = [e for e in entries if e not in existing.split("\n")]
    if add:
        with gi.open("a", encoding="utf-8") as f:
            for e in add:
                f.write(e + "\n")
        log_info(".gitignore aggiornato")


def verify_files() -> None:
    missing = [f for f in ([FILE1] if KDP_ONLY else [FILE1, FILE2]) if not Path(f).is_file()]
    if missing:
        raise SystemExit(f"ERRORE: file mancanti: {', '.join(missing)}")
    count = Path(FILE1).read_text(encoding="utf-8").count(COVER_MARKER)
    if count == 0:
        raise SystemExit(f"ERRORE: marcatore copertina '{COVER_MARKER}' non trovato in {FILE1}")
    if count > 1:
        log_warning(f"Marcatore copertina presente {count} volte")
    log_success("File LaTeX verificati")


#==============================================================================
# SEZIONI E VARIANTI
#==============================================================================

def sanitize_filename(name: str) -> str:
    out = re.sub(r"[^0-9A-Za-z._-]", "_", name)
    return out.replace(" ", "_")


def extract_sections() -> None:
    log_step(f"Estrazione sezioni da {FILE1}")
    content = Path(FILE1).read_text(encoding="utf-8")
    lines = content.split("\n")
    preamble = next((i for i, l in enumerate(lines) if r"\begin{document}" in l), None)
    if preamble is None:
        raise SystemExit("ERRORE: \\begin{document} non trovato")

    heads = [(i, l) for i, l in enumerate(lines) if r"\section{" in l]
    if not heads:
        log_warning("Nessuna sezione trovata")
        return

    tmp = Path(tempfile.mkdtemp(prefix="obss-sezioni-", dir=os.environ.get("TMPDIR", "/tmp")))
    TEMP_DIRS.append(str(tmp))
    (tmp / "00_preambolo.tex").write_text("\n".join(lines[:preamble + 1]), encoding="utf-8")

    count = 0
    first_line = heads[0][0]
    intro = "\n".join(lines[preamble + 1:first_line]).strip("\n")
    if intro:
        (tmp / "01_introduzione.tex").write_text(intro, encoding="utf-8")

    def title_of(raw: str) -> str:
        m = re.search(r"\\section\{([^}]*)\}", raw)
        return sanitize_filename(m.group(1)) if m else "sezione"

    for idx, (line_no, raw) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(lines)
        body = "\n".join(lines[line_no:end])
        num = idx + 2
        (tmp / f"{num:02d}_{title_of(raw)}.tex").write_text(body, encoding="utf-8")
        count += 1

    dest = Path(SECTIONS_DIR)
    dest.mkdir(exist_ok=True)
    for old in dest.glob("*.tex"):
        old.unlink()
    for f in tmp.glob("*.tex"):
        shutil.move(str(f), str(dest / f.name))
    log_success(f"Estratte {count} sezioni in {SECTIONS_DIR}/")


def create_variants() -> list[str]:
    log_step("Generazione varianti")
    docs: list[str] = []

    if not KDP_ONLY:
        src = Path(FILE1).read_text(encoding="utf-8")
        if "\\documentclass[" in src:
            Path(NOIMAGE_TEX).write_text(
                src.replace("\\documentclass[", "\\documentclass[draft,", 1),
                encoding="utf-8")
            docs.append(NOIMAGE_TEX)
            log_success(f"Creata variante senza immagini: {NOIMAGE_TEX}")

    lines = Path(FILE1).read_text(encoding="utf-8").split("\n")
    Path(NOCOVER_TEX).write_text(
        "\n".join(l for l in lines if COVER_MARKER not in l), encoding="utf-8")
    docs.append(NOCOVER_TEX)
    log_success(f"Creata variante KDP senza copertina: {NOCOVER_TEX}")
    return docs


#==============================================================================
# COMPILAZIONE
#==============================================================================

def compile_one(tex: str) -> tuple[str, bool, str]:
    build_dir = Path(BUILD_ROOT) / f"build-{Path(tex).stem}"
    build_dir.mkdir(parents=True, exist_ok=True)
    res = run(["latexmk", "-xelatex", "-synctex=1", "-interaction=nonstopmode",
               f"-auxdir={build_dir}", tex])
    ok = res.returncode == 0
    if not ok:
        log_file = build_dir / f"{Path(tex).stem}.log"
        detail = ""
        if log_file.is_file():
            errs = [l for l in log_file.read_text(errors="ignore").split("\n")
                    if l.startswith("!") or re.match(r"^l\.\d+", l)]
            detail = "\n".join(errs[-15:])
        return tex, False, detail
    return tex, True, ""


def compile_documents() -> None:
    log_step("Compilazione LaTeX")
    documents: list[str] = []
    if not KDP_ONLY:
        documents += [FILE1, FILE2]
        if Path(NOIMAGE_TEX).is_file():
            documents.append(NOIMAGE_TEX)
    documents.append(NOCOVER_TEX)

    log_info(f"{len(documents)} documenti, jobs: {JOBS}")
    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=JOBS) as pool:
        for tex, ok, detail in pool.map(compile_one, documents):
            if ok:
                log_success(f"Compilato: {tex}")
            else:
                log_error(f"Compilazione fallita: {tex}")
                if detail:
                    print(detail, file=sys.stderr)
                failed.append(tex)

    if failed:
        raise SystemExit(f"ERRORE: compilazione fallita per {', '.join(failed)}")
    log_success("Compilazione completata")


def verify_pdfs() -> None:
    log_step("Verifica PDF")
    if not KDP_ONLY:
        expected = [f"{BASE1}.pdf", f"{BASE2}.pdf"]
        if Path(NOIMAGE_TEX).is_file():
            expected.append(f"{Path(NOIMAGE_TEX).stem}.pdf")
    expected.append(f"{Path(NOCOVER_TEX).stem}.pdf")

    for pdf in expected:
        p = Path(pdf)
        if not p.is_file() or p.stat().st_size == 0:
            raise SystemExit(f"ERRORE: PDF mancante o vuoto: {pdf}")
        log_success(f"{pdf} ({p.stat().st_size // 1024} KB)")


def _optimize_pdf_one(pdf: str) -> tuple[str, bool]:
    tmp = Path(pdf + f".tmp.{os.getpid()}")
    if run(["qpdf", "--linearize", pdf, str(tmp)]).returncode == 0:
        tmp.replace(pdf)
        return pdf, True
    tmp.unlink(missing_ok=True)
    return pdf, False


def optimize_pdfs() -> None:
    if not shutil.which("qpdf"):
        return
    log_step("Ottimizzazione PDF")
    pdfs = [f"{BASE1}.pdf", f"{BASE2}.pdf", f"{Path(NOCOVER_TEX).stem}.pdf"]
    if Path(NOIMAGE_TEX).is_file():
        pdfs.append(f"{Path(NOIMAGE_TEX).stem}.pdf")
    if KDP_ONLY:
        pdfs = [f"{Path(NOCOVER_TEX).stem}.pdf"]
    pdfs = [p for p in pdfs if Path(p).is_file()]
    if not pdfs:
        return

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(JOBS, len(pdfs))) as pool:
        for pdf, ok in pool.map(_optimize_pdf_one, pdfs):
            if ok:
                done += 1
            else:
                log_warning(f"Linearizzazione fallita: {pdf}")
    log_success(f"{done} PDF ottimizzati")


def kdp_check() -> None:
    pdf = f"{Path(NOCOVER_TEX).stem}.pdf"
    if not Path(pdf).is_file():
        return
    show_section("📕 Controlli KDP")
    if shutil.which("pdfinfo"):
        info = run(["pdfinfo", pdf]).stdout
        pages = re.search(r"^Pages:\s+(\d+)", info, re.M)
        size = re.search(r"^Page size:\s+(.+)$", info, re.M)
        if pages:
            log_info(f"Pagine: {pages.group(1)}")
            if int(pages.group(1)) < 24:
                log_warning("KDP richiede almeno 24 pagine")
        if size:
            log_info(f"Formato: {size.group(1).strip()}")
            if "595" not in size.group(1) and "A4" not in size.group(1):
                log_warning("Formato non A4: verifica il trim su KDP")
    size = Path(pdf).stat().st_size
    log_info(f"Dimensione: {size // 1024 // 1024} MB")
    if size > 650_000_000:
        log_warning("Oltre il limite KDP di 650 MB")
    log_success(f"Interno pronto per KDP: {pdf}")


#==============================================================================
# MARKDOWN, SEPARATI E SITO
#==============================================================================

def _convert_markdown_one(tex: str, lang: str) -> tuple[str, int] | None:
    src = Path(tex)
    if not src.is_file():
        return None
    md = postprocess_markdown(convert_latex_to_markdown(
        src.read_text(encoding="utf-8")), lang)
    out = src.with_suffix(".md")
    out.write_text(md, encoding="utf-8")
    return str(out), len(md)


def write_markdown() -> None:
    log_step("Conversione LaTeX -> Markdown")
    jobs = [(FILE1, "it"), (FILE2, "en")]
    results = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=min(2, len(jobs))) as pool:
        for res in pool.map(_convert_markdown_one,
                            [j[0] for j in jobs], [j[1] for j in jobs]):
            if res is not None:
                results.append(res)
    for out, size in results:
        log_success(f"{out} ({size // 1024} KB)")


def slugify(title: str) -> str:
    s = title.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE)
    s = re.sub(r"[\s_]+", "-", s)
    return re.sub(r"-+", "-", s).strip("-")


def protect_liquid(text: str) -> str:
    return text.replace("{{", "&#123;&#123;")


def split_one(md_path: Path, out_dir: Path, lang: str) -> int:
    if not md_path.is_file():
        raise SystemExit(f"ERRORE: {md_path} non trovato")
    conf = {"it": ("Italiano", "Indice", "Introduzione", "Libero per uso personale", "Completo e testato"),
            "en": ("English", "Contents", "Introduction", "Free for personal use", "Complete and tested")}[lang]
    label, heading, intro, lic, status = conf
    lines = md_path.read_text(encoding="utf-8").split("\n")
    heads = [(i, l[2:].strip()) for i, l in enumerate(lines) if l.startswith("# ")]
    out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[tuple[str, str]] = []
    generated: set[str] = set()

    first = heads[0][0] if heads else len(lines)
    preamble = "\n".join(lines[:first]).rstrip("\n")
    if preamble.strip():
        name = "00-introduzione.md"
        (out_dir / name).write_text(protect_liquid(preamble), encoding="utf-8")
        generated.add(name); entries.append((intro, name))

    for n, (idx, title) in enumerate(heads, start=1):
        end = heads[n][0] if n < len(heads) else len(lines)
        body = "\n".join(lines[idx:end]).rstrip("\n")
        name = f"{n:02d}-{slugify(title)}.md"
        (out_dir / name).write_text(protect_liquid(body), encoding="utf-8")
        generated.add(name); entries.append((title, name))

    for old in out_dir.glob("*.md"):
        if old.name not in generated and old.name != "index.md":
            old.unlink()

    index = [f"# OBSS - Old Bell School System ({label})", "", f"## {heading}", ""]
    index += [f"- [{t}]({f})" for t, f in entries]
    index += ["", "## Info", "", f"- **License**: {lic}", "- **Original format**: LaTeX",
              f"- **Status**: {status}", "", "## Repository", "",
              f"This manual is also available in the [original repository](https://github.com/{REPO_OWNER}/{REPO_NAME}) in LaTeX format.",
              "", "---", "", "*Automatically generated by deploy script*", ""]
    (out_dir / "index.md").write_text("\n".join(index), encoding="utf-8")
    return len(entries)


def _split_markdown_one(item: tuple[str, str]) -> tuple[str, int]:
    lang, md = item
    return lang, split_one(Path(md), Path("markdown-separati") / lang, lang)


def split_markdown() -> None:
    log_step("Rigenerazione markdown-separati/")
    jobs = (("it", f"{BASE1}.md"), ("en", f"{BASE2}.md"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for lang, n in pool.map(_split_markdown_one, jobs):
            log_success(f"{lang}: {n} sezioni")
    log_success("markdown-separati/ aggiornato")


SITE_INDEX = """# OBSS - Old Bell School System

Sistema di gioco di ruolo completo e testato.

## Lingua / Language

- [Italiano](it/index.md)
- [English](en/index.md)

---

*Generato automaticamente da script deploy*
"""

SITE_CONFIG = """title: OBSS - Old Bell School System
description: Sistema di gioco di ruolo completo e testato / Complete and tested RPG system
theme: minima
plugins:
  - jekyll-relative-links

relative_links:
  enabled: true
  collections: true

markdown: kramdown
highlighter: rouge

header_pages:
  - index.md

# SEO
lang: it
author: buzzqw
"""


def build_site() -> Path:
    show_section("🌐 GitHub Pages")
    out = Path(SITE_ROOT) / "docs"
    out.mkdir(parents=True, exist_ok=True)
    for child in out.iterdir():
        if child.name == ".git":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()

    for lang in ("it", "en"):
        src = Path("markdown-separati") / lang
        dst = out / lang
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.glob("*.md"):
            shutil.copy2(f, dst / f.name)

    (out / "index.md").write_text(SITE_INDEX, encoding="utf-8")
    (out / "README.md").write_text(SITE_INDEX, encoding="utf-8")
    (out / "_config.yml").write_text(SITE_CONFIG, encoding="utf-8")
    log_success(f"Sito generato in {out}")

    archive = Path(f"obss_deploy_{dt.date.today():%Y%m%d}.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(out.rglob("*")):
            rel = f.relative_to(out)
            if f.is_file() and ".git" not in rel.parts:
                zf.write(f, Path(out.name) / rel)
    log_success(f"Archivio: {archive}")
    return out


def deploy_site(out: Path) -> None:
    if not GITHUB_TOKEN:
        log_warning("Token assente: salto push Pages")
        return
    if not (out / ".git").exists():
        run(["git", "init", "-b", "main"], cwd=out)
        run(["git", "remote", "add", "origin",
             f"https://github.com/{REPO_OWNER}/{PAGES_REPO}.git"], cwd=out)
    if not run(["git", "config", "user.email"], cwd=out).stdout.strip():
        run(["git", "config", "user.email", "obss-deploy@localhost"], cwd=out)
    if not run(["git", "config", "user.name"], cwd=out).stdout.strip():
        run(["git", "config", "user.name", "OBSS Deploy"], cwd=out)

    run(["git", "add", "-A"], cwd=out)
    if run(["git", "diff", "--cached", "--quiet"], cwd=out).returncode != 0:
        run(["git", "commit", "-m",
             f"Update OBSS Pages - {dt.datetime.now():%Y-%m-%d %H:%M}"], cwd=out)
        log_success("Commit sito eseguito")

    url = f"https://x-access-token:{GITHUB_TOKEN}@github.com/{REPO_OWNER}/{PAGES_REPO}.git"
    res = run(["git", "push", url, "HEAD:main"], cwd=out)
    if res.returncode != 0:
        log_error("Push Pages fallito")
        print(redact(res.stderr), file=sys.stderr)
        log_warning(f"Verifica che il repo {REPO_OWNER}/{PAGES_REPO} esista")
        return
    log_success(f"Pubblicato: https://{REPO_OWNER}.github.io/{PAGES_REPO}/")


#==============================================================================
# WIKI GITHUB
#==============================================================================

def wiki_slug(title: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9\s-]", "", title)
    s = re.sub(r"\s+", "-", s).strip("-")
    s = re.sub(r"-+", "-", s)
    return s[:100]


def wiki_sections(md_text: str) -> list[tuple[str, str]]:
    lines = md_text.split("\n")
    heads = [(i, l[2:].strip()) for i, l in enumerate(lines) if l.startswith("# ")]
    sections: list[tuple[str, str]] = []
    if not heads:
        return sections
    if heads[0][0] > 0:
        pre = "\n".join(lines[:heads[0][0]]).strip()
        if pre:
            sections.append(("Introduzione", pre))
    for n, (idx, title) in enumerate(heads):
        end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        sections.append((title, "\n".join(lines[idx:end])))

    # Sezioni troppo grandi: spezza a blocchi di ~450 KB
    result: list[tuple[str, str]] = []
    for title, body in sections:
        if len(body.encode("utf-8")) <= 450_000:
            result.append((title, body))
            continue
        parts, current = [], []
        for line in body.split("\n"):
            current.append(line)
            if sum(len(x) + 1 for x in current) > 400_000:
                parts.append("\n".join(current)); current = []
        if current:
            parts.append("\n".join(current))
        for i, part in enumerate(parts, 1):
            result.append((f"{title} (Parte {i})", part))
    return result


def wiki_update() -> None:
    show_section("📖 Wiki GitHub")
    if not GITHUB_TOKEN:
        log_warning("Token assente: wiki saltata")
        return
    today = dt.date.today().isoformat()
    repo = Path(WIKI_DIR)
    if (repo / ".git").exists():
        run(["git", "-C", str(repo), "fetch", "origin", "master"])
        run(["git", "-C", str(repo), "reset", "--hard", "origin/master"])
    else:
        shutil.rmtree(repo, ignore_errors=True)
        if run(["git", "clone", "--depth", "1",
                f"https://github.com/{REPO_OWNER}/{REPO_NAME}.wiki.git", str(repo)]).returncode != 0:
            log_error("Clone wiki fallito")
            return

    if WIKI_CLEAN:
        if not ask_yes("ATTENZIONE: --wiki-clean cancella i contenuti della wiki. Continuare?"):
            log_info("Clean wiki annullato")
            return
        for f in repo.glob("*.md"):
            f.unlink()
        log_success("Wiki svuotata")

    index_pages: list[str] = []
    for md_name, lang in (("OBSSv2.md", "it"), ("OBSSv2-eng.md", "en")):
        md = Path(md_name)
        if not md.is_file():
            log_warning(f"{md_name} assente: salto")
            continue
        sections = wiki_sections(md.read_text(encoding="utf-8"))
        if not sections:
            continue
        names = [f"{today}-{wiki_slug(t)}{'-eng' if lang == 'en' else ''}" for t, _ in sections]
        index_name = f"{today}-OBSSv2{'-eng' if lang == 'en' else ''}"
        for i, ((title, body), name) in enumerate(zip(sections, names)):
            if i + 1 < len(names):
                nav = f"\n\n---\n\n[{'Prossima sezione' if lang == 'it' else 'Next section'} ➡️]({names[i + 1]}.md)\n"
            else:
                back = "Torna all'indice" if lang == "it" else "Back to index"
                nav = f"\n\n---\n\n[{back} ⬅️]({index_name}.md)\n"
            (repo / f"{name}.md").write_text(body + nav, encoding="utf-8")
        links = "\n".join(f"- [{t}]({n}.md)" for (t, _), n in zip(sections, names))
        title = "OBSSv2 - Italiano" if lang == "it" else "OBSSv2 - English"
        (repo / f"{index_name}.md").write_text(f"# {title}\n\n{links}\n", encoding="utf-8")
        index_pages.append(index_name)
        log_success(f"{lang}: {len(sections)} pagine wiki")

    home = repo / "Home.md"
    home_content = home.read_text(encoding="utf-8") if home.is_file() else "# Wiki TUS\n\n"
    entry = "".join(f"- {today} - [{('OBSSv2 (English)' if p.endswith('-eng') else 'OBSSv2 (Italiano)')}]({p}.md)\n"
                    for p in index_pages)
    m = re.search(r"## OBSSv2 - Wiki[\s\S]*?(?=\n##|\n---|\n$|$)", home_content)
    if m:
        new = m.group(0).replace("## OBSSv2 - Wiki\n\n", f"## OBSSv2 - Wiki\n\n{entry}")
        home_content = home_content[:m.start()] + new + home_content[m.end():]
    else:
        home_content = home_content.rstrip("\n") + f"\n\n## OBSSv2 - Wiki\n\n{entry}"
    home.write_text(home_content, encoding="utf-8")

    run(["git", "-C", str(repo), "config", "user.email", "obss-uploader@example.com"])
    run(["git", "-C", str(repo), "config", "user.name", "OBSS Uploader"])
    run(["git", "-C", str(repo), "add", "."])
    if run(["git", "-C", str(repo), "diff", "--cached", "--quiet"]).returncode != 0:
        run(["git", "-C", str(repo), "commit", "-m", f"Update OBSS wiki {today}"])
    url = f"https://x-access-token:{GITHUB_TOKEN}@github.com/{REPO_OWNER}/{REPO_NAME}.wiki.git"
    res = run(["git", "-C", str(repo), "push", url, "HEAD:master"])
    if res.returncode == 0:
        log_success("Wiki aggiornata")
    else:
        log_error("Push wiki fallito")
        print(redact(res.stderr), file=sys.stderr)


#==============================================================================
# GIT, ASSET E RELEASE
#==============================================================================

def git_operations() -> None:
    log_step("Operazioni Git")
    if run(["git", "rev-parse", "--git-dir"]).returncode != 0:
        raise SystemExit("ERRORE: non è un repository Git")

    status = run(["git", "status", "--short", "--", "."]).stdout
    if status.strip():
        print(status, file=sys.stderr)
        if not ask_yes(f"Confermi il commit delle modifiche in {Path.cwd().name}?"):
            log_warning("Commit annullato")
            return

    message = f"Update LaTeX documents - {dt.datetime.now():%Y-%m-%d %H:%M}"
    run(["git", "add", "-A", "--", "."])
    if run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        log_warning("Nessuna modifica da committare")
    elif run(["git", "commit", "-m", message]).returncode == 0:
        log_success("Commit eseguito")
    else:
        log_error("Commit fallito")
        return

    if not DO_PUSH:
        log_info("Push disabilitato")
        return
    if not GITHUB_TOKEN:
        log_warning("Token assente: push saltato")
        return
    branch = run(["git", "branch", "--show-current"]).stdout.strip() or "master"
    url = f"https://x-access-token:{GITHUB_TOKEN}@github.com/{REPO_OWNER}/{REPO_NAME}.git"
    if run(["git", "push", url, f"HEAD:{branch}"]).returncode == 0:
        log_success(f"Push completato ({branch})")
    else:
        log_error("Push fallito")


def prepare_assets() -> None:
    log_step("Preparazione asset")
    assets = [
        f"{BASE1}.pdf", f"{BASE2}.pdf", f"{Path(NOCOVER_TEX).stem}.pdf",
        "OBSS-Iniziativa.pdf", "OBSSv2-scheda.pdf", "OBSSv2-scheda-v3.pdf",
        "OBSS-schema-narratore-personaggi.pdf", "OBSS-utilita.pdf",
        "screenv2.pdf", "screenv2-eng.pdf", "OBSSv2-scheda-eng.pdf",
        "OBSS-options.pdf", "OBSS-utility.pdf",
        "OBSS-schema-arbiter-character-eng.pdf", "combat-quick-ita.pdf",
        "combat-quick-eng.pdf", "magia-quick-eng.pdf", "magia-quick-ita.pdf",
    ]
    dest = Path(ASSETS_DIR)
    dest.mkdir(exist_ok=True)
    for old in dest.glob("*.pdf"):
        old.unlink()
    copied = 0
    for a in assets:
        if Path(a).is_file():
            shutil.copy2(a, dest / a); copied += 1
    log_success(f"{copied} asset in '{ASSETS_DIR}/'")


def api(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(API_URL + path, data=data, method=method, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception as e:
        log_warning(f"API GitHub: {e}")
        return 0, {}


def create_release() -> None:
    if not DO_RELEASE:
        return
    if not GITHUB_TOKEN:
        log_warning("Token assente: release saltata")
        return
    show_section("🚀 Release GitHub")
    default = f"OBSSv2-{dt.datetime.now():%Y-%m-%d-%H%M}"
    name = default
    desc = f"Release automatica per OBSS v2 - {dt.datetime.now():%d/%m/%Y alle %H:%M}"
    if sys.stdin.isatty() and not AUTO_YES:
        name = input(f"Nome versione [{default}]: ").strip() or default
        desc = input(f"Descrizione [{desc}]: ").strip() or desc

    code, _ = api("GET", f"/repos/{REPO_OWNER}/{REPO_NAME}/releases/tags/{name}")
    if code == 200:
        log_error(f"La release '{name}' esiste già")
        return

    sha = run(["git", "rev-parse", "HEAD"]).stdout.strip()
    code, data = api("POST", f"/repos/{REPO_OWNER}/{REPO_NAME}/releases", {
        "tag_name": name, "target_commitish": sha, "name": name,
        "body": f"{desc}\n\nCommit: {sha}", "draft": False, "prerelease": False,
        "generate_release_notes": True,
    })
    if code != 201:
        log_error(f"Creazione release fallita (HTTP {code})")
        return
    log_success(f"Release creata: https://github.com/{REPO_OWNER}/{REPO_NAME}/releases/tag/{name}")

    upload_url = (data.get("upload_url") or "").split("{")[0]
    if not upload_url:
        return
    assets = sorted(Path(ASSETS_DIR).glob("*.pdf"))
    uploaded = 0
    for asset in assets:
        url = f"{upload_url}?name={asset.name}"
        req = urllib.request.Request(url, data=asset.read_bytes(), method="POST", headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Content-Type": "application/pdf",
        })
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if r.status == 201:
                    uploaded += 1
                    log_success(f"Caricato: {asset.name}")
        except urllib.error.HTTPError as e:
            if e.code == 422:
                log_warning(f"{asset.name} già presente")
            else:
                log_warning(f"Upload fallito {asset.name} (HTTP {e.code})")
    log_success(f"{uploaded}/{len(assets)} asset caricati")


#==============================================================================
# MAIN
#==============================================================================

def cleanup() -> None:
    if not KEEP_VARIANTS:
        for f in (NOIMAGE_TEX, NOCOVER_TEX):
            Path(f).unlink(missing_ok=True)
    for f in TEMP_FILES:
        Path(f).unlink(missing_ok=True)
    for d in TEMP_DIRS:
        shutil.rmtree(d, ignore_errors=True)


def show_summary() -> None:
    duration = int(time.time() - START_TIME)
    print(f"\n{GREEN}{'═' * 80}")
    print(f"  🎉 BUILD COMPLETATA — {duration // 60:02d}:{duration % 60:02d} ({OP_COUNT} operazioni)")
    pdf = f"{Path(NOCOVER_TEX).stem}.pdf"
    if Path(pdf).is_file():
        print(f"  📕 KDP: {pdf}")
    print(f"{'═' * 80}{NC}\n")


def main(argv: list[str]) -> int:
    global DO_WIKI, DO_PAGES, DO_RELEASE
    parse_args(argv)
    show_header()
    log_info(f"Avvio in {Path.cwd()}")

    acquire_lock()
    try:
        check_tools()
        ensure_gitignore()
        load_token()
        verify_files()

        if not KDP_ONLY:
            extract_sections()

        create_variants()
        compile_documents()
        verify_pdfs()
        optimize_pdfs()
        kdp_check()

        if not KDP_ONLY:
            if DO_MD:
                write_markdown()
            if DO_SPLIT:
                split_markdown()

        if DO_GIT:
            git_operations()
            prepare_assets()

        if not KDP_ONLY and sys.stdin.isatty() and not AUTO_YES:
            if not DO_WIKI:
                DO_WIKI = ask_yes("Aggiornare la wiki GitHub?")
            if not DO_PAGES:
                DO_PAGES = ask_yes("Generare e pubblicare il sito GitHub Pages?")
            if not DO_RELEASE and DO_GIT and GITHUB_TOKEN:
                DO_RELEASE = ask_yes("Creare una release GitHub?")

        if DO_WIKI:
            wiki_update()
        if DO_PAGES:
            out = build_site()
            if PAGES_PUSH:
                deploy_site(out)
        if DO_RELEASE and DO_GIT:
            create_release()

        show_summary()
        return 0
    finally:
        cleanup()


def _convert_cli(args: list[str]) -> int:
    if len(args) < 1:
        print("Uso: obss.py _convert input.tex [output.md] [it|en]", file=sys.stderr)
        return 2
    src = Path(args[0])
    if not src.is_file():
        print(f"ERRORE: {src} non trovato", file=sys.stderr)
        return 1
    text = convert_latex_to_markdown(src.read_text(encoding="utf-8"))
    if len(args) > 2:
        text = postprocess_markdown(text, args[2])
    if len(args) > 1:
        Path(args[1]).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_convert":
        sys.exit(_convert_cli(sys.argv[2:]))
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\nInterrotto", file=sys.stderr)
        sys.exit(130)
