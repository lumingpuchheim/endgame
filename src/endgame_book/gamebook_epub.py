"""A book of games (gamebook.py) as an ebook (EPUB 3), for Kindle Direct Publishing.

    python -m endgame_book.gamebook_epub gukesh-sindarov-2026
    (or scripts\\make_games.bat gukesh-sindarov-2026 --epub)

It reads the same LaTeX as the PDF (books/<book>/chapters/<book>.tex) and writes books/<book>/<title>.epub.
Build the PDF first: the boards come from the board cache, the index from the PDF's build, and the cover
is page 1 of the PDF.

What it shows as the PDF does: the moves in bold with the time spent on each, the boards with the
players' names and clocks above and below (Black above, White below, as on lichess), the side lines as
a tree, one step further in for each branch, the commentators' words, the Lesson boxes, the ideas
linked to the glossary, the score after each game, the bibliography, the glossary and the index.
What changes against the PDF: one column that the reader's device flows to its screen, no page numbers
(the index and the bibliography link to the places), and the margin notes "Top idea" stand under their
paragraph."""

import argparse
import html
import os
import re
import sys
from typing import Optional

from . import epub
from .epub import Converter, read_group, read_optional, strip_comments, typography, environment_body

SYMBOLS = {"egx": "×", "egequal": "=", "egunclear": "∞", "egwslight": "⩲", "egbslight": "⩱",
           "egwbetter": "±", "egbbetter": "∓", "egwwins": "+−", "egbwins": "−+",
           "egonly": "□", "egattack": "→", "textonehalf": "½"}

CSS = """
p.moves { font-weight: bold; font-size: 1.1em; margin: 1.4em 0 0.4em; }
span.clock { font-weight: normal; font-size: 0.75em; color: #666666; }
p.line { font-size: 0.9em; margin: 0 0 0.35em; }
p.l1 { margin-left: 1.5em; } p.l2 { margin-left: 3em; } p.l3 { margin-left: 4.5em; }
p.l4 { margin-left: 6em; } p.l5 { margin-left: 7.5em; } p.l6 { margin-left: 9em; }
div.lesson { background-color: #fdeee4; padding: 0.4em 0.7em; margin: 0.6em 0 0.9em; }
div.lesson p { margin: 0; }
b.lesson, b.accent { color: #c4501a; }
p.player { font-size: 0.9em; margin: 0.2em 0; text-align: center; }
blockquote { margin: 0.6em 1.5em; font-style: italic; }
"""


class GameBand:
    """What the EPUB writer needs to know of a book of games, in the shape of an endgame band."""
    def __init__(self, book: str, title: str):
        self.book, self.title = book, title
        self.folder = os.path.join("books", book)
        self.chapters = os.path.join(self.folder, "chapters")
        self.job = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-")       # as gamebook.py names the PDF
        self.job_two = self.job

    def describe(self) -> str:
        return self.title.replace("--", "–")


class GameConverter(Converter):
    """The game book's LaTeX: the endgame book's converter, plus the game book's own commands."""

    def reset(self):
        super().reset()
        self.clocks = None                  # \egclocks: the names and clocks for the next board
        self.matter = "main"

    def run(self):
        self.reset()
        self.include(os.path.join(self.band.chapters, self.band.book + ".tex"))
        self.flush()
        return self.chapters

    def include(self, path: str):
        full = os.path.join(self.root, path)
        if os.path.exists(full):
            text = strip_comments(open(full, encoding="utf-8").read())
            # the score after a game: {\color{ocre}\bfseries Score after game 5:} -> bold
            text = re.sub(r"\{\\color\{ocre\}\\bfseries\s*", r"\\egaccent{", text)
            text = re.sub(r"\{\\color\{\w+\}\\bfseries\s*", r"\\textbf{", text)
            text = re.sub(r"\{\\color\{\w+\}\\itshape\s*", r"\\textit{", text)
            self.convert(text)

    def command(self, name: str, text: str, pos: int) -> int:
        base = name.rstrip("*")
        arg = lambda p: read_group(text, p)
        if base in SYMBOLS:
            m = re.compile(r"(\{\})?").match(text, pos)
            self.emit("text", SYMBOLS[base])
            return m.end()
        if base == "chapter":               # a game is a chapter, without a number, as in the PDF
            return super().command("chapter*", text, pos)
        if base == "moves":
            value, pos = arg(pos)
            self.emit("block", f'<p class="moves">{self.inline(value)}</p>')
            return pos
        if base == "egaccent":            # bold in the book's colour, as the PDF's "Score after game 5:"
            value, pos = arg(pos)
            self.emit("text", f'<b class="accent">{self.inline(value)}</b>')
            return pos
        if base == "egclock":
            value, pos = arg(pos)
            self.emit("text", f' <span class="clock">({typography(value)})</span>')
            return pos
        if base == "egclocks":
            white, pos = arg(pos)
            white_left, pos = arg(pos)
            black, pos = arg(pos)
            black_left, pos = arg(pos)
            self.clocks = (white, white_left, black, black_left)
            return pos
        if base == "egline":
            depth, pos = read_optional(text, pos)
            value, pos = arg(pos)
            level = min(int(depth or 1), 6)
            self.emit("block", f'<p class="line l{level}">{self.inline(value)}</p>')
            return pos
        if base == "egquote":
            who, pos = arg(pos)
            said, pos = arg(pos)
            self.emit("text", f'<span class="sc">{self.inline(who)}</span>: <i>{self.inline(said)}</i>')
            return pos
        if base == "eglesson":
            value, pos = arg(pos)
            self.emit("block", f'<div class="lesson"><p><b class="lesson">Lesson.</b> {self.inline(value)}</p></div>')
            return pos
        if base == "egidea":
            value, pos = arg(pos)
            self.emit("top", self.inline(value))
            return pos
        if base in ("nocheck", "egbad", "myreflection"):
            value, pos = arg(pos)
            self.emit("text", self.inline(value))
            return pos
        if base == "mythoughts":
            value, pos = arg(pos)
            self.emit("text", f"<i>{self.inline(value)}</i>")
            return pos
        if base == "engine":
            value, pos = arg(pos)
            self.emit("text", f"<code>{self.inline(value)}</code>")
            return pos
        if base in ("egcheck", "color"):
            _v, pos = arg(pos)
            return pos
        if base in ("bfseries", "itshape", "egclocksnow"):
            return pos
        return super().command(name, text, pos)

    def _environment(self, env: str, body: str):
        if env == "quote":
            self.emit("block", f"<blockquote>{self.paragraphs(body)}</blockquote>")
        else:
            super()._environment(env, body)

    def diagram(self, fen: str, label: Optional[str]):
        """As the endgame book's, with the players and their clocks above and below the board."""
        clocks, self.clocks = self.clocks, None
        start = len(self.tokens)
        super().diagram(fen, label)
        if clocks:
            white, white_left, black, black_left = clocks
            kind, block = self.tokens[start]
            above = (f'<p class="player">• {typography(black)} <b>{typography(black_left)}</b></p>')
            below = (f'<p class="player">◦ {typography(white)} <b>{typography(white_left)}</b></p>')
            block = block.replace("<img ", above + "<img ", 1).replace("</div>", below + "</div>", 1)
            self.tokens[start] = (kind, block)


def write_game_epub(book: str, root: str = ".") -> str:
    from .gamebook import GAMES, _book_title
    title = _book_title(os.path.join(GAMES, book), book).replace("--", "–")
    band = GameBand(book, _book_title(os.path.join(GAMES, book), book))
    conv = GameConverter(band, "one", root)
    copyright_html = (f'<div class="copyright"><p>{html.escape(title)}</p>'
                      "<p>Copyright © 2026 Ming Lu</p></div>")
    blurb = os.path.join(GAMES, book, "description.txt")        # the store's description, also in the EPUB
    description = (re.sub(r"\s+", " ", open(blurb, encoding="utf-8").read()).strip()
                   if os.path.exists(blurb) else title)
    return epub.write_epub(band, "one", root, conv=conv, title=title, copyright_html=copyright_html,
                           description=description, extra_css=CSS,
                           cover_image=os.path.join(GAMES, book, "cover.jpg"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m endgame_book.gamebook_epub",
                                     description="Write a book of games as an EPUB.")
    parser.add_argument("book", help="the folder under games/, e.g. gukesh-sindarov-2026")
    args = parser.parse_args(argv)
    print(write_game_epub(args.book))
    return 0


if __name__ == "__main__":
    sys.exit(main())
