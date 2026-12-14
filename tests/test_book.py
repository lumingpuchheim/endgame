import os
import re
import shutil

import pytest

from endgame_book.build import write_statistics
from endgame_book.collect import collect
from endgame_book.reader import find_files, iter_games
from endgame_book.stats import is_real_blunder, lasting_segments, material, summarize

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def test_files_found_in_issue_order_and_subfolders():
    names = [os.path.basename(p) for p in find_files(FIXTURES)]
    assert names == ["repeat.annotated.pgn", "sample.annotated.pgn"]   # the subfolder is searched too


def test_segments_and_blunders_read_from_comments():
    games = {g.game_id: g for g in iter_games(os.path.join(FIXTURES, "sample.annotated.pgn"))}
    assert not games["000000000001"].endgame and games["000000000001"].segments == []
    g = games["000000000002"]
    assert [(s.signature, s.moves) for s in g.segments] == [("RN-RB", 2), ("R-RB", 3)]
    first, second = g.blunders
    # 3. Rd2?? happened in the R-RB segment; the FEN is the one written before it
    assert (first.move_number, first.mover, first.move, first.signature) == (3, "white", "Rd2", "R-RB")
    assert first.fen == "4k3/8/8/8/8/8/8/3R1Kb1 w - - 0 3"
    assert (first.eval_before, first.eval_after) == (-0.20, -1.80)
    assert (second.move, second.best) == ("Kg2", "Kg2")


def test_only_real_blunders_count():
    games, segments, blunders, _ = collect(FIXTURES)
    assert [is_real_blunder(b) for b in blunders] == [True, False]   # 4. Kg2 was the engine's best move


def test_duplicate_game_counted_once():
    games, _, _, counts = collect(FIXTURES)
    assert counts["duplicates"] == 1 and len(games) == 3


def test_material_is_colour_neutral():
    assert material("RN-RB") == material("RB-RN") == "RB v RN"
    assert material("R-") == "R v pawns" and material("-") == "pawns v pawns"


def test_summary_numbers_and_min_elo():
    games, segments, blunders, _ = collect(FIXTURES)
    all_games = summarize(games, segments, blunders)
    assert (all_games.games, all_games.games_with_endgame) == (3, 2)
    strong = summarize(games, segments, blunders, min_elo=2600)
    assert strong.games == 2                                         # the 2400 player's game is out
    by = {r.key: r for r in strong.by_material}
    assert by["R v RB"].games == 1 and by["R v RB"].blunders == 1
    assert by["R v RB"].per_100_games == 50.0
    assert by["R v RB"].blunders_per_100_all == 50.0     # 1 blunder in 2 games played
    assert "R v R" not in by


def test_mixed_settings_refused(tmp_path):
    shutil.copy(os.path.join(FIXTURES, "sample.annotated.pgn"), tmp_path / "a.annotated.pgn")
    text = open(os.path.join(FIXTURES, "sample.annotated.pgn"), encoding="utf-8").read()
    (tmp_path / "b.annotated.pgn").write_text(
        text.replace('AnnotationDepth "15"', 'AnnotationDepth "20"').replace("00000000000", "10000000000"),
        encoding="utf-8")
    with pytest.raises(ValueError, match="mixes settings"):
        collect(str(tmp_path))


def test_unknown_format_refused(tmp_path):
    text = open(os.path.join(FIXTURES, "sample.annotated.pgn"), encoding="utf-8").read()
    (tmp_path / "x.annotated.pgn").write_text(text.replace("twic 0.2.0", "twic 9.9.9"), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown format"):
        collect(str(tmp_path))


def test_statistics_write_part_one_and_appendix_only(tmp_path):
    chapters = tmp_path / "chapters"
    write_statistics(FIXTURES, str(chapters), min_games=1)
    assert sorted(os.listdir(chapters)) == ["how-the-numbers-were-made.tex", "where-the-mistakes-are.tex"]
    part = (chapters / "where-the-mistakes-are.tex").read_text(encoding="utf-8")
    assert "\\documentclass" not in part and "includegraphics" not in part and "report" not in part.lower()
    assert part.count("\\chapter{") == 3 and "Rook vs rook and bishop" in part
    assert "\\chapter{How the Numbers Were Made}" in (chapters / "how-the-numbers-were-made.tex").read_text(encoding="utf-8")


def test_material_names_for_readers():
    from endgame_book.texts import material_name, pawns_title
    assert material_name("R v R") == "Rook vs rook"
    assert material_name("RB v RN") == "Rook and bishop vs rook and knight"
    assert material_name("RR v RR") == "Two rooks vs two rooks"
    assert material_name("pawns v pawns") == "King and pawns"
    assert material_name("R v pawns") == "Rook vs pawns"
    assert material_name("B v B opposite") == "Bishop vs bishop, opposite colours"
    from endgame_book.stats import material
    assert material("B-B", "bishop_same") == "B v B same" and material("B-B", "bishop_opposite") == "B v B opposite"
    assert material("B-B") == "B v B" and material("RB-R", "mixed") == "R v RB"
    from endgame_book.sections import pawn_split
    assert pawns_title(pawn_split("8/8/8/8/8/2k5/r4PP1/4K2R w - - 0 1")) == "Rook and two pawns vs rook"
    assert pawns_title(pawn_split("8/8/p7/8/8/2k5/r4P2/4K2R w - - 0 1")) == "Rook and pawn vs rook and pawn"
    assert pawns_title(pawn_split("6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59")) == "Rook and pawn vs rook"


def test_book_files_fit_together():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    book = open(os.path.join(root, "book.tex"), encoding="utf-8").read()
    assert "\\usepackage{endgame}" in book and "report" not in book.lower()
    assert "\\chapterfile{introduction.tex}" in book and "grandmaster" not in book.lower()
    for chapter in ("where-the-mistakes-are", "endgames", "how-the-numbers-were-made"):
        assert f"\\egchapters/{chapter}.tex" in book
    sty = open(os.path.join(root, "endgame.sty"), encoding="utf-8").read()
    for macro in ("\\game", "\\diagram", "\\moves", "\\seen", "\\K", "\\bookcover", "\\chapterfile"):
        assert "\\newcommand{" + macro in sty


def test_exchange_in_progress_counts_as_the_material_before():
    segs = [{"order": "0", "moves": "6"},     # RB v RB stands for 6 moves
            {"order": "1", "moves": "1"},     # bishop taken ...
            {"order": "2", "moves": "9"}]     # ... and retaken: R v R
    assert lasting_segments(segs) == {0: 0, 1: 0, 2: 2}
    assert lasting_segments([{"order": "0", "moves": "1"}, {"order": "1", "moves": "4"}]) == {0: 1, 1: 1}


def test_positions_simplest_first():
    from endgame_book.sections import pieces_on_board, positions
    games, _, blunders, _ = collect(FIXTURES)
    shown, found = positions(games, blunders, {g["game_id"] for g in games}, wanted="R v RB")
    assert found == 1                                                  # 4. Kg2 was the engine's move: not shown
    assert shown[0].blunder["move"] == "Rd2"
    assert shown[0].pieces == pieces_on_board("4k3/8/8/8/8/8/8/3R1Kb1 w - - 0 3") == 4


def test_line_marks_blunder_and_stops_at_shown_position():
    from endgame_book.game_line import Shown, build_line
    from endgame_book.reader import Move
    fen = "6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59"
    moves = [Move(1, 59, False, "a5", -0.15, {"before": "winning", "after": "equal", "best": "Re5", "holding": "1"}),
             Move(2, 60, True, "Ke2", -0.03, {}), Move(3, 60, False, "Kb3", -0.06, {}),
             Move(4, 61, True, "Kd2", -0.01, {})]
    shown = Shown()
    items = build_line(fen, moves, 1, "0-1", {}, shown)
    assert [k for k, _ in items] == ["diagram", "moves", "end"]
    assert [(m.san, mark) for m, mark in items[1][1]] == [("a5", "?"), ("Ke2", ""), ("Kb3", ""), ("Kd2", "")]
    assert items[2][1] == "0-1"                                        # no guess about why
    # a second game reaching the same position is not shown again
    assert build_line(fen, moves, 1, "0-1", {}, shown) == [("seen", "diagram-1")]


def test_example_section_in_latex(tmp_path):
    from endgame_book.latex import lichess_url
    assert lichess_url("8/8/p7/2r5 b - - 2 59") == "https://lichess.org/analysis/standard/8/8/p7/2r5_b_-_-_2_59"


def test_list_positions_script(capsys, tmp_path):
    from endgame_book.list_positions import main
    tex = tmp_path / "rook.tex"
    assert main(["--input", FIXTURES, "--material", "R v RB", "--show", "5", "--latex", str(tex)]) == 0
    out = capsys.readouterr().out
    assert "1 positions with a blunder in R v RB" in out and "3.Rd2? Bc5 4.Kg2 0-1" in out
    latex = tex.read_text(encoding="utf-8")
    assert "\\diagram[rook-knight-3w]{4k3/8/8/8/8/8/8/3R1Kb1 w - - 0 3}" in latex
    assert "\\moves{3.\\R d2? \\B c5 4.\\K g2}" in latex


def test_make_book_writes_only_what_is_needed(tmp_path, monkeypatch):
    from endgame_book.band import Band
    from endgame_book.make import make
    monkeypatch.chdir(tmp_path)                                            # books/<band>/ is made here
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    chapters = tmp_path / "chapters"
    monkeypatch.setattr("endgame_book.make.MIN_GAMES_FOR_CHAPTERS", 1)   # the sample has only a few games
    run = lambda **kw: make(str(data), Band(), str(chapters), min_games=1, **kw)
    part, appendix, listing, rook, rb = (chapters / n for n in (
        "where-the-mistakes-are.tex", "how-the-numbers-were-made.tex", "endgames.tex",
        "rook-endgames.tex", "rook-vs-rook-and-bishop.tex"))

    first = run()
    assert all(line.startswith("written") for line in first)
    run(book="two")                                                        # the second book's chapters
    assert {part.name, appendix.name, listing.name, rook.name, rb.name} <= {p.name for p in chapters.iterdir()}
    assert "% material: R v RB" in listing.read_text(encoding="utf-8")             # chapters in the order of study
    assert "\\chapter{Rook vs rook and bishop}" in rb.read_text(encoding="utf-8")
    assert all(line.startswith("kept") for line in run())                 # nothing changed: data not read

    newer = os.path.getmtime(part) + 10
    for pgn in data.rglob("*.pgn"):
        os.utime(pgn, (newer, newer))                                      # new games arrive
    appendix.write_text(appendix.read_text(encoding="utf-8") + "My own note.\n", encoding="utf-8")
    rook.write_text("% my comments\n", encoding="utf-8")
    lines = run()
    assert any(l.startswith("written") and "where-the-mistakes-are" in l for l in lines)   # refreshed
    assert any(l.startswith("kept") and "how-the-numbers" in l and "WARNING" in l for l in lines)
    assert "My own note." in appendix.read_text(encoding="utf-8")         # your edit of a statistics file stays
    assert "\\chapter{Rook vs rook}" in rook.read_text(encoding="utf-8")   # an endgame chapter is the program's
    saved = tmp_path / "books" / Band().slug / "edited" / rook.name
    assert saved.read_text(encoding="utf-8") == "% my comments\n"        # ... but a hand edit is saved first
    assert any(l.startswith("WARNING") and rook.name in l for l in lines)

    assert all(l.startswith("kept") for l in run(top=5, keep_statistics=True))          # kept on request
    assert any(l.startswith("written") and "where-the-mistakes-are" in l for l in run(top=5))  # settings changed

    rb.unlink()                                                            # a missing chapter is written again
    assert any(l.startswith("written") and rb.name in l for l in run(top=5, book="two"))


def test_notes_rewrite_chapters_keep_their_position_and_texts_are_included(tmp_path, monkeypatch):
    from endgame_book.band import Band
    from endgame_book.make import make
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    monkeypatch.setattr("endgame_book.make.MIN_GAMES_FOR_CHAPTERS", 1)
    chapters = tmp_path / "chapters"
    make(str(data), Band(), str(chapters), min_games=1, book="two")   # the sample is a two-piece ending
    rb = chapters / "rook-vs-rook-and-bishop.tex"
    text = rb.read_text(encoding="utf-8")
    assert "\\yourtext{rook-vs-rook-and-bishop}" in text and "\\yourtext{rook-vs-rook-and-bishop/" in text
    key = next(l for l in text.splitlines() if l.startswith("% note: @ "))[len("% note: "):]
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "mine.tex").write_text(key + "\nThe rook must stay active.\n", encoding="utf-8")
    lines = make(str(data), Band(), str(chapters), min_games=1, book="two")   # the sample is a two-piece ending
    assert any(l.startswith("written") and rb.name in l for l in lines)   # your note changed: written again
    assert "The rook must stay active." in rb.read_text(encoding="utf-8")


def test_existing_chapter_positions_are_not_shown_again(tmp_path):
    from endgame_book.game_line import Shown
    chapter = tmp_path / "c.tex"
    chapter.write_text("\\diagram[a-b-59b]{6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59}\n"
                       "\\moves{59...a5? 60.\\K e2 \\K b3}\n", encoding="utf-8")
    shown = Shown()
    shown.register_file(str(chapter))
    assert shown.labels == {"a-b-59b"}
    assert shown.positions["6R1/8/8/p1r5/8/1k6/4K3/8 w"] == "a-b-59b"           # reached after 60...Kb3


def test_mate_sign_is_escaped_for_latex():
    from endgame_book.latex import _mainline
    from endgame_book.reader import Move
    assert _mainline([(Move(1, 33, True, "Rh8#", None, {}), "")]) == "\\moves{33.\\R h8\\#}"


def test_board_cache_finds_every_diagram_once(tmp_path):
    from endgame_book import boards
    a, b = tmp_path / "a.tex", tmp_path / "b.tex"
    a.write_text("\\diagram[x]{8/8/8/4k3/8/8/4K3/8 w - - 0 1}\n\\diagram{6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59}\n",
                 encoding="utf-8")
    b.write_text("\\diagram[y]{8/8/8/4k3/8/8/4K3/8 w - - 0 1}\n", encoding="utf-8")
    assert boards.positions_in([str(a), str(b)]) == ["8/8/8/4k3/8/8/4K3/8 w - - 0 1",
                                                     "6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59"]
    page = boards._map_tex({"8/8/8/4k3/8/8/4K3/8 w - - 0 1": ("batch-1.pdf", 3)}, "output/boards")
    assert "\\csname eg@board@8/8/8/4k3/8/8/4K3/8 w - - 0 1\\endcsname{{output/boards/batch-1.pdf}{3}}" in page


def test_unchanged_file_keeps_its_date(tmp_path):
    from endgame_book.boards import _write_if_changed
    f = tmp_path / "m.tex"
    _write_if_changed(str(f), "x")
    os.utime(f, (1000, 1000))
    _write_if_changed(str(f), "x")
    assert os.path.getmtime(f) == 1000
    _write_if_changed(str(f), "y")
    assert os.path.getmtime(f) > 1000


def test_elo_band_rules_and_names():
    from endgame_book.band import Band
    game = {"white_elo": "1650", "black_elo": "1450"}
    assert not Band(None, 1599).ok(game) and Band(None, 1599, "average").ok(game)       # average 1550
    assert Band(1500, 1599, "average").ok(game) and not Band(1500, 1599).ok(game)
    assert not Band(1500).ok({"white_elo": "1600", "black_elo": ""})                   # rating missing
    assert Band().ok({"white_elo": "", "black_elo": ""})                                # no limits: every game
    assert Band(1500, 1599, "average").slug == "1500-1599-average"
    assert Band(2600).slug == "2600-plus-both" and Band(None, 1599, "average").slug == "upto-1599-average"
    assert Band(1500, 1599, "average").job == "Endgames-Elo-1500-1599-average"
    assert Band(None, 1599, "average").describe() == "Rated 1599 and below (average of both players)"


def test_no_endgame_chapters_for_a_band_without_enough_games(tmp_path, monkeypatch):
    from endgame_book.band import Band
    from endgame_book.make import make
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    lines = make(str(data), Band(1500, 1599, "average"), min_games=1)
    assert any(l.startswith("not yet") for l in lines)
    assert sorted(os.listdir(tmp_path / "books" / "1500-1599-average" / "chapters")) == [
        "endgames.tex", "how-the-numbers-were-made-two-pieces.tex", "how-the-numbers-were-made.tex",
        "where-the-mistakes-are-two-pieces.tex",
        "where-the-mistakes-are.tex"]
    chapters = tmp_path / "books" / "1500-1599-average" / "chapters"
    listing = (chapters / "endgames.tex").read_text(encoding="utf-8")
    assert "\\chapterfile" not in listing and "too few" in listing          # a sentence, not missing files
    part = (chapters / "where-the-mistakes-are.tex").read_text(encoding="utf-8")
    assert "None of the endgames came up" in part and "starts there" not in part     # chapter 2 says why


def test_lichess_study_writes_positions_as_pgn(capsys, tmp_path):
    from endgame_book.lichess_study import main
    out = tmp_path / "study.pgn"
    assert main(["--input", FIXTURES, "--material", "R v RB", "--min-pawns", "0", "--out", str(out)]) == 0
    pgn = out.read_text(encoding="utf-8")
    assert '[FEN "4k3/8/8/8/8/8/8/3R1Kb1 w - - 0 3"]' in pgn and '[SetUp "1"]' in pgn
    assert "3. Rd2 $2" in pgn and "1 positions written" in capsys.readouterr().out
    assert main(["--input", FIXTURES, "--material", "R v RB", "--min-pawns", "0", "--no-moves",
                 "--out", str(out)]) == 0
    assert "Rd2" not in out.read_text(encoding="utf-8")


def test_simple_endgames_come_first_with_a_sentence_in_chapter_3():
    from types import SimpleNamespace
    from endgame_book.make import study_order
    from endgame_book.texts import overall_points
    row = lambda key, value: SimpleNamespace(key=key, blunders_per_100_all=value)
    summary = SimpleNamespace(by_material=[row("RB v RN", 12), row("R v R", 9), row("RR v RR", 7), row("B v N", 5),
                                           row("pawns v pawns", 3), row("B v B same", 2), row("N v N", 1)])
    assert [r.key for r in study_order(summary, 6)] == [
        "pawns v pawns", "R v R", "B v N", "B v B same", "RB v RN", "RR v RR"]
    rows = [SimpleNamespace(key="R v R", blunders_per_100_all=9.0)]
    text = " ".join(overall_points(rows, True, ["pawns v pawns", "R v R", "RB v RN"]))
    assert "starts with king and pawn endings" in text and "starts there" not in text
    assert "does not cover every endgame" in text
    text = " ".join(overall_points(rows, True, ["R v R", "RB v RN"]))
    assert "starts there" in text and "king and pawn" not in text


def test_exercises_after_each_section_and_positions_json(tmp_path, monkeypatch):
    import json
    from endgame_book.band import Band
    from endgame_book.make import make
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    monkeypatch.setattr("endgame_book.make.MIN_GAMES_FOR_CHAPTERS", 1)
    make(str(data), Band(), str(tmp_path / "chapters"), min_games=1, show=1, per_section=1, exercises=5)
    positions = json.loads((tmp_path / "books" / Band().slug / "positions.json").read_text(encoding="utf-8"))
    first = positions["positions"][0]
    assert {"fen", "side_to_move", "best_move", "played_move", "material", "lichess", "game"} <= set(first)
    for chapter in (tmp_path / "chapters").glob("*.tex"):
        text = chapter.read_text(encoding="utf-8")
        if "\\begin{exercises}" in text:
            assert text.index("\\section") < text.index("\\begin{exercises}")
            assert "\\moves" not in text.split("\\begin{exercises}")[1].split("\\end{exercises}")[0]


def test_choose_exercises_one_per_game_never_a_shown_game():
    from types import SimpleNamespace
    from endgame_book.game_line import Shown
    from endgame_book.make import choose_exercises
    pos = lambda gid, fen: SimpleNamespace(game={"game_id": gid}, blunder={"fen": fen})
    a = "8/8/8/8/8/1r5k/R4K2/8 w - - 0 1"
    b = "8/8/8/8/8/1r4k1/R4K2/8 w - - 0 1"
    c = "8/8/8/8/8/1r3k2/R4K2/8 w - - 0 1"
    entries = [(pos("g1", a), [])]
    found = [pos("g1", a), pos("g1", b), pos("g2", b), pos("g2", c), pos("g3", c)]
    chosen = choose_exercises(found, entries, Shown(), 10)
    assert list(chosen.values()) == [[b, c]]


def test_blank_lines_in_a_note_make_paragraphs(tmp_path):
    from endgame_book.notes import load_notes
    (tmp_path / "n.tex").write_text("@ 8/8/8/8/8/8/8/K6k w - - 0 1 | Kb2!\nFirst line\nstill first.\n\n"
                                    "Second paragraph.\n\n\n@ 8/8/8/8/8/8/8/K6k b - - 0 1 | Kg2\nOther.\n",
                                    encoding="utf-8")
    notes = load_notes(str(tmp_path))
    assert notes[("8/8/8/8/8/8/8/K6k w", "Kb2")].text == "First line still first.\n\nSecond paragraph."
    assert notes[("8/8/8/8/8/8/8/K6k b", "Kg2")].text == "Other."


def test_positions_with_many_pawns_share_one_section_with_room_kept_for_it():
    from types import SimpleNamespace
    from endgame_book.sections import MANY, section_of
    from endgame_book.texts import section_title
    assert section_of("8/8/8/8/8/8/PP4k1/K7 w - - 0 1") == (("", 2), ("", 0))
    assert section_of("8/8/8/8/8/p7/PPP3k1/K7 w - - 0 1") == MANY                   # three pawns on one side
    assert section_title(MANY) == "Three or more pawns on one side"


def test_each_pawn_balance_is_one_block_even_with_different_pieces():
    from endgame_book.sections import positions, section_of
    fens = ["8/8/8/2n5/2p5/2P5/2B5/K6k w - - 0 1",      # bishop and pawn vs knight and pawn (white has B)
            "8/8/8/2b5/2p5/2P5/2N5/K6k w - - 0 1",      # knight and pawn vs bishop and pawn
            "8/8/8/2n5/3p4/3P4/2B5/K6k w - - 0 2"]      # bishop and pawn vs knight and pawn again
    games = [{"game_id": f"g{i}"} for i in range(3)]
    blunders = [{"game_id": f"g{i}", "fen": f, "ply": "1", "move": "a", "best": "b", "holding": "1",
                 "signature": "B-N", "kind": ""} for i, f in enumerate(fens)]
    found, _ = positions(games, blunders, {"g0", "g1", "g2"}, wanted="B v N")
    assert len(found) == 3
    order = [section_of(p.blunder["fen"]) for p in found]
    blocks = [s for i, s in enumerate(order) if i == 0 or s != order[i - 1]]
    assert len(blocks) == len(set(order))


def test_opposite_bishops_are_always_a_chapter():
    from types import SimpleNamespace
    from endgame_book.make import study_order
    row = lambda key, value: SimpleNamespace(key=key, blunders_per_100_all=value)
    summary = SimpleNamespace(by_material=[row("R v R", 9), row("RB v RN", 5), row("B v B opposite", 1)])
    assert [r.key for r in study_order(summary, 2)] == ["R v R", "B v B opposite", "RB v RN"]
    assert [r.key for r in study_order(summary, 2, always=())] == ["R v R", "RB v RN"]


def test_same_ending_with_colours_swapped_is_one_section():
    from endgame_book.sections import pawn_split
    from endgame_book.texts import pawns_title
    white_bishop = "2r1n1k1/6p1/7p/8/8/7P/6P1/2R1B1K1 w - - 0 1"
    white_knight = "2r1b1k1/6p1/7p/8/8/7P/6P1/2R1N1K1 w - - 0 1"
    assert pawn_split(white_bishop) == pawn_split(white_knight)
    assert pawns_title(pawn_split(white_knight)) == "Rook and bishop and two pawns vs rook and knight and two pawns"


def test_same_pieces_on_both_sides_only_the_pawns_in_the_section_title():
    from endgame_book.texts import section_title
    assert section_title((("R", 1), ("R", 0))) == "One pawn vs none"
    assert section_title((("R", 2), ("R", 2))) == "Two pawns each"
    assert section_title((("", 2), ("", 1))) == "Two pawns vs one"
    assert section_title((("B", 1), ("N", 0))) == "Bishop and pawn vs knight"


def test_a_position_marked_skip_leaves_the_book(tmp_path, monkeypatch):
    from endgame_book.band import Band
    from endgame_book.make import make
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    monkeypatch.setattr("endgame_book.make.MIN_GAMES_FOR_CHAPTERS", 1)
    chapters = tmp_path / "chapters"
    make(str(data), Band(), str(chapters), min_games=1, book="two")   # the sample is a two-piece ending
    rb = chapters / "rook-vs-rook-and-bishop.tex"
    fen = next(l for l in rb.read_text(encoding="utf-8").splitlines() if l.startswith("% note: @ "))
    fen = fen[len("% note: @ "):].split(" | ")[0]
    assert f"{{{fen}}}" in rb.read_text(encoding="utf-8")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "mine.tex").write_text(f"@ {fen} | skip\n", encoding="utf-8")
    make(str(data), Band(), str(chapters), min_games=1, book="two")   # the sample is a two-piece ending
    assert f"{{{fen}}}" not in rb.read_text(encoding="utf-8")


def test_a_skipped_position_takes_the_later_mistakes_of_its_game_with_it(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import endgame_book.build as build
    from endgame_book.notes import position_key
    fens = ["8/8/8/8/8/7k/P7/K7 w - - 0 1", "8/8/8/8/8/7k/P7/1K6 w - - 0 1", "8/8/8/8/8/7k/P7/2K5 w - - 0 1",
            "8/8/8/8/8/7k/P7/3K4 w - - 0 1"]
    game = {"game_id": "g", "source": "f.pgn", "result": "*", "white": "A", "black": "B"}
    pos = [SimpleNamespace(game=game, blunder={"fen": fen, "ply": str(10 + n), "mover": "white", "move_number": n})
           for n, fen in enumerate(fens)]
    other = SimpleNamespace(game=dict(game, game_id="h"),
                            blunder={"fen": "8/8/8/8/8/7k/P7/4K3 w - - 0 1", "ply": "30", "mover": "white",
                                     "move_number": 9})
    monkeypatch.setattr(build, "find_files", lambda d: ["f.pgn"])
    monkeypatch.setattr(build, "read_moves", lambda path, gid: ({}, []))
    monkeypatch.setattr(build, "build_line", lambda *args: [("diagram", None)])
    (tmp_path / "n.tex").write_text(f"@ {fens[1]} | skip\n", encoding="utf-8")
    noted = {position_key(fens[3])}
    chosen = [p for p, _ in build._entries(str(tmp_path), pos + [other], str(tmp_path), always=noted)]
    assert pos[0] in chosen                  # earlier in the game: stays
    assert pos[1] not in chosen              # skipped
    assert pos[2] not in chosen              # later, no note: goes with the skipped one
    assert pos[3] in chosen                  # later, but you wrote a note for it
    assert other in chosen                   # another game is not affected
    (tmp_path / "n.tex").write_text(f"@ {fens[1]} | skip\n\n@ {fens[3]} | Ka1?\nA note.\n", encoding="utf-8")
    chosen = [p for p, _ in build.position_entries(str(tmp_path), pos + [other], str(tmp_path), limit=10,
                                                   per_section=10, keep_noted=True)]
    assert pos[3] in chosen and pos[2] not in chosen     # the same through the chapter's two passes


def test_a_note_matches_with_or_without_the_check_sign(tmp_path):
    from endgame_book.notes import load_notes
    (tmp_path / "n.tex").write_text("@ 8/8/8/8/6p1/5k2/7K/8 b - - 2 82 | g3?\nA comment.\n", encoding="utf-8")
    assert ("8/8/8/8/6p1/5k2/7K/8 b", "g3") in load_notes(str(tmp_path))


def test_annotated_positions_get_in_even_when_their_section_is_full(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import endgame_book.build as build
    from endgame_book.notes import position_key
    fens = ["8/8/8/8/8/7k/P7/K7 w - - 0 1", "8/8/8/8/8/7k/P7/1K6 w - - 0 1", "8/8/8/8/8/7k/P7/2K5 w - - 0 1",
            "8/8/8/8/8/7k/P7/3K4 w - - 0 1", "8/8/8/8/8/7k/P7/4K3 w - - 0 1"]
    pos = [SimpleNamespace(game={"game_id": f"g{n}", "source": "f.pgn", "result": "*", "white": "A", "black": "B"},
                           blunder={"fen": fen, "ply": "1", "mover": "white", "move_number": n})
           for n, fen in enumerate(fens)]
    monkeypatch.setattr(build, "find_files", lambda d: ["f.pgn"])
    monkeypatch.setattr(build, "read_moves", lambda path, gid: ({}, []))
    monkeypatch.setattr(build, "build_line", lambda *args: [("diagram", None)])
    noted = {position_key(fens[-1])}
    chosen = [p for p, _ in build._entries(str(tmp_path), pos, str(tmp_path), limit=2, per_section=2,
                                          always=noted)]
    assert pos[-1] in chosen and len(chosen) == 3              # the full section grows by one


def test_a_start_note_goes_under_the_diagram():
    from types import SimpleNamespace
    from endgame_book.game_line import Shown, build_line
    from endgame_book.notes import Note
    fen = "6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59"
    moves = [SimpleNamespace(ply=1, number=59, white=False, san="a5", eval=None, blunder={})]
    notes = {("6R1/8/p7/2r5/1k6/5K2/8/8 b", "start"): Note("", "My comment.")}
    items = build_line(fen, moves, 1, "1-0", notes, Shown(), "a-b-59b")
    assert items[0][0] == "diagram" and items[1] == ("note", "My comment.")


def test_unfinished_chapter_warned_but_not_an_unstarted_one():
    from types import SimpleNamespace
    from endgame_book.build import missing_notes

    def entry(fen, name, kind="diagram"):
        pos = SimpleNamespace(blunder={"fen": fen, "mover": "white", "move_number": 10},
                              game={"white": name, "black": "B"})
        return pos, [(kind, None)]

    a, b = "8/8/8/8/8/8/8/K6k w - - 0 10", "8/8/8/8/8/8/8/K5k1 w - - 0 10"
    entries = [entry(a, "A"), entry(b, "C"), entry(a, "D", kind="seen")]
    assert missing_notes(entries, {}) == []                                   # not started
    assert missing_notes(entries, {("8/8/8/8/8/8/8/K6k w", "Kb1"): None}) == ["c-b-10w"]
    assert missing_notes(entries, {("8/8/8/8/8/8/8/K6k w", "start"): None,
                                   ("8/8/8/8/8/8/8/K5k1 w", "Kb2"): None}) == []  # finished
    assert missing_notes(entries, {("8/8/8/8/8/8/8/K6k w", "skip"): None}) == []


def test_note_can_remove_the_automatic_mark(tmp_path):
    from endgame_book.notes import NO_MARK, load_notes
    (tmp_path / "n.tex").write_text("@ 8/8/8/8/8/8/8/K6k b - - 0 1 | Kh6 (no mark)\nGood.\n", encoding="utf-8")
    notes = load_notes(str(tmp_path))
    assert notes[("8/8/8/8/8/8/8/K6k b", "Kh6")].mark == NO_MARK


def test_section_with_own_text_always_written():
    from types import SimpleNamespace
    from endgame_book.latex import positions_latex
    from endgame_book.sections import possible_sections

    pos = SimpleNamespace(blunder={"fen": "8/8/8/8/8/8/P7/K6k w - - 0 10", "move": "Kb2", "mover": "white",
                                   "move_number": 10},
                          game={"white": "A", "black": "B", "event": "E", "result": "1-0"})
    two_vs_one = [s for s in possible_sections("pawns v pawns") if s != ("many",) and s[0][1] == 2 and s[1][1] == 1][0]
    text = positions_latex([], {}, "king-and-pawns", [two_vs_one])
    assert "\\section{Two pawns vs one}" in text
    assert "\\yourtext{king-and-pawns/two-pawns-vs-one}" in text


def test_collect_reads_unchanged_files_from_cache(tmp_path, monkeypatch):
    import endgame_book.collect as collect_module
    data = tmp_path / "data"
    shutil.copytree(FIXTURES, data)
    cache = str(tmp_path / "cache")
    first = collect_module.collect(str(data), cache)
    calls = []
    real = collect_module._read_file
    monkeypatch.setattr(collect_module, "_read_file", lambda path: calls.append(path) or real(path))
    assert collect_module.collect(str(data), cache) == first      # all from the cache
    assert calls == []
    changed = sorted(data.rglob("*.annotated.pgn"))[0]
    changed.write_text(changed.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert collect_module.collect(str(data), cache)[0] == first[0]
    assert calls == [str(changed)] or [os.path.abspath(c) for c in calls] == [str(changed)]


def test_working_pgn_numbers_come_from_the_compiled_book(tmp_path):
    from endgame_book import working_pgn
    rec = working_pgn.record("a-b-62b", "A - B, Open", "8/8/8/4n3/2pK4/2Np1k2/8/8 b - - 1 62",
                             ["Kf4", "Nd5+", "Kf5"])
    assert rec["moves"] == "62...Kf4 63. Nd5+ Kf5"
    path, aux = tmp_path / "working.pgn", tmp_path / "book.aux"
    working_pgn.write(str(path), [rec], str(aux))
    assert '[Event "Diagram a-b-62b"]' in path.read_text(encoding="utf-8")
    aux.write_text("\\newlabel{a-b-62b}{{110}{130}{Two pawns vs none}{diagram.110}{}}\n", encoding="utf-8")
    assert working_pgn.renumber(str(path), str(aux))
    out = path.read_text(encoding="utf-8")
    assert '[Event "Diagram 110"]' in out and '[FEN "8/8/8/4n3/2pK4/2Np1k2/8/8 b - - 1 62"]' in out


def test_a_library_unit_is_placed_once_before_its_first_use():
    from endgame_book.library import link
    lib = {"bahr-rule": "% uses \\xref{Section}{bahr-rule}\n\\paragraph{B}\\label{bahr-rule}",
           "lucena": "\\paragraph{L} needs \\uses{cut-off}", "cut-off": "\\paragraph{C}", "unused": "x"}
    first = "\n".join(["\\section{One}", "% note: @ a | b", "\\diagram{a}", "no call here",
                        "% note: @ c | d", "\\diagram{c}", "see \\xref{Section}{bahr-rule}",
                        "% note: @ e | f", "again \\xref{Section}{bahr-rule}"])
    included = set()
    out = link(first, lib, included).split("\n")
    assert out.count("\\libunit{bahr-rule}") == 1
    assert out.index("\\libunit{bahr-rule}") == out.index("% note: @ c | d") - 1   # just before its first use
    second = link("% note: @ g | h\nsee \\xref{Section}{bahr-rule} and \\uses{lucena}", lib, included)
    assert "\\libunit{bahr-rule}" not in second                                 # already in the book
    assert second.index("\\libunit{cut-off}") < second.index("\\libunit{lucena}")  # dependencies first
    assert "unused" not in included                                              # never used: left out


def test_a_book_without_the_call_has_no_unit():
    from endgame_book.library import link
    text = "% note: @ a | b\nnothing here"
    assert link(text, {"bahr-rule": "x"}, set()) == text


def test_chapter_errors_counted_from_note_index_entries():
    from types import SimpleNamespace
    from endgame_book import errors, latex
    from endgame_book.notes import Note
    fen_a, fen_b = "8/8/8/8/8/8/8/K6k w - - 0 1", "8/8/8/8/8/8/8/K6k b - - 0 1"
    pos = lambda fen, move, before: (SimpleNamespace(blunder={"fen": fen, "move": move, "group_before": before}), [])
    notes = {("8/8/8/8/8/8/8/K6k w", "Kb1"): Note("?", r"x\index{Rook!Cut-off} y\index{Strategy!Prophylaxis}"),
             ("8/8/8/8/8/8/8/K6k b", "Kg1"): Note("?", r"\index{Rook!Cut-off}\index{Rook!Long side}")}
    found = errors.count([pos(fen_a, "Kb1+", "winning"), pos(fen_b, "Kg1", "equal")], notes)
    assert found == [("Cut-off", 50.0, 50.0), ("Long side", 0.0, 50.0)]      # the broad idea is left out
    chart = latex.errors_chart(found)
    assert "xbar stacked" in chart and "{Cut-off}" in chart


def test_note_can_place_a_position_after_another_diagram(tmp_path):
    from types import SimpleNamespace
    from endgame_book.build import moved_after, diagram_label
    from endgame_book.notes import load_notes
    (tmp_path / "n.tex").write_text("@ 8/8/8/8/8/8/8/K6k b - - 0 1 | Kg1? | after a-b-1w\nText.\n", encoding="utf-8")
    notes = load_notes(str(tmp_path))
    assert next(iter(notes.values())).after == "a-b-1w"
    pos = lambda w, fen, move, mover: SimpleNamespace(
        game={"white": w, "black": "b"}, blunder={"fen": fen, "move": move, "move_number": 1, "mover": mover})
    a = (pos("a", "8/8/8/8/8/8/8/K6k w - - 0 1", "Kb1", "white"), [])
    x = (pos("x", "8/8/8/8/8/8/8/K5k1 w - - 0 1", "Kb1", "white"), [])
    c = (pos("c", "8/8/8/8/8/8/8/K6k b - - 0 1", "Kg1", "black"), [])
    assert diagram_label(a[0]) == "a-b-1w"
    assert moved_after([a, x, c], notes) == [a, c, x]


def test_a_comment_on_the_reply_counts_as_a_note_on_the_diagram():
    from types import SimpleNamespace
    from endgame_book.build import missing_notes
    pos = lambda w, fen: SimpleNamespace(game={"white": w, "black": "b"},
                                         blunder={"fen": fen, "move_number": 10, "mover": "white"})
    a = (pos("a", "8/8/8/8/8/8/8/K6k w - - 0 1"), [("diagram", None), ("moves", []), ("note", "Text.")])
    c = (pos("c", "8/8/8/8/8/8/8/K5k1 w - - 0 1"), [("diagram", None), ("moves", [])])
    notes = {("8/8/8/8/8/8/8/K5k1 w", "Kb1"): None}
    assert missing_notes([a, c], notes) == []


def test_endgames_with_two_pieces_go_into_the_second_book(tmp_path):
    from types import SimpleNamespace
    from endgame_book.make import render_endgames, listed_chapters, book_of
    rows = [SimpleNamespace(key="R v R"), SimpleNamespace(key="RB v RN"), SimpleNamespace(key="pawns v pawns")]
    text = render_endgames(rows, "chapters")
    assert "\\egbook{one}{\\chapterfile{chapters/rook-vs-rook.tex}" in text or "\\egbook{one}" in text
    assert text.count("\\egbook{two}") == 1
    path = tmp_path / "endgames.tex"
    path.write_text(text, encoding="utf-8")
    assert [key for key, _path in listed_chapters(str(path))] == ["R v R", "RB v RN", "pawns v pawns"]
    assert [book_of(r.key) for r in rows] == ["one", "two", "one"]


def test_each_book_has_statistics_of_its_own_endgames_only():
    from types import SimpleNamespace
    from endgame_book.make import book_summary
    rows = [SimpleNamespace(key=k) for k in ("R v R", "RB v RN", "pawns v pawns", "QRR v QRR", "B v B opposite")]
    summary = SimpleNamespace(by_material=rows)
    import dataclasses
    @dataclasses.dataclass
    class S:
        by_material: list
    one = book_summary(S(rows), "one").by_material
    two = book_summary(S(rows), "two").by_material
    assert [r.key for r in one] == ["R v R", "pawns v pawns", "B v B opposite"]
    assert [r.key for r in two] == ["RB v RN"]


def test_book_two_collects_its_library_units_in_one_basics_chapter(tmp_path, monkeypatch):
    from endgame_book.band import Band
    from endgame_book.make import make
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    monkeypatch.setattr("endgame_book.make.MIN_GAMES_FOR_CHAPTERS", 1)
    chapters = tmp_path / "chapters"
    make(str(data), Band(), str(chapters), min_games=1, book="two")
    basics = (chapters / "basics-two-pieces.tex").read_text(encoding="utf-8")
    assert basics.startswith("% No basics") or "\\begin{basics}" in basics
    for f in chapters.glob("*.tex"):
        if f.name != "basics-two-pieces.tex" and f.name != "endgames.tex":
            assert "\\libunit{" not in f.read_text(encoding="utf-8") or f.name.startswith("rook-endgames")


def test_a_position_that_is_a_diagram_in_the_other_book_gets_a_board():
    from endgame_book.game_line import build_line, Shown, Move
    import chess
    board = chess.Board("8/8/8/8/8/8/4K3/k7 w - - 0 1")
    sans = ["Ke3", "Ka2", "Ke4", "Ka3"]
    moves, b = [], board.copy()
    for ply, san in enumerate(sans, 1):
        moves.append(Move(ply=ply, san=san, number=(ply + 1) // 2, white=ply % 2 == 1, eval=None, blunder=None))
        b.push_san(san)
    after_two = board.copy(); after_two.push_san("Ke3"); after_two.push_san("Ka2")
    shown = Shown()
    shown.elsewhere = {" ".join(after_two.fen().split()[:2]): "other-book-label"}
    items = build_line(board.fen(), moves, 1, "1/2-1/2", {}, shown, "this-1w")
    kinds = [k for k, _v in items]
    assert kinds.count("diagram") == 2 and items[2][0] == "diagram" and items[2][1].label == "other-book-label"


def test_uncommented_mistakes():
    from endgame_book.status import uncommented_mistakes
    lines = ["\\diagram[x]{fen}", "", "\\moves{52.\\R b8? \\B xa4 53.\\K f2 \\B d1?}", "Ignoring the weaknesses.",
             "\\moves{57.\\R c8+? \\K b5 58.h1=\\Q{}?! \\K c6!?}", "1/2-1/2\\par"]
    assert uncommented_mistakes(lines, 0) == ["52.Rb8?", "57.Rc8+?", "58.h1=Q?!"]
    pair = ["\\diagram[x]{fen}", "\\moves{58...\\N f3? 59.\\K c5?}", "59.\\N d3+! wins.", "1-0\\par"]
    assert uncommented_mistakes(pair, 0) == ["58...Nf3?"]       # every mistake needs its own comment
    split = ["\\diagram[x]{fen}", "\\moves{58...\\N f3?}", "\\diagram[y]{fen2}", "", "\\moves{59.\\K c5?}",
             "59.\\N d3+! wins.", "1-0\\par"]
    assert uncommented_mistakes(split, 0) == ["58...Nf3?"]


def test_line_ends_after_the_last_note_with_the_result():
    from endgame_book.game_line import Shown, build_line
    from endgame_book.notes import Note
    from endgame_book.reader import Move
    fen = "6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59"
    moves = [Move(1, 59, False, "a5", -0.15, {}), Move(2, 60, True, "Ke2", -0.03, {}),
             Move(3, 60, False, "Kb3", -0.06, {}), Move(4, 61, True, "Kd2", -2.0, {})]
    notes = {("6R1/8/p7/2r5/1k6/5K2/8/8 b", "a5"): Note("?", "My comment.")}
    items = build_line(fen, moves, 1, "1/2-1/2", notes, Shown())
    # the game ends within five moves after the comment: all of it is shown, without marks
    assert [k for k, _ in items] == ["diagram", "moves", "note", "moves", "end"]
    assert [m.san for m, _ in items[3][1]] == ["Ke2", "Kb3", "Kd2"]
    assert items[4][1].startswith("1/2-1/2")
    # a longer game: five moves each side, then the result counted from the last move shown
    long = moves + [Move(5 + i, 61 + (i + 1) // 2, i % 2 == 1, s, -2.0, {}) for i, s in
                    enumerate(["Ka2", "Ke3", "Kb3", "Kd3", "Ka2", "Ke3", "Kb3", "Kd3", "Ka2", "Ke3"])]
    items = build_line(fen, long, 1, "1/2-1/2", notes, Shown())
    assert len(items[3][1]) == 10
    assert items[4][1] == "The game was drawn 2 moves later, on move 66."


def test_same_move_in_a_repeated_position_gets_its_own_note(tmp_path):
    from endgame_book.game_line import Shown, build_line
    from endgame_book.notes import load_notes
    from endgame_book.reader import Move
    fen = "8/8/8/6p1/8/1r5k/R4K2/8 w - - 6 58"
    (tmp_path / "n.tex").write_text(f"@ {fen} | Kg1?\nFirst.\n\n@ 8/8/8/6p1/8/1r5k/R4K2/8 w - - 10 60 | Kg1?\n"
                                    "Second.\n\n@ 8/8/8/6p1/8/1r5k/R7/6K1 b - - 11 60 | g4?\nThird.\n")
    notes = load_notes(str(tmp_path))
    sans = ["Kg1", "Rb1+", "Kf2", "Rb3", "Kg1", "g4", "Ra1"]
    moves = [Move(i + 1, 58 + i // 2, i % 2 == 0, s, 0.0, {}) for i, s in enumerate(sans)]
    items = build_line(fen, moves, 1, "1/2-1/2", notes, Shown())
    assert [v for k, v in items if k == "note"] == ["First.", "Second.", "Third."]


def test_a_board_before_each_later_mistake():
    from endgame_book.game_line import Shown, build_line
    from endgame_book.notes import Note
    from endgame_book.reader import Move
    fen = "8/8/8/6p1/8/1r5k/R4K2/8 w - - 6 58"
    sans = ["Kg1", "Rb1+", "Kf2", "Rb3", "Kg1", "g4"]
    moves = [Move(i + 1, 58 + i // 2, i % 2 == 0, s, 0.0, {}) for i, s in enumerate(sans)]
    notes = {("8/8/8/6p1/8/1r5k/R4K2/8 w", "Kg1"): Note("?", "First."),
             ("8/8/8/6p1/8/7k/R4K2/1r6 b", "Rb3"): Note("?", "Second."),
             ("8/8/8/6p1/8/1r5k/R7/6K1 b", "g4"): Note("", "Last.")}
    items = build_line(fen, moves, 1, "1/2-1/2", notes, Shown(), "a-b-58w")
    boards = [v for k, v in items if k == "diagram"]
    assert [b.label for b in boards] == ["a-b-58w", "a-b-59b"]
    assert boards[1].fen.startswith("8/8/8/6p1/8/7k/R4K2/1r6 b")


def test_next_diagram_from_the_same_game_does_not_repeat_the_players():
    from types import SimpleNamespace
    from endgame_book.game_line import Diagram
    from endgame_book.latex import positions_latex
    game = {"game_id": "g", "source": "f.pgn", "white": "A, X", "black": "B, Y", "white_elo": "1500",
            "black_elo": "1600", "event": "Open", "date": "2020.01.01", "time_control": ""}
    pos = lambda fen: SimpleNamespace(game=game, blunder={"fen": fen, "move": "Kd2", "mover": "white", "move_number": 1})
    fens = ["8/8/8/4k3/8/8/3P4/4K3 w - - 0 1", "8/8/8/4k3/8/8/3P4/3K4 w - - 0 1"]
    entries = [(pos(f), [("diagram", Diagram(i + 1, f, f"l{i}")), ("end", "1-0")]) for i, f in enumerate(fens)]
    text = positions_latex(entries)
    assert text.count("\\game{") == 1 and text.count("\\samegame") == 1


def test_notes_after_a_position_already_shown_do_not_keep_the_line_going():
    import chess
    from endgame_book.game_line import Shown, build_line
    from endgame_book.notes import Note, position_key
    from endgame_book.reader import Move
    fen = "8/8/8/6p1/8/1r5k/R4K2/8 w - - 6 58"
    sans = ["Kg1", "Rb1+", "Kf2", "Rb3", "Ke2", "g4", "Kf2", "g3+"]
    moves = [Move(i + 1, 58 + i // 2, i % 2 == 0, s, 0.0, {}) for i, s in enumerate(sans)]
    board = chess.Board(fen)
    keys = []
    for s in sans:
        keys.append(position_key(board.fen()))
        board.push_san(s)
    shown = Shown()
    shown.positions[keys[5]] = "other-60b"          # the line runs into another diagram before 60...g4
    notes = {(keys[0], "Kg1"): Note("?", "First."), (keys[7], "g3"): Note("?", "Belongs to the other diagram.")}
    items = build_line(fen, moves, 1, "0-1", notes, shown, "a-b-58w")
    assert [k for k, _ in items] == ["diagram", "moves", "note", "moves", "end"]
    assert len(items[3][1]) == 3             # it stops before the position shown elsewhere


def test_later_mistakes_after_the_cut_do_not_become_diagrams():
    from endgame_book.game_line import Shown, build_line
    from endgame_book.notes import Note
    from endgame_book.reader import Move
    fen = "8/8/8/6p1/8/1r5k/R4K2/8 w - - 6 58"
    sans = ["Kg1", "Rb1+", "Kf2", "Rb3", "Ke2", "g4"]
    moves = [Move(i + 1, 58 + i // 2, i % 2 == 0, s, 0.0, {}) for i, s in enumerate(sans)]
    shown = Shown()
    build_line(fen, moves, 1, "0-1", {("8/8/8/6p1/8/1r5k/R4K2/8 w", "Kg1"): Note("?", "First.")}, shown, "a-b-58w")
    # a later mistake of the same game, after the cut: already part of the first diagram's line
    later = "8/8/8/6p1/8/1r5k/R3K3/8 b - - 0 60"
    assert build_line(later, moves, 6, "0-1", {}, shown) == [("seen", "a-b-58w")]


def test_a_mark_only_note_does_not_make_a_diagram():
    from types import SimpleNamespace
    from endgame_book.build import missing_notes
    from endgame_book.notes import Note
    pos = SimpleNamespace(game={"white": "a", "black": "b"}, blunder={"fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                                                                     "move_number": 1, "mover": "white"})
    other = SimpleNamespace(game={"white": "c", "black": "d"}, blunder={"fen": "8/8/8/8/8/8/8/K5k1 w - - 0 1",
                                                                       "move_number": 1, "mover": "white"})
    entries = [(pos, [("diagram", None), ("moves", [])]), (other, [("diagram", None), ("moves", [])])]
    assert missing_notes(entries, {("8/8/8/8/8/8/8/K6k w", "Kb1"): Note("(no mark)", "")}) == []   # nothing started


def test_a_long_stretch_without_comments_before_a_board_is_not_printed():
    from endgame_book.game_line import shorten
    from endgame_book.reader import Move
    run = [(Move(i, 60 + i // 2, i % 2 == 0, "Kg1", None, {}), "") for i in range(25)]
    items = [("diagram", 1), ("moves", [(Move(0, 59, True, "a4", None, {}), "?")]), ("note", "N."),
             ("moves", run), ("diagram", 2), ("moves", [(Move(30, 75, True, "h4", None, {}), "?")]), ("note", "M.")]
    out = shorten(items)
    assert out[3] == ("skipped", 13) and out[4] == ("diagram", 2)
    assert shorten(items[:3] + [("moves", run[:6]), ("diagram", 2)])[3][0] == "moves"     # a short one stays



def test_a_stop_note_ends_the_line_with_one_sentence(tmp_path):
    from endgame_book.game_line import Shown, build_line, figurine
    from endgame_book.notes import load_notes
    from endgame_book.reader import Move
    fen = "8/8/8/6p1/8/1r5k/R4K2/8 w - - 6 58"
    (tmp_path / "n.tex").write_text(f"@ {fen} | Kg1? | stop\nFirst.\n\n"
                                    "@ 8/8/8/6p1/8/7k/R4K2/1r6 b - - 9 59 | Rb3?\nNot printed.\n")
    notes = load_notes(str(tmp_path))
    sans = ["Kg1", "Rb1+", "Kf2", "Rb3", "Ke2", "g4"]
    moves = [Move(i + 1, 58 + i // 2, i % 2 == 0, s, 0.0, {}) for i, s in enumerate(sans)]
    items = build_line(fen, moves, 1, "1/2-1/2", notes, Shown())
    assert [k for k, _ in items] == ["diagram", "moves", "note", "end"]
    assert items[3][1] == "After 2 more moves, with mistakes on both sides, the game ended in a draw."
    assert figurine("e8=Q+") == "e8=\\Q{}+"


def test_time_control_choice():
    from types import SimpleNamespace
    from endgame_book.timecontrol import choose, is_fast
    g = lambda event, tc="": SimpleNamespace(game={"event": event, "time_control": tc})
    a, b, c, d = g("World Blitz 2019"), g("ch-EUR Indiv 2015"), g("Norway Chess"), g("Nutcracker Rapid 2015")
    assert is_fast(a.game, []) and is_fast(d.game, []) and not is_fast(b.game, [])
    assert is_fast(g("17th Corsican Circuit Final").game, ["corsican circuit"])
    default = {"event": "Corsican Circuit Final", "time_control": "classical", "time_control_source": "default"}
    assert is_fast(default, ["corsican circuit"])            # the annotator's default does not count
    assert choose([a, b, c, d], "classical") == [b, c] and choose([a, b, c, d], "fast") == [a, d]
    assert choose([a, b, c, d], "mixed") == [b, a, c, d] and choose([a, b, c, d], "all") == [a, b, c, d]


def test_mixed_takes_at_most_half_fast_even_of_annotated_positions(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import endgame_book.build as build
    files = "abcdefgh"
    fens = [f"8/8/8/8/8/7k/P7/{n}K{7 - n} w - - 0 1".replace("0K", "K").replace("K0", "K") for n in range(8)]
    pos = [SimpleNamespace(game={"game_id": f"g{n}", "source": "f.pgn", "result": "*", "white": "A", "black": "B",
                                 "event": "World Blitz" if n < 6 else "Olympiad"},
                           blunder={"fen": fen, "ply": "1", "mover": "white", "move_number": n})
           for n, fen in enumerate(fens)]
    monkeypatch.setattr(build, "find_files", lambda d: ["f.pgn"])
    monkeypatch.setattr(build, "read_moves", lambda path, gid: ({}, []))
    monkeypatch.setattr(build, "build_line", lambda *args: [("diagram", None)])
    (tmp_path / "n.tex").write_text("".join(f"@ {f} | Kb2?\nNote.\n\n" for f in fens[:5]), encoding="utf-8")
    kind = lambda p: "fast" if "Blitz" in p.game["event"] else "classical"
    chosen = [p for p, _ in build.position_entries(str(tmp_path), pos, str(tmp_path), limit=4,
                                                    keep_noted=True, kind=kind)]
    assert [kind(p) for p in chosen].count("fast") == 2 and len(chosen) == 4
    assert pos[0] in chosen and pos[1] in chosen and pos[4] not in chosen   # the later annotated fast ones make way


def test_chapter_sizes_apply_to_one_chapter_only(tmp_path, monkeypatch):
    """make_book --material "R v R" --show N: only the rook chapter is asked for N positions; the setting
    is kept in books/<band>/chapter-sizes.txt, and a change there writes the chapters again."""
    import endgame_book.make as make_module
    from endgame_book.band import Band
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "input"
    shutil.copytree(FIXTURES, data)
    monkeypatch.setattr(make_module, "MIN_GAMES_FOR_CHAPTERS", 1)
    asked, wanted = [], []
    real_positions, real_entries = make_module.positions, make_module.position_entries
    monkeypatch.setattr(make_module, "positions",
                        lambda *a, **k: (wanted.append(k.get("wanted")), real_positions(*a, **k))[1])
    monkeypatch.setattr(make_module, "position_entries",
                        lambda i, f, n, show, per_section, *a, **k: (asked.append((show, per_section)),
                                                                     real_entries(i, f, n, show, per_section, *a, **k))[1])
    make_module.save_sizes(Band().folder, {"R v R": (80, 20)})
    assert make_module.load_sizes(Band().folder) == {"R v R": (80, 20)}
    make_module.make(str(data), Band(), str(tmp_path / "chapters"), min_games=1, show=30, per_section=10,
                     exercises=0, always=("pawns v pawns",))
    sizes = dict(zip(wanted, asked))
    assert sizes["R v R"] == (80, 20)
    assert all(v == (30, 10) for k, v in sizes.items() if k != "R v R")
    stamp = (tmp_path / "chapters" / "rook-endgames.tex").read_text(encoding="utf-8").split("\n")[0]
    assert "R v R 80/20" in stamp


def test_lines_without_a_statement_and_lines_ending_with_the_other_side():
    """Diagrams 345 and 353 of the 1500-1599 book: the builder warns about both kinds of line."""
    from endgame_book.notecheck import problems
    found = problems("The bishop must be activated. 48.\\K g2.")
    assert found == ["line 48.Kg2 says nothing about what it leads to (who is better, and why)"]
    # the note is on White's 39.Rb5?: the correction 39.Rb1 ... must end with a White move
    found = problems("39.\\R b1 h5 40.\\R f1 \\K b7 41.\\R f8 g5 42.\\R f5 h4 43.\\R xg5 h3.", (True, 39))
    assert any("39.Rb1 ... 43...h3 corrects White's mistake but ends with the other side's move" in p for p in found)
    assert len(found) == 1
    assert problems("39.\\R b1 h5 40.\\R f1 \\K b7 41.\\R f8, and White wins.", (True, 39)) == []
    # Diagram 7: a clear statement after the line is enough
    assert problems("83.\\K h1! g2+ 84.\\K g1 \\K g3 is stalemate.", (True, 83)) == []
    # the opponent's tries (Diagram 1: 78...Kd5 79.Kb4, White wins) and refutations are not corrections
    assert problems("78...\\K d5 79.\\K b4 or 78...\\K d6 79.\\K d4. White wins.", (True, 79)) == []
    assert problems("39.\\R b1? h5, and Black holds.", (True, 39)) == []
    assert problems("Black misses the same idea as before, 39...h5!") == []
    assert problems("This draws: 42.\\K e5! \\K h5 43.\\K f4 g1=\\Q{} 44.\\B xg1, a draw.", (True, 42)) == []


def test_a_game_move_your_line_passes_over_without_a_mark():
    """Diagram 49 of the 1500-1599 book: the note shows 83...Rh3 84.Kb5, the game went 84.Ra5 unmarked."""
    from endgame_book.status import missed_moves
    chapter = ["\\game{Yassibag (1493)}{Tahaoglu (1695)}{Turkey Cup 2014}",
               "\\diagram[yassibag-tahaoglu-83b]{8/8/2K5/2R5/p6r/8/3k4/8 b - - 3 83}",
               "",
               "\\moves{83...\\R h3?}",
               "White has a simple way: 83...\\R h3 84.\\K b5 a3 85.\\K b4 \\R f3 86.\\R a5, and the game is a draw.",
               "",
               "\\moves{84.\\R a5 a3 85.\\R a4 \\K c2}",
               "0-1\\par"]
    found = missed_moves(chapter)
    assert list(found) == ["yassibag-tahaoglu-83b"]
    assert "84.Ra5" in found["yassibag-tahaoglu-83b"][0] and "84.Kb5" in found["yassibag-tahaoglu-83b"][0]
    marked = [line.replace("84.\\R a5 a3", "84.\\R a5? a3") for line in chapter]
    assert missed_moves(marked) == {}


def test_a_side_line_with_the_same_move_number_is_not_the_game():
    """Diagram 398 of the 1500-1599 book: the side line (56...f5+ 57.Kd4) belongs to 56.f4!, not to the
    game's 56.Bf8 f5+ 57.Ke3; the same move names do not make it the game."""
    from endgame_book.status import missed_moves
    chapter = ["\\game{Dhanuka Aman (1194)}{Flynn (1872)}{Hastings Masters 2022-23, 2023}",
               "\\diagram[dhanukaaman-flynn-56w]{8/1p6/4kp1B/7b/p3K3/5P2/8/8 w - - 0 56}",
               "",
               "\\moves{56.\\B f8?}",
               "White should get rid of the weakness first: 56.f4! \\B d1 (56...f5+ 57.\\K d4 a3 58.\\K c4, "
               "and the king joins the defence.) 57.f5+ \\K d7 58.\\B c1, and White draws.",
               "\\moves{56...f5+ 57.\\K e3 \\K d5 58.f4}",
               "0-1\\par"]
    assert missed_moves(chapter) == {}


def test_a_line_after_a_move_just_mentioned_goes_on_from_there():
    """Diagram 34 of the 1500-1599 book: 'after 60...Ke6: 61.Ke4 Ke7' goes on from 60...Ke6, not from the
    game's 60...Kg4 61.Ke4 Kh5, although 61.Ke4 was played in the game too."""
    from endgame_book.status import missed_moves
    chapter = ["\\game{Jungandreas (1564)}{Stowicek (1508)}{German Youth Teams 2017}",
               "\\diagram[jungandreas-stowicek-60b]{8/5p2/6p1/4PkP1/5P2/4K3/8/8 b - - 10 60}",
               "",
               "\\moves{60...\\K g4?}",
               "The only move is 60...\\K e6.",
               "",
               "The game is still a draw after 60...\\K e6, although now Black does have to calculate: "
               "61.\\K e4 \\K e7 62.f5 gxf5+ 63.\\K xf5 \\K e8, and the game is drawn.\\par",
               "\\moves{61.\\K e4 \\K h5 62.e6 fxe6 63.\\K e5 \\K g4}",
               "1-0\\par"]
    assert missed_moves(chapter) == {}


def test_the_erring_side_choosing_another_losing_move_is_not_flagged():
    """Diagram 88 of the 1500-1599 book: after 47...Kd5? the line shows White winning with 48.Rf8 e4;
    the game's 48...Ke6 is just another way for Black to lose."""
    from endgame_book.status import missed_moves
    chapter = ["\\game{Diaz Martin}{Sanchez Ramirez}{Test}",
               "\\diagram[diazmartin-sanchezramirez-47b]{4R3/8/4k1K1/4p3/8/2r2PP1/8/8 b - - 4 47}",
               "",
               "\\moves{47...\\K d5?}",
               "After 47...\\K d5? White wins: 48.\\R f8 e4 49.fxe4+ \\K xe4 50.g4.\\par",
               "\\moves{48.\\R f8 \\K e6 49.g4 \\R c1}",
               "1-0\\par"]
    assert missed_moves(chapter) == {}
    # the same line, but White goes wrong: that is flagged
    white_errs = [l.replace("48.\\R f8 \\K e6 49.g4", "48.\\R e7 \\K d4 49.g4") for l in chapter]
    assert "48.Re7" in missed_moves(white_errs)["diazmartin-sanchezramirez-47b"][0]


def test_a_game_move_your_comment_names_is_commented():
    """Diagram 37 of the 1500-1599 book: '46.Ke6! ... 46.h4? lets the win slip' names the game's move."""
    from endgame_book.status import missed_moves
    chapter = ["\\game{Akin}{Camlar}{Test}",
               "\\diagram[akin-camlar-45b]{8/1p4p1/1p6/1P1K4/5k2/8/7P/8 b - - 0 45}",
               "",
               "\\moves{45...\\K e3?}",
               "45...\\K e3? goes the wrong way, and after it White had 46.\\K e6!, going for the g-pawn. "
               "46.h4? lets the win slip.\\par",
               "\\moves{46.h4 \\K f4 47.\\K d6 \\K g4}",
               "1/2-1/2\\par"]
    assert missed_moves(chapter) == {}
    unnamed = [l.replace(" 46.h4? lets the win slip.", "") for l in chapter]
    assert "46.h4" in missed_moves(unnamed)["akin-camlar-45b"][0]


def _epub_converter(tmp_path):
    from endgame_book.epub import Converter
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "glossary.tex").write_text(
        "\\newglossaryentry{counting}{name={counting (practical play)},text={counting},\n"
        "  description={Count the moves instead of playing them out.}}\n", encoding="utf-8")

    class FakeBand:
        folder = str(tmp_path / "band")
        chapters = str(tmp_path / "band" / "chapters")

    conv = Converter(FakeBand(), "one", str(tmp_path))
    conv.reset()
    conv.matter = "main"
    return conv


def test_epub_text_moves_terms_and_diagram_links(tmp_path):
    """The ebook's text: pieces as figurines, a glossary link, a numbered diagram that a later \\xref finds."""
    from endgame_book.epub import strip_comments
    conv = _epub_converter(tmp_path)
    chapter = ("\\chapter{Rook vs rook}\\label{ch:rook}\n"
               "We use \\term{counting} here.% a comment\n\n"
               "\\game{Wang Hao (2737)}{Mamedyarov (2764)}{SportAccord Blitz Men 2012}\n"
               "\\diagram[wanghao-59b]{6R1/8/p7/2r5/1k6/5K2/8/8 b - - 2 59}\n"
               "\\moves{59...a5? 60.\\K e2 \\R xc1+ 61.e8=\\Q{}}\n"
               "See \\xref{Diagram}{wanghao-59b} and \\xref{Chapter}{ch:rook}.\\par")
    for _ in range(2):                       # as the real build: the second run knows the numbers
        conv.reset()
        conv.matter = "main"
        conv.convert(strip_comments(chapter))   # as when a file is read
        conv.flush()
    body = "\n".join(conv.chapters[-1].blocks)
    assert '<span class="chapnum">Chapter 1</span>' in body
    assert '<a class="term" href="glossary.xhtml#g-counting">counting</a>' in body
    assert "a comment" not in body
    assert '<p class="dnum">Diagram 1</p>' in body and "Wang Hao (2737) \u2013 Mamedyarov (2764)" in body
    fig = lambda c: f'<span class="fig">{c}</span>'
    assert f"<b>59...a5? 60.{fig(chr(0x2654))}e2 {fig(chr(0x2656))}xc1+ 61.e8={fig(chr(0x2655))}</b>" in body
    assert 'href="lichess.org' not in body and "https://lichess.org/analysis/standard/6R1/8/p7/2r5/1k6/5K2/8/8_b_-_-_2_59" in body
    assert '<a href="c001.xhtml#wanghao-59b">Diagram\u00a01</a>' in body
    assert '<a href="c001.xhtml#ch-rook">Chapter\u00a01</a>' in body


def test_epub_chart_becomes_a_table(tmp_path):
    """A stacked bar chart of the PDF becomes a table, from the top bar down."""
    conv = _epub_converter(tmp_path)
    chart = ("\\begin{axis}[xbar stacked,xmin=0,ytick={0,...,1},yticklabels={{Opposition},{Counting}},ymin=-0.5]\n"
             "\\addplot[fill=bar,draw=none] coordinates {(3.2,0) (6.5,1)};\n"
             "\\addplot[fill=night!70,draw=none] coordinates {(0.0,0) (12.9,1)};\n"
             "\\legend{a win thrown away,a draw lost}\n\\end{axis}")
    table = conv.chart(chart)
    assert table.index("Counting") < table.index("Opposition")
    assert "<th>a win thrown away</th>" in table and "<td>12.9%</td>" in table and "<td>\u2013</td>" in table


def test_game_book_marks_a_move_that_cannot_be_played():
    """Grandmaster Plays (Caruana): '21.Ne1 f5 22.Ne1' - the second Ne1 is marked, not the first."""
    import chess
    from endgame_book.gamebook import check_comment, mark_problems
    board = chess.Board("5r2/1p2qpbk/2nNb1pp/2Ppp3/1P2n3/2P1BNPP/4PPB1/Q2R2K1 w - - 1 20")
    text = "Capturing on e4 feels limp: 20.\\N xe4 dxe4 21.\\N e1 f5 22.\\N e1 \\R d8."
    problems = check_comment(text, {(20, True): board})
    assert [str(p) for p in problems] == ["20.Nxe4 ... 22...Rd8: 22.Ne1 cannot be played"]
    marked = mark_problems(text, problems)
    assert "21.\\N e1 f5 \\egbad{22.\\N e1}\\egcheck{22.\\N e1 cannot be played}" in marked


def test_game_book_prints_captures_with_a_cross():
    from endgame_book.gamebook import capture_signs
    assert capture_signs("32.\\R xb4 axb4 33.\\Q c4+ \\N bxc4 exd5 box") == \
        "32.\\R \\egx{}b4 a\\egx{}b4 33.\\Q c4+ \\N b\\egx{}c4 e\\egx{}d5 box"
    assert capture_signs("\\diagram{r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1}") == \
        "\\diagram{r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1}"


def test_epub_bibliography_as_in_the_pdf():
    from endgame_book.epub import bib_entry, bib_sort_key
    kasparov = {"author": "Kasparov, Garry", "title": "How Life Imitates Chess", "publisher": "Bloomsbury",
                "address": "New York", "year": "2007"}
    assert bib_entry(kasparov) == "Garry Kasparov. <i>How Life Imitates Chess</i>. New York: Bloomsbury, 2007"
    edited = {"editor": "Peter D. Kaufman", "title": "Almanack", "publisher": "Donning", "year": "2005"}
    assert bib_entry(edited).startswith("Peter D. Kaufman, editor. <i>Almanack</i>.")
    online = {"title": "Avoid Ineptitude", "url": "https://x.org", "urldate": "2026-10-27"}
    assert "(visited on 10/27/2026)" in bib_entry(online)
    # biblatex: by last name (else title), then year, then title
    keys = sorted([kasparov, edited, online], key=lambda e: bib_sort_key(e, ""))
    assert [e["title"] for e in keys] == ["Avoid Ineptitude", "How Life Imitates Chess", "Almanack"]


def test_game_book_check_and_mate_signs():
    import chess
    from endgame_book.gamebook import check_comment
    start = chess.Board("6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 30")
    before = {(30, True): start}
    assert check_comment("30.\\R e8\\# wins.", before) == []
    missing = check_comment("30.\\R e8 wins.", before)
    assert len(missing) == 1 and "30.Re8 mates: write 30.Re8#" in missing[0]
    extra = check_comment("30.\\R e7+ is slow.", before)
    assert len(extra) == 1 and "gives no check" in extra[0]


def test_study_import_notes_and_resignation():
    import io
    import chess.pgn
    from endgame_book.study_import import convert
    pgn = ('[White "Gukesh D"]\n[Black "Sindarov, Javokhir"]\n[Round "6.1"]\n[Date "2026.11.11"]\n[Result "0-1"]\n\n'
           '1. e4 { [%clk 1:59:55] } 1... e5 { [%clk 1:59:00] } 2. Nf3 { Leko: natural. } '
           '(2. Bc4 Nf6 $10 { c2 is fine. }) 2... Nc6 { Gukesh resigns. } 3. Bb5 a6 0-1')
    name, moves, notes = convert(chess.pgn.read_game(io.StringIO(pgn)), "World Championship 2026")
    assert name == "gukesh-sindarov-2026-game6"
    assert "[%clk" in moves and "Bb5" not in moves                   # the game ends where he resigns
    assert "@ 2.Nf3\nLeko: natural.\n\n\\egline{2.\\B c4 \\N f6: The position is equal. c2 is fine.}" in notes
    assert "@ 2...Nc6\nGukesh resigns.\n\n\\egline{3.\\B b5 a6}" in notes   # the rest is analysis


def test_side_lines_as_a_tree():
    """A side line that branches: the branches follow, one step further in, and the checker reads
    them as if they stood in parentheses."""
    import io
    import chess.pgn
    from endgame_book import study_import
    from endgame_book.gamebook import _tree_as_parentheses
    game = chess.pgn.read_game(io.StringIO("1. e4 (1. d4 d5 (1... Nf6 2. c4) 2. c4) (1. Nf3) 1... e5 *"))
    side = study_import._side(game.variations[1])
    assert side == "\\egline{1.d4}\n\\egline[2]{1...d5 2.c4}\n\\egline[2]{1...\\N f6 2.c4}"
    assert re.sub(r"\\s+", "", _tree_as_parentheses(side)) == "1.d4.(1...d52.c4.)(1...\\Nf62.c4.)"
