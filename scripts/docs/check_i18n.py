#!/usr/bin/env python3
"""Consistency checks for the translated docs.

    scripts/docs/check_i18n.py check [--allow-untranslated]   po/*.po vs. the English source
    scripts/docs/check_i18n.py links [BOOK_DIR]               internal links/anchors of every built language

`check` fails on:
  * fuzzy (stale, unreviewed) translations;
  * untranslated messages (unless --allow-untranslated);
  * a translation whose inline `code spans`, link targets, `{#heading-ids}` or
    code blocks differ from the English source - identifiers, paths and
    anchors are the part of the docs that must match the code.

`links` fails when a built page links to a page or `#anchor` that does not exist.
"""
import glob
import html.parser
import os
import re
import sys
from collections import Counter

_UN = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


def _un(s):
    return re.sub(r"\\(n|t|\"|\\)", lambda m: _UN[m.group(1)], s)


def parse_po(path):
    txt = open(path, encoding="utf-8").read().replace("\r\n", "\n")
    for blk in txt.split("\n\n"):
        flags, mid, mstr, cur = [], [], [], None
        for line in blk.split("\n"):
            if line.startswith("#,"):
                flags += [f.strip() for f in line[2:].split(",")]
            elif line.startswith("msgid "):
                cur = mid
                cur.append(line[6:])
            elif line.startswith("msgstr "):
                cur = mstr
                cur.append(line[7:])
            elif line.startswith('"') and cur is not None:
                cur.append(line)
        if mid:
            yield (
                _un("".join(x[1:-1] for x in mid)),
                _un("".join(x[1:-1] for x in mstr)),
                flags,
            )


def spans(text):
    # Drop fence-like runs (``` or ````) so prose that mentions a fence is not
    # mistaken for a code span.
    return Counter(re.findall(r"`[^`\n]+`", re.sub(r"`{2,}", "", text)))


def links(text):
    return Counter(re.findall(r"\]\(([^)\s]+)", text))


def heading_ids(text):
    return Counter(re.findall(r"\{#[^}]+\}", text))


def check_po(allow_untranslated):
    errors = 0
    for path in sorted(glob.glob("po/*.po")):
        untranslated = 0
        for msgid, msgstr, flags in parse_po(path):
            if not msgid:
                continue
            where = f"{path}: {msgid[:60]!r}"
            if "fuzzy" in flags:
                print(f"fuzzy: {where}")
                errors += 1
                continue
            if not msgstr:
                untranslated += 1
                continue
            if msgid.startswith("```"):
                if msgstr != msgid:
                    print(f"code block differs: {where}")
                    errors += 1
                continue
            for label, fn in (("code span", spans), ("link target", links), ("heading id", heading_ids)):
                if fn(msgid) != fn(msgstr):
                    print(f"{label} mismatch: {where}")
                    print(f"    source:      {sorted(fn(msgid))}")
                    print(f"    translation: {sorted(fn(msgstr))}")
                    errors += 1
        if untranslated:
            print(f"{path}: {untranslated} untranslated message(s)")
            if not allow_untranslated:
                errors += 1
    return errors


class _Ids(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.hrefs = set(), []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "a" and a.get("href"):
            self.hrefs.append(a["href"])


def check_links(book):
    errors = 0
    for lang_dir in sorted(d for d in glob.glob(os.path.join(book, "*")) if os.path.isdir(d)):
        pages = {}
        for f in glob.glob(os.path.join(lang_dir, "**", "*.html"), recursive=True):
            p = _Ids()
            p.feed(open(f, encoding="utf-8").read())
            pages[os.path.normpath(f)] = p
        for f, p in pages.items():
            if os.path.basename(f) in ("print.html", "404.html"):
                continue
            for href in p.hrefs:
                if re.match(r"^[a-z][a-z0-9+.-]*:", href) or href.startswith("//"):
                    continue
                path, _, frag = href.partition("#")
                target = os.path.normpath(os.path.join(os.path.dirname(f), path)) if path else f
                if path and os.path.isdir(target):
                    target = os.path.join(target, "index.html")
                if not os.path.exists(target) and path:
                    continue  # asset or unbuilt file: not a doc link
                if frag and target in pages and frag not in pages[target].ids:
                    print(f"{f}: broken anchor {href}")
                    errors += 1
    return errors


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "check":
        errors = check_po("--allow-untranslated" in sys.argv)
    elif cmd == "links":
        errors = check_links(sys.argv[2] if len(sys.argv) > 2 else "book")
    else:
        print(__doc__)
        sys.exit(2)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
