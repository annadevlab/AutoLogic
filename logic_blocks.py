"""logic_blocks.py - shared pieces for laying out a network.

    Sheet       holds everything drawn on the tab so far (wires as borders, texts, shapes, notes)
    item_kind   what kind of drawing a TIA block gets (gate, comparator, box, timer, coil, ...)
    item_cols   how many columns it takes
    item_rect   its size in pixels
    note        adds a line to the Debug sheet
"""
# pixel positions of columns and rows
from logic_grid import xpos, ypos
# tells whether a block is a sub-module call
from logic_simplify import is_fb_call
# the collection of Excel shapes
from logic_shapes import Drawing


# ---------------------------------------------------------------- layout + draw
class Sheet:
    """Everything drawn on the tab so far: wire borders, cell texts, fills, links, shapes and notes."""
    def __init__(self):
        """An empty tab."""
        # wires are drawn as cell borders: bottom borders = flat wires
        self.bottom = {}   # (row, col) -> style
        # left borders = upright wires
        self.left = {}
        # text to write in cells, and what kind of text it is (tag, title, pin...)
        self.text = {}     # (row,col) -> (value, kind)
        # the shapes (blocks, dots, lines)
        self.dr = Drawing()
        # cells where two different wires tried to use the same border (shown on the Debug sheet)
        self.conflicts = []
        # merged cells (none at the moment)
        self.merges = []
        # which wire owns each border (to spot two wires running into each other)
        self.bown, self.lown = {}, {}
        self.boxes = []   # drawn block rectangles (px)
        self.notes = []   # debug entries
        # the row each network starts on
        self.net_row = {}
        # constants used (kept for reference)
        self.consts = set()
        self.fills = {}    # (row, col) -> rgb
        self.links = {}    # (row, col) -> 'Sheet'!A1

    def hwire(self, row, c0, c1, style, owner=None):
        """Draw a horizontal wire as bottom borders along a row (remembers who owns each cell)."""
        # every cell along the row from column c0 to c1
        for c in range(c0, c1 + 1):
            # this cell's position
            k = (row, c)
            # another wire already uses this border with a different style -> note the clash
            if k in self.bottom and self.bottom[k] != style:
                self.conflicts.append(k)
            # draw the border
            self.bottom[k] = style
            # remember which wire it belongs to
            self.bown[k] = owner

    def vwire(self, col, r0, r1, style, owner=None):  # vertical between bottom of r0 and bottom of r1
        """Draw a vertical wire as left borders down a column."""
        # every row between r0 and r1
        for r in range(min(r0, r1) + 1, max(r0, r1) + 1):
            k = (r, col)
            # another wire already uses this border with a different style -> note the clash
            if k in self.left and self.left[k] != style:
                self.conflicts.append(k)
            # draw the border
            self.left[k] = style
            # remember which wire it belongs to
            self.lown[k] = owner



# ---------------------------------------------------------------- block catalogue
# TIA block symbols -> the word written on our gate shapes
GATES = {'&': 'AND', '>=1': 'OR', 'x': 'XOR', 'NOT': 'NOT', 'RET': 'RET', 'JMP': 'JMP', 'JMPN': 'JMPN'}
# TIA comparison symbols -> the text written in our comparator box
CMP_TXT = {'==': 'a = b', '<>': 'a <> b', '<': 'a < b', '<=': 'a ≤ b', '>': 'a > b', '>=': 'a ≥ b'}
# the timer types
TIMERS = {'TON', 'TOF', 'TP'}
# the edge (one-shot) types
EDGES = {'P_TRIG', 'N_TRIG'}
# box blocks we know how to draw
KNOWN_BOXES = {'MOVE', 'MOVE_BLK', 'ADD', 'SUB', 'MUL', 'DIV', 'MOD', 'OUT_RANGE', 'IN_RANGE', 'LIMIT', 'MIN', 'MAX',
               'MUX', 'SEL', 'CONV', 'CALCULATE', 'NORM_X', 'SCALE_X', 'RS', 'SR', 'FILL_BLK', 'UMOVE_BLK', 'SWAP', 'ABS'}


def item_kind(b):
    """Which kind of drawing a block gets: gate, cmp(arator), box, timer, edge, coil, latch, jump, fb (call box)."""
    # the TIA block type
    t = b['type']
    # a call of another function block -> call box
    if is_fb_call(b): return 'fb'
    # a coil (= / S / R writing a variable)
    if b.get('coil'): return 'coil'
    # AND / OR / XOR / NOT / RET / JMP
    if t in GATES: return 'gate'
    # a comparison (==, <>, <, ...)
    if t in CMP_TXT: return 'cmp'
    # TON / TOF / TP
    if t in TIMERS: return 'timer'
    # P_TRIG / N_TRIG
    if t in EDGES: return 'edge'
    # everything else (MOVE, ADD, ...) is a box
    return 'box'


FB_COL, FB_COLS = 7, 6          # a sub-module call box always spans G..L


def item_cols(b):
    """How many grid columns a block takes up."""
    # a call box is 6 columns wide (G..L)
    if item_kind(b) == 'fb': return FB_COLS
    # gates, comparators, timers, coils... take 1 column
    if item_kind(b) != 'box': return 1
    # a CALCULATE box is as wide as its formula needs
    if b.get('formula'):   # CALCULATE: wide enough for its formula (64 px columns)
        return max(2, 1 + -(-(6 * len(b['formula']) + 24) // 64))
    # other boxes take 2 columns
    return 2


def item_rect(b, prow):
    """Pixel footprint of a drawn item (box, gate, coil...) including the label above a JMP/RET."""
    # the sheet row of every pin of the block
    rr = [prow(p) for p in b['inputs'] + b['outputs']] or [0]
    # the block's starting column and width in columns
    s = b['_slot']; c = b['_cols']
    # call box:
    if item_kind(b) == 'fb':
        # from its first column to its last, two rows above/below its pins
        return xpos(s), ypos(min(rr) - 2), xpos(s + c), ypos(max(rr) + 2)
    # every block straddles a column boundary (fixed pixel offsets, so wide columns don't stretch it)
    # every block straddles a column boundary (fixed pixel offsets, so wide columns don't stretch it)
    # wide blocks: from 34 px before to 30 px after the column boundaries
    if c >= 2: x0, x1 = xpos(s + 1) - 34, xpos(s + c - 1) + 30
    # narrow blocks: 25 px either side of one boundary
    else: x0, x1 = xpos(s + 1) - 25, xpos(s + 1) + 25
    # the top: above the first pin (more room for a formula or a header)
    top = ypos(min(rr) + 1) - (36 if b.get('formula') else 24 if c >= 2 else 12)
    # JMP / RET have their label above them
    if b['type'] in ('JMP', 'JMPN', 'RET'): top -= 14
    # the bottom: just below the last pin
    bot = ypos(max(rr) + 1) + (9 if c >= 2 else 12)
    # timers are a fixed 33 px tall around their pins
    if item_kind(b) == 'timer': top, bot = ypos(min(rr) + 1) - 17, ypos(max(rr) + 1) + 17
    # a NOT in front of an input makes the footprint wider on the left
    if b.get('_not_col') and any(p.get('negated') for p in b['inputs']):
        x0 = min(x0, xpos(b['_not_col'] + 1) - 24)
    # (left, top, right, bottom) in pixels
    return x0, top, x1, bot


def note(S, n, sev, cat, detail, row=None):
    """Add a line to the Debug sheet for this network."""
    # one line on the Debug sheet: network, title, sheet row, severity, category, detail
    S.notes.append({'net': n['number'], 'title': n['title'], 'row': row or S.net_row.get(n['number']),
                    'sev': sev, 'cat': cat, 'detail': detail})


# the gate types that combine inputs
GATE_TYPES = ('&', '>=1', 'x')

