"""doublecheck.py - checks a grey tab (and, simply, the yellow tabs) against the TIA PDFs.

GREY TABS - compare(pdf, xlsx, sheet)
    For every network it compares what TIA has with what the Excel tab shows: input tags, output
    tags, constants, and the blocks drawn (gates, boxes, comparators, coils, jumps, labels).
    Differences are listed for a person to look at - some are only differences in how a thing
    is drawn (e.g. an XOR drawn as "x"), so read each one before changing anything.
    Used after every grey tab is made, and on its own (option 5).

YELLOW TABS - check_yellow(...)   (simple for now)
    every pin of the block is on the tab, solid/dashed lines match Bool/analog, every pin is in
    the OB1 call, suffix codes exist in EQ_AND_SUFFIX, x counts up correctly, no duplicate suffixes.
"""
# sys/os = files, re = text patterns, zipfile = open xlsx insides, posixpath = paths inside the xlsx
import sys, os, re, zipfile, posixpath
# Counter = a dictionary that counts things (e.g. how many times each tag appears)
from collections import Counter
# so the other AutoLogic files can be imported
sys.path.insert(0, os.path.dirname(__file__))
# hide openpyxl's warnings about drawings it can't read (harmless)
import warnings
warnings.filterwarnings('ignore')
# openpyxl reads Excel files
import openpyxl


def _fixed_title(t):
    """The title with the generator's own spelling corrections applied (those are not differences)."""
    # use the same spelling fixer as the grey-tab maker
    try:
        from logic_titles import fix_title
        # spell-checked title
        return fix_title(t, set())[0]
    # if that fails, use the title as it is
    except Exception:
        return t
# lxml reads XML (the drawing inside the xlsx)
from lxml import etree
# reading the PDF
from understandpdf import parse, parse_interface
# the same tidying the grey-tab maker does, so both sides are compared the same way
from logic_simplify import simplify
# the comparison types
from logic_grid import CMP_IMG

# the XML "name tags" used inside Excel drawings
NS = {'xdr': 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
# (old: comparator pictures by file name - only used if a tab shows comparators as pictures)
IMG_CMP = {'image60.png': '==', 'image61.png': '<', 'image62.png': '<=', 'image63.png': '>', 'image64.png': '>='}
# texts that are pin names inside blocks (not tags)
PIN = re.compile(r'^(IN\d*|OUT\d*|EN|ENO|MIN|MAX|VAL|MN|MX|COUNT|K|ELSE|CLK|Q|PT|ET|G|a|b)$')
# gate words written on shapes
GATES = {'AND', 'OR', 'XOR', 'NOT', 'RET', 'JMP', 'JMPN'}
# box titles written on shapes
BOXES = {'MOVE', 'MOVE_BLK', 'ADD', 'SUB', 'MUL', 'DIV', 'MOD', 'OUT_RANGE', 'IN_RANGE', 'LIMIT', 'CALCULATE',
         'MIN', 'MAX', 'MUX', 'SEL', 'CONV', 'P_TRIG', 'N_TRIG', 'TON', 'TOF', 'TP', 'SR', 'RS', 'FILL_BLK'}


def norm(s):
    """Tag text without spaces and # (so wrapped or prefixed names still match)."""
    # remove spaces and #
    return re.sub(r'\s+', '', str(s)).replace('#', '')


def norm_soft(s):
    """Looser key for spotting near-misses (case, underscores)."""
    # also ignore upper/lower case and underscores
    return norm(s).lower().replace('_', '')


# ------------------------------------------------------------------ expected (from TIA)
def expected(pdf):
    """What TIA says each network contains: input/output tags, constants, blocks, jump targets."""
    # read the PDF, and which section each variable is in
    model = parse(pdf); iface = parse_interface(pdf)
    # (remembered for later)
    expected.iface = iface
    # one entry per network
    out = []
    from logic_simplify import prepare_model, is_fb_call
    # tidy the whole block the same way the grey-tab maker does
    prepare_model(model, None)
    # each network
    for n in model['networks']:
        # left-out (variant copy) networks are skipped
        if n.get('_skip'):
            continue
        # tidy this network
        simplify(n, iface)
        # counts of: input tags, output tags, constants, blocks, jump targets; and its label
        e = {'number': n['number'], 'title': n['title'], 'ins': Counter(), 'outs': Counter(), 'consts': Counter(),
             'blocks': Counter(), 'targets': Counter(), 'label': n['label']}
        # every wire
        for nid, ne in n['_nets'].items():
            # it starts at a tag:
            if ne['src'] and ne['src'][0] == 'term' and ne['src'][1]['text'] and ne['src'][1]['text'] != '...':
                # the tag text
                t = ne['src'][1]['text']
                # an ALWAYS_ON added by the tidying (no tag in TIA):
                if ne['src'][1].get('synthetic'):
                    # remember the network expects an "always on"
                    e['always'] = True
                    continue
                # a number or TRUE/FALSE -> constant
                if re.match(r'^-?[0-9.]+$|^(TRUE|FALSE)$', t, re.I):
                    e['consts'][t.upper()] += 1
                # otherwise -> input tag
                else:
                    e['ins'][norm(t)] += 1
            # every output tag it writes (ignoring true/false)
            for s in ne['sinks']:
                if s[0] == 'term' and s[1]['text'] and not re.match(r'^(true|false)$', s[1]['text']):
                    e['outs'][norm(s[1]['text'])] += 1
        # every block
        for b in n['blocks']:
            # its type
            t = b['type']
            # a latch with a variable: remember the variable
            if t in ('SR', 'RS') and b.get('operand'):
                e.setdefault('latch_ops', set()).add(norm(b['operand']))
            # a sub-module call -> "FB name"
            if is_fb_call(b):
                e['blocks']['FB ' + (b.get('name') or t)] += 1
            # a set/reset coil -> "coil S" / "coil R"
            elif b.get('coil'):
                e['blocks']['coil ' + t] += 1
            # a latch -> "latch SR"
            elif b.get('latch') or t in ('SR', 'RS'):
                e['blocks']['latch SR'] += 1
            # a timer
            elif t in ('TON', 'TOF', 'TP'):
                e['blocks']['timer'] += 1
            # an edge
            elif t in ('P_TRIG', 'N_TRIG'):
                e['blocks']['edge'] += 1
            # a gate -> AND / OR / XOR
            elif t in ('&', '>=1', 'x'):
                e['blocks'][{'&': 'AND', '>=1': 'OR', 'x': 'XOR'}[t]] += 1
            # a comparison
            elif t in CMP_IMG or t == '<>':
                e['blocks']['compare'] += 1
            # anything else by its own type (MOVE, ADD...)
            else:
                e['blocks'][t] += 1
            # a RET with a value (TRUE / FALSE)
            if t == 'RET' and b.get('value'):
                v = b['value']
                # count it as a constant (TRUE/FALSE in capitals)
                e['consts'][v.upper() if v.upper() in ('TRUE', 'FALSE') else v] += 1
                e['ret_values'] = e.get('ret_values', 0) + 1
            # a JMP target
            if t in ('JMP', 'JMPN') and b['operand']:
                e['targets'][b['operand']] += 1
            # every negated input counts as a NOT
            e['blocks']['NOT'] += sum(1 for p in b['inputs'] if p.get('negated'))
        # drop zero counts
        e['blocks'] = Counter({k: v for k, v in e['blocks'].items() if v})
        # add the network
        out.append(e)
    # all networks
    return out


# ------------------------------------------------------------------ drawn (from the Excel tab)
def sheet_drawing(xlsx, sheet):
    """Every drawn shape on a tab: its cell position, its text, and any picture it shows."""
    # open the xlsx (it is a zip file)
    z = zipfile.ZipFile(xlsx)
    # the list of sheets
    wb = z.read('xl/workbook.xml').decode()
    # find this sheet's link id
    rid = re.search(r'<sheet [^>]*name="%s"[^>]*r:id="(rId\d+)"' % re.escape(sheet), wb).group(1)
    # the workbook's links
    rels = z.read('xl/_rels/workbook.xml.rels').decode()
    # the link for that id
    tgt = re.search(r'<Relationship [^>]*Id="%s"[^>]*/>' % rid, rels).group(0)
    # its file name
    tgt = re.search(r'Target="([^"]+)"', tgt).group(1)
    # the full path of the sheet's file inside the zip
    sp = tgt.lstrip('/') if tgt.startswith('/') else posixpath.normpath('xl/' + tgt)
    # the sheet's own link list
    srels = posixpath.join(posixpath.dirname(sp), '_rels', posixpath.basename(sp) + '.rels')
    # no links -> no drawing
    if srels not in z.namelist():
        return [], {}
    # the drawing it links to
    m = re.search(r'Target="([^"]*drawings/drawing\d+\.xml)"', z.read(srels).decode())
    # none -> no drawing
    if not m:
        return [], {}
    # the drawing's full path
    dp = posixpath.normpath(posixpath.join(posixpath.dirname(sp), m.group(1)))
    # the drawing's own link list (pictures)
    drels = posixpath.join(posixpath.dirname(dp), '_rels', posixpath.basename(dp) + '.rels')
    # link id -> picture file name
    imgs = {}
    if drels in z.namelist():
        # each link
        for mm in re.finditer(r'<Relationship [^>]*/>', z.read(drels).decode()):
            i = re.search(r'Id="([^"]+)"', mm.group(0)).group(1); t = re.search(r'Target="([^"]+)"', mm.group(0)).group(1)
            imgs[i] = posixpath.basename(t)
    # read the drawing
    t = etree.fromstring(z.read(dp))
    # one entry per shape
    items = []
    # every top-level shape
    for a in t.xpath('/xdr:wsDr/*', namespaces=NS):
        # the cell its top-left corner is in
        fr = a.find('xdr:from', NS)
        # row (counting from 1)
        row = int(fr.find('xdr:row', NS).text) + 1
        # how far down into that row
        rowoff = int(fr.find('xdr:rowOff', NS).text)
        # column (counting from 1)
        col = int(fr.find('xdr:col', NS).text) + 1
        # the shape itself (text box, group, line or picture)
        obj = a.xpath('xdr:sp|xdr:grpSp|xdr:cxnSp|xdr:pic', namespaces=NS)[0]
        # all the text in it
        texts = [x.strip() for x in obj.xpath('.//a:t/text()', namespaces=NS) if x.strip()]
        # any pictures in it
        pics = [imgs.get(x) for x in obj.xpath('.//a:blip/@r:embed', namespaces=NS)]
        # does it have an outline?
        has_border = bool(obj.xpath('./xdr:spPr/a:ln/a:solidFill', namespaces=NS))
        # how many lines are in it (timers/edges are groups with lines)
        lines = len(obj.xpath('.//xdr:cxnSp', namespaces=NS)) + len(obj.xpath('.//a:prstGeom[@prst="straightConnector1" or @prst="line"]', namespaces=NS))
        # store it
        items.append({'row': row, 'rowoff': rowoff, 'col': col, 'kind': etree.QName(obj).localname,
                      'texts': texts, 'pics': pics, 'border': has_border, 'lines': lines})
    # every shape, and the picture names
    return items, imgs


def drawn(xlsx, sheet):
    """What the Excel tab shows for each network (found from the bold titles in column B)."""
    # open the workbook
    wb = openpyxl.load_workbook(xlsx)
    # the tab
    ws = wb[sheet]
    # network titles = bold text in column B (from row 4)
    titles = []
    for r in range(4, ws.max_row + 1):
        c = ws.cell(r, 2)
        if c.value and c.font and c.font.b:
            titles.append((r, str(c.value).strip()))
    # titles can wrap onto two bold rows ("Inner Loop - Set Other Unit" / "Comes First Flag")
    # titles can wrap onto two bold rows ("Inner Loop - Set Other Unit" / "Comes First Flag")
    # join wrapped titles back together
    merged, last = [], -9
    for r, t in titles:
        # a title wrapped over consecutive bold rows
        if merged and r == last + 1:   # a title wrapped over consecutive bold rows
            merged[-1] = (merged[-1][0], merged[-1][1] + ' ' + t)
        # a new title
        else:
            merged.append((r, t))
        last = r
    # every shape on the tab
    items, _ = sheet_drawing(xlsx, sheet)
    # one entry per network
    nets = []
    # each network: from its title row to the row before the next title
    for i, (r0, title) in enumerate(merged):
        # the last row of this network
        r1 = merged[i + 1][0] - 1 if i + 1 < len(merged) else ws.max_row + 20
        # what the tab shows: input/output tags, constants, blocks, jump targets, label
        d = {'title': title, 'row': r0, 'ins': Counter(), 'outs': Counter(), 'consts': Counter(), 'blocks': Counter(),
             'targets': Counter(), 'label': None, 'comment': []}
        # each row of the network
        for r in range(r0 + 1, r1 + 1):
            # column G
            fb = ws.cell(r, 7)
            # a bold WC_... name there is a call box drawn in cells
            if isinstance(fb.value, str) and fb.font and fb.font.b and fb.value.startswith('WC_'):
                d['blocks']['FB ' + fb.value.strip()] += 1     # sub-module call box drawn in cells
            # input tags are in B/C, output tags in S/T
            for c, key in ((2, 'ins'), (3, 'ins'), (19, 'outs'), (20, 'outs')):
                v = ws.cell(r, c).value
                # (bold text in B is a title, not a tag)
                if v not in (None, '') and not (c == 2 and ws.cell(r, c).font.b):
                    # count the tag
                    d[key][norm(v)] += 1
        # each shape
        for it in items:
            # shapes anchored just above the title row belong to that network (labels sit on the title row)
            # shapes anchored just above the title row belong to that network (labels sit on the title row)
            if not (r0 - 1 <= it['row'] <= r1 - 1 or (it['row'] == r1 and it['rowoff'] < 9525 * 5)):
                continue
            # outside this network - skip
            if it['row'] < r0 - 1 or it['row'] > r1:
                continue
            # its text
            tx = it['texts']
            # a picture -> a comparator
            if it['pics']:
                d['blocks']['compare'] += len(it['pics'])   # comparator pictures
                continue
            # a plain line - skip
            if it['kind'] == 'cxnSp':
                continue
            # a group with lines and only a time (or no text) -> timer or edge
            if it['kind'] == 'grpSp' and it['lines'] and (not tx or all(re.match(r'^[0-9.]+\s*(ms|s|m|h)?$', t) for t in tx)):
                d['blocks']['timer' if tx else 'edge'] += 1   # timer (time + step) or P/N_TRIG arrow
                continue
            # no text - skip
            if not tx:
                continue
            # "a ≥ b" etc -> comparator
            if any(re.match(r'^a\s*(=|<>|<|>|≤|≥|<=|>=|≠)\s*b$', t) for t in tx):
                d['blocks']['compare'] += 1
                continue
            # an edge block
            if tx[0] in ('P_TRIG', 'N_TRIG'):
                d['blocks']['edge'] += 1
                continue
            # an SR/RS latch
            if tx[0] in ('RS', 'SR') or (it['kind'] == 'grpSp' and ('RS' in tx or 'SR' in tx)):
                d['blocks']['latch SR'] += 1
                continue
            # L + R + S -> a latch
            if 'L' in tx and 'R' in tx and 'S' in tx and len(tx) <= 4:
                d['blocks']['latch SR'] += 1
                continue
            # L + R or L + S -> a coil
            if 'L' in tx and ('R' in tx or 'S' in tx) and len(tx) <= 3:
                d['blocks']['coil ' + ('R' if 'R' in tx else 'S')] += 1
                continue
            # a known box title in the text
            head = [t for t in tx if t in BOXES]
            # a group with a box title -> that box
            if it['kind'] == 'grpSp' and head:
                d['blocks'][head[0]] += 1; continue
            # a shape with one word:
            if len(tx) == 1:
                t = tx[0]
                # AND / OR / NOT / RET / JMP
                if t in GATES:
                    d['blocks'][t] += 1
                # a number or TRUE/FALSE -> constant
                elif re.match(r'^-?[0-9.]+$|^(TRUE|FALSE)$', t, re.I):
                    d['consts'][t.upper()] += 1
                # a pin name - ignore
                elif PIN.match(t):
                    pass
                # CAPITALS in a box with an outline -> the jump label
                elif re.match(r'^[A-Z][A-Z0-9_]+$', t) and it['border']:
                    d['label'] = t
                # CAPITALS without an outline -> a jump target
                elif re.match(r'^[A-Z][A-Z0-9_]+$', t):
                    d['targets'][t] += 1
                # a box title
                elif t in BOXES:
                    d['blocks'][t] += 1
            # several words including a box title
            elif head:
                d['blocks'][head[0]] += 1
        # add the network
        nets.append(d)
    # all networks
    return nets


def diff_counter(exp, got, what):
    """Compare two counts (e.g. of tags) and describe what is missing or extra."""
    # one line per difference
    out = []
    # every name in either count
    for k in sorted(set(exp) | set(got)):
        # different counts:
        if exp[k] != got[k]:
            # not on the sheet at all:
            if got[k] == 0:
                # a name on the sheet that only differs in case/underscores
                near = [g for g in got if norm_soft(g) == norm_soft(k) and exp[g] == 0]
                if near:
                    # -> a spelling difference
                    out.append(f"{what} '{k}' is spelled '{near[0]}' on the sheet")
                    continue
                # -> missing
                out.append(f"missing {what} '{k}'" + (f" (x{exp[k]})" if exp[k] > 1 else ''))
            # not in TIA at all:
            elif exp[k] == 0:
                # (already reported as a spelling difference)
                if any(norm_soft(e) == norm_soft(k) and got[e] == 0 for e in exp):
                    continue
                # -> extra
                out.append(f"extra {what} '{k}'" + (f" (x{got[k]})" if got[k] > 1 else ''))
            # in both, different number of times
            else:
                out.append(f"{what} '{k}': TIA has {exp[k]}, sheet has {got[k]}")
    # all the differences
    return out


def compare(pdf, xlsx, sheet, strict_counts=False):
    """Match the tab's networks to the TIA networks and list the differences for each one."""
    # what TIA has
    E = expected(pdf)
    # what the tab shows
    D = drawn(xlsx, sheet)
    # (network, tab section, list of issues) for each network
    results = []
    # match networks by order (titles are hand-written, so also report title mismatch)
    # match networks by order (titles are hand-written, so also report title mismatch)
    # difflib compares sequences
    import difflib
    # a title squashed to lower-case letters and digits only
    tn = lambda s: re.sub(r'[^a-z0-9]', '', s.lower())
    # align TIA networks to sheet sections by title (tolerates spelling fixes and missing/extra sections)
    # align TIA networks to sheet sections by title (tolerates spelling fixes and missing/extra sections)
    sm = difflib.SequenceMatcher(None, [tn(e['title']) for e in E], [tn(d['title']) for d in D], autojunk=False)
    # TIA network number -> tab section number
    pair = {}
    # each run of matching titles
    for a, b, n in sm.get_matching_blocks():
        # pair them up
        for k in range(n): pair[a + k] = b + k
    # tab sections already paired
    used = set(pair.values())
    # fuzzy-pair the leftovers that sit between matched neighbours
    for i in range(len(E)):   # fuzzy-pair the leftovers that sit between matched neighbours
        # already paired
        if i in pair: continue
        # the paired sections either side of it
        lo = max([pair[j] for j in pair if j < i], default=-1); hi = min([pair[j] for j in pair if j > i], default=len(D))
        # unpaired tab sections in between
        cands = [j for j in range(lo + 1, hi) if j not in used]
        # some:
        if cands:
            # the one with the most similar title
            best = max(cands, key=lambda j: difflib.SequenceMatcher(None, tn(E[i]['title']), tn(D[j]['title'])).ratio())
            # similar enough -> pair them
            if difflib.SequenceMatcher(None, tn(E[i]['title']), tn(D[best]['title'])).ratio() > 0.6:
                pair[i] = best; used.add(best)
    # now compare each TIA network with its tab section
    for i, e in enumerate(E):
        # no section on the tab:
        if i not in pair:
            # an empty network doesn't matter
            empty = not (e['ins'] or e['outs'] or e['blocks'])
            # otherwise: missing from the tab
            results.append((e, None, [] if empty else ['network missing from the sheet']))
            continue
        # its tab section
        d = D[pair[i]]
        # the differences found
        issues = []
        # titles differ (even after the spelling fixes)
        if tn(e['title']) != tn(d['title']) and tn(_fixed_title(e['title'])) != tn(d['title']):
            issues.append(f"title differs: TIA '{e['title']}' vs sheet '{d['title']}'")
        # a tag used twice as an input in TIA may legitimately be drawn once with a branch
        # a tag used twice as an input in TIA may legitimately be drawn once with a branch
        # so only check that each input tag appears, not how many times
        ein = Counter({k: 1 for k in e['ins']}); din = Counter({k: 1 for k in d['ins']})
        # TIA expects an "always on" here:
        if e.get('always'):
            # the ALWAYS_ tags on the tab that TIA doesn't have by name
            al = [k for k in din if k.upper().startswith('ALWAYS') and k not in ein]
            # each one:
            for k in al:
                # don't count it as an extra tag
                del din[k]
                # a name the block doesn't declare:
                if k not in expected.iface:
                    # the ALWAYS_ names it does declare
                    decl = [x for x in expected.iface if x.upper().startswith('ALWAYS')]
                    # report it
                    issues.append(f"'{k}' is not declared in this block" + (f" (it has {', '.join(decl)})" if decl else ''))
            # none drawn at all:
            if not al:
                # report it
                issues.append("TIA input is unconnected (always executes) but no ALWAYS_ tag is drawn")
        # missing / extra input tags
        issues += diff_counter(ein, din, 'input tag')
        # the same for output tags
        eo = Counter({k: 1 for k in e['outs']}); do = Counter({k: 1 for k in d['outs']})
        # an RS/SR instance name may be written on the box instead of as a tag
        for k in e.get('latch_ops', ()):   # an RS/SR instance name may be written on the box instead of as a tag
            if k not in do: eo.pop(k, None)
        # missing / extra output tags
        issues += diff_counter(eo, do, 'output tag')
        # constants
        ec, dc = Counter(e['consts']), Counter(d['consts'])
        # a RET's TRUE/FALSE value not shown on the tab:
        for v in ('True', 'False', 'TRUE', 'FALSE'):
            if ec[v] and not dc[v] and not dc[v.upper()] and not dc[v.capitalize()]:
                # report it
                issues.append(f"RET value '{v}' not shown on the sheet")
                # (and don't report it again as a missing constant)
                del ec[v]
        # missing / extra constants
        issues += diff_counter(ec, dc, 'constant')
        # missing / extra blocks
        issues += diff_counter(e['blocks'], d['blocks'], 'block')
        # missing / extra jump targets
        issues += diff_counter(e['targets'], d['targets'], 'jump target')
        # a different jump label
        if (e['label'] or None) != (d['label'] or None):
            issues.append(f"jump label: TIA '{e['label']}' vs sheet '{d['label']}'")
        # store the result
        results.append((e, d, issues))
    # tab sections that match no TIA network
    for j, d in enumerate(D):
        if j not in set(pair.values()):
            # report them
            results.append((None, d, ['extra network on the sheet (not in TIA)']))
    # every network's result
    return results


if __name__ == '__main__':
    # (only runs if you start this file on its own: python doublecheck.py BLOCK.pdf WORKBOOK.xlsx "Tab name")
    pdf, xlsx, sheet = sys.argv[1:4]
    # check it
    res = compare(pdf, xlsx, sheet)
    # count networks with issues
    bad = 0
    # each network
    for e, d, issues in res:
        # its name
        name = f"N{e['number']} {e['title']}" if e else f"(sheet) {d['title']}"
        # it has issues:
        if issues:
            bad += 1
            # print the name and its row on the tab
            print(f"{name}  [sheet row {d['row'] if d else '-'}]")
            # and each issue
            for s in issues: print('   -', s)
        # no issues:
        else:
            print(f"{name}: OK")
    # the total
    print(f"\n{bad} of {len(res)} networks need a look")


# =====================================================================================
#  YELLOW TAB CHECK  (simple for now - the yellow tabs are still a work in progress)
# =====================================================================================
def suffix_codes(baseline):
    """The allowed P, M1 and M2 codes, read from the EQ_AND_SUFFIX sheet of the baseline."""
    # open the baseline's EQ_AND_SUFFIX sheet
    ws = openpyxl.load_workbook(baseline, read_only=True)['EQ_AND_SUFFIX']
    # the three sets of codes
    P, M1, M2 = set(), set(), set()
    # every row from row 9 down
    for row in ws.iter_rows(min_row=9, values_only=True):
        # column E = P code, column I = M1 code, column L = M2 code
        # put each code in its set
        for value, bucket in ((row[4], P), (row[8], M1), (row[11], M2)):
            # ignore blanks and headings
            if isinstance(value, str) and value.strip() and value.strip() not in ('Code', 'M1', 'M2'):
                bucket.add(value.strip())
    # the three sets
    return P, M1, M2


def check_yellow(yellow_xlsx, ob1_pdf, fb_pdfs, baseline):
    """Check the yellow tabs against the PDFs.  Returns rows of (tab, pin, severity, finding)."""
    # (bigblock has the helpers that read OB1 and the block's pins)
    import bigblock
    # the list of findings
    findings = []
    def add(tab, pin, sev, text):
        """Record one finding."""
        findings.append((tab, pin, sev, text))

    # the blocks called in OB1
    calls = bigblock.ob1_calls(ob1_pdf)
    # the allowed codes
    P_codes, M1_codes, M2_codes = suffix_codes(baseline)
    # the yellow workbook
    wb = openpyxl.load_workbook(yellow_xlsx)
    # each block PDF
    for fb in fb_pdfs:
        # which block it is
        block = bigblock.block_name_of(fb, calls)
        # its tab name (Excel allows 31 letters)
        tab = block[:31]
        # no tab for it:
        if tab not in wb.sheetnames:
            # report it and move on
            add(tab, '', 'ERROR', 'no yellow tab for this block'); continue
        # the tab
        ws = wb[tab]
        # not called in OB1:
        if block not in calls:
            # report it
            add(tab, '', 'WARN', 'block not found in OB1')
        # the block's pins from its PDF
        pins = bigblock.block_pins(fb)
        # -- pins drawn in the Module Connections box (inputs in L, outputs and in/outs in P)
        # pin name -> row, for the left side and the right side
        drawn_in, drawn_out = {}, {}
        # every row from the first pin row down
        for r in range(bigblock.FIRST_PIN_ROW, ws.max_row + 1):
            # a name in L -> an input (or in/out)
            if isinstance(ws[f'L{r}'].value, str): drawn_in[ws[f'L{r}'].value.strip()] = r
            # a name in P -> an output (or in/out)
            if isinstance(ws[f'P{r}'].value, str): drawn_out[ws[f'P{r}'].value.strip()] = r
        # check each pin of the block
        for section, name, dtype, comment in pins:
            # its row on the tab
            row = drawn_in.get(name) if section in ('Input', 'InOut') else drawn_out.get(name)
            # not there:
            if row is None:
                # report it and move on
                add(tab, name, 'ERROR', f'{section} pin missing from Module Connections'); continue
            # an in/out must also appear on the right:
            if section == 'InOut' and name not in drawn_out:
                # report it
                add(tab, name, 'ERROR', 'in/out pin not shown on the right-hand side')
            # Bool = solid line, anything else = dashed line
            # is it a Bool?
            is_bool = dtype.strip() == 'Bool' or '(Bool)' in comment
            # the line style it should have
            want = 'medium' if is_bool else 'mediumDashed'
            # the cell that holds its line (J on the left, S on the right)
            stub = ws[f'J{row}'] if section in ('Input', 'InOut') else ws[f'S{row}']
            # the line style it does have
            got = stub.border.bottom.style if stub.border.bottom else None
            # different:
            if got != want:
                # report it
                add(tab, name, 'WARN', f"line style is {got}, expected {want} for type {dtype}")
            # the pin name isn't in the OB1 call:
            if calls.get(block) and name not in calls[block]:
                # report it
                add(tab, name, 'WARN', 'pin not found in the OB1 call')
        # the block's pin names
        names = {p[1] for p in pins}
        # every name on the tab
        for name in list(drawn_in) + list(drawn_out):
            # that isn't a pin of the block:
            if name not in names:
                # report it
                add(tab, name, 'ERROR', 'pin on the tab is not a pin of the block')
        # -- the IO List suffixes
        # find the IO List columns
        io = bigblock.io_list_columns(ws)
        # suffix -> row; P code -> how many so far
        seen, count = {}, {}
        # the first IO List row
        r = bigblock.IO_FIRST_ROW
        # how many rows are listed
        listed = 0
        # go down the rows until the "No" column is empty
        while ws[f"{io['No']}{r}"].value not in (None, ''):
            # count it
            listed += 1
            # its P code
            P = ws[f"{io['P']}{r}"].value or ''
            # its x
            x = ws[f"{io['x']}{r}"].value
            # its M1
            M1 = ws[f"{io['M1']}{r}"].value or ''
            # its M2
            M2 = ws[f"{io['M2']}{r}"].value or ''
            # the suffix they make
            suffix = f'{P}{x if x is not None else ""}{M1}{M2}'
            # where it is (for the report)
            where = f"IO List row {r}"
            # no P:
            if not P:
                # report it
                add(tab, where, 'WARN', 'no tag suffix (P is blank)')
            # it has a P:
            else:
                # not a code from EQ_AND_SUFFIX
                if P not in P_codes: add(tab, where, 'WARN', f"P code '{P}' is not in EQ_AND_SUFFIX")
                # count this P code
                count[P] = count.get(P, 0) + 1
                # x should count 1, 2, 3... for each P code
                if x != count[P]: add(tab, where, 'ERROR', f"x for {P} is {x}, expected {count[P]}")
                # the same suffix twice
                if suffix in seen: add(tab, where, 'ERROR', f"suffix {suffix} also used on row {seen[suffix]}")
                # remember where this suffix was
                seen[suffix] = r
            # M1 not a known code
            if M1 and M1 not in M1_codes: add(tab, where, 'WARN', f"M1 code '{M1}' is not in EQ_AND_SUFFIX")
            # M2 not a known code
            if M2 and M2 not in M2_codes: add(tab, where, 'WARN', f"M2 code '{M2}' is not in EQ_AND_SUFFIX")
            # M2 without M1
            if M2 and not M1: add(tab, where, 'ERROR', 'M2 used without an M1')
            # next row
            r += 1
        # the number of rows should match the number of pins
        if listed != len(pins):
            # report it if not
            add(tab, '', 'ERROR', f'IO List has {listed} rows but the block has {len(pins)} pins')
    # nothing found at all:
    if not findings:
        # say so
        add('', '', 'OK', 'nothing found')
    # all the findings
    return findings
