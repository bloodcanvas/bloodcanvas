"""Finds comments that are not in English. CONTRIBUTING.md has the rule.

Words for people, such as button texts, are strings and are not checked. A comment may quote them inside
backticks, double quotes or Chinese quotation marks.

    python3 -B tools/comments.py            every tracked file
    python3 -B tools/comments.py app/a.blood
"""
import argparse
import io
from pathlib import Path
import re
import subprocess
import sys
import tokenize


ROOT = Path(__file__).resolve().parent.parent
# Han, kana, Hangul, and the punctuation and full-width forms that go with them.
FOREIGN = re.compile("[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]")
QUOTED = re.compile("`[^`]*`|\"[^\"]*\"|\u201c[^\u201d]*\u201d|\u300c[^\u300d]*\u300d")

# One alternative per thing that can hold a comment mark without being a comment, then the comments themselves.
STRING = r'"(?:\\.|[^"\\])*"' + r"|'(?:\\.|[^'\\\n])*'"
C_LIKE = re.compile(rf"(?P<skip>{STRING}|`(?:\\.|[^`\\])*`)|(?P<comment>//[^\n]*|/\*.*?\*/)", re.S)
HTML = re.compile(rf"(?P<skip>{STRING})|(?P<comment><!--.*?-->|/\*.*?\*/|(?<![:\w])//[^\n]*)", re.S)
SHELL = re.compile(rf"(?P<skip>{STRING}|\\.)|(?P<comment>(?:^|(?<=\s))#[^\n]*)", re.S | re.M)
KINDS = {".blood": C_LIKE, ".swift": C_LIKE, ".m": C_LIKE, ".js": C_LIKE, ".cjs": C_LIKE, ".html": HTML, ".sh": SHELL}


def python_comments(text):
    """Comments and docstrings, as (line, text)."""
    fresh = True
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type == tokenize.COMMENT:
            yield t.start[0], t.string
        elif t.type == tokenize.STRING and fresh:
            yield t.start[0], re.sub(r"""(?s)^\w*("{3}|'{3}|"|')(.*)\1$""", r"\2", t.string)
        if t.type not in (tokenize.COMMENT, tokenize.NL):
            fresh = t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING)


def comments(text, suffix):
    if suffix == ".py":
        yield from python_comments(text)
        return
    for m in KINDS[suffix].finditer(text):
        if m.group("comment"):
            yield text.count("\n", 0, m.start()) + 1, m.group("comment")


def findings(text, suffix):
    """The lines of comments that hold something other than English, as (line, text)."""
    out = []
    for first, comment in comments(text, suffix):
        plain = QUOTED.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), comment)
        for i, (line, shown) in enumerate(zip(plain.split("\n"), comment.split("\n"))):
            if FOREIGN.search(line):
                out.append((first + i, shown.strip()))
    return out


def tracked():
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [ROOT / n for n in names.decode().split("\0") if n]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Find comments that are not in English.")
    parser.add_argument("files", nargs="*", type=Path)
    found = 0
    for path in parser.parse_args(argv).files or tracked():
        if path.suffix not in KINDS and path.suffix != ".py" or not path.is_file():
            continue
        for line, text in findings(path.read_text(encoding="utf-8"), path.suffix):
            found += 1
            print(f"{path}:{line}: write this comment in English: {text}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
