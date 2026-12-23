"""logic_fb.py - sub-module call boxes (on function-block tabs).

    fb_sheet       which tab a call links to (WC_PGC_MAIN -> LogicDiagram_Main)
    draw_fb_cells  a call box drawn with cell borders among other logic
    layout_fb      a network that is only a call: the box with every pin listed
"""
# "re" finds patterns in text
import re
from logic_grid import WIRE_FIRST, xpos, ypos
from logic_simplify import tag_col
from logic_blocks import FB_COL, FB_COLS, note


def fb_sheet(name, sheets):
    """The logic tab a sub-module call links to (WC_PGC_MAIN -> LogicDiagram_Main)."""
    # the part of the name that identifies the module, e.g. WC_PGC_MAIN -> "main"
    suf = re.sub(r'^WC_(PGC_)?', '', name or '').replace('_', '').lower()
    # if a known tab name ends with that part, link to it
    for sh in sheets:
        k = sh.replace('_', '').lower()
        if suf and k.endswith(suf) and k != suf: return sh
    # otherwise make the name: LogicDiagram_ + each word capitalised
    return 'LogicDiagram_' + ''.join(w.capitalize() for w in re.sub(r'^WC_(PGC_)?', '', name or '').split('_'))


def draw_fb_cells(S, n, b, r0, rlast, ins, outs, sheets):
    """Cell-border sub-module box (G..L) for a call that sits among other logic."""
    # the box runs from column G to column L
    G, L = FB_COL, FB_COL + FB_COLS - 1
    # pale yellow for the pin cells
    FILL = 'FFF2CC'
    # the box title is the sub-module's name
    title = b.get('name') or b['type']
    # write it at the top of the box
    S.text[(r0, G)] = (title, 'fbtitle')
    # the tab it links to
    tab = fb_sheet(title, sheets)
    # make the title a link to that tab
    S.links[(r0, G)] = f"'{tab}'!A1"
    # note the link on the Debug sheet
    note(S, n, 'INFO', 'Sub-module', f'{title} (instance {b.get("operand") or "?"}) links to tab {tab}', r0)
    # the top and bottom edges of the box (bottom borders)
    for c in range(G, L + 1):
        S.bottom[(r0 - 1, c)] = 'medium'; S.bottom[(rlast, c)] = 'medium'
    # the left and right edges (left borders)
    for r in range(r0, rlast + 1):
        S.left[(r, G)] = 'medium'; S.left[(r, L + 1)] = 'medium'
    # input pins: name in G, G and H pale yellow (H is left for the tag suffix)
    for r, p in ins:
        S.text[(r, G)] = (p['pin'], 'fbin'); S.fills[(r, G)] = FILL; S.fills[(r, G + 1)] = FILL
    # output pins: name in K, K and L pale yellow (L is left for the tag suffix)
    for r, p in outs:
        S.text[(r, L - 1)] = (p['pin'], 'fbout'); S.fills[(r, L - 1)] = FILL; S.fills[(r, L)] = FILL


def layout_fb(S, n, row0, b, iface, sheets):
    """A sub-module (FB) call, drawn with cell borders like WC_INSTRUMENT_SIGNAL in the analog valve
    tab: box G..L, title on top (linked to the sub-module's tab), inputs in G, outputs in K, one row
    apart, pin cells filled FFF2CC; H and L are left for the acronyms."""
    # the wires of this network
    nets = n['_nets']
    # the box runs from G (column 7) to L (column 12)
    G, L = 7, 12
    # pale yellow for the pin cells
    FILL = 'FFF2CC'
    # the network title in column B
    S.text[(row0, 2)] = (n['_title'], 'title')
    # the box starts two rows lower
    r0 = row0 + 2
    # the sub-module's name
    title = b.get('name') or b['type']
    # write it at the top of the box
    S.text[(r0, G)] = (title, 'fbtitle')
    # the tab it links to
    tab = fb_sheet(title, sheets)
    # make the title a link to that tab
    S.links[(r0, G)] = f"'{tab}'!A1"
    # note the link on the Debug sheet
    note(S, n, 'INFO', 'Sub-module', f'{title} (instance {b.get("operand") or "?"}) links to tab {tab}', r0)
    def src_term(p):
        """The tag text feeding a pin, if a tag drives it directly."""
        # the wire connected to the pin
        ne = nets.get(p['net'])
        # no wire, or nothing drives it
        if not ne or not ne['src']: return None, ne
        # driven by a tag -> that tag; driven by another block -> 'pin'
        return (ne['src'][1] if ne['src'][0] == 'term' else 'pin'), ne
    # the input pins to show, and the output pins to show
    ins, outs = [], []
    # each input pin of the call
    for p in b['inputs']:
        # what drives it
        t, ne = src_term(p)
        # nothing (or "...") drives it:
        if t is None or (t != 'pin' and (t.get('text') in (None, '...', ''))):
            # still list it (except EN, which is always on)
            if p['pin'] != 'EN':
                ins.append((p, None, ne))        # pin shown, nothing wired
            # move on to the next pin
            continue
        # driven by other logic in the same network - not handled yet
        if t == 'pin':
            # note it on the Debug sheet
            note(S, n, 'WARN', 'Sub-module', f'input {p["pin"]} is driven by logic in the same network - not drawn yet', r0)
            continue
        # driven by a tag -> show the pin with its tag
        ins.append((p, t, ne))
    # each output pin of the call
    for p in b['outputs']:
        # its wire
        ne = nets.get(p['net'])
        # the tags the output writes to (ignore TRUE/FALSE)
        sinks = [s for s in (ne['sinks'] if ne else []) if s[0] == 'term' and s[1].get('text')
                 and not re.match(r'^(true|false)$', s[1]['text'])]
        # writes to nothing:
        if not sinks:
            # still list it (except ENO)
            if p['pin'] != 'ENO': outs.append((p, None, ne))   # pin shown, nothing wired
            continue
        # writes to more than one place - only the first is drawn
        if len(sinks) > 1 or any(s[0] == 'pin' for s in ne['sinks']):
            # note it on the Debug sheet
            note(S, n, 'WARN', 'Sub-module', f'output {p["pin"]} goes to more than one place - only {sinks[0][1]["text"]} drawn', r0)
        # show the pin with its tag
        outs.append((p, sinks[0][1], ne))
    # how many pin rows the box needs (inputs and outputs side by side)
    nrow = max(len(ins), len(outs), 1)
    # the box's last row
    last = r0 + 2 * nrow
    # the top and bottom edges of the box
    for c in range(G, L + 1):
        S.bottom[(r0 - 1, c)] = 'medium'          # top edge
        S.bottom[(last + 1, c)] = 'medium'        # bottom edge
    # the left and right edges
    for r in range(r0, last + 2):
        S.left[(r, G)] = 'medium'; S.left[(r, L + 1)] = 'medium'
    # each input pin, two rows apart
    for i, (p, t, ne) in enumerate(ins):
        # its row
        r = r0 + 2 + 2 * i
        # pin name in G, G and H pale yellow
        S.text[(r, G)] = (p['pin'], 'fbin'); S.fills[(r, G)] = FILL; S.fills[(r, G + 1)] = FILL
        # nothing wired - just the pin name
        if t is None: continue
        # solid line for Bool, dashed for anything else
        style = 'medium' if ne['kind'] == 'bool' else 'mediumDashed'
        # which column its tag goes in (B, C, or 'lit' for a constant)
        col = tag_col(t['text'], 'in', iface)
        # a constant (a number or TRUE/FALSE):
        if col == 'lit':
            # TRUE/FALSE always gets a solid line
            if re.match(r'^(true|false)$', t['text'], re.I): style = 'medium'
            # write TRUE/FALSE in capitals
            val = t['text'].upper() if re.match(r'^(true|false)$', t['text'], re.I) else t['text']
            # a box wide enough for the value
            bw = max(37, 6 * len(val) + 8)
            # draw the constant box in column C
            S.dr.textbox(xpos(3, 1), ypos(r + 1) - 5, bw, 10, val, border=True, name='Const')
            # and the wire from it to the call box
            S.hwire(r, 3, G - 1, style)
        # a tag:
        else:
            # the column the wire starts in
            scol = WIRE_FIRST[col]
            # write the tag name
            S.text[(r, col)] = (t['text'], 'in')
            # the short upright tag bar at the start of the wire
            S.left[(r, scol)] = 'medium'
            # the short flat line on top of the tag bar (the fixed 28 px tag bar)
            S.dr.line(xpos(scol) - 14, ypos(r), xpos(scol) + 14, ypos(r))
            # the wire from the tag to the call box
            S.hwire(r, scol, G - 1, style)
        # an in/out pin (iq...) is shown on the input side - note it
        if p['pin'] and p['pin'].startswith('iq'):
            note(S, n, 'INFO', 'Sub-module', f'{p["pin"]} is an in/out - drawn on the input side', r)
    # each output pin, two rows apart
    for j, (p, t, ne) in enumerate(outs):
        # its row
        r = r0 + 2 + 2 * j
        # pin name in K, K and L pale yellow
        S.text[(r, G + 4)] = (p['pin'], 'fbout'); S.fills[(r, G + 4)] = FILL; S.fills[(r, L)] = FILL
        # nothing wired - just the pin name
        if t is None: continue
        # solid line for Bool, dashed for anything else
        style = 'medium' if ne['kind'] == 'bool' else 'mediumDashed'
        # which column the output tag goes in
        oc = tag_col(t['text'], 'out', iface)
        # the wire from the box to the tag
        S.hwire(r, L + 1, oc - 1, style)
        # write the tag name
        S.text[(r, oc)] = (t['text'], 'out')
        # the short upright tag bar
        S.left[(r, oc)] = 'medium'
        # the short flat line on top of the tag bar
        S.dr.line(xpos(oc) - 14, ypos(r), xpos(oc) + 14, ypos(r))
    # the next network starts 5 rows below the box
    return last + 5


