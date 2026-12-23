"""bigblock.py - makes the YELLOW tabs (one per block called in OB1).

!! Work in progress: this only fills in the Module Connections box and the tag suffix part of
!! the IO List.  Everything else on the yellow tab is left as it is in the base sheet.

What goes in:
    OB1.pdf             the OB1 printout - tells us which blocks are called and checks the pins
    one or more FB PDFs the printout of each called block - gives its list of pins
    BASELINE_DS40-05    the workbook in resources/, its WC_EXAMPLE_SEMIBASE sheet is copied
    tag_suffixes.json   your P / M1 / M2 / description choice for each pin name

What comes out:
    one workbook with a yellow tab per block, plus a Debug sheet listing every suffix and anything
    that needs checking (the yellow double-check results are added at the end).

How a tag suffix is made:   P + x + M1 + M2    e.g.  RTR1,  DTY3C,  K2SH
    P, M1, M2 and the description come from tag_suffixes.json (looked up by pin name).
    x is counted automatically: the 1st pin with P = RTR gets 1, the 2nd gets 2, and so on,
    in pin order (inputs, then in/outs, then outputs), separately on each tab.
    M2 is only used if there is an M1.
"""
# os = files, re = text patterns, json = read the suffix list, copy = copy styles,
# zipfile/shutil/tempfile = open, write and move the xlsx file
import os, re, json, copy, zipfile, shutil, tempfile
# openpyxl reads and writes Excel files
import openpyxl
# cell formatting pieces
from openpyxl.styles import Border, Side, PatternFill, Font, Alignment
# colours
from openpyxl.styles.colors import Color
# column_index_from_string('C') = 3
from openpyxl.utils import column_index_from_string
# PyMuPDF reads the PDFs
import pymupdf as fitz
# interface() reads a block's pin list from its PDF
from understandpdf import interface

BASE_SHEET = 'WC_EXAMPLE_SEMIBASE'   # the yellow base sheet inside BASELINE_DS40-05.xlsx
FIRST_PIN_ROW = 11                   # first pin row inside the Module Connections box
IO_FIRST_ROW = 4                     # first data row of the IO List (row 3 is its header)
PIN_ROW_HEIGHT = 15.75               # height of a pin row (the rows in between keep the default)
# the order pins are listed in: inputs, then in/outs, then outputs
PIN_ORDER = {'Input': 0, 'InOut': 1, 'Output': 2}

# ---- the look of the Module Connections cells (copied from the finished ANALOG_VALVE tab)
PINK = PatternFill('solid', fgColor='FFFFE1FF')        # description cells (K and R)
PALE_YELLOW = PatternFill('solid', fgColor='FFFFF2CC')  # pin name / suffix cells (L, M, P, Q)
# no fill
NO_FILL = PatternFill()
# a medium line (the box outline)
MEDIUM = Side(style='medium')
# no line
NO_LINE = Side()


def tnr():
    """Times New Roman 11, black (theme colour 1) - the font of every Module Connections cell."""
    # a new Times New Roman 11 font each time (Excel needs a fresh one per cell)
    return Font(name='Times New Roman', size=11, color=Color(theme=1))


def wire(is_bool):
    """The line style for a signal: solid for Bool, dashed for analog."""
    # medium solid or medium dashed
    return Side(style='medium' if is_bool else 'mediumDashed')


# =====================================================================================
#  READING THE INPUTS
# =====================================================================================
def ob1_calls(ob1_pdf):
    """Find every block called in OB1.

    Returns {block name: the text of that page with all spaces/line breaks removed}.
    The squashed text is used to check that each pin name really appears in the OB1 call
    (TIA wraps long pin names over two lines, so spaces are removed before searching).
    """
    # block name -> squashed text of its page
    out = {}
    # each page of OB1
    for page in fitz.open(ob1_pdf):
        # its text
        text = page.get_text()
        m = re.search(r'"(WC_[A-Z0-9_]+)"', text)       # the called block's name is in quotes
        # found a block call:
        if m:
            # squash the text (remove spaces, line breaks and TIA's ⇌ arrows)
            out[m.group(1)] = re.sub(r'[\s⇌]+', '', text)
    # all the calls
    return out


def block_name_of(fb_pdf, calls):
    """Which block a printout is: the longest OB1 block name found on its first page."""
    # the text of the printout's first page
    first_page = fitz.open(fb_pdf)[0].get_text()
    # try the longest names first (so WC_PGC_TWO_UNITS wins over WC_PGC)
    for name in sorted(calls, key=len, reverse=True):
        # found on the page -> that's the block
        if name in first_page:
            return name
    # not in OB1: any WC_... name on the page
    m = re.search(r'\b(WC_[A-Z0-9_]+)\b', first_page)
    # or, failing that, the file name
    return m.group(1) if m else os.path.splitext(os.path.basename(fb_pdf))[0]


def block_pins(fb_pdf):
    """The block's pins in yellow-tab order: inputs, then in/outs, then outputs (EN/ENO left out)."""
    # all pins except EN / ENO
    pins = [p for p in interface(fb_pdf) if p[1] not in ('EN', 'ENO')]
    # sorted into inputs, in/outs, outputs
    return sorted(pins, key=lambda p: PIN_ORDER[p[0]])      # sorted() keeps the PDF order inside each group


def load_suffix_table(json_path):
    """Read tag_suffixes.json.  Keys starting with '_' are notes, not pins."""
    # open the file (utf-8 = allow any characters)
    with open(json_path, encoding='utf-8') as f:
        # read it into a dictionary
        table = json.load(f)
    # leave out the "_about" notes
    return {k: v for k, v in table.items() if not k.startswith('_')}


# =====================================================================================
#  WORKING OUT THE TAG SUFFIXES
# =====================================================================================
def make_suffixes(pins, table):
    """Give every pin its P, x, M1, M2, suffix and description.

    pins  : [(section, name, type, comment), ...] in yellow-tab order
    table : the JSON contents {pin name: {'P':..., 'M1':..., 'M2':..., 'desc':...}}
    Returns a list of dictionaries, one per pin.
    """
    count = {}          # how many times each P code has been used so far on this tab
    # one entry per pin
    rows = []
    # each pin in order
    for section, name, dtype, comment in pins:
        # its entry in the JSON
        entry = table.get(name)
        # any problem to show on the Debug sheet
        check = ''
        # pin not in the JSON yet: leave its suffix blank
        if entry is None:                      # pin not in the JSON yet: leave its suffix blank
            entry = {'P': '', 'M1': '', 'M2': '', 'desc': ''}
            check = 'not in tag_suffixes.json - suffix left blank'
        # the P code (blank if none)
        P = entry.get('P', '') or ''
        # the M1 code
        M1 = entry.get('M1', '') or ''
        # no M2 without an M1
        M2 = (entry.get('M2', '') or '') if M1 else ''      # no M2 without an M1
        # it has a P:
        if P:
            # count it
            count[P] = count.get(P, 0) + 1
            # x = how many times this P has been used so far (1, 2, 3...)
            x = count[P]
        # no P:
        else:
            # no x
            x = ''
        # everything about the pin:
        rows.append({
            # where it is in the PDF, its name, type and comment
            'section': section, 'name': name, 'type': dtype, 'comment': comment,
            # Bool (solid line) or not (dashed line)
            'bool': dtype.strip() == 'Bool' or '(Bool)' in comment,     # solid or dashed line
            # its codes
            'P': P, 'x': x, 'M1': M1, 'M2': M2,
            # the full suffix, e.g. RTR1 (blank if no P)
            'suffix': f'{P}{x}{M1}{M2}' if P else '',
            # its short description
            'desc': entry.get('desc', ''),
            # any note from the JSON, or our own
            'check': entry.get('check', '') or check,
        })
    # all the pins
    return rows


# =====================================================================================
#  WRITING ONE YELLOW TAB
# =====================================================================================
def io_list_columns(ws):
    """Find the IO List columns by their header text in row 3, so the base sheet can change.

    Returns {'No': 'CA', 'Tag Suffix': 'CG', 'P': 'CH', ...} plus 'first' and 'last' -
    the range of IO List columns that gets cleared (from 'No' up to just before 'Area Power').
    """
    # the headers we need -> their column letter (found below)
    wanted = {'No': None, 'Tag Suffix': None, 'P': None, 'x': None, 'M1': None, 'M2': None,
              'Description': None, 'RTU/PLC Program Name': None}
    # the first column after the IO List data
    area_power = None
    # each cell of row 3
    for cell in ws[3]:
        # its text
        text = str(cell.value or '').strip()
        # one of our headers (only the IO List, far right):
        if text in wanted and wanted[text] is None and cell.column > 30:     # only the IO List (far right)
            # remember its column letter
            wanted[text] = cell.column_letter
        # the "Area Power" column:
        if text.startswith('Area Power') and area_power is None:
            # remember it
            area_power = cell.column
    # headers not found
    missing = [k for k, v in wanted.items() if v is None]
    if missing:
        # stop with a clear message
        raise SystemExit(f'The yellow base sheet has no IO List header(s): {missing}')
    # the first column to clear (No)
    wanted['first'] = column_index_from_string(wanted['No'])
    # the last column to clear (just before Area Power)
    wanted['last'] = (area_power - 1) if area_power else column_index_from_string(wanted['RTU/PLC Program Name'])
    # the column letters
    return wanted


def set_cell(ws, ref, value=None, fill=NO_FILL, align=None, left=NO_LINE, right=NO_LINE, top=NO_LINE, bottom=NO_LINE):
    """Write one Module Connections cell: value, font, fill, alignment and borders in one go."""
    # the cell
    c = ws[ref]
    # a value was given:
    if value is not None:
        # write it
        c.value = value
    # Times New Roman 11
    c.font = tnr()
    # the fill
    c.fill = fill
    # left/right alignment, always centred up and down
    c.alignment = Alignment(horizontal=align, vertical='center')
    # the four borders
    c.border = Border(left=left, right=right, top=top, bottom=bottom)


def build_tab(ws, block, rows, program):
    """Fill one yellow tab (ws is a fresh copy of the base sheet)."""
    # find the IO List columns
    io = io_list_columns(ws)
    # pin -> its IO List row
    io_row = {id(x): IO_FIRST_ROW + i for i, x in enumerate(rows)}      # IO List row of each pin

    # ---- 1. clear what the base sheet had in the Module Connections area and the IO List
    # ---- 1. clear what the base sheet had in the Module Connections area and the IO List
    # every row from 8 down...
    for r in range(8, ws.max_row + 1):
        # ...columns F to W
        for c in range(column_index_from_string('F'), column_index_from_string('W') + 1):
            cell = ws.cell(r, c)
            # empty it
            cell.value = None
            # no borders
            cell.border = Border()
            # no fill
            cell.fill = PatternFill()
    # remember the style of a normal IO List row (row 5) for each column
    io_styles = {k: copy.copy(ws[f'{v}5']._style) for k, v in io.items() if isinstance(v, str)}   # row 5 = a normal IO row
    # every IO List row...
    for r in range(IO_FIRST_ROW, ws.max_row + 1):
        # ...from No to just before Area Power
        for c in range(io['first'], io['last'] + 1):
            # empty it (the style stays)
            ws.cell(r, c).value = None
    # the block name in the grey title bar
    ws['F7'] = block                                    # the block name in the grey title bar

    # the inputs
    ins = [x for x in rows if x['section'] == 'Input']
    # the in/outs
    ios = [x for x in rows if x['section'] == 'InOut']
    # the outputs
    outs = [x for x in rows if x['section'] == 'Output']

    # ---- 2. where the box ends: inputs and outputs side by side, the in/outs underneath both
    # ---- 2. where the box ends: inputs and outputs side by side, the in/outs underneath both
    # in/outs start below the longer of the two sides
    first_inout = FIRST_PIN_ROW + 2 * max(len(ins), len(outs))
    # the last pin row
    last_pin = max(FIRST_PIN_ROW + 2 * (max(len(ins), len(outs)) - 1),
                   first_inout + 2 * (len(ios) - 1) if ios else 0)
    # the box's bottom edge is the row after
    bottom_row = last_pin + 1

    # ---- 3. the box outline: columns L..Q, from row 10 down to bottom_row
    # ---- 3. the box outline: columns L..Q, from row 10 down to bottom_row
    # the row above the first pin
    top_row = FIRST_PIN_ROW - 1
    # each column of the box
    for col in 'LMNOPQ':
        # top edge (plus the corners' side edges)
        set_cell(ws, f'{col}{top_row}', top=MEDIUM, left=MEDIUM if col == 'L' else NO_LINE,
                 right=MEDIUM if col == 'Q' else NO_LINE)
        # bottom edge (plus the corners' side edges)
        set_cell(ws, f'{col}{bottom_row}', bottom=MEDIUM, left=MEDIUM if col == 'L' else NO_LINE,
                 right=MEDIUM if col == 'Q' else NO_LINE)
    # each row in between
    for r in range(FIRST_PIN_ROW, bottom_row):
        # left side
        set_cell(ws, f'L{r}', left=MEDIUM)
        # right side
        set_cell(ws, f'Q{r}', right=MEDIUM, align='left')

    # ---- 4. the pins
    # ---- 4. the pins
    def suffix_formula(x):
        """Formula that shows this pin's suffix from its IO List row, e.g. =CG12."""
        # e.g. =CG12 shows whatever the IO List works out for that pin
        return f"={io['Tag Suffix']}{io_row[id(x)]}"        # shows the suffix from the IO List

    def input_pin(x, r):
        """Left side: line out to the I|J border, description in K, pin in L, suffix in M."""
        # solid or dashed
        line = wire(x['bool'])
        # J: the line out to the I|J border
        set_cell(ws, f'J{r}', bottom=line)
        # K: description (pink), line under it
        set_cell(ws, f'K{r}', x['desc'], fill=PINK, align='right', bottom=line)
        # L: pin name (pale yellow), the box's left edge
        set_cell(ws, f'L{r}', x['name'], fill=PALE_YELLOW, align='right', left=MEDIUM)
        # M: the suffix (pale yellow)
        set_cell(ws, f'M{r}', suffix_formula(x), fill=PALE_YELLOW, align='left')

    def output_pin(x, r):
        """Right side: pin in P, suffix in Q, description in R, line out to the S|T border."""
        # solid or dashed
        line = wire(x['bool'])
        # P: pin name (pale yellow)
        set_cell(ws, f'P{r}', x['name'], fill=PALE_YELLOW, align='right')
        # Q: the suffix (pale yellow), the box's right edge
        set_cell(ws, f'Q{r}', suffix_formula(x), fill=PALE_YELLOW, align='left', right=MEDIUM)
        # R: description (pink), line under it
        set_cell(ws, f'R{r}', x['desc'], fill=PINK, bottom=line)
        # S: the line out to the S|T border
        set_cell(ws, f'S{r}', bottom=line)

    def inout_pin(x, r):
        """In/out: goes straight through the box, same name and suffix on both sides."""
        # the left side is the same as an input
        input_pin(x, r)
        # solid or dashed
        line = wire(x['bool'])
        # N and O: the line through the box
        set_cell(ws, f'N{r}', bottom=line)
        set_cell(ws, f'O{r}', bottom=line)
        # P: pin name again
        set_cell(ws, f'P{r}', x['name'], fill=PALE_YELLOW, align='right')
        # Q: suffix again
        set_cell(ws, f'Q{r}', suffix_formula(x), fill=PALE_YELLOW, align='left', right=MEDIUM)

    # inputs down the left, 2 rows apart
    for i, x in enumerate(ins):
        input_pin(x, FIRST_PIN_ROW + 2 * i)
    # outputs down the right, 2 rows apart
    for i, x in enumerate(outs):
        output_pin(x, FIRST_PIN_ROW + 2 * i)
    # in/outs below both
    for i, x in enumerate(ios):
        inout_pin(x, first_inout + 2 * i)

    # ---- 5. row heights: pin rows taller, the rows in between default
    # ---- 5. row heights: pin rows taller, the rows in between default
    # every row of the box
    for r in range(top_row, bottom_row + 2):
        # pin rows 15.75, the others back to default
        ws.row_dimensions[r].height = PIN_ROW_HEIGHT if (r - FIRST_PIN_ROW) % 2 == 0 else None

    # ---- 6. the IO List: No, Tag Suffix (= P & x & M1 & M2), P, x, M1, M2, Description, Program Name
    # ---- 6. the IO List: No, Tag Suffix (= P & x & M1 & M2), P, x, M1, M2, Description, Program Name
    # one IO List row per pin
    for i, x in enumerate(rows):
        # its row
        r = IO_FIRST_ROW + i
        # give each of our columns the normal IO-row style
        for key in ('No', 'Tag Suffix', 'P', 'x', 'M1', 'M2', 'Description', 'RTU/PLC Program Name'):
            ws[f'{io[key]}{r}']._style = copy.copy(io_styles[key])
        # No: 1, 2, 3...
        ws[f"{io['No']}{r}"] = i + 1
        # Tag Suffix: a formula joining P, x, M1 and M2
        ws[f"{io['Tag Suffix']}{r}"] = f"={io['P']}{r}&{io['x']}{r}&{io['M1']}{r}&{io['M2']}{r}"
        # P (blank if none)
        ws[f"{io['P']}{r}"] = x['P'] or None
        # x
        ws[f"{io['x']}{r}"] = x['x'] if x['x'] != '' else None
        # M1
        ws[f"{io['M1']}{r}"] = x['M1'] or None
        # M2
        ws[f"{io['M2']}{r}"] = x['M2'] or None
        # Description
        ws[f"{io['Description']}{r}"] = x['desc'] or None
        # Program Name column
        prog = io['RTU/PLC Program Name']
        # first row: the block name; the rows below repeat it with a formula
        ws[f'{prog}{r}'] = program if i == 0 else f'=IF({prog}${IO_FIRST_ROW}<>"",{prog}${IO_FIRST_ROW},"")'
    # the column letters (the checker and cache_values need them)
    return io


# =====================================================================================
#  MAKING THE WHOLE WORKBOOK
# =====================================================================================
def build(out_xlsx, baseline, ob1_pdf, fb_pdfs, json_path):
    """Make one workbook with a yellow tab for each FB printout.  Returns a report per block."""
    # the suffix list
    table = load_suffix_table(json_path)
    # the blocks called in OB1
    calls = ob1_calls(ob1_pdf)
    # open the baseline
    wb = openpyxl.load_workbook(baseline)
    # the yellow base sheet
    base = wb[BASE_SHEET]
    # block name -> its pins and IO columns
    report = {}
    # each block printout
    for fb in fb_pdfs:
        # which block it is
        block = block_name_of(fb, calls)
        # its pins
        pins = block_pins(fb)
        # its OB1 call text
        ob1_text = calls.get(block, '')
        # work out the suffixes
        rows = make_suffixes(pins, table)
        # pins TIA shows in the block but not in OB1
        for x in rows:                                   # pins TIA shows in the block but not in OB1
            # not in the OB1 text:
            if ob1_text and x['name'] not in ob1_text:
                # add a note
                x['check'] = (x['check'] + '; ' if x['check'] else '') + 'pin not found in the OB1 call'
        # a fresh copy of the base sheet
        ws = wb.copy_worksheet(base)
        # named after the block
        ws.title = block[:31]
        # yellow tab colour, like the base
        ws.sheet_properties.tabColor = copy.copy(base.sheet_properties.tabColor)
        # fill it in
        io = build_tab(ws, block, rows, block)
        # remember it
        report[block] = {'rows': rows, 'io': io, 'in_ob1': block in calls}
    # keep only the new yellow tabs
    for name in list(wb.sheetnames):                     # keep only the new yellow tabs
        if name not in report:
            # (delete everything else from the baseline copy)
            del wb[name]
    # the Debug sheet
    add_debug_sheet(wb, report)
    # save
    wb.save(out_xlsx)
    # store the suffix answers next to the formulas
    cache_values(out_xlsx, report)
    # the report
    return report


def add_debug_sheet(wb, report, findings=()):
    """A 'Debug' sheet: every pin's suffix and the reason, plus the double-check findings."""
    # remove an old Debug sheet
    if 'Debug' in wb.sheetnames:
        del wb['Debug']
    # a new one
    ds = wb.create_sheet('Debug')
    # the column headings
    ds.append(['Tab', 'Pin', 'Section', 'Type', 'Tag Suffix', 'P', 'x', 'M1', 'M2', 'Description', 'TIA comment', 'Check'])
    # bold on grey
    for c in ds[1]:
        c.font = Font(bold=True); c.fill = PatternFill('solid', fgColor='D9D9D9')
    # each block...
    for block, rep in report.items():
        # ...each pin: one row
        for x in rep['rows']:
            ds.append([block, x['name'], x['section'], x['type'], x['suffix'], x['P'], x['x'], x['M1'], x['M2'],
                       x['desc'], x['comment'][:200], x['check']])
    # double-check findings (when given):
    if findings:
        # a blank row
        ds.append([])
        # their headings
        ds.append(['Double check', 'Pin', 'Severity', 'Finding'])
        # bold on grey
        for c in ds[ds.max_row]:
            c.font = Font(bold=True); c.fill = PatternFill('solid', fgColor='D9D9D9')
        # one row per finding
        for f in findings:
            ds.append(list(f))
    # column widths
    for col, width in zip('ABCDEFGHIJKL', (22, 28, 9, 9, 11, 6, 4, 5, 5, 44, 70, 50)):
        ds.column_dimensions[col].width = width
    # headings stay visible when scrolling
    ds.freeze_panes = 'A2'


def cache_values(path, report):
    """Store each suffix formula's answer in the file next to the formula.

    Excel only works formulas out after 'Enable Editing', so without this the suffixes would
    look blank in Protected View.  The formulas themselves are kept.
    """
    # lxml reads and writes XML
    from lxml import etree
    # the XML "name tags"
    M = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
    # open the xlsx (a zip)
    z = zipfile.ZipFile(path)
    # the list of sheets
    wbx = etree.fromstring(z.read('xl/workbook.xml'))
    # link id -> file
    rels = {r.get('Id'): r.get('Target') for r in etree.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    # sheet file -> (answers, program name, IO columns)
    todo = {}                                       # sheet part -> (answers, program name, IO columns)
    # each sheet
    for sh in wbx.find('{%s}sheets' % M):
        # a yellow tab:
        if sh.get('name') in report:
            # its file
            part = rels[sh.get(R)].lstrip('/')
            part = part if part.startswith('xl/') else 'xl/' + part
            # its report
            rep = report[sh.get('name')]
            # IO List row -> its suffix
            answers = {IO_FIRST_ROW + i: x['suffix'] for i, x in enumerate(rep['rows'])}
            # remember it
            todo[part] = (answers, sh.get('name'), rep['io'])
    # write a new xlsx to a scratch file
    tmp = tempfile.mktemp(suffix='.xlsx')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as out:
        # copying every part
        for item in z.infolist():
            data = z.read(item.filename)
            # a yellow tab's sheet:
            if item.filename in todo:
                answers, program, io = todo[item.filename]
                # read its XML
                root = etree.fromstring(data)
                # every cell
                for c in root.iter('{%s}c' % M):
                    # its formula
                    f = c.find('{%s}f' % M)
                    # no formula - skip
                    if f is None or not f.text:
                        continue
                    # the formula text
                    text = f.text
                    # a suffix formula (=CG12) or a joining formula (=CH12&CI12&CJ12&CK12)?
                    m = (re.fullmatch(io['Tag Suffix'] + r'(\d+)', text) or
                         re.fullmatch(io['P'] + r'(\d+)&' + io['x'] + r'\1&' + io['M1'] + r'\1&' + io['M2'] + r'\1', text))
                    # yes: its answer is that row's suffix
                    if m:
                        value = answers.get(int(m.group(1)))
                    # the program-name formula:
                    elif text.startswith('IF(' + io['RTU/PLC Program Name'] + '$'):
                        # its answer is the block name
                        value = program
                    # any other formula - skip
                    else:
                        continue
                    # no answer - skip
                    if value is None:
                        continue
                    # the cell's stored value
                    v = c.find('{%s}v' % M)
                    # none yet:
                    if v is None:
                        # add one
                        v = etree.SubElement(c, '{%s}v' % M)
                    # store the answer
                    v.text = value
                    # mark it as text
                    c.set('t', 'str')
                # the changed sheet
                data = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
            # write the part
            out.writestr(item, data)
    # close the original
    z.close()
    # replace the original with the new file
    shutil.move(tmp, path)
