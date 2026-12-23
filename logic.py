"""logic.py - makes a GREY tab (logic diagram) from a TIA Portal PDF printout.

This is the top of the grey-tab code; the work is split over:
    understandpdf.py   reads the PDF
    logic_simplify.py  tidies the logic
    logic_grid.py      column/row grid
    logic_titles.py    network titles
    logic_blocks.py    shared layout pieces
    logic_layout.py    lays out and draws each network
    logic_fb.py        sub-module call boxes
    logic_shapes.py    Excel shapes
autologic.py (options 1 and 2) calls build() and then double-checks the result.
"""
# os = files/folders, re = text patterns, sys = command line, zipfile = open xlsx insides, tempfile = scratch files
import os, re, sys, zipfile, tempfile
# openpyxl writes Excel files
import openpyxl
# the cell formatting pieces: borders, line styles, fonts, alignment, fills
from openpyxl.styles import Border, Side, Font, Alignment, PatternFill
# colours
from openpyxl.styles.colors import Color
# CL(3) = "C" (column number -> letter)
from openpyxl.utils import get_column_letter as CL
# reading the PDF: the logic, which section each variable is in, and the data types
from understandpdf import parse, parse_interface, parse_types
# the column grid
from logic_grid import BASE_W, COL_W, DEF_W, FB_W, MAXCOL, set_grid
# network titles
from logic_titles import fix_title, nice_title, tag_vocab, title_lines
# tidying the logic
from logic_simplify import is_fb_call, prepare_model, simplify
# the coil / latch shapes from resources/shapes
from logic_shapes import load_shapes
# the record of everything drawn, and Debug notes
from logic_blocks import Sheet, note
# draws a normal network
from logic_layout import layout_network
# draws a network that is just a sub-module call
from logic_fb import layout_fb


def build(pdf, out_xlsx, shapes_dir, sheet_name=None, extra_sheets=()):
    """Make the grey tab for one TIA PDF and save it to out_xlsx.

    1. read the PDF into a model (blocks, wires, tags)          understandpdf.py
    2. tidy the model (single-input gates, negations...)          logic_simplify.py
    3. lay out and draw each network, top to bottom               logic_layout.py / logic_fb.py
    4. write the cells (tags, borders = wires, titles)            here, with openpyxl
    5. add the Debug sheet, then put the drawn shapes in the file here
    Returns (model, report, S): report lists what each network was unsure about.
    """
    # 1. read the PDF: all networks with their blocks, wires and tags
    model = parse(pdf)
    # which section (Input/Output/Static...) each variable is in
    iface = parse_interface(pdf)
    # the coil / latch shapes
    pieces = load_shapes(shapes_dir)
    # every variable's data type (Bool, Int...)
    types = parse_types(pdf)
    # an empty tab to draw on
    S = Sheet()
    # the first network starts on row 5
    row = 5
    # what each network was unsure about (printed at the end)
    report = []
    # the words in the tag names (so the spell checker leaves them alone)
    vocab = tag_vocab(types)
    # 2. block-wide tidying (variant copies, negated outputs, /=)
    prepare_model(model, S)
    # does any network call a sub-module? then it is a function-block tab
    fb_tab = any(is_fb_call(bb) for nn in model['networks'] if not nn.get('_skip') for bb in nn['blocks'])
    # use the function-block column widths, or the sub-module ones
    set_grid(FB_W if fb_tab else BASE_W)
    # (no tab names known here - call boxes link by the naming rule)
    sheets = []
    # 3. draw each network in turn
    for n in model['networks']:
        # a variant-copy network that is left out:
        if n.get('_skip'):
            # note it on the Debug sheet
            S.notes.append({'net': n['number'], 'title': n['title'], 'row': row, 'sev': 'INFO', 'cat': 'Skipped',
                            'detail': 'WC_VARIANT_COPY network - left out; its t-copies are shown by their original iq names'})
            # next network
            continue
        # tidy this network's logic
        simplify(n, iface)
        # put any notes from the tidying on the Debug sheet
        for sev, cat, det in n.get('_prep', []):
            S.notes.append({'net': n['number'], 'title': n['title'], 'row': row, 'sev': sev, 'cat': cat, 'detail': det})
        # fix spelling mistakes in the title
        fixed, fixes = fix_title(n['title'], vocab)
        # and make it Title Case
        n['_title'] = nice_title(fixed)
        # a wrapped title grows upwards; keep the gap below it
        row += len(title_lines(n['_title'])) - 1      # a wrapped title grows upwards; keep the gap below it
        # remember the network's row
        S.net_row[n['number']] = row
        # note each spelling fix
        for f in fixes:
            note(S, n, 'INFO', 'Title spelling corrected', f'{f}  (check the wording)', row)
        # an empty network: just the title
        if not n['blocks'] and not n['_nets']:
            S.text[(row, 2)] = (n['_title'], 'title')
            # the next network starts 3 rows down
            row += 3
            continue
        # the sub-module calls in this network
        fbs = [b for b in n['blocks'] if is_fb_call(b)]
        # the network is only one call:
        if len(fbs) == 1 and len(n['blocks']) == 1:
            # draw it as a call box with every pin listed
            row = layout_fb(S, n, row, fbs[0], iface, sheets)
            continue
        # (the tab names, for links)
        S.sheets = sheets
        # draw the network; get the next free row back
        row = layout_network(S, n, iface, row, pieces, types)
        # remember what it was unsure about
        report.append((n['number'], n['title'], [e['detail'] for e in S.notes if e['net'] == n['number'] and e['sev'] != 'INFO']))
    # the block's name, e.g. WC_PGC_MAIN
    name = (model['block'].get('name') or 'BLOCK')
    # the tab name: LogicDiagram_ + the name without WC_PGC_, each word capitalised (max 31 letters)
    sheet_name = sheet_name or ('LogicDiagram_' + ''.join(w.capitalize() for w in re.sub(r'^WC_(PGC_)?', '', name).split('_')))[:31]
    # ---------------- 4. the workbook (cells)
    # ---------------- workbook (cells)
    # a new, empty workbook
    wb = openpyxl.Workbook()
    # its one sheet gets the tab name
    ws = wb.active; ws.title = sheet_name
    # grey tab colour, like the logic tabs
    ws.sheet_properties.tabColor = Color(theme=0, tint=-0.249977111117893)   # grey, like the logic tabs
    # set every column's width
    for c in range(1, MAXCOL + 1):
        ws.column_dimensions[CL(c)].width = COL_W.get(c, DEF_W)
    # default row height (11.25 pt = 15 px)
    ws.sheet_format.defaultRowHeight = 11.25
    ws.sheet_format.customHeight = True
    # show the grid lines
    ws.sheet_view.showGridLines = True
    # tnr() = Times New Roman 8 pt (bold etc. can be added)
    tnr = lambda **k: Font(name='Times New Roman', size=8, **k)
    # the headings on row 1: column -> (text, alignment)
    hdr = {2: ('Input', 'right'), 3: ('Internal', 'right'), 19: ('Internal', 'left'), 20: ('Output', None), 22: ('Comment', 'left')}
    for c, (t, al) in hdr.items():
        # bold heading
        ws.cell(1, c, t).font = tnr(bold=True)
        # aligned left or right
        if al: ws.cell(1, c).alignment = Alignment(horizontal=al)
    # row 2 is a light grey bar...
    grey = PatternFill('solid', fgColor=Color(theme=0, tint=-0.1499984740745262))
    for c in range(2, MAXCOL + 1):
        # ...across the whole width
        ws.cell(2, c).fill = grey; ws.cell(2, c).font = tnr()
    # with the block's name in bold
    ws.cell(2, 2, name).font = tnr(bold=True)
    # the last row used
    maxrow = row + 2
    # side("medium") = a medium line; side(None) = no line
    side = lambda s: Side(style=s) if s else Side()
    # every cell that has a wire border
    cells = set(S.bottom) | set(S.left)
    for (r, c) in cells:
        cell = ws.cell(r, c)
        # set its bottom and left borders (the wires)
        cell.border = Border(bottom=side(S.bottom.get((r, c))), left=side(S.left.get((r, c))))
    # every cell with text
    for (r, c), (v, kind) in S.text.items():
        # write the text
        cell = ws.cell(r, c, v)
        # a network title:
        if kind == 'title':
            # split it over rows if it is too long
            lines = title_lines(v)
            # each line goes one row higher, ending on the title row
            for i, l in enumerate(lines):
                tc = ws.cell(r - (len(lines) - 1) + i, c, l)
                # bold, right-aligned
                tc.font = tnr(bold=True); tc.alignment = Alignment(horizontal='right', vertical='center')
        # an input tag: right-aligned (next to its wire)
        elif kind == 'in':
            cell.font = tnr(); cell.alignment = Alignment(horizontal='right', vertical='center')
        # an output tag: left-aligned
        elif kind == 'out':
            cell.font = tnr(); cell.alignment = Alignment(horizontal='left', vertical='center')
        # a comment (not used at the moment): blue italic, wrapped
        elif kind == 'comment':
            cell.font = Font(name='Times New Roman', size=8, italic=True, color=Color(theme=4))
            cell.alignment = Alignment(vertical='top', wrap_text=True)
        # a warning: bold red
        elif kind == 'warn':
            cell.font = Font(name='Times New Roman', size=8, bold=True, color='C00000')
        # a call box title: bold, underlined, blue if it is a link
        elif kind == 'fbtitle':
            cell.font = tnr(bold=True, underline='single', color='0563C1' if (r, c) in S.links else None)
            # centred across the box
            cell.alignment = Alignment(horizontal='centerContinuous', vertical='center')
            for cc in range(c + 1, c + 6):
                ws.cell(r, cc).alignment = Alignment(horizontal='centerContinuous', vertical='center')
        # a call box input pin: right-aligned
        elif kind == 'fbin':
            cell.font = tnr(); cell.alignment = Alignment(horizontal='right', vertical='center')
        # a call box output pin: right-aligned
        elif kind == 'fbout':
            cell.font = tnr(); cell.alignment = Alignment(horizontal='right', vertical='center')
    # the pale yellow fills of the call boxes
    for (r, c), rgb in S.fills.items():
        ws.cell(r, c).fill = PatternFill('solid', fgColor=rgb)
    # the links on call box titles (to the sub-module's tab)
    for (r, c), loc in S.links.items():
        from openpyxl.worksheet.hyperlink import Hyperlink; ws.cell(r, c).hyperlink = Hyperlink(ref=ws.cell(r, c).coordinate, location=loc)
    # every cell in the used area...
    for r in range(1, maxrow + 1):
        for c in range(1, MAXCOL + 1):
            cell = ws.cell(r, c)
            # ...gets Times New Roman 8 if it doesn't have it already
            if cell.font.name != 'Times New Roman':
                cell.font = tnr()
    # merged cells (none at the moment)
    for (r0, c0, r1, c1) in S.merges:
        ws.merge_cells(start_row=r0, start_column=c0, end_row=r1, end_column=c1)
    # print settings: A4...
    ws.page_setup.paperSize = 9
    # ...landscape...
    ws.page_setup.orientation = 'landscape'
    # ...fit to one page wide
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
    # ---------------- 5. debug tab: everything the generator was unsure about, network by network
    # ---------------- debug tab: everything the generator was unsure about, network by network
    # a second sheet called Debug
    dbg = wb.create_sheet('Debug')
    # its title
    dbg.append([f'Debug - {sheet_name} (generated from {os.path.basename(pdf)})'])
    # bold, size 12
    dbg['A1'].font = Font(bold=True, size=12)
    # the column headings
    dbg.append(['Network', 'Title', 'Sheet row', 'Severity', 'Category', 'Detail'])
    # bold on grey
    for c in dbg[2]: c.font = Font(bold=True); c.fill = PatternFill('solid', fgColor='D9D9D9')
    # errors first, then warnings, then information
    order = {'ERROR': 0, 'WARN': 1, 'INFO': 2}
    # (to skip repeated notes)
    seen = set()
    # every note, by network then severity
    for e in sorted(S.notes, key=lambda e: (e['net'], order.get(e['sev'], 3))):
        # a note is a repeat if network, category and detail are the same
        key = (e['net'], e['cat'], e['detail'])
        # skip repeats
        if key in seen: continue
        seen.add(key)
        # one row per note
        dbg.append([e['net'], nice_title(e['title']), e['row'], e['sev'], e['cat'], e['detail']])
        # colour the severity: red, orange or blue
        col = {'ERROR': 'C00000', 'WARN': 'C65911', 'INFO': '2F5597'}.get(e['sev'], '000000')
        dbg.cell(dbg.max_row, 4).font = Font(bold=True, color=col)
    # nothing at all to note:
    if len(seen) == 0:
        # say so
        dbg.append(['', 'Nothing flagged', '', '', '', ''])
    # column widths
    for col, wdt in zip('ABCDEF', (9, 48, 10, 10, 24, 100)):
        dbg.column_dimensions[col].width = wdt
    # filter buttons on the headings
    dbg.auto_filter.ref = f'A2:F{dbg.max_row}'
    # headings stay visible when scrolling
    dbg.freeze_panes = 'A3'
    # any extra sheets asked for (not used by AutoLogic at the moment)
    for title, rows in extra_sheets:
        cs = wb.create_sheet(title[:31])
        cs.append(['Network', 'Sheet row', 'Finding'])
        for c in cs[1]: c.font = Font(bold=True)
        for r in rows: cs.append(list(r))
        cs.column_dimensions['A'].width = 52; cs.column_dimensions['B'].width = 10; cs.column_dimensions['C'].width = 90
    # save the workbook to a scratch folder first...
    tmp = tempfile.mkdtemp()
    p0 = os.path.join(tmp, 'base.xlsx')
    wb.save(p0)
    # ---------------- 6. inject drawing: copy it into the real file, adding the shapes
    # ---------------- inject drawing
    # the scratch file
    zin = zipfile.ZipFile(p0)
    # the real output file
    zout = zipfile.ZipFile(out_xlsx, 'w', zipfile.ZIP_DEFLATED)
    # copy every part across...
    for it in zin.infolist():
        d = zin.read(it.filename)
        # ...the sheet itself:
        if it.filename == 'xl/worksheets/sheet1.xml':
            # as text
            s = d.decode()
            # make sure the "r:" name tag is declared (needed for the drawing link)
            if 'xmlns:r=' not in s.split('>', 2)[1]:
                s = s.replace('<worksheet ', '<worksheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ', 1)
            # add the link to the drawing at the end of the sheet
            s = s.replace('</worksheet>', '<drawing r:id="rIdDr1"/></worksheet>')
            d = s.encode()
        # the list of file types inside the xlsx:
        if it.filename == '[Content_Types].xml':
            s = d.decode()
            # add png (pictures) if it isn't there
            if 'Extension="png"' not in s:
                s = s.replace('<Default ', '<Default Extension="png" ContentType="image/png"/><Default ', 1)
            # register the drawing file
            s = s.replace('</Types>', '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>')
            d = s.encode()
        # write the (maybe changed) part to the output
        zout.writestr(it, d)
    # the sheet's link list: points to the drawing
    zout.writestr('xl/worksheets/_rels/sheet1.xml.rels',
                  '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                  '<Relationship Id="rIdDr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/></Relationships>')
    # the drawing's own link list (empty - no pictures)
    zout.writestr('xl/drawings/_rels/drawing1.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>')
    # the drawing itself: every shape collected while drawing
    zout.writestr('xl/drawings/drawing1.xml', S.dr.xml())
    # finished writing the file
    zout.close()
    # hand back the model, the list of unsure things, and the drawn tab
    return model, report, S


# (only runs if you start this file on its own: python logic.py BLOCK.pdf OUT.xlsx resources/shapes)
if __name__ == '__main__':
    model, report, S = build(sys.argv[1], sys.argv[2], sys.argv[3])
    # print a summary
    print('networks:', len(model['networks']), 'shapes:', len(S.dr.items), 'border conflicts:', len(S.conflicts))
    # and what each network was unsure about
    for num, title, w in report:
        if w: print(f'  N{num} {title}: ' + '; '.join(dict.fromkeys(w)))
