"""A lichess study (exported as PGN) as a book of games for the game book builder.

    python -m endgame_book.study_import <study.pgn> <book> [--players Gukesh Sindarov] [--title "..."]
    (or scripts\\import_study.bat ...)

Each game of the study whose players match --players becomes games/<book>/<name>.pgn (the moves with
their clock times and ! ? marks) and games/<book>/<name>.tex (the study's comments and side lines as
notes, in the format of gamebook.py: "@ <move>" and the text after that move). Boards are added where
the reader needs one: before long analysis, at the turning points (moves marked ?, ?? or !!) and before a move
that took more than 20 minutes. A comment that says the
player resigns ends the game there: what follows in the study is analysis and goes into the note.
Run it again after you change the study: the files are written anew from the study.
If the book's folder has a language.json ({comment as in the study: comment as in the book}), the comments
are printed in that wording; a comment you later change in the study is printed as you wrote it."""

import argparse
import io
import os
import re
import sys
from typing import List, Optional

import chess
import chess.pgn

from .gamebook import FIGURE, GAMES, _times_used

# PGN's evaluation signs, written out as words in the notes (the book keeps only ! ? !! ?? !? ?!)
EVAL = {10: "the position is equal", 13: "the position is unclear", 14: "White is slightly better",
        15: "Black is slightly better", 16: "White is better", 17: "Black is better", 18: "White is winning",
        19: "Black is winning", 40: "{side} has an attack"}
ONLY_MOVE = 7
MARK = {1: "!", 2: "?", 3: "!!", 4: "??", 5: "!?", 6: "?!"}
# people whose words the notes quote; "Leko: “...”" is shown as their own voice
SPEAKERS = {"Leko", "Svidler", "Niemann", "Sutovsky", "Ashley", "Carlsen", "Gukesh", "Sindarov", "Kramnik", "Giri", "Anish"}
LONG_LINE = 10          # a side line of this many half-moves or more ends with a board of its last position
DROP_HEADERS = ("StudyName", "ChapterName", "ChapterURL", "Annotator", "Orientation")
_RESULT_NOTE = re.compile(r"^\s*(1-0|0-1|1/2-1/2)\s+(White wins|Black wins|The game is a draw)\.\s*")
_SAN_IN_TEXT = re.compile(r"(?<![\w\\])(?:(\d+\.(?:\.\.)?)\s?)?([KQRBN])(x?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?)(?![\w])")


_NUMBERED_IN_TEXT = re.compile(r"(?<![\w.])(\d+\.(?:\.\.)?)\s?((?:\\[KQRBN] )?(?:[a-h]?x?[a-h][1-8](?:=[QRBN])?|O-O(?:-O)?)[+#]?)")


def _escape(text: str) -> str:
    """Plain text as LaTeX; moves like Rxf3 or 18. Bxh7 as in your notes (\\R xf3, 18.\\B xh7)."""
    boards = re.findall(r'\[FEN\s+"([^"]+)"\]', text)     # [FEN "..."] in a comment: a board
    text = re.sub(r'\s*\[FEN\s+"[^"]+"\]\s*', " @@BOARD@@ ", text)
    text = text.replace("\\", "/")
    for ch in "&%$#_{}":
        text = text.replace(ch, "\\" + ch)
    text = text.replace("~", "-").replace("^", "")

    text = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", text)       # **the point** in bold
    # [prophylaxis]: an idea; [index: Pin]: an index entry. The words they follow become a link to the
    # glossary, as in the endgame books, so the margin note does not come out of nowhere.
    text = _with_links(text)
    # what someone said: Leko: “...” in the commentators' own voice
    text = re.sub(r"\b((?:[A-Z][a-z]+ )?[A-Z][a-z]+):\s*(“[^”]*”)", lambda m: f"\\egquote{{{m.group(1)}}}{{{m.group(2)}}}"
                  if m.group(1).split()[-1] in SPEAKERS else m.group(0), text)
    text = _SAN_IN_TEXT.sub(lambda m: f"{m.group(1) or ''}\\{m.group(2)} {m.group(3)}", text)
    # a move named in the text ("didn't take 18. Bxh7 seriously") is not a line to check
    text = _NUMBERED_IN_TEXT.sub(lambda m: f"\\nocheck{{{m.group(1)}{m.group(2)}}}", text)
    for fen in boards:
        text = text.replace(" @@BOARD@@ ", f"\n\\diagram{{{fen}}}\n", 1)
    return text


# Your comments in better English: {comment as in the study: comment as in the book}, from the book's
# language.json. A comment you change in the study no longer matches and is printed as you wrote it.
EDITED: dict = {}
# Your notes added to a move that the study leaves without them: {"<game> <move>": text}, from the book's
# notes.json. Kept when the study is imported again.
ADDED: dict = {}
CURRENT = {"game": ""}           # the game being converted: "<name>|<comment>" in language.json is for it alone
WARNINGS: List[str] = []


def _glossary() -> dict:
    """{key: name} of the glossary entries (lib/glossary.tex)."""
    path = os.path.join("lib", "glossary.tex")
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    return dict(re.findall(r"\\newglossaryentry\{([^}]*)\}\{name=\{([^}]*)\}", text))


GLOSSARY = _glossary()


def _glossary_words() -> dict:
    """{key: {its words in lower case}}: the name without the kind in parentheses, and the text."""
    path = os.path.join("lib", "glossary.tex")
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    words = {}
    for key, name, shown in re.findall(r"\\newglossaryentry\{([^}]*)\}\{name=\{([^}]*)\}(?:,\s*text=\{([^}]*)\})?", text):
        words[key] = {w.strip().lower() for w in (re.sub(r"\s*\([^)]*\)\s*$", "", name), shown) if w.strip()}
    return words


GLOSSARY_WORDS = _glossary_words()


# Ideas that your endgame books index under another name: the game books use the same entry.
SAME_AS_ENDGAME_BOOK = {
    "wrong-bishop": "Theoretical draws!Wrong bishop and rook's pawn against king",
}


def _idea(key: str) -> str:
    """[prophylaxis] in a comment: an important idea, in the margin as a Top idea, linked to the glossary
    and in the index (e.g. under Strategy)."""
    name = GLOSSARY.get(key)
    if name is None:
        WARNINGS.append(f"[{key}] has no glossary entry in lib/glossary.tex")
        return f"\\egidea{{{key.replace('-', ' ')}}}\\index{{Ideas!{key.replace('-', ' ').capitalize()}}}"
    m = re.match(r"(.*?)\s*\(([^)]*)\)\s*$", name)
    entry, kind = (m.group(1), m.group(2)) if m else (name, "")
    entry = entry[:1].upper() + entry[1:]
    index = f"{kind[:1].upper() + kind[1:]}!{entry}" if kind else entry
    index = SAME_AS_ENDGAME_BOOK.get(key, index)
    return f"\\egidea{{\\term{{{key}}}}}\\index{{{index}}}"


# index entries whose glossary entry has another name
INDEX_GLOSSARY = {"Strategy!Do not weaken yourself": "do-not-weaken", "Pawn!Breakthrough": "pawn-breakthrough", "Perpetual check": "perpetual-check-tactics"}
_WINDOW_END = re.compile(r"(?:[.!?:;]\s|\{|\n|“|”)")


def _glossary_key(entry: str) -> Optional[str]:
    """The glossary key of an index entry ('Practical play!Process of elimination' -> 'process-of-elimination')."""
    if entry in INDEX_GLOSSARY:
        return INDEX_GLOSSARY[entry]
    leaf = entry.split("!")[-1].strip().lower()
    for key, words in GLOSSARY_WORDS.items():
        if leaf in words:
            return key
    return None


def _link(before: str, key: str) -> str:
    """The words just before a marker, as a link to the glossary entry: the entry's own words if the
    sentence has them ('process of elimination', 'prophylactic'), else the end of the sentence."""
    starts = [0] + [m.end() for m in _WINDOW_END.finditer(before)]
    k = len(starts) - 1
    while k > 0 and not re.search(r"\w", before[starts[k]:]):     # “... waiting move.” [index]: the quote
        k -= 1
    start = starts[k]
    window = before[start:]
    if k < len(starts) - 1:
        window = before[start:starts[k + 1]]
        tail = before[starts[k + 1]:]
    else:
        tail = ""
    if not window.strip() or "\\" in window.replace("\\textbf", ""):
        return before
    found = None
    for phrase in sorted(GLOSSARY_WORDS.get(key, ()), key=len, reverse=True):
        m = list(re.finditer(r"\b" + re.escape(phrase) + r"\w*", window, re.I))
        if m:
            found = (m[-1].start(), m[-1].end())
            break
    if found is None:                              # 'force matters', 'worst piece': the entry's words, by their stems
        for phrase in GLOSSARY_WORDS.get(key, ()):
            words = phrase.split()
            for size in range(len(words), 1, -1):
                for first in range(len(words) - size, -1, -1):
                    part = words[first:first + size]
                    if not any(len(w) >= 5 for w in part):
                        continue
                    pattern = r"\b" + r"\w*\s+".join(re.escape(w[:max(4, len(w) - 3)] if len(w) >= 5 else w)
                                                    for w in part) + r"\w*"
                    m = list(re.finditer(pattern, window, re.I))
                    if m:
                        found = (m[-1].start(), m[-1].end())
                        break
                if found:
                    break
            if found:
                break
    if found is None:                              # 'prophylactic', 'pinned', 'weaknesses': a word of the entry
        for phrase in GLOSSARY_WORDS.get(key, ()):
            for word in phrase.split():
                if len(word) >= 5:
                    stem = word[:max(4, len(word) - 3)]
                    m = list(re.finditer(r"\b" + re.escape(stem) + r"\w*", window, re.I))
                    if m:
                        found = (m[-1].start(), m[-1].end())
                        break
            if found:
                break
    if found is None:                              # the end of the sentence: at most eight words
        words = list(re.finditer(r"\S+", window))
        if not words:
            return before
        first = words[0] if len(words) <= 8 else words[-4]
        found = (first.start(), words[-1].end())
    a, b = found
    return before[:start] + window[:a] + "\\termas{" + key + "}{" + window[a:b] + "}" + window[b:] + tail


def _with_links(text: str) -> str:
    out, pos = "", 0
    for m in re.finditer(r"\s*\[(?:([a-z][a-z-]*)|index:\s*([^\]]+))\]", text):
        before = out + text[pos:m.start()]
        if m.group(1):                              # [prophylaxis]
            key = m.group(1)
            out = (_link(before, key) if key in GLOSSARY else before) + _idea(key)
        else:                                       # [index: Pin]
            entry = m.group(2).strip()
            key = _glossary_key(entry)
            out = (_link(before, key) if key else before) + f"\\index{{{entry}}}"
        pos = m.end()
    return out + text[pos:]


def comment_text(node: chess.pgn.GameNode) -> str:
    """The comment without [%clk] and other commands, as paragraphs of LaTeX."""
    text = re.sub(r"\[%[^\]]*\]", "", node.comment or "").strip()
    text = EDITED.get(f"{CURRENT['game']}|{text}", EDITED.get(text, text))
    if isinstance(node, chess.pgn.ChildNode) and node.is_mainline():   # notes.json: your text added to this move
        board = node.parent.board()
        label = f"{board.fullmove_number}{'.' if board.turn else '...'}{board.san(node.move)}"
        added = ADDED.get(f"{CURRENT['game']} {label}")
        if added:
            text = (text + "\n" + added).strip()
    text = _RESULT_NOTE.sub("", text.strip()).strip()
    paragraphs = [p.strip() for p in re.split(r"\s*\n\s*", text) if p.strip()]
    out, takeaways = [], None
    for p in paragraphs:
        if takeaways is not None and p.startswith("- "):
            takeaways.append(_escape(p[2:]))
            continue
        if p.lower().startswith("takeaways:"):
            takeaways = []
            continue
        if p.lower().startswith("lesson:"):           # a lesson for chess and for life: in a box
            out.append(f"\\eglesson{{{_escape(p[len('lesson:'):].strip())}}}")
            continue
        out.append(_escape(p))
    if takeaways:                                      # "Takeaways:" and "- ..." lines: the game's summary
        out.append("\\subsection*{What I take away}\n\\begin{itemize}\n"
                   + "\n".join(f"\\item {t}" for t in takeaways) + "\n\\end{itemize}")
    return "\n\n".join(out)


def _san(board: chess.Board, node: chess.pgn.ChildNode) -> str:
    san = board.san(node.move)
    san = (FIGURE[san[0]] + san[1:] if san[0] in FIGURE else san).replace("#", "\\#")
    marks = "".join(MARK[n] for n in sorted(node.nags) if n in MARK)
    return san + marks


def verdict(board: chess.Board, node: chess.pgn.ChildNode) -> str:
    """The evaluation sign of a move as a sentence, e.g. 'White is slightly better.'; '' if none."""
    side = "White" if board.turn else "Black"          # the side that made the move
    words = (["the only move"] if ONLY_MOVE in node.nags else []) + \
        [EVAL[n].format(side=side) for n in sorted(node.nags) if n in EVAL]
    return " ".join(w[0].upper() + w[1:] + "." for w in words)


def line_text(start: chess.pgn.ChildNode) -> str:
    """A side line from `start` on, with its comments, and its own side lines in parentheses right after
    the move they replace, as in PGN."""
    out: List[str] = []
    node, resume, subs = start, True, []
    while True:
        board = node.parent.board()
        number = f"{board.fullmove_number}." if board.turn else (f"{board.fullmove_number}..." if resume else "")
        out.append(number + _san(board, node))
        resume = False
        said = verdict(board, node)
        text = comment_text(node)
        if said or text:
            out[-1] += ":"                  # so that a word of the comment is not read as the next move
            out.append(" ".join(t for t in (said, text.replace("\n\n", " ")) if t))
            resume = True
        if subs:
            out += subs
            resume = True
        if not node.variations:
            return " ".join(out)
        subs = [f"({line_text(v)})" for v in node.variations[1:]]
        if subs:
            out[-1] = out[-1].rstrip(":")
        node = node.variations[0]


def _count(node: chess.pgn.GameNode) -> int:
    return 1 + sum(_count(child) for child in node.variations)


LONG_NOTE = 600          # a note this long (in characters) is a long discussion: a board before the move
LONG_THINK = 20 * 60     # a move that took longer than this gets a board of the position before it


def _needs_board(node: chess.pgn.ChildNode, has_next: bool, since_last: int) -> bool:
    """A board where the reader needs one: before long analysis (side lines of 8 half-moves or more in
    all), and at the turning points of the game (a move marked ?, ?? or !!, or the next one). Not within
    six half-moves of the previous board, unless the move is a turning point."""
    analysis = sum(_count(v) for v in node.variations[1:]) if has_next else 0
    nxt = node.variations[0] if node.variations else None
    turning = any(n in (2, 3, 4) for n in node.nags) or (nxt is not None and any(n in (2, 3, 4) for n in nxt.nags))
    if turning:
        return since_last >= 2
    return analysis >= 8 and since_last >= 6


def _side(start: chess.pgn.ChildNode) -> str:
    """A side line as a tree: the line runs to where it branches; there all the possible moves follow,
    each in its own paragraph, one step further in, the line's own continuation first. A board where a
    long line ends."""
    out = []
    for depth, text in _tree(start, 1):
        # no bold headline inside a side line: there it would stand in the middle of the text
        text = re.sub(r"\\textbf\{([^{}]*)\}", r"\1", text)      # each line is its own paragraph: no full stop needed
        out.append(f"\\egline{{{text}}}" if depth == 1 else f"\\egline[{depth}]{{{text}}}")
    return "\n".join(out) + _end_board(start)


def _measured(body: List[str], pairs: list) -> int:
    """A note's length, its side lines counted as one paragraph each (the layout before the tree)."""
    text = "\n\n".join(body)
    for tree, one in pairs:
        text = text.replace(tree, one, 1)
    return len(text)


def _side_inline(start: chess.pgn.ChildNode) -> str:
    """A side line in one paragraph, its branches in parentheses: only to measure a note's length."""
    text = re.sub(r"\\textbf\{([^{}]*)\}", r"\1", line_text(start))
    return f"\\egline{{{_closed(text)}}}" + _end_board(start)


def _tree(start: chess.pgn.ChildNode, depth: int) -> List[tuple]:
    """[(depth, text)]: the line from `start` until it branches, then each branch one level deeper."""
    out: List[str] = []
    node, resume = start, True
    while True:
        board = node.parent.board()
        number = f"{board.fullmove_number}." if board.turn else (f"{board.fullmove_number}..." if resume else "")
        out.append(number + _san(board, node))
        resume = False
        said = verdict(board, node)
        text = comment_text(node)
        if said or text:
            out[-1] += ":"                  # so that a word of the comment is not read as the next move
            out.append(" ".join(t for t in (said, text.replace("\n\n", " ")) if t))
            resume = True
        if not node.variations:
            return [(depth, " ".join(out))]
        if len(node.variations) > 1:        # a branch: every possible move, one level deeper
            paragraphs = [(depth, " ".join(out))]
            for child in node.variations:
                paragraphs += _tree(child, depth + 1)
            return paragraphs
        node = node.variations[0]


def _end_board(start: chess.pgn.ChildNode) -> str:
    """After a long side line, a board of where it ends."""
    node, plies = start, 1
    while node.variations:
        node, plies = node.variations[0], plies + 1
    return f"\n\n\\diagram{{{node.board().fen()}}}" if plies >= LONG_LINE else ""


def _closed(line: str) -> str:
    """A line ends with a full stop, so that the next one is not read as its continuation."""
    line = line.rstrip()
    return line if line[-1:] in ".!?)" and not re.search(r"\d\.\S*[!?]$|[a-h][1-8][!?]+$", line) else line + "."


def _last_name(name: str) -> str:
    """'Sindarov, Javokhir' -> 'Sindarov'; 'Gukesh D' -> 'Gukesh'; 'Magnus Carlsen' -> 'Carlsen'."""
    if "," in name:
        return name.split(",")[0].strip()
    parts = name.split()
    if len(parts) == 2 and len(parts[1]) == 1:
        return parts[0]
    return parts[-1] if parts else name


def _display(name: str) -> str:
    """'Sindarov, Javokhir' -> 'J. Sindarov'; 'Gukesh D' -> 'D. Gukesh'."""
    if "," in name:
        last, first = [p.strip() for p in name.split(",", 1)]
        return f"{first[:1]}. {last}"
    parts = name.split()
    if len(parts) == 2 and len(parts[1]) == 1:          # 'Gukesh D'
        return f"{parts[1]}. {parts[0]}"
    return f"{parts[0][:1]}. {' '.join(parts[1:])}" if len(parts) > 1 else name


def convert(game: chess.pgn.Game, event_short: str) -> tuple:
    """(name, pgn text, notes text) for one game of the study."""
    h = game.headers
    year = (h.get("UTCDate") or h.get("Date") or "????")[:4]
    rnd = h.get("Round", "").split(".")[0]
    white, black = _last_name(h.get("White", "")), _last_name(h.get("Black", ""))
    name = f"{white}-{black}-{year}" + (f"-game{rnd}" if rnd.isdigit() else "")
    name = re.sub(r"[^a-z0-9-]", "", name.lower())
    CURRENT["game"] = name

    # the game ends where a comment says the player resigns; the rest is analysis
    mainline = list(game.mainline())
    cut = None
    for i, node in enumerate(mainline):
        if re.search(r"\bresigns?\b", node.comment or "", re.I) and i + 1 < len(mainline):
            cut = i
            break

    notes = [f"% {_display(h.get('White', ''))} - {_display(h.get('Black', ''))}, {event_short}: notes from the lichess "
             f"study, written by study_import.py (run it again after changing the study)."]
    title = (f"Game {rnd}: " if rnd.isdigit() else "") + f"{_display(h.get('White', ''))} -- {_display(h.get('Black', ''))}"
    notes.append(f"@ title | {title}")
    start = comment_text(game)
    if start:
        notes += ["", "@ start", start]
    last = cut if cut is not None else len(mainline) - 1
    last_board = -99
    end_text = ""
    # each move's note: its evaluation, its comment, then the other moves that were possible instead of
    # it (as in PGN: 1.e4 (1.d4 is another possibility)); a board goes into the note before, where
    # those side lines start
    bodies, boards = [], [False] * (last + 1)
    inline: List[list] = []
    for i in range(last + 1):
        node = mainline[i]
        board = node.parent.board()
        parts = []
        said = verdict(board, node)
        if ONLY_MOVE in node.nags or said:
            move = f"{board.fullmove_number}{'.' if board.turn else '...'}{_san(board, node)}"
            only = ONLY_MOVE in node.nags
            rest = said.split(". ", 1)[1] if only and ". " in said else ("" if only else said)
            parts.append(" ".join(t for t in (f"{move} is the only move." if only else "",
                                              f"After {move}: {rest[0].lower() + rest[1:]}" if rest else "") if t))
        text = comment_text(node)
        if text:
            parts.append(text)
        alternatives = node.parent.variations[1:]
        parts += [_side(v) for v in alternatives]
        # to measure the discussion as one paragraph per side line (as before the tree), so that the
        # layout of the side lines does not change where boards go
        inline.append([(_side(v), _side_inline(v)) for v in alternatives])
        if i == last and node.variations:          # after the last move: what the study goes on with is analysis
            parts.append(_side(node.variations[0]))
        elif i == last and text and not alternatives:
            parts.pop()                             # the comment on the last move sums up the game:
            end_text = text                         # it goes after the result
        if any("\\diagram{" in part for part in parts) and not (i == last and end_text):
            # a board from a side line or a comment: show the game's position again, so the reader
            # knows where the game stands before its next move
            parts.append("\\egclocksnow\n\\diagram{" + node.board().fen() + "}")
        bodies.append(parts)
        if i > 0 and _needs_board(mainline[i - 1], True, i - 1 - last_board):
            boards[i - 1] = True
            last_board = i - 1
    # a long discussion of a move (its note of LONG_NOTE characters or more): the position before it,
    # unless the reader has just seen it
    for i in range(1, last + 1):
        if _measured(bodies[i], inline[i]) >= LONG_NOTE and not boards[i - 1] \
                and "\\egclocksnow" not in "".join(bodies[i - 1]):
            boards[i - 1] = True
    # a long think (more than LONG_THINK seconds on one move): the position the player was looking at
    for ply, spent in _times_used(game).items():
        if spent > LONG_THINK and 0 < ply <= last:
            boards[ply - 1] = True
    for i in range(last + 1):
        node = mainline[i]
        board = node.parent.board()
        label = f"{board.fullmove_number}{'.' if board.turn else '...'}{board.san(node.move)}"
        if bodies[i] or boards[i]:
            notes += ["", f"@ {label}" + (" | board" if boards[i] else "")] + (["\n\n".join(bodies[i])] if bodies[i] else [])

    # the game's summary ("What I take away") goes after the result, wherever the comment stood
    for i, note in enumerate(notes):
        cut_at = note.find("\\subsection*{What I take away}")
        if cut_at > 0 and not end_text:
            stop = note.index("\\end{itemize}", cut_at) + len("\\end{itemize}")
            end_text = note[cut_at:stop]
            notes[i] = (note[:cut_at].rstrip() + "\n\n" + note[stop:].lstrip()).strip()
    if end_text:
        notes += ["", "@ end", end_text]

    # the moves of the game, with clocks and ! ? marks
    copy = chess.pgn.Game()
    for key, value in h.items():
        if key not in DROP_HEADERS:
            copy.headers[key] = value
    target = copy
    for node in mainline[:last + 1]:
        target = target.add_variation(node.move, nags={n for n in node.nags if n in MARK})
        clock = node.clock()
        if clock is not None:
            target.set_clock(clock)
    pgn = copy.accept(chess.pgn.StringExporter(headers=True, variations=False, comments=True))
    return name, pgn + "\n", "\n".join(notes) + "\n"


_MARKS = {"!": 1, "?": 2, "!!": 3, "??": 4, "!?": 5, "?!": 6}


def _add_marks(game, path: str) -> None:
    """marks.txt in the book's folder: ! ? marks you add, one per line, "<game> <move> <mark>", e.g.
    "gukesh-sindarov-2026-game12 33...Qe2+ !!". Kept when the study is imported again."""
    if not os.path.exists(path):
        return
    name = None
    for line in open(path, encoding="utf-8"):
        parts = line.split()
        if len(parts) != 3 or line.startswith("#") or parts[2] not in _MARKS:
            continue
        if name is None:
            name = convert(game, "")[0]                  # the game's name, as the book knows it
        if parts[0] != name:
            continue
        for node in game.mainline():
            board = node.parent.board()
            label = f"{board.fullmove_number}{'.' if board.turn else '...'}{board.san(node.move)}"
            if label == parts[1]:
                node.nags = {n for n in node.nags if n not in _MARKS.values()} | {_MARKS[parts[2]]}
                break
        else:
            WARNINGS.append(f"marks.txt: {parts[0]} {parts[1]}: no such move in the game")


def _with_boards(notes: str, path: str, name: str, game=None) -> str:
    """boards.txt in the book's folder: boards you asked for, one per line, "<game> <move>", e.g.
    "gukesh-sindarov-2026-game6 21...Nac4": a board after that move (before the next one). A move that is
    not in the game but starts a side line ("gukesh-sindarov-2026-game10 25.a4"): the game's position,
    with the clocks, just before that side line. Kept when the study is imported again."""
    if not os.path.exists(path):
        return notes
    wanted = [line.split()[1] for line in open(path, encoding="utf-8")
              if len(line.split()) == 2 and line.split()[0] == name and not line.startswith("#")]
    lines = notes.split("\n")
    for label in wanted:
        at = next((k for k, l in enumerate(lines) if l.split(" |")[0] == f"@ {label}"), None)
        side = _side_line_board(label, game) if at is None and game is not None else None
        if side:
            start, board = side
            k = next((k for k, l in enumerate(lines) if l.startswith(start)), None)
            if k is not None:
                lines[k:k] = [board, ""]
            else:
                WARNINGS.append(f"boards.txt: {name} {label}: no such move or side line")
        elif at is None:
            lines += ["", f"@ {label} | board"]
        elif "board" not in lines[at]:
            lines[at] = f"@ {label} | board"
    return "\n".join(lines)


def _side_line_board(label: str, game) -> Optional[tuple]:
    """For "25.a4", a side line instead of White's 25th move: (how the side line starts in the notes,
    the game's position before that move with both clocks). None if the game never reaches that move."""
    m = re.match(r"(\d+)(\.\.\.|\.)(\S+)$", label)
    if not m:
        return None
    number, white, san = int(m.group(1)), m.group(2) == ".", m.group(3)
    left, board_node = {True: None, False: None}, game
    for node in game.mainline():
        before = node.parent.board()
        if before.fullmove_number == number and before.turn == white:
            board_node = node.parent
            break
        if node.clock() is not None:
            left[before.turn] = node.clock()
    else:
        return None
    from .gamebook import _left, _surname
    piece = re.sub(r"^([KQRBN])", r"\\\1 ", san)
    start = "\\egline{" + f"{number}{m.group(2)}{piece}"
    board = ""
    if left[True] is not None and left[False] is not None:
        board = (f"\\egclocks{{{_surname(game.headers.get('White', ''))}}}{{{_left(left[True])}}}"
                 f"{{{_surname(game.headers.get('Black', ''))}}}{{{_left(left[False])}}}\n")
    return start, board + "\\diagram{" + board_node.board().fen() + "}"


def _with_before(notes: str, path: str) -> str:
    """before/<game>.tex in the book's folder: your own text at the start of that game, before the
    study's first comment. It is kept when the study is imported again."""
    if not os.path.exists(path):
        return notes
    text = "\n".join(l for l in open(path, encoding="utf-8").read().strip().split("\n")
                     if not l.startswith("%"))
    lines = notes.split("\n")
    if "@ start" in lines:
        i = lines.index("@ start")
        lines[i + 1:i + 1] = [text, ""]
    else:
        i = next(k for k, l in enumerate(lines) if l.startswith("@ title"))
        lines[i + 1:i + 1] = ["", "@ start", text]
    return "\n".join(lines)


def run(pgn_path: str, book: str, players: List[str], title: Optional[str], event_short: str) -> int:
    folder = os.path.join(GAMES, book)
    os.makedirs(folder, exist_ok=True)
    added = os.path.join(folder, "notes.json")
    if os.path.exists(added):
        import json
        with open(added, encoding="utf-8") as handle:
            ADDED.update(json.load(handle))
    edits = os.path.join(folder, "language.json")
    if os.path.exists(edits):
        import json
        with open(edits, encoding="utf-8") as handle:
            EDITED.update(json.load(handle))
    names = []
    with open(pgn_path, encoding="utf-8") as handle:
        while True:
            game = chess.pgn.read_game(handle)
            if game is None:
                break
            who = (game.headers.get("White", "") + " " + game.headers.get("Black", "")).lower()
            if players and not all(p.lower() in who for p in players):
                continue
            _add_marks(game, os.path.join(folder, "marks.txt"))
            name, pgn, notes = convert(game, event_short)
            notes = _with_before(notes, os.path.join(folder, "before", name + ".tex"))
            notes = _with_boards(notes, os.path.join(folder, "boards.txt"), name, game)
            for ext, text in ((".pgn", pgn), (".tex", notes)):
                with open(os.path.join(folder, name + ext), "w", encoding="utf-8") as out:
                    out.write(text)
            names.append(name)
            print(f"written   {os.path.join(folder, name)}.pgn and .tex")
    with open(os.path.join(folder, "games.txt"), "w", encoding="utf-8") as out:
        out.write("# The games of this book, in order: one name per line (name.pgn and name.tex).\n")
        out.write("".join(n + "\n" for n in names))
    if title:
        with open(os.path.join(folder, "title.tex"), "w", encoding="utf-8") as out:
            out.write(f"\\newcommand{{\\gbtitle}}{{{title}}}\n"
                      "\\newcommand{\\gbchapters}{}   % each game is a chapter\n"
                      "\\newcommand{\\gballgames}{}   % every game of the study, with or without comments\n")
    for warning in dict.fromkeys(WARNINGS):
        print("warning   " + warning)
    print(f"{len(names)} games in {folder}. Build the book with: scripts\\make_games.bat {book}")
    return 0 if names else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m endgame_book.study_import",
                                     description="Turn a lichess study (PGN) into a book of games.")
    parser.add_argument("pgn", help="the study, downloaded from lichess as PGN")
    parser.add_argument("book", help="the folder under games/ to write, e.g. gukesh-sindarov-2026")
    parser.add_argument("--players", nargs="*", default=[], help="only games of these players, e.g. Gukesh Sindarov")
    parser.add_argument("--title", help="the book's title")
    parser.add_argument("--event", default="World Championship 2026", help="the event as the headings show it")
    args = parser.parse_args(argv)
    return run(args.pgn, args.book, args.players, args.title, args.event)


if __name__ == "__main__":
    sys.exit(main())
