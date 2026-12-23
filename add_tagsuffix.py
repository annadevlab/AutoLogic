"""add_tagsuffix.py - puts the yellow-tab tag suffixes into the sub-module call boxes of a grey tab.

On a function-block grey tab (e.g. LogicDiagram_TwoUnits) each sub-module call is drawn as a box
G..L.  Column G/K holds the pin name and the cell next to it (H for inputs, L for outputs) is
left free for the pin's tag suffix.  A suffix is filled in when the call pin is wired straight to
one of the block's own pins - you can tell because that pin name is written as the tag on the
same row (columns B..F on the left, S..U on the right).

The suffix itself is read from the block's yellow tab (Module Connections: pin name in L / P,
its suffix in M / Q).

This runs on its own, after both tabs exist, so the grey-tab and yellow-tab code never depend on
each other.  It edits the file's XML directly so all the drawn shapes are kept.
"""
# zipfile = open the xlsx insides, shutil = copy and move files
import zipfile
import shutil
# tempfile = scratch files
import tempfile
# hide openpyxl's warnings about drawings it can't read (harmless)
import warnings
warnings.filterwarnings('ignore')
# openpyxl reads Excel files
import openpyxl
# lxml reads and writes XML (the insides of the xlsx)
from lxml import etree

# the XML "name tag" of Excel sheets
M = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
CALL_BOX_FILL = 'FFF2CC'          # the pale yellow of the call-box pin cells


def suffixes_from_yellow(yellow_xlsx, tab):
    """{pin name: tag suffix} from one yellow tab (uses the stored formula answers)."""
    # open the yellow tab (data_only = read the formula answers, i.e. the suffixes)
    ws = openpyxl.load_workbook(yellow_xlsx, data_only=True)[tab]
    # pin name -> suffix
    out = {}
    # every row from the first pin row down
    for r in range(11, ws.max_row + 1):
        # inputs: name in L, suffix in M; outputs/in-outs: name in P, suffix in Q
        for name_col, suffix_col in (('L', 'M'), ('P', 'Q')):
            # the name and the suffix
            name, suffix = ws[f'{name_col}{r}'].value, ws[f'{suffix_col}{r}'].value
            # both there -> remember them
            if isinstance(name, str) and isinstance(suffix, str) and suffix:
                out[name.strip()] = suffix
    # all of them
    return out


def block_of_grey(grey_xlsx, sheet):
    """The block name written in B2 of the grey tab, e.g. WC_PGC_TWO_UNITS."""
    # open the grey tab
    ws = openpyxl.load_workbook(grey_xlsx, read_only=True)[sheet]
    # B2 holds the block name
    return str(ws['B2'].value or '').strip()


def sheet_part(z, sheet):
    """The file inside the xlsx that holds a given tab, e.g. 'xl/worksheets/sheet3.xml'."""
    # the XML name of a link id
    R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
    # the list of sheets
    wb = etree.fromstring(z.read('xl/workbook.xml'))
    # link id -> file
    rels = {r.get('Id'): r.get('Target') for r in etree.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    # each sheet
    for sh in wb.find('{%s}sheets' % M):
        # the one we want:
        if sh.get('name') == sheet:
            # its file
            t = rels[sh.get(R)].lstrip('/')
            # as a full path inside the zip
            return t if t.startswith('xl/') else 'xl/' + t
    # not found
    raise KeyError(sheet)


def cells_to_fill(grey_xlsx, sheet, suffixes):
    """Find the empty acronym cells of the call boxes whose pin is wired to one of the block's pins.

    Returns {'H388': 'CST1', 'L390': 'DTY3', ...}.
    """
    # open the grey tab
    ws = openpyxl.load_workbook(grey_xlsx)[sheet]

    def pale_yellow(c):
        """True if the cell has the pale-yellow call-box fill."""
        # has a fill, and the fill is FFF2CC
        return bool(c.fill and c.fill.fill_type) and (c.fill.fgColor.rgb or '')[-6:] == CALL_BOX_FILL

    def tag_on_row(r, cols):
        """The first text cell in the given columns of row r (the tag wired to that pin)."""
        # look in each column
        for c in cols:
            # the cell's value
            v = ws.cell(r, c).value
            # text -> that's the tag
            if isinstance(v, str):
                # (without any # in front)
                return v.strip().lstrip('#')
        # no tag on this row
        return None

    # cell -> suffix to write
    hits = {}
    # every row
    for r in range(1, ws.max_row + 1):
        # input side: pin name in G (col 7), acronym cell H (col 8), tag on the left in B..F
        # the cell in G
        g = ws.cell(r, 7)
        # pale-yellow G and an empty pale-yellow H -> an input pin of a call box
        if isinstance(g.value, str) and pale_yellow(g) and pale_yellow(ws.cell(r, 8)) and not ws.cell(r, 8).value:
            # the tag on the left
            tag = tag_on_row(r, (2, 3, 4, 5, 6))
            # it is one of the block's own pins:
            if tag in suffixes:
                # put its suffix in H
                hits[f'H{r}'] = suffixes[tag]
        # output side: pin name in K (col 11), acronym cell L (col 12), tag on the right in S..U
        # the cell in K
        k = ws.cell(r, 11)
        # pale-yellow K and an empty pale-yellow L -> an output pin of a call box
        if isinstance(k.value, str) and pale_yellow(k) and pale_yellow(ws.cell(r, 12)) and not ws.cell(r, 12).value:
            # the tag on the right
            tag = tag_on_row(r, (19, 20, 21))
            # it is one of the block's own pins:
            if tag in suffixes:
                # put its suffix in L
                hits[f'L{r}'] = suffixes[tag]
    # all the cells to fill
    return hits


def write_cells(grey_xlsx, sheet, out_xlsx, hits):
    """Write the suffixes into the grey tab's XML (font of the pin name, left-aligned)."""
    # open the xlsx (a zip)
    z = zipfile.ZipFile(grey_xlsx)
    # the tab's file
    part = sheet_part(z, sheet)
    # read the tab's XML
    root = etree.fromstring(z.read(part))
    # read the styles
    styles = etree.fromstring(z.read('xl/styles.xml'))
    # the list of cell styles
    xfs = styles.find('{%s}cellXfs' % M)
    # cell reference -> its XML element
    cells = {c.get('r'): c for c in root.iter('{%s}c' % M)}
    # (style pairs already made, so each is only made once)
    made = {}                                  # (acronym style, pin style) -> new style number

    def acronym_style(ref):
        """A copy of the acronym cell's style, with the pin name's font and left alignment."""
        # the pin name's cell (G for an H cell, K for an L cell)
        pin_ref = ('G' if ref[0] == 'H' else 'K') + ref[1:]
        key = (cells[ref].get('s'), cells[pin_ref].get('s'))
        # not made yet:
        if key not in made:
            # copy the acronym cell's style (keeps the pale fill and borders)
            xf = etree.fromstring(etree.tostring(xfs[int(cells[ref].get('s') or 0)]))
            # use the pin name's font
            xf.set('fontId', xfs[int(cells[pin_ref].get('s') or 0)].get('fontId'))
            xf.set('applyFont', '1')
            # remove any alignment
            for a in xf.findall('{%s}alignment' % M):
                xf.remove(a)
            # and left-align
            etree.SubElement(xf, '{%s}alignment' % M, horizontal='left', vertical='center')
            xf.set('applyAlignment', '1')
            # add it to the style list
            xfs.append(xf)
            xfs.set('count', str(len(xfs)))
            # remember its number
            made[key] = len(xfs) - 1
        # the style's number
        return str(made[key])

    # each cell to fill
    for ref, text in hits.items():
        # its XML
        c = cells[ref]
        # give it the new style
        c.set('s', acronym_style(ref))
        # empty it
        for child in list(c):
            c.remove(child)
        # it will hold text directly
        c.set('t', 'inlineStr')
        # write the suffix
        t = etree.SubElement(etree.SubElement(c, '{%s}is' % M), '{%s}t' % M)
        t.text = text

    # write a new xlsx to a scratch file...
    tmp = tempfile.mktemp(suffix='.xlsx')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zo:
        # ...copying every part
        for item in z.infolist():
            data = z.read(item.filename)
            # except the tab, which gets the changed XML
            if item.filename == part:
                data = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
            # and the styles, which get the new style
            elif item.filename == 'xl/styles.xml':
                data = etree.tostring(styles, xml_declaration=True, encoding='UTF-8', standalone=True)
            zo.writestr(item, data)
    # close the original
    z.close()
    # move the new file to where it should go
    shutil.move(tmp, out_xlsx)


def add_suffixes(grey_xlsx, sheet, yellow_xlsx, out_xlsx):
    """Fill the call-box suffixes of one grey tab, if the yellow workbook has its block.

    The result is written to out_xlsx (the original file is not changed).
    Returns the cells filled ({} if the block has no yellow tab or no call boxes).
    """
    # the block this grey tab is for
    block = block_of_grey(grey_xlsx, sheet)
    # the yellow workbook's tab names
    yellow_tabs = openpyxl.load_workbook(yellow_xlsx, read_only=True).sheetnames
    # no yellow tab for it:
    if block[:31] not in yellow_tabs:
        # just copy the grey file unchanged
        shutil.copy(grey_xlsx, out_xlsx)
        # nothing filled
        return {}
    # find the cells to fill
    hits = cells_to_fill(grey_xlsx, sheet, suffixes_from_yellow(yellow_xlsx, block[:31]))
    # fill them
    write_cells(grey_xlsx, sheet, out_xlsx, hits)
    # the cells filled
    return hits
