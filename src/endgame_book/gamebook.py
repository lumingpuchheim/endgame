"""Books of whole games with your own comments, e.g. "Grandmaster Plays" (chapter 6 of myChessNotebook).

    python -m endgame_book.gamebook grandmaster-plays      (or scripts\\make_games.bat grandmaster-plays)

A book is a folder games/<book>/ with
- games.txt      the games in order, one name per line;
- <name>.pgn     the game's moves (from the PGN the game is played through, so the moves are always legal);
- <name>.tex     your comments: a line "@ <move>" (e.g. "@ 7...d6", "@ 24.Qb5 | board") and below it the
                 text that follows that move ("| exercise" instead of "| board": the board is marked as an
                 exercise for later use; in the book it is an ordinary board); "@ title | <heading>" for the game's heading, "@ end" for
                 text after the last move. Write variations as in the endgame notes: 7...O-O 8.c5, pieces
                 as \\K \\Q \\R \\B \\N, side lines in parentheses;
- intro.tex      the chapter's introduction (optional); title.tex: \\newcommand{\\gbtitle}{...} (optional).
- epilogue.tex   your text after the games (optional), e.g. a closing chapter of your own.

The builder plays every game and every variation in your comments on a board and reports each move that
cannot be played, with the line it is in, before anything is compiled. Boards are drawn once by the board
cache (output/boards). Library units (lib/, \\uses{name}, \\term{name}) are put before the first game
that uses them, as in the endgame books. The PDF is books/<book>/<Book>.pdf."""

import argparse
import os
import re
import shutil
import sys
from typing import Dict, List, Optional, Tuple

import chess
import chess.pgn

from . import boards, compile as tex, library
from .notecheck import plain, runs_of_moves, bare_move

GAMES = "games"
NAG = {1: "!", 2: "?", 3: "!!", 4: "??", 5: "!?", 6: "?!",
       # evaluation signs, e.g. from a lichess study: macros defined in MAIN
       7: " \\egonly", 10: " \\egequal", 13: " \\egunclear", 14: " \\egwslight", 15: " \\egbslight",
       16: " \\egwbetter", 17: " \\egbbetter", 18: " \\egwwins", 19: " \\egbwins", 40: " \\egattack"}
FIGURE = {"K": "\\K ", "Q": "\\Q ", "R": "\\R ", "B": "\\B ", "N": "\\N "}


class Note:
    def __init__(self, label: str, board: bool):
        self.label, self.board, self.lines = label, board, []
        self.exercise = False           # "| exercise": a board to use as an exercise later; printed as a board

    @property
    def text(self) -> str:
        return "\n".join(self.lines).strip()


def read_notes(path: str) -> Tuple[str, List[Note]]:
    """(title, notes in file order) from a game's .tex file."""
    title, notes, current = "", [], None
    if not os.path.exists(path):
        return title, notes
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.rstrip("\n")
            if line.startswith("@"):
                head, _, option = line[1:].partition("|")
                head, option = head.strip(), option.strip()
                if head == "title":
                    title, current = option, None
                    continue
                words = option.split()
                current = Note(head, "board" in words or "exercise" in words)
                current.exercise = "exercise" in words
                notes.append(current)
            elif current is not None and not line.lstrip().startswith("%"):
                current.lines.append(line)
    return title, notes


def label_of(board: chess.Board, move: chess.Move) -> str:
    return f"{board.fullmove_number}{'.' if board.turn else '...'}{board.san(move)}"


def key(label: str) -> str:
    """'24...Rfxf4?' and '24...Rfxf4' are the same move."""
    return re.sub(r"[?!+#]+$", "", label.replace(" ", ""))


def figurines(san: str) -> str:
    return FIGURE[san[0]] + san[1:] if san[0] in FIGURE else san


# ---------------------------------------------------------------------------------------------
# Checking the moves of your comments
# ---------------------------------------------------------------------------------------------

class Problem(str):
    """A problem in a comment, as text for the report; .move is the move to mark in the book
    (e.g. '14...Nc5'), .first the first move of its line."""
    move = ""
    first = ""


def _problem(text: str, move: str, first: str) -> Problem:
    p = Problem(text)
    p.move, p.first = move, first
    return p


def _tree_as_parentheses(text: str) -> str:
    """Side lines as a tree (\\egline[2]{...}: a branch, one step further in, of the line above it) are
    checked as if the branches stood in parentheses, as in PGN: each branch starts where the line it
    branches off stops."""
    out, pos, opened = [], 0, 0
    for m in re.finditer(r"\\egline(?:\[(\d+)\])?\{", text):
        if m.start() < pos:
            continue
        depth, i, level = int(m.group(1) or 1), m.end(), 1
        while i < len(text) and level:              # the paragraph's closing brace
            level += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        out.append(text[pos:m.start()])
        if depth == 1:
            out.append(")" * opened)
            opened = 0
        else:
            while opened > depth - 2:
                out.append(")")
                opened -= 1
            while opened < depth - 1:
                out.append("(")
                opened += 1
        out.append(text[m.end():i - 1] + ". ")      # a line ends where its paragraph ends
        pos = i
    out.append(text[pos:] + ")" * opened)
    return "".join(out)


def check_comment(text: str, before: Dict[Tuple[int, bool], chess.Board],
                  here: Optional[chess.Board] = None) -> List[str]:
    """The moves in a comment that cannot be played. Each line starts from the game's position before the
    move with its number (an alternative to the game's move), or goes on from the line just before it
    ("10...Kh8. 11.c5+ Be6"), also as a plan that skips the opponent's reply ("threatens 33.Rxb4 and
    then 34.Qb7"), or, in parentheses, branches off the line it stands in; a board of its own in the
    comment (\\diagram{FEN}) is a starting position too. Moves inside \\nocheck{...} are not checked:
    a move that is impossible on purpose, e.g. a thinking error your reflection points out."""
    text = _tree_as_parentheses(text)
    text = re.sub(r"\\nocheck\{[^{}]*\}", lambda m: " " * len(m.group(0)), text)
    text = plain(text)
    runs = runs_of_moves(text)
    own = [chess.Board(m.group(1)) for m in re.finditer(r"\\diagram(?:\[[^\]]*\])?\{([^}]*)\}", text)
           if _fen_ok(m.group(1))]
    ends: List[Optional[chess.Board]] = []
    starts: List[Optional[chess.Board]] = []
    problems = []
    def groups(pos: int) -> tuple:
        """The parentheses open at pos: where each one starts."""
        stack = []
        for i, ch in enumerate(text[:pos]):
            if ch == "(":
                stack.append(i)
            elif ch == ")" and stack:
                stack.pop()
        return tuple(stack)

    for r, (begin, _end, moves) in enumerate(runs):
        depth = text[:begin].count("(") - text[:begin].count(")")
        opened = groups(begin)
        first = (moves[0][0], moves[0][1])
        candidates: List[chess.Board] = []
        for q in range(r - 1, -1, -1):                  # the line just before, or the one it branches off
            qdepth = text[:runs[q][0]].count("(") - text[:runs[q][0]].count(")")
            there = groups(runs[q][0])
            if starts[q] is None or there != opened[:len(there)]:
                continue                        # a side line in parentheses closed before this one: not its start
            board = starts[q].copy()
            for n, w, san in runs[q][2]:
                if (n, w) == first:
                    candidates.append(board.copy())
                try:
                    board.push_san(bare_move(san))
                except ValueError:
                    break
            if (board.fullmove_number, board.turn) == first:
                candidates.append(board.copy())
            # a plan or a threat: "threatens 33.Rxb4 and then 34.Qb7" skips the opponent's reply
            if not board.is_check():
                skipped = board.copy()
                skipped.push(chess.Move.null())
                if (skipped.fullmove_number, skipped.turn) == first:
                    candidates.append(skipped)
            if qdepth <= depth:
                break
        if first in before:
            candidates.append(before[first].copy())
        # a threat from the position of the note ("Black threatens 26...Qd1" after 25...Qd7): the side to
        # move passes, the game's next move is not played
        if here is not None and not here.is_check():
            passed = here.copy()
            passed.push(chess.Move.null())
            if (passed.fullmove_number, passed.turn) == first:
                candidates.append(passed)
        candidates += [b.copy() for b in own if (b.fullmove_number, b.turn) == first]
        best, best_done, chosen = None, -1, None
        for start in candidates:
            board, done = start.copy(), 0
            for n, w, san in moves:
                try:
                    board.push_san(bare_move(san))
                    done += 1
                except ValueError:
                    break
            if done == len(moves):
                # of the starts where the whole line can be played, the one where your check signs fit
                if chosen is None or (_wrong_signs(chosen[0], moves, "") and not _wrong_signs(start, moves, "")):
                    chosen = (start, board)
                if not _wrong_signs(chosen[0], moves, ""):
                    break
                continue
            if done > best_done:
                best, best_done = start, done
        if chosen:
            starts.append(chosen[0])
            ends.append(chosen[1])
            problems += _wrong_signs(chosen[0], moves, line=_shown(moves))
            continue
        starts.append(None)
        ends.append(None)
        line = _shown(moves)
        if not candidates:
            problems.append(_problem(f"{line}: no position to start from (move {_name(*moves[0])} is not in the game)",
                                     _name(*moves[0]), _name(*moves[0])))
        else:
            bad = moves[best_done]
            problems.append(_problem(f"{line}: {_name(*bad)} cannot be played", _name(*bad), _name(*moves[0])))
    return problems


def _sign(san: str) -> str:
    """The check sign as written: '#' for mate, '+' for check, '' for neither."""
    tail = re.search(r"[+#?!]*$", san).group(0)
    return "#" if "#" in tail else "+" if "+" in tail else ""


def _wrong_signs(start: chess.Board, moves, line: str) -> List["Problem"]:
    """Moves in a line whose check or mate sign is wrong: a check without +, a mate without #,
    a + or # where the move gives no check (or a + on a mate)."""
    problems, board = [], start.copy()
    for n, w, san in moves:
        move = board.parse_san(bare_move(san))
        right = _sign(board.san(move))
        written = _sign(san)
        if right != written:
            what = {"#": "mates", "+": "gives check", "": "gives no check"}[right]
            plain_san = re.sub(r"[?!]+$", "", san)
            should = bare_move(san) + right + re.search(r"[?!]*$", san).group(0)
            problems.append(_problem(f"{line}: {_name(n, w, plain_san)} {what}: write {_name(n, w, should)}",
                                     _name(n, w, plain_san), _name(*moves[0])))
        board.push(move)
    return problems


def _fen_ok(fen: str) -> bool:
    try:
        chess.Board(fen)
        return True
    except ValueError:
        return False


def _name(n: int, w: bool, san: str) -> str:
    return f"{n}{'.' if w else '...'}{san}"


def _shown(moves) -> str:
    return _name(*moves[0]) if len(moves) == 1 else f"{_name(*moves[0])} ... {_name(*moves[-1])}"


# ---------------------------------------------------------------------------------------------
# Writing the chapter
# ---------------------------------------------------------------------------------------------

def _used(seconds: float) -> str:
    """Time spent on a move: m:ss, or h:mm:ss from an hour on (e.g. 1588 -> 26:28)."""
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _left(seconds: float) -> str:
    """Time left on a clock as on lichess: h:mm:ss (1:59:23)."""
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _surname(name: str) -> str:
    """'Sindarov, Javokhir' -> 'Sindarov'; 'Gukesh D' -> 'Gukesh'; 'Magnus Carlsen' -> 'Carlsen'."""
    if "," in name:
        return name.split(",")[0].strip()
    parts = name.split()
    if len(parts) == 2 and len(parts[1]) == 1:
        return parts[0]
    return parts[-1] if parts else name


def _time_control(text: str):
    """(starting time, increment from which move, increment) in seconds, from a PGN TimeControl such as
    "5400+30" or "120'/40m + 30'/end, 30/move from move 41". Unknown parts are None or 0."""
    text = text or ""
    m = re.match(r"\s*(\d+)(?:\+(\d+))?\s*$", text)                       # 5400+30
    if m:
        return int(m.group(1)), 1, int(m.group(2) or 0)
    base = re.match(r"\s*(\d+)'", text)                                      # 120'/40m ...
    inc = re.search(r"(\d+)(?:\"|s|)/move from move (\d+)", text)
    return (int(base.group(1)) * 60 if base else None,
            int(inc.group(2)) if inc else 1, int(inc.group(1)) if inc else 0)


def _times_used(game) -> Dict[int, float]:
    """{ply: seconds spent on that move}, from the [%clk] times after each move: the side's clock before
    the move minus its clock after it, plus the increment. Moves whose time cannot be told are left out."""
    base, inc_from, inc = _time_control(game.headers.get("TimeControl", ""))
    before = {True: base, False: base}            # each side's clock before its next move
    used: Dict[int, float] = {}
    board = game.board()
    for ply, node in enumerate(game.mainline()):
        white = board.turn
        clock = node.clock()
        if clock is not None:
            previous = before[white]
            if previous is not None:
                spent = previous - clock + (inc if board.fullmove_number >= inc_from else 0)
                if spent >= 0:                     # a time bonus (e.g. after move 40) makes it unknowable
                    used[ply] = spent
            before[white] = clock
        board.push(node.move)
    return used


def _event_year(h) -> str:
    """'Event 1914', or the event alone when its name already has the year ('... Match 2026')."""
    event, year = h.get("Event", ""), h.get("Date", "")[:4]
    return event if not year.isdigit() or year in event else f"{event} {year}"


def game_latex(name: str, folder: str, report: List[str], level: str = "section") -> str:
    """One game as LaTeX: heading, the moves with your comments between them, boards where you asked."""
    with open(os.path.join(folder, name + ".pgn"), encoding="utf-8") as handle:
        game = chess.pgn.read_game(handle)
    title, notes = read_notes(os.path.join(folder, name + ".tex"))
    all_games = _all_games(folder)
    h = game.headers
    title = title or f"{h.get('White', '?')} - {h.get('Black', '?')}, {h.get('Event', '')} {h.get('Date', '')[:4]}"
    by_move: Dict[str, Note] = {}
    end_note: Optional[Note] = None
    for note in notes:
        if note.label in ("end", "start"):
            end_note = note if note.label == "end" else end_note
            continue
        by_move[key(note.label)] = note

    out = [f"% note: @ {name}", f"\\{level}{{{_tex_title(title)}}}"]
    if not _all_games(folder):           # a book of a whole match: no event, and no result to give away
        out.append(f"{{\\color{{muted}}{_event_year(h)}, {h.get('Result', '')}}}\\par")
    out.append("")
    start_note = next((n for n in notes if n.label == "start"), None)
    if start_note and start_note.text:
        out += [start_note.text, ""]
    before: Dict[Tuple[int, bool], chess.Board] = {}      # every position of the game, before each move
    board = game.board()
    for move in game.mainline_moves():
        before[(board.fullmove_number, board.turn)] = board.copy()
        board.push(move)
    before[(board.fullmove_number, board.turn)] = board.copy()   # after the last move
    board = game.board()
    run: List[str] = []
    resume = True                                   # write the move number of a black move after a break
    found = set()
    used = _times_used(game)
    left = {True: None, False: None}                # each side's clock after its last move
    players = {True: _surname(h.get("White", "")), False: _surname(h.get("Black", ""))}
    for ply, node in enumerate(game.mainline()):
        move = node.move
        label = label_of(board, move)
        number = (f"{board.fullmove_number}." if board.turn
                  else (f"{board.fullmove_number}..." if resume else ""))
        mark = "".join(NAG.get(n, "") for n in sorted(node.nags))
        spent = used.get(ply)       # from the [%clk] times in the PGN
        shown = f"\\egclock{{{_used(spent)}}}" if spent is not None else ""
        run.append(number + figurines(board.san(move)).replace("#", "\\#") + mark + shown)
        resume = False
        if node.clock() is not None:
            left[board.turn] = node.clock()
        board.push(move)
        note = by_move.get(key(label))
        if note is None:
            continue
        found.add(key(label))
        out.append("\\moves{" + " ".join(run) + "}")
        run, resume = [], True
        out.append(f"% note: @ {name} {label}")
        clocks = (f"\\egclocks{{{players[True]}}}{{{_left(left[True])}}}{{{players[False]}}}{{{_left(left[False])}}}"
                  if left[True] is not None and left[False] is not None else "")
        game_board = []
        if note.board:
            if note.exercise:
                game_board.append(f"% exercise: {name} {label}")
            if clocks:                                               # the clocks, above the board
                game_board.append(clocks)
            game_board.append(f"\\diagram[{name}-{_slug(label)}]{{{board.fen()}}}")
        # a book of a whole match: first why the move was played (the note), then the board after it;
        # elsewhere the board comes first, as you wrote it
        after = note.board and all_games and note.text
        if not after:
            out += game_board
        problems = check_comment(note.text, before, board)
        if note.text:
            text = mark_problems(note.text, problems)
            if after:                       # the game's position again after a side line: the board follows anyway
                text = re.sub(r"\s*\\egclocksnow\s*\\diagram\{[^{}]*\}\s*$", "", text)
            # \egclocksnow in a note (the game's position again after a side line): the clocks of the game
            out += [text.replace("\\egclocksnow", clocks), ""]
        if after:
            out += game_board + [""]
        for problem in problems:
            report.append(f"{name}, {label}: {problem}")
    if run:
        out.append("\\moves{" + " ".join(run) + "}")
    out.append(f"\\textbf{{{h.get('Result', '')}}}\\par")
    for label in by_move:
        if label not in found:
            report.append(f"{name}: @ {by_move[label].label} is not a move of the game")
    if end_note and end_note.text:
        problems = check_comment(end_note.text, before)
        out += ["", f"% note: @ {name} end", mark_problems(end_note.text, problems)]
        for problem in problems:
            report.append(f"{name}, end: {problem}")
    return "\n".join(capture_signs(line) for line in out) + "\n"


_CAPTURE = re.compile(r"((?:\\[KQRBN](?:\{\})?\s*[a-h1-8]?)|(?<![A-Za-z\\])[a-h])x(?=[a-h][1-8])")


def capture_signs(line: str) -> str:
    """Captures printed with ×, as you prefer: \\R xb4 -> \\R \\egx{}b4, axb4 -> a\\egx{}b4. Your notes keep
    the x; boards (\\diagram{FEN}) are left alone."""
    if line.startswith(("\\diagram", "% ")):
        return line
    return _CAPTURE.sub(lambda m: m.group(1) + "\\egx{}", line)


def _raw_move(move: str, numbered: bool = False) -> str:
    """A regular expression for a move as you write it: '14...Nc5' finds '14...\\N c5' and, inside a
    line, '\\N c5' without its number."""
    m = re.match(r"(\d+)\.(\.\.)?(.*)$", move)
    number, san = (m.group(1) + (r"\.\.\." if m.group(2) else r"\."), m.group(3)) if m else ("", move)
    san = re.sub(r"[?!]+$", "", san)
    body = re.escape(san[1:]) if san[:1] in FIGURE else re.escape(san)
    piece = (r"\\" + san[0] + r"(?:\{\})?\s*") if san[:1] in FIGURE else ""
    body = body.replace("\\#", r"\\?#")
    if numbered and number:
        return rf"(?<![\d.]){number}\s*{piece}{body}(?![a-h1-8])"
    return rf"(?:{number}\s*)?{piece}{body}(?![a-h1-8])"


def mark_problems(text: str, problems: List["Problem"]) -> str:
    """Your comment with each problem shown in the book: the move in red, the reason in the margin."""
    for p in problems:
        start = 0
        first = re.search(_raw_move(p.first), text)
        if first:
            start = first.start()
        # the move with its number first ("22.\\N e1", not the "\\N e1" of 21.Ne1), else inside its line
        m = (re.compile(_raw_move(p.move, numbered=True)).search(text, start)
             or re.compile(_raw_move(p.move)).search(text, start))
        reason = str(p).split(": ", 1)[-1]
        note = f"\\egcheck{{{_tex_escape(reason)}}}"
        if m:
            text = text[:m.start()] + f"\\egbad{{{m.group(0)}}}" + note + text[m.end():]
        else:
            text = note + text
    return text


def _tex_escape(text: str) -> str:
    text = text.replace("#", "\\#")
    return re.sub(r"(?<![\\])\b([KQRBN])(?=[a-h1-8x])", lambda m: "\\" + m.group(1) + " ", text)


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def _tex_title(title: str) -> str:
    return title.replace(" - ", " -- ")


def commented(path: str) -> bool:
    """A game goes into the book once you have written a comment on it (not just its title), or once
    it has a board (e.g. a game from a study without comments, with boards before the long thinks)."""
    _title, notes = read_notes(path)
    return any(note.text or note.board for note in notes)


def chapter_latex(book: str, folder: str, report: List[str]) -> str:
    names = [l.strip() for l in open(os.path.join(folder, "games.txt"), encoding="utf-8")
             if l.strip() and not l.startswith("#")]
    title = _book_title(folder, book)
    as_chapters = _games_as_chapters(folder)
    all_games = _all_games(folder)
    parts = [] if as_chapters else [f"\\chapter{{{title}}}\\label{{ch:{book}}}"]
    intro = os.path.join(folder, "intro.tex")
    if os.path.exists(intro):
        parts.append(open(intro, encoding="utf-8").read())
    games: List[str] = []
    score: Dict[str, float] = {}                   # a whole match: the score after each game
    for number, name in enumerate(names, 1):
        if not all_games and not commented(os.path.join(folder, name + ".tex")):
            print(f"not yet   {name}: no comments yet, so it stays out of the book")
            continue
        games.append(game_latex(name, folder, report, "chapter" if as_chapters else "section"))
        if all_games:
            games.append(_match_score(name, folder, score, title, number))
    parts += games
    epilogue = os.path.join(folder, "epilogue.tex")
    if os.path.exists(epilogue):
        parts.append(open(epilogue, encoding="utf-8").read())
    body = "\n".join(parts)
    return library.link(body, library.units(), set(), ())


def _half(points: float) -> str:
    """2.5 -> 2\\textonehalf, 0.5 -> \\textonehalf, 3.0 -> 3."""
    whole, half = int(points), points - int(points) >= 0.5
    return (str(whole) if whole or not half else "") + ("\\textonehalf{}" if half else "")


def _match_score(name: str, folder: str, score: Dict[str, float], title: str, number: int) -> str:
    """'Score after game 5: Gukesh 2, Sindarov 3', from the game's result, the players in the title's order."""
    with open(os.path.join(folder, name + ".pgn"), encoding="utf-8") as handle:
        headers = chess.pgn.read_headers(handle)
    white, black = _surname(headers.get("White", "")), _surname(headers.get("Black", ""))
    points = {"1-0": (1, 0), "0-1": (0, 1), "1/2-1/2": (0.5, 0.5)}.get(headers.get("Result", ""), (0, 0))
    for player, p in zip((white, black), points):
        score[player] = score.get(player, 0) + p
    players = sorted(score, key=lambda p: (title.find(p) if p in title else len(title), p))
    shown = ", ".join(f"{p} {_half(score[p])}" for p in players)
    return f"\\par\\bigskip\\noindent{{\\color{{ocre}}\\bfseries Score after game {number}:}} {shown}\\par"


def _games_as_chapters(folder: str) -> bool:
    """A book of one match or one event: each game is a chapter of its own (\\gbchapters in title.tex)."""
    path = os.path.join(folder, "title.tex")
    return os.path.exists(path) and "\\gbchapters" in open(path, encoding="utf-8").read()


def _all_games(folder: str) -> bool:
    """A book of a whole match (\\gballgames in title.tex): every game is printed, with or without comments."""
    path = os.path.join(folder, "title.tex")
    return os.path.exists(path) and "\\gballgames" in open(path, encoding="utf-8").read()


def _book_title(folder: str, book: str) -> str:
    path = os.path.join(folder, "title.tex")
    if os.path.exists(path):
        m = re.search(r"\\newcommand\{\\gbtitle\}\{([^}]*)\}", open(path, encoding="utf-8").read())
        if m:
            return m.group(1)
    return book.replace("-", " ").title()


# A book whose chapters are the games ("Game 1: ..."): no "Chapter 1" above the title, no number in the
# contents or the page headings; the title says which game it is.
NO_CHAPTER_NUMBERS = r"""\renewcommand{\printchaptername}{}\renewcommand{\chapternamenum}{}\renewcommand{\printchapternum}{}
\renewcommand{\afterchapternum}{}
\renewcommand{\cftchapterpresnum}{\setbox0=\hbox\bgroup}\renewcommand{\cftchapteraftersnum}{\egroup}
\setlength{\cftchapternumwidth}{0pt}
\makeatletter\renewcommand{\chaptermark}[1]{\markboth{\memUChead{#1}}{\memUChead{#1}}}\makeatother
"""

MAIN = r"""\documentclass[12pt,a4paper,oneside]{memoir}
\usepackage{endgame}
% Your two voices, as in myChessNotebook: what you thought at the board, and what you saw afterwards.
\providecommand{\mythoughts}[1]{{\itshape #1}}
\providecommand{\myreflection}[1]{{\color{teal}#1}}
\providecommand{\engine}[1]{\texttt{#1}}
% A move in your comments that cannot be played (the builder's check): red, the reason in the margin.
% Both disappear when you fix the move.
\providecommand{\nocheck}[1]{#1}
\providecommand{\egx}{\ensuremath{\times}}    % the capture sign
\providecommand{\egclock}[1]{\,{\scriptsize\color{muted}(#1)}}   % the time spent on a move, if the PGN has clock times
% evaluation signs: = equal, ∞ unclear, +=/=+ slightly better, ± ∓ clearly better, +- -+ winning,
% a box for the only move, an arrow for an attack
\providecommand{\egequal}{\ensuremath{=}}
\providecommand{\egunclear}{\ensuremath{\infty}}
\providecommand{\egwslight}{\ensuremath{+\!=}}
\providecommand{\egbslight}{\ensuremath{=\!+}}
\providecommand{\egwbetter}{\ensuremath{\pm}}
\providecommand{\egbbetter}{\ensuremath{\mp}}
\providecommand{\egwwins}{\ensuremath{+-}}
\providecommand{\egbwins}{\ensuremath{-+}}
\providecommand{\egonly}{\tikz[baseline=-0.1ex]\draw (0,0) rectangle (0.55em,0.55em);}
\providecommand{\egattack}{\ensuremath{\rightarrow}}
% The clocks above a board: time left for White and for Black (if the PGN has clock times)
\makeatletter
% as on lichess: Black's name and clock above the board, White's below; \egclocks{White}{0:38:25}{Black}{1:11:12}
\newcommand{\egclocks}[4]{%
  \def\eg@game{\eg@player{\ensuremath{\bullet}}{#3}{#4}}%
  \def\eg@after{\par\nopagebreak\eg@player{\ensuremath{\circ}}{#1}{#2}}}
\newcommand{\eg@player}[3]{{\small #1~#2\hspace{2em}\textbf{#3}}\par\nopagebreak}
\makeatother
% What a commentator or a player said: the name in small capitals, the words in italics
\providecommand{\egquote}[2]{\textsc{#1}: {\itshape #2}}
% An important idea ([prophylaxis] in a lichess study): in the margin, as in the endgame books
\providecommand{\egidea}[1]{\marginpar{\raggedright\scriptsize\color{ocre}\textbf{Top idea}\\ #1}}
% Notes as blocks: no indent, a little space between paragraphs
\setlength{\parindent}{0pt}\setlength{\parskip}{0.25\baselineskip plus 1pt}
% A group: the moves of the game, then the note and the side lines that belong to them. Groups are
% set apart by space; inside a group the paragraphs stay close
\renewcommand{\moves}[1]{\par\vspace{1.6\baselineskip plus 4pt}\noindent{\large\bfseries #1}\par\nopagebreak[3]}
% A side line (from a lichess study): smaller and indented, below the note it belongs to
% \egline{...}: a side line; \egline[2]{...}: a branch of it, one step further in
\providecommand{\egline}[2][1]{\par{\small\leftskip=#1\dimexpr1.5em\relax\noindent #2\par}\nopagebreak[2]}
% A lesson, for chess and for life (a comment that starts with "Lesson:" in a lichess study): in a box
\providecommand{\eglesson}[1]{\par\medskip\noindent\colorbox{ocre!10}{\parbox{\dimexpr\linewidth-2\fboxsep\relax}{%
  {\color{ocre}\bfseries Lesson.}\ #1}}\par\medskip}
\newcommand{\egbad}[1]{\textcolor{red}{\bfseries #1}}
\newcommand{\egcheck}[1]{\marginpar{\raggedright\scriptsize\color{red}#1}}
@@NOCHAPNUM@@\hypersetup{pdftitle={@@TITLE@@}, pdfauthor={Ming Lu}}
\begin{document}
\frontmatter
\begin{titlingpage}\centering\vspace*{5cm}{\Huge\bfseries\color{ocre}@@TITLE@@\par}\vspace{1cm}
{\Large Ming Lu\par}\end{titlingpage}
\tableofcontents*
\mainmatter
\input{@@CHAPTER@@}
\backmatter
@@BIB@@\printglossary[title={Glossary}]
\printindex
\end{document}
"""


def build(book: str, compile_pdf: bool = True) -> int:
    folder = os.path.join(GAMES, book)
    out_folder = os.path.join("books", book)
    chapters = os.path.join(out_folder, "chapters")
    os.makedirs(chapters, exist_ok=True)
    report: List[str] = []
    chapter = chapter_latex(book, folder, report)
    chapter_path = os.path.join(chapters, book + ".tex")
    with open(chapter_path, "w", encoding="utf-8") as handle:
        handle.write(f"% Written by the game book builder from games/{book}. Do not edit: your comments are in "
                     f"games/{book}/<game>.tex.\n" + chapter)
    print(f"written   {chapter_path}")
    if report:
        print(f"\n{len(report)} problems in your comments: moves that cannot be played or a wrong check or mate sign"
              " (in the PDF: in red, the reason in the margin):")
        for line in report:
            print("  " + line)
        print()
    else:
        print("All moves in your comments can be played, and their check and mate signs are right.")
    if not compile_pdf:
        return 0
    pdflatex = shutil.which("pdflatex")
    if not pdflatex:
        print("pdflatex was not found. Install MiKTeX: https://miktex.org/download")
        return 1
    new, total = boards.update(files=[chapter_path] + boards.tex_files(("lib",)), pdflatex=pdflatex)
    print(f"boards    {total} ({new} new)")
    title = _book_title(folder, book)
    job = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-")      # a file name: no colon or other signs Windows forbids
    main = os.path.join(out_folder, "main.tex")
    with open(main, "w", encoding="utf-8") as handle:
        bib = ("\\chapter*{Bibliography}\\addcontentsline{toc}{chapter}{Bibliography}\n"
               "\\printbibliography[heading=bibempty]\n") if "\\cite{" in chapter else ""    # only a book that cites
        handle.write(MAIN.replace("@@TITLE@@", title).replace("@@CHAPTER@@", chapter_path.replace(os.sep, "/"))
                     .replace("@@BIB@@", bib).replace("@@NOCHAPNUM@@", NO_CHAPTER_NUMBERS if _games_as_chapters(folder) else ""))
    tex.OUT = os.path.join(out_folder, "build")
    os.makedirs(tex.OUT, exist_ok=True)
    for number in range(1, tex.MAX_PASSES + 1):
        if not tex._pdflatex(job, main.replace(os.sep, "/"), f"pass {number}", pdflatex):
            tex._show_error(job)
            return 1
        helpers = [tex._bibliography(job), tex._glossary(job), tex._index(job)]
        if not any(helpers) and not tex._needs_rerun(job):
            break
    pdf = os.path.join(out_folder, job + ".pdf")
    shutil.copyfile(os.path.join(tex.OUT, job + ".pdf"), pdf)
    print(f"written   {pdf}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m endgame_book.gamebook", description="Build a book of games.")
    parser.add_argument("book", help="the folder under games/, e.g. grandmaster-plays")
    parser.add_argument("--check", action="store_true", help="only check the moves, do not compile")
    parser.add_argument("--epub", action="store_true",
                        help="also write the ebook books/<book>/<title>.epub for Kindle (needs: py -m pip install pymupdf)")
    args = parser.parse_args(argv)
    status = build(args.book, not args.check)
    if args.epub and status == 0 and not args.check:
        from .gamebook_epub import write_game_epub
        print(write_game_epub(args.book))
    return status


if __name__ == "__main__":
    sys.exit(main())
