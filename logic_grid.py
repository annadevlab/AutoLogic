"""logic_grid.py - the column/row grid of a grey tab.

Shapes in Excel are placed in pixels, but wires are drawn as cell borders, so both need to agree on
where every column and row starts.  Everything here is about that:
    COL_W      the width of each column (only the ones that are not Excel's default 9.14)
    COLX       COLX[c] = the pixel where column c starts
    xpos/ypos  pixel position of a column / row edge
    cell_of    the other way round: which cell a pixel is in (to anchor a shape)
Two sets of widths: BASE_W for sub-module tabs and FB_W for function-block tabs (wider G and K
for the call boxes).  load_base_widths() reads both from the base sheets in BASELINE_DS40-05.
"""


# Excel measures shape positions in "EMU": 9525 EMU = 1 pixel
EMU = 9525
# ---------------------------------------------------------------- grid geometry
# the width of the columns that are NOT Excel's default width (column number -> width)
COL_W = {1: 26, 2: 8.28515625, 3: 7.7109375, 18: 4.42578125, 19: 7.28515625, 20: 19.28515625}
# Excel's default column width
DEF_W = 9.140625
# every row is treated as 15 pixels high
ROW_PX = 15
# the tab uses columns A to AC (29 columns)
MAXCOL = 29


def col_px(c):
    # Excel's own conversion for Calibri 11 (max digit width 7 px): 9.140625 -> 64 px
    """Width of column c in pixels, the way Excel works it out from the column width."""
    # this column's width (or the default if it isn't listed)
    w = COL_W.get(c, DEF_W)
    # Excel's own formula for turning a column width into pixels
    return int(((256 * w + int(128 / 7)) / 256) * 7)


# COLX[c] will be the pixel where column c starts (two zeros so COLX[1] = 0)
COLX = [0, 0]
# add up the column widths one by one
for c in range(1, 60):
    COLX.append(COLX[-1] + col_px(c))  # COLX[c] = left edge of column c (1-based)

# column widths: sub-module tabs use LogicDiagram_basexx; function-block tabs (the ones that call
# sub-modules) use the spacing of LogicDiagram_AnalogValve (wide G/K for the call boxes)
# the widths used for sub-module tabs
BASE_W = dict(COL_W)
# the widths used for function-block tabs (wide G and K for the call boxes)
FB_W = {1: 17.0, 2: 10.43, 3: 11.71, 4: 8.57, 7: 23.71, 8: 8.29, 11: 16.29, 14: 8.29, 15: 8.71, 16: 11.0,
        19: 10.29, 20: 9.57, 21: 9.57}


def set_grid(widths):
    """Switch to a set of column widths and work out where every column starts."""
    # replace the widths with the new ones (in place, so other files see the change)
    COL_W.clear(); COL_W.update(widths)
    # forget the old column start positions
    del COLX[2:]
    # work them out again
    for c in range(1, 60):
        COLX.append(COLX[-1] + col_px(c))


def xpos(c, off=0):
    """Pixel x of the left edge of column c (plus an offset)."""
    # where the column starts, plus the offset
    return COLX[c] + off


def ypos(r, off=0):  # r 1-based, top edge of row r
    """Pixel y of the top edge of row r (plus an offset)."""
    # rows are all 15 px, so row r starts at (r - 1) x 15
    return (r - 1) * ROW_PX + off


def cell_of(xpx, ypx):
    """Which cell a pixel position falls in, and how far into it (used to anchor shapes)."""
    # start at column 1...
    c = 1
    # ...and move right until the next column starts after this x
    while COLX[c + 1] <= xpx:
        c += 1
    # which row (counting from 0)
    r = ypx // ROW_PX
    # Excel counts rows and columns from 0 here; also how far into the cell (in px)
    return c - 1, xpx - COLX[c], int(r), ypx - int(r) * ROW_PX  # zero-based col,row


# where blocks go across the sheet, depending on how many block columns a network needs
SLOTS = {1: [10], 2: [10, 14], 3: [6, 10, 14], 4: [5, 8, 11, 14], 5: [4, 6, 9, 12, 15]}
# column numbers: input tags in B or C, output tags in S or T
IN_B, IN_C, OUT_S, OUT_T = 2, 3, 19, 20
# the first column a wire from an input tag starts in
WIRE_FIRST = {IN_B: 3, IN_C: 4}
# the TIA block types and the text written on our gate shapes
GATE_TXT = {'&': 'AND', '>=1': 'OR', 'x': 'XOR', 'NOT': 'NOT', 'RET': 'RET', 'JMP': 'JMP', 'JMPN': 'JMPN'}
# comparison types (TIA symbol -> short name)
CMP_IMG = {'==': 'eq', '<': 'lt', '<=': 'le', '>': 'gt', '>=': 'ge'}


def load_base_widths(baseline):
    """Take the column widths from the base sheets in BASELINE_DS40-05.xlsx (if it is there).

    SUB_MODULE_BASE      -> BASE_W  (normal logic tabs)
    FUNCTION_BLOCK_BASE  -> FB_W    (tabs that call sub-modules: wide G and K for the call boxes)
    Columns the base sheet does not set keep Excel's default width (DEF_W).
    The dictionaries are changed in place so every module that imported them sees the new values.
    """
    # openpyxl reads Excel files
    import openpyxl
    from openpyxl.utils import column_index_from_string
    # open the baseline workbook
    wb = openpyxl.load_workbook(baseline, read_only=False)
    # do the same for both base sheets
    for sheet, widths in (('SUB_MODULE_BASE', BASE_W), ('FUNCTION_BLOCK_BASE', FB_W)):
        # no such sheet - keep the widths in the code
        if sheet not in wb.sheetnames:
            continue
        # the widths found on this sheet
        new = {}
        # every column that has a width set
        for letter, dim in wb[sheet].column_dimensions.items():
            # ignore Excel's default width
            if dim.width and dim.width != DEF_W:
                # the first column this entry covers
                lo = column_index_from_string(letter)
                # one entry can cover several columns
                hi = dim.max or lo            # one entry can cover several columns
                for c in range(lo, hi + 1):
                    # remember the width
                    new[c] = dim.width
        # replace the old widths with the new ones
        widths.clear()
        widths.update(new)
