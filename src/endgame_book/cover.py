"""A cover for a book of games: 1600 x 2560 pixels (Kindle's size), dark, the title in the book's
orange, one board from the book's key moment in the middle, the author at the bottom.

    python -m endgame_book.cover gukesh-sindarov-2026

writes games/<book>/cover.jpg from games/<book>/cover.json:
    {"title": "Gukesh – Sindarov", "subtitle": "World Championship 2026", "line": "All 13 games of the match",
     "fen": "...", "lastmove": "f8f3", "caption": "13...Rxf3!!", "author": "Ming Lu"}
The EPUB uses games/<book>/cover.jpg when it is there."""

import json
import os
import sys

import chess
import chess.svg

W, H = 1600, 2560
NIGHT = (38, 42, 51)
OCRE = (243, 102, 25)
LIGHT = (236, 236, 236)
MUTED = (160, 164, 172)
SERIF_BOLD = "/usr/share/texmf/fonts/opentype/public/tex-gyre/texgyrepagella-bold.otf"
SERIF = "/usr/share/texmf/fonts/opentype/public/tex-gyre/texgyrepagella-regular.otf"
SERIF_ITALIC = "/usr/share/texmf/fonts/opentype/public/tex-gyre/texgyrepagella-italic.otf"


def _font(path: str, size: int):
    from PIL import ImageFont
    for p in (path, "C:/Windows/Fonts/georgiab.ttf", "C:/Windows/Fonts/georgia.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _board_png(fen: str, lastmove: str, size: int) -> "Image":
    import io
    import pymupdf
    from PIL import Image
    board = chess.Board(fen)
    move = chess.Move.from_uci(lastmove) if lastmove else None
    svg = chess.svg.board(board, lastmove=move, coordinates=False, size=size,
                          colors={"square light": "#eee3d3", "square dark": "#9c7b5b",
                                  "square light lastmove": "#f6a066", "square dark lastmove": "#e0782f",
                                  "margin": "#262a33"})
    doc = pymupdf.open(stream=svg.encode("utf-8"), filetype="svg")
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(size / doc[0].rect.width, size / doc[0].rect.width))
    return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")


def _centered(draw, y: int, text: str, font, fill) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(((W - (box[2] - box[0])) / 2 - box[0], y), text, font=font, fill=fill)
    return y + (box[3] - box[1])


def make_cover(spec: dict, target: str) -> str:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (W, H), NIGHT)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, W, 28], fill=OCRE)                     # a thin band of the book's colour
    y = _centered(draw, 230, spec["title"], _font(SERIF_BOLD, 156), OCRE)
    y = _centered(draw, y + 70, spec["subtitle"], _font(SERIF, 96), LIGHT)
    if spec.get("line"):
        _centered(draw, y + 50, spec["line"], _font(SERIF_ITALIC, 64), MUTED)
    size = 1160
    board = _board_png(spec["fen"], spec.get("lastmove", ""), size)
    top = 860
    draw.rectangle([(W - size) // 2 - 10, top - 10, (W + size) // 2 + 9, top + size + 9], fill=OCRE)
    img.paste(board, ((W - size) // 2, top))
    if spec.get("caption"):
        _centered(draw, top + size + 55, spec["caption"], _font(SERIF_BOLD, 92), OCRE)
    _centered(draw, H - 250, spec["author"], _font(SERIF, 100), LIGHT)
    draw.rectangle([0, H - 28, W, H], fill=OCRE)
    img.save(target, "JPEG", quality=92)
    return target


def main(argv=None) -> int:
    book = (argv or sys.argv[1:])[0]
    folder = os.path.join("games", book)
    spec = json.load(open(os.path.join(folder, "cover.json"), encoding="utf-8"))
    print("written   " + make_cover(spec, os.path.join(folder, "cover.jpg")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
