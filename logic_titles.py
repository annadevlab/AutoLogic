"""logic_titles.py - network titles.

    fix_title   fixes obvious spelling mistakes in a TIA title (never tags or acronyms)
    nice_title  Title Case For Every Word
    title_lines splits a long title over several rows so it fits columns A..B
"""
# "os" works with files and folders
import os
# "re" finds patterns in text
import re
# col_px = width of a column in pixels
from logic_grid import col_px


# small words (kept for reference)
SMALL = {'if', 'or', 'and', 'not', 'the', 'of', 'to', 'a', 'an', 'in', 'on', 'for', 'by', 'when', 'is'}


# words the spell checker doesn't know but are correct in PLC work - never "fix" these
PLC_WORDS = {'pgc', 'inout', 'runhours', 'fb', 'fc', 'db', 'hmi', 'plc', 'scada', 'oip', 'dnp3', 'udt', 'pid', 'io',
             'setpoint', 'setpoints', 'changeover', 'standby', 'cleanup', 'oneshot', 'demote', 'demotion', 'unhealthy',
             'runtime', 'runtimes', 'enc', 'dec', 'reorder', 'interlock', 'interlocks', 'healthy', 'readback', 'subroutine'}


def fix_title(title, vocab):
    """Correct clear typos in a network title; never touch anything that looks like a tag or acronym."""
    # the spell-checking package
    try:
        from spellchecker import SpellChecker
    # not installed -> leave the title as it is
    except ImportError:
        return title, []
    # make the spell checker once and keep it for next time (it is slow to start)
    sc = fix_title.__dict__.setdefault('sc', SpellChecker())
    # the corrected title pieces, and a list of what was changed
    out, fixes = [], []
    # split the title into words and the bits between them (spaces, dashes...)
    for tok in re.split(r'(\W+)', title):
        # the word in lower case
        w = tok.lower()
        # leave it alone if: not a plain word, short, a tag word, a PLC word, already correct,
        if (not tok.isalpha() or len(w) < 5 or w in vocab or w in PLC_WORDS or w in sc
                # has no vowels (an acronym),
                or not re.search(r'[aeiou]', w)
                # or a British "-ise" spelling of a correct word
                or re.sub(r'is(e|ed|es|ing|ation)$', r'iz\1', w) in sc):   # British -ise spellings are fine
            # keep it unchanged
            out.append(tok); continue
        # ask the spell checker for its best guess
        cand = sc.correction(w)
        # only accept a guess that is close in length (avoids wild changes)
        if cand and cand != w and abs(len(cand) - len(w)) <= 2:
            # keep capitals if the word was in capitals
            new = cand.upper() if tok.isupper() else cand
            # use it and note the change for the Debug sheet
            out.append(new); fixes.append(f'{tok} -> {new}')
        else:
            # no good guess - keep the word
            out.append(tok)
    # the fixed title and the list of changes
    return ''.join(out), fixes


def tag_vocab(types):
    """Words that appear in the block's tag names - never "corrected" as spelling mistakes."""
    # the set of words
    v = set()
    # each tag name...
    for k in types:
        # ...cut into words at capital letters (iLocalTime -> i, Local, Time)
        for part in re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?![a-z])', k):
            # store each word in lower case
            v.add(part.lower())
    return v


# Places to look for a bold Times New Roman font file, used only to measure how wide a title is.
# Liberation Serif (Linux) has exactly the same letter widths as Times New Roman.
# the folder this file is in (the AutoLogic folder)
HERE = os.path.dirname(os.path.abspath(__file__))
BOLD_FONT_FILES = [
    os.path.join(HERE, 'resources', 'fonts', 'timesbd.ttf'),           # a copy you put in AutoLogic
    os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'timesbd.ttf'),   # Windows
    '/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf',      # Linux
    '/Library/Fonts/Times New Roman Bold.ttf',                           # Mac
]


_WIDTH = []      # remembers the width function once the font has been found


def text_width_function():
    """Return a function that gives the width in pixels of 8 pt bold text."""
    # already found the font -> reuse it
    if _WIDTH:
        return _WIDTH[0]
    # find it the first time
    _WIDTH.append(_find_width_function())
    return _WIDTH[0]


def _find_width_function():
    """Look for a bold Times New Roman font file and return a text-width function."""
    try:
        # Pillow (the PIL package) can measure text in a font
        from PIL import ImageFont
        # try each place in turn
        for path in BOLD_FONT_FILES:
            # the font file is there
            if os.path.exists(path):
                # measure in 8 pt (8 pt = 10.7 px on screen)
                return ImageFont.truetype(path, 8 * 96 / 72).getlength
    # Pillow isn't installed
    except ImportError:
        pass
    return lambda s: 6 * len(s)          # no font found: a rough guess of 6 px per letter


def title_lines(t):
    """Split a network title over as few rows as needed so it fits columns A..B (8 pt bold)."""
    # the text-measuring function
    width = text_width_function()
    # the space available: columns A + B, minus a margin
    room = col_px(1) + col_px(2) - 45
    # the words of the title
    words = t.split()
    # fits on one line (or is one word) -> one line
    if width(t) <= room or len(words) < 2:
        return [t]
    # try 2 lines, then 3, and so on
    for n in range(2, len(words) + 1):
        # the best way found so far for this number of lines
        best = None
        def split(ws, k):                       # all ways to cut the words into k lines
            """Every way of cutting the words into k lines."""
            # one line left -> all remaining words go on it
            if k == 1:
                yield [' '.join(ws)]; return
            # try every place to end the first line...
            for i in range(1, len(ws) - k + 2):
                # ...and every way to split the rest
                for rest in split(ws[i:], k - 1):
                    yield [' '.join(ws[:i])] + rest
        # try every way to split into n lines
        for lines in split(words, n):
            # the widest line of this split
            w = max(width(l) for l in lines)
            # it fits, and is more even than the best so far -> keep it
            if w <= room and (best is None or w < best[0]):
                best = (w, lines)
        # found a split that fits -> use it
        if best:
            return best[1]
    # (should never get here) one word per line
    return words


def nice_title(t):
    """Every word capitalised (also after - and /); words without vowels stay upper case (PGC, HMI)."""
    def cap(w):
        """Capitalise one word (acronyms without vowels go fully upper case)."""
        # empty -> nothing to do
        if not w: return w
        # no vowels (PGC, HMI) -> all capitals
        if not re.search(r'[aeiouAEIOU]', w) and w.isalpha(): return w.upper()
        # otherwise: first letter capital, the rest small
        return w[:1].upper() + w[1:].lower()
    # capitalise every word, and every part of a word joined by - or /
    return ' '.join('/'.join('-'.join(cap(p) for p in part.split('-')) for part in word.split('/'))
                    for word in t.split())


