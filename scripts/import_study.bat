@echo off
rem A lichess study as a book of games: the moves with clock times, your comments and side lines as notes.
rem
rem Usage (from anywhere):
rem   import_study.bat <study.pgn> <book> [--players Gukesh Sindarov] [--title "..."]
rem e.g.
rem   import_study.bat "%USERPROFILE%\Desktop\study.pgn" gukesh-sindarov-2026 --players Gukesh Sindarov
rem then build the book with
rem   make_games.bat gukesh-sindarov-2026
rem
rem Download the study on lichess: the study's menu (the "share" tab), "Study PGN", with clocks and comments.
rem The book's files are written anew each time: change the comments in the study, then import again.

setlocal
set "REPO=%~dp0.."
cd /d "%REPO%"

set PY=
where py >nul 2>nul && set PY=py
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
    echo Python was not found. Install it from https://www.python.org/downloads/
    goto end
)

set "PYTHONPATH=%REPO%\src"
%PY% -m endgame_book.study_import %*

:end
echo.
pause
