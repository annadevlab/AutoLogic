"""combine.py - joins sheets from several workbooks into one, keeping every shape.

Why this exists: copying a grey tab into another workbook with Excel's "Move or Copy" breaks the
drawn shapes.  This works on the files' insides (their XML) instead:
  * each sheet is copied across as it is,
  * cell styles (fonts, fills, borders) are added to the new workbook and renumbered,
  * text is stored in the cells directly (instead of a shared list of texts),
  * drawings, pictures and comments are copied with new file names,
  * hyperlinks between tabs are matched to the real tab names.

Use it from autologic.py (option 4), or directly:
    python combine.py OUT.xlsx THEME_FROM.xlsx  SRC1.xlsx "Sheet A"  [SRC2.xlsx "Sheet B" ...]
"""
# sys = command line, re = text patterns, zipfile = open/write xlsx insides,
# posixpath = paths inside the xlsx, copy = make copies of XML pieces
import sys, re, zipfile, posixpath, copy
# lxml reads and writes XML
from lxml import etree

# An xlsx file is really a zip of XML text files. These long names are the "name tags"
# (namespaces) those XML files use - copied exactly from Excel's own files.
M = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PR = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
# q('row') = the full XML name of a <row> in a sheet
q = lambda t: '{%s}%s' % (M, t)
# the file types we tell Excel about: a sheet, a drawing, comments
T_SHEET = 'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'
T_DRAW = 'application/vnd.openxmlformats-officedocument.drawing+xml'
T_COMM = 'application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml'
# the link type "this is a worksheet"
REL_SHEET = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet'


def rels_path(p):
    """Where the relationship list of a part lives: xl/worksheets/sheet1.xml -> xl/worksheets/_rels/sheet1.xml.rels"""
    # the folder + "_rels" + the file name + ".rels"
    return posixpath.join(posixpath.dirname(p), '_rels', posixpath.basename(p) + '.rels')


def read_rels(z, p):
    """Read the relationship list of a part (which drawing / comments / pictures it uses)."""
    # where the list is
    rp = rels_path(p)
    # no list -> no links
    if rp not in z.namelist():
        return []
    # one entry per link
    out = []
    # each link in the list
    for r in etree.fromstring(z.read(rp)):
        # where it points
        tgt = r.get('Target')
        # work out the full path inside the zip (unless it points outside the file, e.g. a website)
        full = tgt if r.get('TargetMode') == 'External' else (
            tgt.lstrip('/') if tgt.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(p), tgt)))
        # store its id, type, target, full path, and whether it is external
        out.append({'Id': r.get('Id'), 'Type': r.get('Type'), 'Target': tgt, 'full': full, 'ext': r.get('TargetMode')})
    # all the links
    return out


def write_rels(rels):
    """Turn a list of relationships back into XML text."""
    # the outer <Relationships> element
    root = etree.Element('{%s}Relationships' % PR, nsmap={None: PR})
    # each link...
    for r in rels:
        # ...as a <Relationship> element
        e = etree.SubElement(root, '{%s}Relationship' % PR, Id=r['Id'], Type=r['Type'], Target=r['Target'])
        # external links (websites) are marked so
        if r.get('ext'):
            e.set('TargetMode', r['ext'])
    # as XML text
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


class Out:
    """The new workbook being built: its parts (files inside the xlsx), styles and list of sheets."""
    def __init__(self, theme_src):
        """Start an empty workbook that uses the colour theme and default styles of `theme_src`."""
        # every file of the new xlsx: name -> contents
        self.parts = {}          # name -> bytes
        # the file types to register
        self.ctypes = {}         # override part -> content type
        # the sheets added so far: (tab name, file name, print area)
        self.sheets = []         # (name, part, print_area)
        # open the workbook whose colours we use (the baseline)
        z = zipfile.ZipFile(theme_src)
        # copy its colour theme
        self.parts['xl/theme/theme1.xml'] = z.read('xl/theme/theme1.xml')
        self.ctypes['/xl/theme/theme1.xml'] = 'application/vnd.openxmlformats-officedocument.theme+xml'
        # an empty style list...
        st = etree.fromstring(b'<styleSheet xmlns="%s"><numFmts count="0"/><fonts count="0"/><fills count="0"/>'
                              b'<borders count="0"/><cellStyleXfs count="0"/><cellXfs count="0"/>'
                              b'<cellStyles count="0"/><dxfs count="0"/></styleSheet>' % M.encode())
        # ...plus the default font/fill/border taken from the theme workbook
        src = etree.fromstring(z.read('xl/styles.xml'))     # defaults (index 0 entries) from the theme workbook
        # the first font, border and the two required fills
        for tag in ('fonts', 'fills', 'borders'):
            for e in src.find(q(tag))[:2 if tag == 'fills' else 1]:
                st.find(q(tag)).append(copy.deepcopy(e))
        # the default cell style
        csx = copy.deepcopy(src.find(q('cellStyleXfs'))[0]); csx.set('fontId', '0'); csx.set('fillId', '0'); csx.set('borderId', '0'); csx.set('numFmtId', '0')
        st.find(q('cellStyleXfs')).append(csx)
        # style 0 = plain
        x0 = copy.deepcopy(csx); x0.set('xfId', '0'); st.find(q('cellXfs')).append(x0)
        # the "Normal" named style
        etree.SubElement(st.find(q('cellStyles')), q('cellStyle'), name='Normal', xfId='0', builtinId='0')
        # keep the style list
        self.st = st
        # new number formats are numbered from 200
        self.next_fmt = 200
        self.n = {'sheet': 0, 'drawing': 0, 'comments': 0, 'vml': 0, 'media': 0}   # counters for new part names
        self.cache = {}          # per source workbook: its style renumbering and its shared texts
# the per-source information

    def new(self, kind, ext):
        """A fresh part name of a kind, e.g. xl/drawings/drawing3.xml."""
        # count up
        self.n[kind] += 1
        # the folder and start of the name
        base = {'sheet': 'xl/worksheets/sheet', 'drawing': 'xl/drawings/drawing', 'comments': 'xl/comments',
                'vml': 'xl/drawings/vmlDrawing', 'media': 'xl/media/image'}[kind]
        # e.g. xl/drawings/drawing3.xml
        return f'{base}{self.n[kind]}.{ext}'

    # ---- styles of one source workbook -> index maps
    def merge_styles(self, z):
        """Add a source workbook's fonts, fills, borders and cell styles; return how its style numbers map to the new ones."""
        # the source workbook's styles
        src = etree.fromstring(z.read('xl/styles.xml'))
        # the new workbook's styles
        st = self.st
        # old number format id -> new id
        fmt_map = {}
        # the source's custom number formats
        nf = src.find(q('numFmts'))
        # it has some:
        if nf is not None:
            # each one
            for e in nf:
                # its id
                fid = int(e.get('numFmtId'))
                # its format text
                code = e.get('formatCode')
                # the same format already in the new workbook?
                have = next((x for x in st.find(q('numFmts')) if x.get('formatCode') == code), None)
                # yes -> reuse it
                if have is not None:
                    fmt_map[fid] = int(have.get('numFmtId'))
                # no -> add it with a new id
                else:
                    e2 = copy.deepcopy(e); e2.set('numFmtId', str(self.next_fmt)); st.find(q('numFmts')).append(e2)
                    fmt_map[fid] = self.next_fmt; self.next_fmt += 1
        # for fonts, fills and borders: where the source's list starts in the new list
        maps = {}
        for tag in ('fonts', 'fills', 'borders'):
            # the new list so far, and where the source's entries will start
            dst = st.find(q(tag)); base = len(dst)
            # the source's entries
            sl = src.find(q(tag))
            # add them all at the end
            for e in (sl if sl is not None else []):
                dst.append(copy.deepcopy(e))
            # remember the starting position
            maps[tag] = base
        # old cell style number -> new number
        xf_map = {}
        # the new list of cell styles
        dst = st.find(q('cellXfs'))
        # each source cell style
        for i, e in enumerate(src.find(q('cellXfs'))):
            # a copy of it
            e2 = copy.deepcopy(e)
            # point at the font's new position
            e2.set('fontId', str(int(e.get('fontId', 0)) + maps['fonts']))
            # ...the fill's
            e2.set('fillId', str(int(e.get('fillId', 0)) + maps['fills']))
            # ...the border's
            e2.set('borderId', str(int(e.get('borderId', 0)) + maps['borders']))
            # ...and the number format's
            f = int(e.get('numFmtId', 0)); e2.set('numFmtId', str(fmt_map.get(f, f)))
            # based on the plain named style
            e2.set('xfId', '0')
            # add it and remember its new number
            xf_map[i] = len(dst); dst.append(e2)
        # conditional-format styles: old number -> new number
        dxf_map = {}
        # the source's conditional-format styles
        sd = src.find(q('dxfs'))
        if sd is not None:
            # the new list
            dd = st.find(q('dxfs'))
            # add each one and remember its new number
            for i, e in enumerate(sd):
                dxf_map[i] = len(dd); dd.append(copy.deepcopy(e))
        # the two number maps
        return xf_map, dxf_map

    def add_sheet(self, src_path, name, new_name=None):
        """Copy sheet `name` of workbook `src_path` into the new workbook (as `new_name` if given)."""
        # style maps and texts of each source workbook (worked out once)
        cache = self.cache
        # open the source workbook
        z = zipfile.ZipFile(src_path)
        # first time we see this workbook:
        if src_path not in cache:
            # add its styles
            cache[src_path] = self.merge_styles(z)
            # its shared text list (Excel stores repeated text once and refers to it by number)
            sst = []
            if 'xl/sharedStrings.xml' in z.namelist():
                sst = list(etree.fromstring(z.read('xl/sharedStrings.xml')))
            cache[src_path + '#sst'] = sst
        # this workbook's style maps
        xf_map, dxf_map = cache[src_path]
        # and its shared texts
        sst = cache[src_path + '#sst']
        # the source's list of sheets
        wb = etree.fromstring(z.read('xl/workbook.xml'))
        # its links (sheet id -> file)
        wrels = {r['Id']: r for r in read_rels(z, 'xl/workbook.xml')}
        # find the sheet by name
        sh = next(s for s in wb.find(q('sheets')) if s.get('name') == name)
        # its position (for the print area)
        idx = list(wb.find(q('sheets'))).index(sh)
        # its file inside the zip
        part = wrels[sh.get('{%s}id' % R)]['full']
        # read the sheet's XML
        root = etree.fromstring(z.read(part))
        # only the first tab is selected
        for sv in root.iter(q('sheetView')):            # only the first tab is selected
            sv.attrib.pop('tabSelected', None)
            if not self.sheets: sv.set('tabSelected', '1')
        # renumber the styles in every cell
        # styles
        # each cell
        for c in root.iter(q('c')):
            # give it its new style number
            if c.get('s') is not None: c.set('s', str(xf_map[int(c.get('s'))]))
            # drop references to things we don't copy (rich data / array formulas metadata)
            c.attrib.pop('cm', None); c.attrib.pop('vm', None)
            # a cell that refers to the shared text list:
            if c.get('t') == 's':
                # its number
                v = c.find(q('v'))
                # the text it refers to
                si = sst[int(v.text)]
                # remove the reference
                c.remove(v)
                # (and any formula on it)
                f = c.find(q('f'))
                if f is not None: c.remove(f)
                # store the text inside the cell itself instead ("inline")
                is_ = etree.SubElement(c, q('is'))
                # copy the text (with any formatting runs)
                for ch in si:
                    is_.append(copy.deepcopy(ch))
                # mark the cell as holding inline text
                c.set('t', 'inlineStr')
        # rows with a style
        for r in root.iter(q('row')):
            # get the new number
            if r.get('s') is not None: r.set('s', str(xf_map[int(r.get('s'))]))
        # columns with a style
        for col in root.iter(q('col')):
            # get the new number
            if col.get('style') is not None: col.set('style', str(xf_map[int(col.get('style'))]))
        # conditional formatting rules
        for cf in root.iter(q('cfRule')):
            # get the new number
            if cf.get('dxfId') is not None: cf.set('dxfId', str(dxf_map[int(cf.get('dxfId'))]))
        # sheet-level relationships: drawing, comments + their vml, hyperlinks; printer settings dropped
        # sheet-level relationships: drawing, comments + their vml, hyperlinks; printer settings dropped
        # the new sheet's file name
        new_part = self.new('sheet', 'xml')
        # its links in the new workbook
        out_rels = []
        # link ids to remove
        drop = []
        # each link of the source sheet
        for rel in read_rels(z, part):
            # what kind of link it is (last part of the type)
            t = rel['Type'].rsplit('/', 1)[-1]
            # a link outside the file (website) - keep as is
            if rel.get('ext'):
                out_rels.append(rel); continue
            # the drawing (shapes):
            if t == 'drawing':
                # copy it (and its pictures) under new names
                np_ = self.copy_drawing(z, rel['full'])
            # cell comments:
            elif t == 'comments':
                # copy them under a new name
                np_ = self.new('comments', 'xml'); self.parts[np_] = z.read(rel['full']); self.ctypes['/' + np_] = T_COMM
            # the drawing that shows comment boxes:
            elif t == 'vmlDrawing':
                # copy it under a new name
                np_ = self.new('vml', 'vml'); self.parts[np_] = z.read(rel['full'])
            # a hyperlink:
            elif t == 'hyperlink':
                # keep as is
                out_rels.append(rel); continue
            # printerSettings, threadedComments, tables ... not needed
            else:                              # printerSettings, threadedComments, tables ... not needed
                drop.append(rel['Id']); continue
            # point the link at the new file name
            out_rels.append(dict(rel, Target=posixpath.relpath(np_, posixpath.dirname(new_part))))
        # remove the dropped links from the sheet
        for e in list(root.iter()):
            # (the link id of this element, if any)
            rid = e.get('{%s}id' % R)
            # it is one we dropped:
            if rid in drop:
                # remove the element
                e.getparent().remove(e)
        # page setup refers to dropped printer settings
        # page setup refers to dropped printer settings
        for ps in root.iter(q('pageSetup')):
            # remove that reference
            ps.attrib.pop('{%s}id' % R, None)
        # save the sheet's XML
        self.parts[new_part] = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
        # it has links:
        if out_rels:
            # save its link list
            self.parts[rels_path(new_part)] = write_rels(out_rels)
        # register it as a worksheet
        self.ctypes['/' + new_part] = T_SHEET
        # print area of that sheet, if any
        # print area of that sheet, if any
        pa = None
        # the workbook's named ranges
        dn = wb.find(q('definedNames'))
        if dn is not None:
            # each one
            for d in dn:
                # this sheet's print area (and it isn't broken):
                if d.get('name') == '_xlnm.Print_Area' and d.get('localSheetId') == str(idx) and '#REF' not in (d.text or ''):
                    # keep the range part (after the "!")
                    pa = d.text.split('!', 1)[1]
        # add the sheet to the list
        self.sheets.append((new_name or name, new_part, pa))

    def copy_drawing(self, z, dpart):
        """Copy a drawing (and the pictures it uses) across under new names; return the new drawing name."""
        # a new name for the drawing
        np_ = self.new('drawing', 'xml')
        # copy it across unchanged
        self.parts[np_] = z.read(dpart)
        # register it as a drawing
        self.ctypes['/' + np_] = T_DRAW
        # its links (pictures)
        rels = []
        # each link
        for rel in read_rels(z, dpart):
            # websites and hyperlinks: keep as is
            if rel.get('ext') or rel['Type'].endswith('/hyperlink'):
                rels.append(rel); continue
            # a picture: its file type (png, emf...)
            ext = rel['full'].rsplit('.', 1)[-1]
            # a new name for the picture
            mp = self.new('media', ext)
            # copy the picture
            self.parts[mp] = z.read(rel['full'])
            # point the link at it
            rels.append(dict(rel, Target=posixpath.relpath(mp, posixpath.dirname(np_))))
        # any links:
        if rels:
            # save the drawing's link list
            self.parts[rels_path(np_)] = write_rels(rels)
        # the new drawing name
        return np_

    def fix_tab_links(self):
        """Make links like 'LogicDiagram_RunhoursPriority'!A1 use the tab's exact name
        ('LogicDiagram_RunHoursPriority').  Excel ignores upper/lower case in links, but this keeps
        the names tidy and identical to the tabs."""
        # lower-case name -> real tab name
        exact = {name.lower(): name for name, _, _ in self.sheets}
        # each sheet
        for name, part, _ in self.sheets:
            # its XML
            root = etree.fromstring(self.parts[part])
            # (did we change anything?)
            changed = False
            # each hyperlink
            for h in root.iter(q('hyperlink')):
                # where it points
                loc = h.get('location') or ''
                # split "'Tab name'!A1" into the tab and the cell
                m = re.match(r"^'?([^'!]+)'?!(.*)$", loc)
                # a tab that exists, but with different upper/lower case:
                if m and m.group(1).lower() in exact and exact[m.group(1).lower()] != m.group(1):
                    # use the real tab name
                    h.set('location', f"'{exact[m.group(1).lower()]}'!{m.group(2)}")
                    changed = True
            # changed:
            if changed:
                # save the sheet's XML again
                self.parts[part] = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)

    def save(self, path, active=0):
        """Write the new workbook."""
        # fix the tab links first
        self.fix_tab_links()
        # the style list
        st = self.st
        # write how many entries each list has
        for tag in ('numFmts', 'fonts', 'fills', 'borders', 'cellStyleXfs', 'cellXfs', 'cellStyles', 'dxfs'):
            el = st.find(q(tag)); el.set('count', str(len(el)))
        # no custom number formats -> remove the empty list
        if not len(st.find(q('numFmts'))):
            st.remove(st.find(q('numFmts')))
        # save the style list
        self.parts['xl/styles.xml'] = etree.tostring(st, xml_declaration=True, encoding='UTF-8', standalone=True)
        # register it
        self.ctypes['/xl/styles.xml'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml'
        # the workbook's main file: header...
        wbx = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
               # ...the workbook...
               f'<workbook xmlns="{M}" xmlns:r="{R}"><workbookPr/>',
               # ...which tab is open, and the start of the sheet list
               f'<bookViews><workbookView activeTab="{active}" tabRatio="900"/></bookViews><sheets>']
        # the workbook's links
        rels = []
        # the print areas
        names = []
        # each sheet
        for i, (name, part, pa) in enumerate(self.sheets):
            # its link id
            rid = f'rId{i + 1}'
            # add it to the sheet list
            wbx.append(f'<sheet name="{esc(name)}" sheetId="{i + 1}" r:id="{rid}"/>')
            # link the id to the sheet's file
            rels.append({'Id': rid, 'Type': REL_SHEET, 'Target': posixpath.relpath(part, 'xl')})
            # it has a print area:
            if pa:
                # add it as a named range
                names.append(f'<definedName name="_xlnm.Print_Area" localSheetId="{i}">\'{esc(name)}\'!{esc(pa)}</definedName>')
        # end of the sheet list
        wbx.append('</sheets>')
        # any print areas:
        if names:
            # add them
            wbx.append('<definedNames>' + ''.join(names) + '</definedNames>')
        # recalculate all formulas when the file opens
        wbx.append('<calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>')
        # save the main file
        self.parts['xl/workbook.xml'] = ''.join(wbx).encode()
        # register it
        self.ctypes['/xl/workbook.xml'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
        # the workbook also links to its styles and theme
        n = len(rels)
        rels += [{'Id': f'rId{n + 1}', 'Type': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles', 'Target': 'styles.xml'},
                 {'Id': f'rId{n + 2}', 'Type': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme', 'Target': 'theme/theme1.xml'}]
        # save the workbook's link list
        self.parts['xl/_rels/workbook.xml.rels'] = write_rels(rels)
        # the very top-level link: "the main file is xl/workbook.xml"
        self.parts['_rels/.rels'] = write_rels([{'Id': 'rId1', 'Target': 'xl/workbook.xml',
                                                 'Type': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument'}])
        # the list of file types inside the xlsx
        ct = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="{CT}">']
        # file types by extension (rels, xml, pictures, comment drawings)
        for ext, t in (('rels', 'application/vnd.openxmlformats-package.relationships+xml'), ('xml', 'application/xml'),
                       ('png', 'image/png'), ('emf', 'image/x-emf'), ('jpeg', 'image/jpeg'), ('jpg', 'image/jpeg'),
                       ('gif', 'image/gif'), ('svg', 'image/svg+xml'),
                       ('vml', 'application/vnd.openxmlformats-officedocument.vmlDrawing')):
            ct.append(f'<Default Extension="{ext}" ContentType="{t}"/>')
        # and each special file by name
        for p, t in self.ctypes.items():
            ct.append(f'<Override PartName="{p}" ContentType="{t}"/>')
        ct.append('</Types>')
        # save it
        self.parts['[Content_Types].xml'] = ''.join(ct).encode()
        # write the zip (= the xlsx), main files first
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zo:
            for p in ['[Content_Types].xml', '_rels/.rels', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels'] + \
                     [p for p in self.parts if p not in ('[Content_Types].xml', '_rels/.rels', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels')]:
                # write each file
                zo.writestr(p, self.parts[p])


def esc(s):
    """Make text safe to put inside XML (& < > " are special there)."""
    # swap each special character for its XML code
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def combine_all(out_xlsx, baseline, yellow_xlsx, grey_tabs, add_suffixes=True):
    """Build the full DS 40-05 workbook:  General Symbols, then the yellow tabs, then the grey tabs.

    out_xlsx    : the file to write
    baseline    : BASELINE_DS40-05.xlsx (gives General Symbols and the colour theme)
    yellow_xlsx : workbook made by bigblock.py (None if there are no yellow tabs yet)
    grey_tabs   : [(workbook, tab name), ...] in the order they should appear
    Debug / DoubleCheck sheets are never copied.  If add_suffixes is True, the call boxes on the
    grey tabs first get their tag suffixes from the matching yellow tab (add_tagsuffix.py).
    """
    # tempfile = scratch files, openpyxl = read the yellow workbook's tab names
    import tempfile, openpyxl
    # fills the call-box suffixes
    import add_tagsuffix
    # a new workbook using the baseline's colours
    o = Out(baseline)
    # 1. General Symbols from the baseline
    o.add_sheet(baseline, 'General Symbols')
    # 2. every yellow tab
    if yellow_xlsx:
        for name in openpyxl.load_workbook(yellow_xlsx, read_only=True).sheetnames:
            # (not the Debug / DoubleCheck sheets)
            if name not in ('Debug', 'DoubleCheck'):
                o.add_sheet(yellow_xlsx, name)
    # which call boxes got suffixes (shown on screen)
    filled = {}
    # 3. every grey tab, in the order given
    for grey, sheet in grey_tabs:
        # the workbook to copy from
        src = grey
        # there are yellow tabs:
        if add_suffixes and yellow_xlsx:
            # a copy with the suffixes added
            src = tempfile.mktemp(suffix='.xlsx')          # a copy with the suffixes added
            # fill them in
            filled[sheet] = add_tagsuffix.add_suffixes(grey, sheet, yellow_xlsx, src)
        # copy the tab
        o.add_sheet(src, sheet)
    # write the file
    o.save(out_xlsx)
    # the tab names, and the suffixes filled
    return [s[0] for s in o.sheets], filled


# (only runs if you start this file on its own:
# python combine.py OUT.xlsx THEME_FROM.xlsx SRC1.xlsx "Sheet A" [SRC2.xlsx "Sheet B" ...])
if __name__ == '__main__':
    # the output file, the theme workbook, then pairs of workbook + tab name
    out, theme, *rest = sys.argv[1:]
    # a new workbook
    o = Out(theme)
    # each pair
    for src, name in zip(rest[0::2], rest[1::2]):
        # copy that tab
        o.add_sheet(src, name)
    # write it
    o.save(out)
    # say what was written
    print('wrote', out, [s[0] for s in o.sheets])
