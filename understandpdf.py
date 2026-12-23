"""understandpdf.py - reads a TIA Portal FBD printout (PDF) and works out the logic in it.

The PDF is a drawing, not text, so this reads the drawing itself:
    grey filled rectangles      -> blocks (the darker strip on top holds the block's name)
    black lines / orange lines  -> Bool wires / other (analog) wires
    small circles on pins       -> negations
    text just inside a block    -> pin names;  text at a wire end -> a tag
Wire pieces whose ends touch are joined into one connection ("net") with union-find (class UF).

parse(pdf) gives the model, one entry per network:
    number, title, comment, label (jump label at the start of the network, if any)
    blocks: id, type, x, y, inputs[{pin, y, negated, net}], outputs[{pin, y, net}], operand
    nets:   id, kind ('bool' | 'analog')
    terms:  wire ends that carry a tag: {net, side: 'in'|'out', text, y}
Also here:
    parse_interface / parse_types   the block's variables and their data types
    interface                        the block's pin list (Input / Output / InOut) for the yellow tabs
"""
# "sys" lets us read what was typed after the program name, "json" saves data as text, "re" finds patterns in text
import sys, json, re
# PyMuPDF reads PDF files - we call it "fitz" (its old name) to keep the code short
import pymupdf as fitz

# The colours TIA uses in its printouts, as (red, green, blue) from 0 to 1:
# the light grey inside of a block
BODY = (0.87, 0.88, 0.91)
# the darker grey strip at the top of a block (where its name is written)
HEAD = (0.79, 0.8, 0.85)
# black lines are Bool (true/false) wires
BLACK = (0.0, 0.0, 0.0)
# orange lines are every other kind of wire (numbers, times...)
ORANGE = (1.0, 0.64, 0.0)
# how close (in PDF points) two positions must be to count as "the same place"
TOL = 0.8


def rc(c):
    """A colour rounded to 2 decimals, so colours can be compared."""
    # round each part of the colour so tiny differences don't matter
    return tuple(round(v, 2) for v in c) if c else None


def close(a, b, t=TOL):
    """True if two numbers are within a tolerance."""
    # subtract the two numbers and see if the gap is small enough
    return abs(a - b) <= t


class UF:
    """Union-find: joins touching wire pieces into groups (each group = one net)."""
    # "Union-find" in plain words: every wire piece starts in its own group.
    # When two pieces touch we join their groups. At the end, each group is one whole wire.
    # Set things up.
    # s.p[i] = which piece "leads" piece i's group. At first every piece leads itself.
    def __init__(s, n): s.p = list(range(n))
    def f(s, a):
        """The group a piece belongs to."""
        # follow the leaders up until we reach a piece that leads itself - that is the group's name
        while s.p[a] != a:
            # (this line also shortens the path, so the next lookup is quicker)
            s.p[a] = s.p[s.p[a]]; a = s.p[a]
        # the piece at the top is the group
        return a
    # to join two groups, make one group's leader follow the other group's leader
    # Join the groups of two pieces.
    def u(s, a, b): s.p[s.f(a)] = s.f(b)


def page_items(page, pno):
    """Return frames, boxes, segments, circles, text blocks, titles for one page."""
    # empty lists to collect each kind of thing we find on the page
    segs, circles, frames, bodies, heads, flags = [], [], [], [], [], []
    # thin black lines (used for the page frames around each network)
    hlines = []
    # go through every drawn thing on the page (lines, filled boxes, circles)
    for g in page.get_drawings():
        # its line colour, fill colour and line width
        col, fill, w = rc(g.get('color')), rc(g.get('fill')), g.get('width') or 0
        # what it is made of: 'l' = straight line, 'c' = curve (circles are 4 curves)
        kinds = ''.join(i[0] for i in g['items'])
        # the rectangle it sits in
        r = g['rect']
        # a filled shape in the light block grey, wide enough -> the body of a block
        if g['type'] == 'f' and fill == BODY and r.width > 10:
            # remember it
            bodies.append(fitz.Rect(r))
        # a filled shape in the darker header grey -> the top strip of a block
        elif g['type'] == 'f' and fill == HEAD and r.width > 10:
            # remember it
            heads.append(fitz.Rect(r))
        # a single thin black line -> part of the frame drawn around a network
        elif g['type'] == 's' and kinds == 'l' and 0.2 < w < 0.4 and col == BLACK:
            # remember the line
            hlines.append(g['items'][0])
        # four curves, thick, small -> a negation circle on a pin
        elif g['type'] == 's' and kinds == 'cccc' and w > 0.9 and r.width < 4:
            # remember it
            circles.append(fitz.Rect(r))
        # several straight lines that end where they started, small -> the little "flag" TIA draws
        # when a wire continues further down the page
        elif g['type'] == 's' and w > 0.9 and col in (BLACK, ORANGE) and set(kinds) == {'l'} and len(g['items']) >= 4 \
                and abs(g['items'][0][1].x - g['items'][-1][2].x) < 0.3 and abs(g['items'][0][1].y - g['items'][-1][2].y) < 0.3 \
                and r.width < 60 and r.height < 14:
            # (that's what this is)
            flags.append(fitz.Rect(r))   # TIA connector flag (wire carried onto another line)
        # any other thick black or orange straight lines -> wire pieces
        elif g['type'] == 's' and w > 0.9 and col in (BLACK, ORANGE) and set(kinds) == {'l'}:
            # a drawing can hold several lines; take each one
            for it in g['items']:
                # its two end points
                p1, p2 = it[1], it[2]
                # store the wire piece: start point, end point,
                segs.append({'a': (p1.x, p1.y), 'b': (p2.x, p2.y),
                             # and whether it is a Bool (black) or analog (orange) wire
                             'kind': 'bool' if col == BLACK else 'analog'})
    # frames: built from thin black lines; take horizontal full-width lines pairs
    # keep only the vertical frame lines
    vx = [it for it in hlines if abs(it[1].x - it[2].x) < 0.1]
    # frame boxes: consecutive vertical-line extents
    # the frames: one rectangle per vertical line on the left side of the page
    fr = []
    for it in vx:
        # a vertical line near the left margin marks the height of one network's frame
        if it[1].x < 100:
            # its top and bottom
            y0, y1 = sorted((it[1].y, it[2].y))
            # the frame spans the whole width of the page
            fr.append(fitz.Rect(60, y0, 812, y1))
    # a block = a light grey body with a dark header on top; a light grey box without a header
    # is the little label box of a jump label
    boxes, labelboxes = [], []
    for b in bodies:
        # look for a header that starts in the same place as this body
        h = [x for x in heads if close(x.x0, b.x0, 0.5) and close(x.y0, b.y0, 0.5)]
        # found one -> it is a block
        if h:
            # remember the body and its header together
            boxes.append({'rect': b, 'head': h[0]})
        # no header but box-shaped -> a jump label box
        elif b.height < 40 and b.width > 15:
            # remember it
            labelboxes.append(b)
    # drop the black edge lines of label boxes (they are not wires)
    def on_label_edge(sg):
        """True if a line is part of a jump-label box outline (not a wire)."""
        # for every label box...
        for L in labelboxes:
            # the line's two heights and its left/right ends
            ys = (sg['a'][1], sg['b'][1]); xs = sorted((sg['a'][0], sg['b'][0]))
            # a flat line lying along the label box (top or bottom edge) is part of the box, not a wire
            if close(ys[0], ys[1], 0.3) and L.y0 - 2.5 <= ys[0] <= L.y1 + 2.5 and xs[0] >= L.x0 - 1 and xs[1] <= L.x1 + 1:
                # yes - this line is part of a label box
                return True
        # no label box claims this line
        return False
    # keep only the real wire pieces
    segs = [sg for sg in segs if not on_label_edge(sg)]
    # now the text on the page: every piece of text ("span") with its position, size and colour
    blocks = []
    # used to skip text TIA prints twice in the same spot
    seen = set()
    # the page's text comes in blocks...
    for blk in page.get_text('dict')['blocks']:
        # ...of lines...
        for ln in blk.get('lines', []):
            # ...of spans (runs of text in one style)
            for sp in ln['spans']:
                # the text and its rounded position identify it
                key = (sp['text'], round(sp['bbox'][0]), round(sp['bbox'][1]))
                # skip blank text and anything we've already seen
                if sp['text'].strip() and key not in seen:
                    # remember we've seen it
                    seen.add(key)
                    # store the text, its rectangle, size, colour and whether it is bold
                    blocks.append({'bno': blk['number'], 'bbox': fitz.Rect(sp['bbox']),
                                   'text': sp['text'], 'size': sp['size'], 'color': sp['color'],
                                   'bold': 'Bold' in sp['font'] or sp['size'] > 10})
    # hand back everything found on this page
    return {'pno': pno, 'frames': sorted(fr, key=lambda r: r.y0), 'boxes': boxes, 'labelboxes': labelboxes, 'flags': flags,
            'segs': segs, 'circles': circles, 'spans': blocks}


def in_rect(r, R, t=0.6):
    """True if rectangle r sits inside rectangle R."""
    # each edge of r must be inside R (allowing t points of slack)
    return r.x0 >= R.x0 - t and r.x1 <= R.x1 + t and r.y0 >= R.y0 - t and r.y1 <= R.y1 + t


def clean(s):
    """Tidy text from the PDF (odd hyphens and hidden characters)."""
    # swap the special PDF hyphen for a normal one and remove invisible "soft" hyphens
    s = s.replace('‐', '-').replace('­', '')
    # remove all spaces/line breaks and the # that TIA puts in front of local tags
    return re.sub(r'\s+', '', s).replace('#', '')


def group_text(spans):
    """Group spans into labels by geometry: vertically stacked lines that share a
    left edge, right edge or centre (TIA wraps long tag names over several lines)."""
    # sort the text pieces top to bottom, then left to right
    ss = sorted(spans, key=lambda s: (s['bbox'].y0, s['bbox'].x0))
    # each group will be one tag name (which TIA may have split over a few lines)
    groups = []
    # look at each piece of text in turn
    for s in ss:
        # its rectangle and its horizontal centre
        b = s['bbox']; cx = (b.x0 + b.x1) / 2
        # not put in a group yet
        placed = False
        # try each existing group
        for g in groups:
            # the lowest piece in that group so far
            last = g[-1]['bbox']
            # the vertical gap between that piece and this one
            gap = b.y0 - last.y1
            # right under it (small gap) and lined up on the left, right or centre -> same tag name
            if -1.5 <= gap <= 2.5 and (close(b.x1, last.x1, 1.5) or close(b.x0, last.x0, 1.5) or close(cx, (last.x0 + last.x1) / 2, 1.5)):
                # add it to that group and stop looking
                g.append(s); placed = True; break
        # no group fits -> start a new group with just this piece
        if not placed:
            groups.append([s])
    # now turn each group into one label
    out = []
    for run in groups:
        # find the first line that starts with # (where the tag name starts)
        idx = next((i for i, s in enumerate(run) if s['text'].strip().startswith('#')), None)
        # there is one:
        if idx is not None:
            # the lines from the # onwards are the name; the lines above it are a value
            names, vals = run[idx:], run[:idx]
        # all black text:
        elif all(s['color'] == 0 for s in run):
            # it is all name
            names, vals = run, []
        # coloured text is a constant (a number or TRUE/FALSE)
        else:  # literal constant (coloured), e.g. 1, TRUE, 10
            # it is all value
            names, vals = [], run
        # the rectangle around the whole group
        r = fitz.Rect(run[0]['bbox'])
        # grow it to cover every piece
        for s in run: r |= s['bbox']
        # the rectangle around just the black (name) part
        nr = None
        for s in names:
            # grow it piece by piece
            nr = fitz.Rect(s['bbox']) if nr is None else nr | s['bbox']
        # store the joined-up name (cleaned), the value, and where it all sits
        out.append({'rect': r, 'black_rect': nr, 'text': clean(''.join(s['text'] for s in names)),
                    'value': ''.join(s['text'] for s in vals).strip(), 'spans': run})
    # the list of labels
    return out


def parse_network(netno, title, comment, parts):
    # start an empty model for this network
    """parts: list of (page_items, frame_rect) making up one network (usually one)."""
    model = {'number': netno, 'title': title, 'comment': comment, 'label': None,
             'blocks': [], 'nets': [], 'terms': [], 'warnings': []}
    # a network can run over two pages, so it can come in several parts (usually one)
    for pi, (it, fr) in enumerate(parts):
        # keep only the wire pieces whose two ends are inside this network's frame
        segs = [s for s in it['segs'] if fr.contains(fitz.Point(s['a'])) and fr.contains(fitz.Point(s['b']))]
        # keep only the blocks inside the frame
        boxes = [b for b in it['boxes'] if fr.contains(b['rect'])]
        # keep only the negation circles inside the frame
        circles = [c for c in it['circles'] if fr.contains(c)]
        # keep only the text inside the frame
        spans = [s for s in it['spans'] if fr.contains(s['bbox'])]
        # --- block text
        # text that belongs to a block (so it is not mistaken for a tag later)
        used = set()
        # the blocks found in this network
        blocks = []
        # go through the blocks from left to right
        for i, b in enumerate(sorted(boxes, key=lambda b: (b['rect'].x0, b['rect'].y0))):
            # its body and header rectangles
            R, H = b['rect'], b['head']
            # text in the header (block type, e.g. "AND", "MOVE", or a sub-module name)
            head = [s for s in spans if in_rect(s['bbox'], H, 1.0)]
            # text inside the body (pin names like IN1, OUT, EN)
            inner = [s for s in spans if in_rect(s['bbox'], R, 1.0) and s not in head]
            # mark all of it as used
            for s in head + inner: used.add(id(s))
            # the header text from top to bottom
            htoks = [s['text'].strip() for s in sorted(head, key=lambda s: (s['bbox'].y0, s['bbox'].x0))]
            # a pattern that matches data-type words TIA prints in headers (Int, Real, "Auto (DInt)"...)
            dt_re = r'^(Auto \(.*\)|[A-Z]?[A-Za-z]*Int|Real|LReal|Bool|Time|Word|DWord|.* to .*)$'
            # header words that are NOT data types -> the block type
            htype = [t for t in htoks if not re.match(dt_re, t)]
            # header words that ARE data types
            hdt = [t for t in htoks if re.match(dt_re, t)]
            # data types sometimes sit just under the header, inside the body
            body_dt = [s for s in inner if re.match(dt_re, s['text'].strip()) and s['bbox'].y0 < H.y1 + 12]
            # take those out of the pin names
            for s in body_dt: inner.remove(s)
            # the block type is the first non-data-type word (or the data type if that's all there is)
            htxt = htype[0] if htype else (hdt[0] if hdt else '')
            # all the data types found
            hdt = (hdt + [s['text'].strip() for s in body_dt])
            dtype = hdt
            # text with ":=" in it is a CALCULATE formula
            fsp = [s for s in inner if ':=' in s['text']]
            # found one:
            if fsp:
                # its height
                fy = (fsp[0]['bbox'].y0 + fsp[0]['bbox'].y1) / 2
                # all the formula pieces on that same line, left to right
                fsp = sorted([s for s in inner if abs((s['bbox'].y0 + s['bbox'].y1) / 2 - fy) < 2], key=lambda s: s['bbox'].x0)
            # join them into one formula
            formula = [' '.join(s['text'].strip() for s in fsp)] if fsp else []
            # everything else inside the body is a pin name
            pins = [s for s in inner if s not in fsp]
            # store the block: an id, its type, rectangle, pin texts,
            blocks.append({'id': f'B{netno}_{pi}_{i}', 'type': htxt, 'rect': R, 'pins': pins,
                           # its own name if quoted (sub-module calls have "WC_..." in the header),
                           'name': next((t.strip('"') for t in htoks if t.startswith('"')), None),
                           # its data type and formula (if any),
                           'dtype': dtype[0] if dtype else None, 'formula': formula[0] if formula else None,
                           # and empty lists for its inputs/outputs (filled in below)
                           'inputs': [], 'outputs': [], 'operand': None, 'value': None})
        # --- which wire pieces belong together (same wire)
        # --- union nets
        # how many wire pieces
        n = len(segs)
        # start the union-find with one group per piece
        uf = UF(n)
        def on_seg(pt, s):
            """True if a point lies on a wire piece."""
            # the two ends of the wire piece
            (x1, y1), (x2, y2) = s['a'], s['b']
            # a flat (horizontal) piece:
            if close(y1, y2, 0.3):
                # the point must be at the same height and between the two ends
                return close(pt[1], y1) and min(x1, x2) - TOL <= pt[0] <= max(x1, x2) + TOL
            # an upright (vertical) piece:
            if close(x1, x2, 0.3):
                # the point must be at the same x and between the two ends
                return close(pt[0], x1) and min(y1, y2) - TOL <= pt[1] <= max(y1, y2) + TOL
            # a slanted piece - TIA never draws these
            return False
        # compare every piece with every other piece...
        for i in range(n):
            for j in range(n):
                # ...if an end of one touches the other, they are the same wire
                if i != j and (on_seg(segs[i]['a'], segs[j]) or on_seg(segs[i]['b'], segs[j])):
                    # join their groups
                    uf.u(i, j)
        # --- attach endpoints to boxes / circles
        def box_at(pt):
            """The block whose edge a point touches (a pin), if any."""
            # try each block
            for b in blocks:
                # its body
                R = b['rect']
                # the point is level with the block...
                if R.y0 - 0.5 <= pt[1] <= R.y1 + 0.5:
                    # ...and on its left edge -> an input pin
                    if close(pt[0], R.x0, 1.2): return b, 'in'
                    # ...or on its right edge -> an output pin
                    if close(pt[0], R.x1, 1.2): return b, 'out'
            # not touching any block
            return None, None
        def circle_at(pt):
            """The negation circle at a point, if any."""
            # try each negation circle
            for c in circles:
                # level with the circle's middle and touching its left or right side -> this one
                if close(pt[1], (c.y0 + c.y1) / 2, 1.2) and (close(pt[0], c.x0, 1.2) or close(pt[0], c.x1, 1.2)):
                    return c
            # no circle here
            return None
        # every loose wire end: (which piece, which point, which block it touches, which side, negated?)
        ends = []  # (seg idx, pt)
        # for each wire piece...
        for i, s in enumerate(segs):
            # ...look at both of its ends
            for pt in (s['a'], s['b']):
                # does this end touch another wire piece? (then it is a bend or a join, not an end)
                touch = any(on_seg(pt, segs[j]) for j in range(n) if j != i)
                # does it touch a block?
                b, side = box_at(pt)
                # not negated unless we find a circle
                neg = False
                # not on a block - maybe it ends at a negation circle in front of a block
                if not b:
                    c = circle_at(pt)
                    # there is a circle here
                    if c:
                        # look for a block on the far side of the circle (an input pin)
                        b, side = box_at((c.x1, pt[1]))
                        # not an input...
                        if b is None or side != 'in':
                            # ...try the other side (a negated output: the circle sits on the block's right edge)
                            b, side = box_at((c.x0, pt[1]))     # negated output: circle sits on the box's right edge
                            # only accept it if it really is an output
                            if b is not None and side != 'out': b = None
                        # if we found a block through the circle, the pin is negated
                        neg = b is not None
                # this end connects to a block pin
                if b:
                    # remember it
                    ends.append((i, pt, b, side, neg))
                # this end touches nothing at all - a loose end where a tag (variable name) is written
                elif not touch:
                    # remember it (no block)
                    ends.append((i, pt, None, None, False))
        # give every wire (group of pieces) a name like N5_0_2 (network 5, part 0, wire 2)
        netid = {}
        # for each piece...
        for i in range(n):
            # ...find its group
            r = uf.f(i)
            # a group we haven't named yet
            if r not in netid:
                # name it with the next number
                netid[r] = f'N{netno}_{pi}_{len(netid)}'
        # work out whether each wire is Bool or analog
        kinds = {}
        for i, s in enumerate(segs):
            # the wire this piece belongs to
            nid = netid[uf.f(i)]
            # collect the kinds of its pieces
            kinds.setdefault(nid, set()).add(s['kind'])
        for nid, ks in kinds.items():
            # if any piece is orange the whole wire is analog, otherwise Bool
            model['nets'].append({'id': nid, 'kind': 'analog' if 'analog' in ks else 'bool'})
        # the "continues on next line" flags and the tag written in each
        net_flags = []
        for F in it.get('flags', []):
            # only flags inside this network
            if fr.contains(F):
                # the text written inside the flag
                inside = [sp for sp in spans if in_rect(sp['bbox'], F, 1.5)]
                # mark that text as used
                for sp in inside: used.add(id(sp))
                # remember the flag and its tag
                net_flags.append((F, clean(''.join(sp['text'] for sp in inside))))
        # jump label boxes (the label at the start of a network, e.g. INIT_DATA)
        for L in it.get('labelboxes', []):
            if fr.contains(L):
                inside = [sp for sp in spans if in_rect(sp['bbox'], L, 1.0)]
                # text inside the label box
                if inside:
                    # that text is the network's label
                    model['label'] = clean(''.join(sp['text'] for sp in inside))
                    # mark it used
                    for sp in inside: used.add(id(sp))
        # --- the text left over (not part of a block) is tags, constants and comments
        # --- text groups not used by blocks
        # ignore bold text (titles)
        free_spans = [s for s in spans if id(s) not in used and not s['bold']]
        # join wrapped lines back into whole tag names
        groups = group_text(free_spans)
        # which of those groups have been matched to a wire
        gused = set()
        def pin_name(b, side, y):
            """The pin name written inside a block next to height y."""
            # the block's body
            R = b['rect']
            # possible pin names
            cands = []
            # look at every text inside the block
            for s in b['pins']:
                # its vertical centre
                cy = (s['bbox'].y0 + s['bbox'].y1) / 2
                # an input: text near the left edge, at about the same height as the wire
                if side == 'in' and s['bbox'].x0 < R.x0 + 8 and abs(cy - y) < 4.5:
                    # keep it with how far off it is
                    cands.append((abs(cy - y), s['text'].strip()))
                # an output: text near the right edge, at about the same height
                if side == 'out' and s['bbox'].x1 > R.x1 - 8 and abs(cy - y) < 4.5:
                    # keep it with how far off it is
                    cands.append((abs(cy - y), s['text'].strip()))
            # nothing found
            if not cands: return None
            # TIA wraps long pin names: the first part sits one text line (about 7 px) higher
            # the closest one
            best = min(cands)
            # its text
            name = best[1]
            # the text piece itself
            cur = next(s for s in b['pins'] if s['text'].strip() == name and abs((s['bbox'].y0 + s['bbox'].y1) / 2 - y) < 4.5)
            # check up to three lines above it
            for _ in range(3):
                # its centre
                cy0 = (cur['bbox'].y0 + cur['bbox'].y1) / 2
                # a piece one text line higher...
                up = [s for s in b['pins'] if 5.0 < cy0 - (s['bbox'].y0 + s['bbox'].y1) / 2 < 8.5
                      # ...lined up on the left (inputs)
                      and ((side == 'in' and abs(s['bbox'].x0 - cur['bbox'].x0) < 3) or
                           # ...or on the right (outputs)
                           (side == 'out' and abs(s['bbox'].x1 - cur['bbox'].x1) < 3))]
                # nothing above - the name is complete
                if not up: break
                # join the piece above onto the front of the name
                cur = up[0]; name = cur['text'].strip() + name
            # the full pin name
            return name
        # now go through every wire end and decide what it is
        for (i, pt, b, side, neg) in ends:
            # the name of the wire it belongs to
            nid = netid[uf.f(i)]
            # it ends on a block pin:
            if b is not None:
                # read the pin's name (e.g. IN1)
                nm = pin_name(b, side, pt[1])
                # a pin entry: name, height, wire
                entry = {'pin': nm, 'y': round(pt[1], 1), 'net': nid}
                # input pin:
                if side == 'in':
                    # note whether it has a negation circle
                    entry['negated'] = neg
                    # add it to the block's inputs
                    b['inputs'].append(entry)
                # output pin:
                else:
                    # note a negated output
                    if neg: entry['negated'] = True
                    # add it to the block's outputs
                    b['outputs'].append(entry)
            # it ends at a "continues on next line" flag:
            elif any(close(pt[1], (F.y0 + F.y1) / 2, 2.5) and (close(pt[0], F.x1, 1.5) or close(pt[0], F.x0, 1.5)) for F, _ in net_flags):
                # find that flag and its tag
                F, fid = next((F, fid) for F, fid in net_flags if close(pt[1], (F.y0 + F.y1) / 2, 2.5) and (close(pt[0], F.x1, 1.5) or close(pt[0], F.x0, 1.5)))
                # a flag on the left of the wire feeds it; one on the right receives it
                side = 'in' if close(pt[0], F.x1, 1.5) else 'out'   # flag left of the wire feeds it; right of it receives
                # store it as a tag end ("term") linked to the flag
                model['terms'].append({'net': nid, 'side': side, 'text': None, 'conn': fid, 'y': round(pt[1], 1), 'x': round(pt[0], 1)})
            # a plain loose end:
            else:
                # free end: left end of a wire => input operand; right end => output operand
                # free end: left end of a wire => input operand; right end => output operand
                # the wire piece
                s = segs[i]
                # its other end
                other = s['b'] if pt == s['a'] else s['a']
                # is this the left end?
                is_left = pt[0] < other[0] - 0.1
                # the closest text group so far
                best = None
                # check every text group
                for gi, g in enumerate(groups):
                    # the area of the name text
                    R = g['black_rect'] or g['rect']
                    # a left end: the tag is written to the LEFT of the end
                    if is_left:
                        # how far left of the end the text stops
                        dx = pt[0] - R.x1
                        # close enough and at the right height
                        if -1.5 <= dx <= 6 and R.y0 - 4 <= pt[1] <= R.y1 + 4:
                            # how far off it is overall
                            d = dx + abs(pt[1] - R.y1)
                            # keep the closest
                            if best is None or d < best[0]: best = (d, gi)
                    # a right end: the tag is written to the RIGHT of the end
                    else:
                        # how far right of the end the text starts
                        dx = R.x0 - pt[0]
                        # close enough and at the right height
                        if -1.5 <= dx <= 6 and R.y0 - 4 <= pt[1] <= R.y1 + 4:
                            # how far off it is overall
                            d = dx + abs(pt[1] - (R.y0 + R.y1) / 2)
                            # keep the closest
                            if best is None or d < best[0]: best = (d, gi)
                # found the text for this end:
                if best:
                    # mark the group used
                    g = groups[best[1]]; gused.add(best[1])
                    # the tag name (or the constant if there is no name)
                    txt = g['text'] or g['value']
                    # store the tag end: its wire, which side, the text,
                    model['terms'].append({'net': nid, 'side': 'in' if is_left else 'out', 'text': txt,
                                           # the value (if a constant was written above a tag name), and where it is
                                           'value': g['value'] if g['text'] else None, 'y': round(pt[1], 1),
                                           'x': round(pt[0], 1)})
                # no text found next to this end:
                else:
                    # store it with no text
                    model['terms'].append({'net': nid, 'side': 'in' if is_left else 'out', 'text': None,
                                           'y': round(pt[1], 1), 'x': round(pt[0], 1)})
                    # a wire starting with no name is odd - note it
                    if is_left:
                        model['warnings'].append(f'Network {netno}: unlabelled wire start at y={pt[1]:.0f}')
        # --- operands above blocks (coils, JMP target, RET value, edge memory bits)
        # --- operands above blocks (coils, JMP target, RET value, edge memory bits)
        # for each block...
        for b in blocks:
            R = b['rect']
            # ...look at the text groups not used yet
            for gi, g in enumerate(groups):
                # already used - skip
                if gi in gused: continue
                # its rectangle
                G = g['rect']
                # how far above the block the text may be (timers, edges and latches print it further up)
                lim = 16 if b['type'] in ('P_TRIG', 'N_TRIG', 'TON', 'TOF', 'TP', 'SR', 'RS') else 7
                # edge blocks may also have the memory bit printed beside them
                near_edge = b['type'] in ('P_TRIG', 'N_TRIG') and G.y0 >= R.y0 - lim and G.y1 <= R.y1 + lim
                # text just above the block (or beside an edge block) and over it left-to-right
                if (0 <= R.y0 - G.y1 <= lim or near_edge) and G.x0 < R.x1 + 4 and G.x1 > R.x0 - 4:
                    # that text is the block's operand (the variable a coil writes, a JMP's target...)
                    b['operand'] = g['text'] or None
                    # and any constant value printed with it
                    b['value'] = g['value'] or None
                    # mark it used
                    gused.add(gi)
        # --- jump label: a stroked small text not attached to anything, top-left of the network
        # --- jump label: a stroked small text not attached to anything, top-left of the network
        # any text still unused...
        for gi, g in enumerate(groups):
            if gi in gused: continue
            t = g['text']
            # ...that looks like a label name (CAPITALS_AND_NUMBERS)...
            if t and re.match(r'^[A-Z][A-Z0-9_]+$', t) and t not in ('...',):
                # ...near the left of the network, if no label was found yet -> it is the label
                if model['label'] is None and g['rect'].x0 < 200:
                    # remember it and mark it used
                    model['label'] = t; gused.add(gi)
        # any text still left over is reported as a warning
        for gi, g in enumerate(groups):
            if gi not in gused and g['text'] not in ('', '...'):
                model['warnings'].append(f"Network {netno}: unplaced text '{g['text']}'")
        # tidy each block for the model
        for b in blocks:
            # its position (top-left corner)
            b['x'], b['y'] = round(b['rect'].x0, 1), round(b['rect'].y0, 1)
            # its size
            b['w'], b['h'] = round(b['rect'].width, 1), round(b['rect'].height, 1)
            # inputs and outputs sorted top to bottom
            b['inputs'].sort(key=lambda e: e['y']); b['outputs'].sort(key=lambda e: e['y'])
            # drop the working-only bits (rectangle and raw pin texts)
            for k in ('rect', 'pins'): b.pop(k)
            # add it to the network
            model['blocks'].append(b)
    # the finished network
    return model


def parse(pdf):
    """Read the whole PDF: every network with its blocks, wires and tags."""
    # open the PDF
    doc = fitz.open(pdf)
    # find everything on every page
    pages = [page_items(p, i) for i, p in enumerate(doc)]
    # the block's name and number
    header = {}
    # block name / number from page 1
    # the first page's text
    t0 = doc[0].get_text()
    # look for e.g. "WC_PGC_MAIN [FB61]"
    m = re.search(r'\n(\S+) \[(FB|FC)(\d+)\]', t0)
    # found -> remember name, kind (FB or FC) and number
    if m: header = {'name': m.group(1), 'kind': m.group(2), 'number': int(m.group(3))}
    # walk titles and frames in reading order
    # list every network title and every frame, with its page and height
    events = []
    for it in pages:
        for s in it['spans']:
            # a "Network 5: TITLE" line in big text
            m = re.match(r'^Network (\d+):\s*(.*)$', s['text'].strip())
            if m and s['size'] > 10:
                # remember it as a title
                events.append((it['pno'], s['bbox'].y0, 'title', (int(m.group(1)), m.group(2).strip(), s)))
        # every frame on the page
        for fr in it['frames']:
            # remember it
            events.append((it['pno'], fr.y0, 'frame', (it, fr)))
    # put titles and frames in reading order (page, then top to bottom)
    events.sort(key=lambda e: (e[0], e[1]))
    # the list of networks, and the one being built
    nets, cur = [], None
    # walk through them in order
    for pno, y, kind, data in events:
        # a title:
        if kind == 'title':
            # the same title again (TIA repeats it when a network carries onto a new page) - skip
            if cur and cur['number'] == data[0]:
                continue  # TIA repeats the title when a network carries onto a new page
            # a new network starts: finish the last one
            if cur: nets.append(cur)
            # start the new one
            cur = {'number': data[0], 'title': data[1], 'pno': pno, 'y': y, 'parts': []}
        # a frame belongs to the network whose title came before it
        elif cur is not None:
            # add it as a part of that network
            cur['parts'].append(data)
    # finish the last network
    if cur: nets.append(cur)
    # now read each network properly
    out = []
    for n in nets:
        # comment: normal-size text between title and first frame
        # comment: normal-size text between title and first frame
        # the network's comment text
        cmt = []
        # the page the title is on
        it0 = pages[n['pno']]
        # where the first frame starts (if it is on the same page)
        fy = n['parts'][0][1].y0 if n['parts'] and n['parts'][0][0]['pno'] == n['pno'] else 1e9
        # any normal-size text between the title and the frame is the comment
        for s in it0['spans']:
            if n['y'] + 8 < s['bbox'].y0 < fy - 1 and s['bbox'].x0 < 700 and s['size'] > 8:
                cmt.append(s['text'])
        # the frame is on the next page: the comment may continue at the top of that page
        if n['parts'] and n['parts'][0][0]['pno'] != n['pno']:
            it1 = n['parts'][0][0]; fy1 = n['parts'][0][1].y0
            # (skipping the "Totally Integrated Automation Portal" page footer)
            for s in it1['spans']:
                if 40 < s['bbox'].y0 < fy1 - 1 and s['size'] > 8 and 'Totally' not in s['text'] and 'Automation' not in s['text']:
                    cmt.append(s['text'])
        # a network with no frame at all (empty network):
        if not n['parts']:
            # store it with no blocks
            out.append({'number': n['number'], 'title': n['title'], 'comment': ' '.join(cmt), 'blocks': [],
                        'nets': [], 'terms': [], 'label': None, 'warnings': []})
            # skip to the next network
            continue
        # read the network's blocks, wires and tags
        out.append(parse_network(n['number'], n['title'], ' '.join(cmt).strip(), n['parts']))
    # the whole block: its name/number and all its networks
    return {'block': header, 'networks': out}



# =====================================================================================
#  THE BLOCK'S OWN PIN LIST (Input / Output / InOut table at the top of the printout)
# =====================================================================================
def interface(pdf):
    """Read the block's interface table from the first page(s) of the PDF.

    Returns a list of [section, name, type, comment], for example
        ['Input', 'iLocalTime', 'DTL', 'Local time from the PLC clock']
    Only the Input, Output and InOut sections are kept (not Static / Temp / Constant).

    How it works: every bit of text on the page has an x/y position.  Text that sits on the
    same line (same y) is grouped into one row, then the row is split into columns by x:
        x < 205        -> name           (section headings sit at x = 77.8, members at x = 89)
        205 <= x < 275 -> data type
        x >= 680       -> comment
    """
    # open the PDF
    doc = fitz.open(pdf)
    # the pins found, the section we're in, and whether we've reached the networks
    out, section, done = [], None, False
    # each page...
    for p in doc:
        # ...until we reach the first network
        if done:
            break
        # every text span on the page as (y, x, text)
        spans = []
        for b in p.get_text('dict')['blocks']:
            for l in b.get('lines', []):
                for s in l['spans']:
                    if s['text'].strip():
                        spans.append((s['bbox'][1], s['bbox'][0], s['text']))
        # group spans into rows (same y within 1.6 pt); stop at the first network
        rows = []
        for y, x, t in sorted(spans):
            if t.startswith('Network ') and x < 80:
                done = True
                break
            if rows and abs(rows[-1]['y'] - y) < 1.6:
                r = rows[-1]
            else:
                r = {'y': y, 'parts': []}
                rows.append(r)
            r['parts'].append((x, t))
        for r in rows:
            # the text in the name column
            name = [t for x, t in r['parts'] if x < 205]
            # no name in this row:
            if not name:
                # a row with only far-right text is the comment of the previous pin wrapping onto a new line
                if out and section and r['parts'] and min(x for x, t in r['parts']) >= 680:
                    out[-1][3] += ' ' + ' '.join(t for x, t in r['parts'])
                continue
            # where the name starts (left edge)
            x0 = min(x for x, t in r['parts'] if x < 205)
            # the name text
            nm = ' '.join(name).strip()
            if abs(x0 - 77.8) < 1.5:                       # a section heading (Input, Output, InOut, Static...)
                section = nm if nm in ('Input', 'Output', 'InOut') else None
                continue
            if section and abs(x0 - 89.0) < 2.0:           # a pin inside one of the three kept sections
                # split "name type" in case they came as one piece of text
                parts = nm.split(None, 1)
                # the text in the type column
                ty = ' '.join(t for x, t in r['parts'] if 205 <= x < 275)
                if not ty and len(parts) == 2:             # name and type came as one piece of text
                    nm, ty = parts
                # the text in the comment column
                cmt = ' '.join(t for x, t in r['parts'] if x >= 680)
                # store [section, name, type, comment]
                out.append([section, nm.split()[0], ty.strip(), cmt.strip()])
    # all the pins found
    return out


# (only runs if you start this file on its own - prints what it read, for testing)
if __name__ == '__main__':
    # read the PDF
    m = parse(sys.argv[1])
    # save the model as a text file
    json.dump(m, open(sys.argv[2], 'w'), indent=1)
    # print each network...
    for n in m['networks']:
        print(f"N{n['number']} {n['title']} | label={n['label']} | {n['comment'][:60]}")
        # ...each block with its pins...
        for b in n['blocks']:
            ins = ', '.join(f"{'!' if e.get('negated') else ''}{e['pin']}<{e['net'].split('_')[-1]}" for e in b['inputs'])
            outs = ', '.join(f"{e['pin']}>{e['net'].split('_')[-1]}" for e in b['outputs'])
            print(f"   [{b['type']}] op={b['operand']} val={b['value']} dt={b['dtype']} f={b['formula']} in({ins}) out({outs})")
        # ...and each tag end
        for t in n['terms']:
            print(f"   {t['side']:3} {t['net'].split('_')[-1]} {t['text']}" + (f" ={t['value']}" if t.get('value') else ''))
        for w in n['warnings']: print('   !!', w)


def parse_interface(pdf):
    """Top-level interface members -> section (Input, Output, InOut, Static, Temp, Constant)."""
    # open the PDF
    doc = fitz.open(pdf)
    # the section we're in, and name -> section
    sec, out = None, {}
    # each page
    for p in doc:
        # the lines of text with their position
        lines = []
        for b in p.get_text('dict')['blocks']:
            for l in b.get('lines', []):
                # the first piece of the line
                s = l['spans'][0]
                # (height, left edge, whole line of text)
                lines.append((s['bbox'][1], s['bbox'][0], ''.join(x['text'] for x in l['spans']).strip()))
        # top to bottom
        for y, x, t in sorted(lines):
            # reached the networks - the table is finished
            if t.startswith('Network '):
                return out
            # a section heading (they all start at x = 77.8)
            if abs(x - 77.8) < 1.5 and t in ('Input', 'Output', 'InOut', 'Static', 'Temp', 'Constant'):
                # we're now in this section
                sec = t
            # a member of the section (one step indented, x = 89)
            elif sec and abs(x - 89.0) < 1.5 and t:
                # first word = the name -> remember its section
                out[t.split()[0]] = sec
    return out


def parse_types(pdf):
    """Full member path -> data type from the interface table (IO list).
    e.g. 'tPGCData.Status.Ready' -> 'Array[1..9] of Bool', 'tPGCData.Status.Ready[1]' -> 'Bool'."""
    # open the PDF
    doc = fitz.open(pdf)
    # each entry: [indent (x), name, type, comment]
    entries = []  # [indent_x, name, type]
    # set to True when we reach the networks
    done = False
    # set to True once the first section heading is seen
    started = [False]
    # each page...
    for p in doc:
        # ...until the networks start
        if done: break
        # all text pieces with position
        lines = defaultdict_list()
        for b in p.get_text('dict')['blocks']:
            for l in b.get('lines', []):
                for s in l['spans']:
                    t = s['text']
                    # skip blank text
                    if not t.strip(): continue
                    # (height, left edge, text)
                    lines.append((s['bbox'][1], s['bbox'][0], t))
        # group the pieces into rows
        rows = []
        # top to bottom
        for y, x, t in sorted(lines.items):
            # reached the networks: stop
            if t.startswith('Network ') and x < 80:
                done = True; break
            # same height as the last row -> same row
            if rows and abs(rows[-1]['y'] - y) < 1.6:
                r = rows[-1]
            # new row: name, its indent, type, comment
            else:
                r = {'y': y, 'name': None, 'nx': None, 'type': None, 'cmt': ''}; rows.append(r)
            # far right -> comment
            if x >= 680:
                r['cmt'] += t
            # name column (first piece only)
            elif x < 205 and r['name'] is None:
                # maybe "name type" came as one piece
                parts = t.strip().split(None, 1)
                # it did (the second word looks like a data type)
                if len(parts) == 2 and x > 85 and re.match(r'^(Bool|U?S?D?L?Int|Real|LReal|Word|DWord|Byte|Time|DTL|Struct|Variant|Array|"|TON|TOF|TP)', parts[1]):
                    # split it
                    r['name'] = parts[0]; r['nx'] = x       # name and data type printed as one run of text
                    if r['type'] is None: r['type'] = parts[1]
                # a normal name
                else:
                    r['name'] = t; r['nx'] = x
            # type column
            elif 205 <= x < 275 and r['type'] is None:
                r['type'] = t
        # now turn the rows into entries
        for r in rows:
            nm, ty = r['name'], r['type']
            # a section heading -> from now on we're inside the table
            if nm and r['nx'] is not None and abs(r['nx'] - 77.8) < 1.5 and nm.strip() in ('Input', 'Output', 'InOut', 'Static', 'Temp', 'Constant'):
                started[0] = True
            # skip rows before the table, and rows at odd indents (page furniture)
            if not started[0] or (r['nx'] is not None and not (abs(r['nx'] - 77.8) < 1.5 or 85 < r['nx'] < 150)):
                continue
            # headings and page-footer text: start a new section
            if nm in ('Name', 'Totally Integrated', 'Automation Portal') or (nm and nm.strip() in ('Input', 'Output', 'InOut', 'Static', 'Temp', 'Constant') and r['nx'] < 80):
                if nm and r['nx'] and r['nx'] < 80: entries.append([None, nm.strip(), None, ''])
                continue
            # a normal row with name and type
            if nm and ty:
                # store it
                entries.append([r['nx'], nm, ty, r['cmt']])
            # a name with no type, indented like the last one -> the rest of a wrapped name
            elif nm and not ty and entries and entries[-1][0] is not None and r['nx'] >= entries[-1][0] - 0.5:
                entries[-1][1] = entries[-1][1].rstrip('‐-') + nm   # wrapped name
            # only a comment -> the rest of a wrapped comment
            elif not nm and not ty and r['cmt'] and entries and len(entries[-1]) > 3:
                entries[-1][3] += r['cmt']
            # only a type -> the rest of a wrapped type
            elif ty and not nm and entries and entries[-1][2] is not None:
                sep = '' if entries[-1][2].endswith(('‐', '_', '[', '.')) else ' '
                entries[-1][2] = entries[-1][2].rstrip('‐') + sep + ty  # wrapped type
    # the different indents = levels of nesting (a member inside a structure is indented more)
    levels = sorted({round(e[0], 0) for e in entries if e[0] is not None and 85 < e[0] < 150})
    # full path -> type, and the names of the structures we are inside
    out, stack = {}, []
    # each entry
    for x, nm, ty, cmt in entries:
        # a section heading: back to the top level
        if x is None:
            stack = []; continue
        # "Variant" pins say their real type in the comment, e.g. "(Bool)"
        if ty and ty.strip().lower() == 'variant':   # e.g. 'External duty change request (Bool)'
            m = re.search(r'\((Bool|DInt|Dint|Int|Real|Word|UDInt|Time)\)', cmt or '')
            if m: ty = {'dint': 'DInt', 'udint': 'UDInt'}.get(m.group(1).lower(), m.group(1))
        # how deep this member is
        lvl = levels.index(round(x, 0))
        nm = nm.strip()
        # the path of structure names down to this member
        stack = stack[:lvl] + [nm]
        # e.g. tPGCData.Status.Ready
        path = '.'.join(stack)
        # store its type (tidied)
        out[path] = re.sub(r'\s+', ' ', ty.replace('‐', '')).strip()
    # path -> type for every member
    return out


class defaultdict_list:
    """A tiny list wrapper."""
    # Set things up.
    def __init__(self): self.items = []
    # Add an item.
    def append(self, x): self.items.append(x)


def type_of(tag, types):
    """Data type of a tag as used in the logic: handles array indexing and constants."""
    # remove # and spaces
    t = tag.replace('#', '').replace(' ', '')
    # found directly -> done
    if t in types: return types[t]
    # a single bit of a word (e.g. tStatus.%X3) is Bool
    if re.search(r'\.%X\d+$', t): return 'Bool'        # bit of a word
    # a byte of a word
    if re.search(r'\.%B\d+$', t): return 'Byte'
    # a word
    if re.search(r'\.%W\d+$', t): return 'Word'
    # TRUE / FALSE are Bool
    if re.match(r'^(TRUE|FALSE)$', t, re.I): return 'Bool'
    # a plain number
    if re.match(r'^-?[0-9.]+$', t): return 'Int'
    # strip indexes one by one from the right: a.b[i].c -> try a.b[1].c, then element type of a.b
    # strip indexes one by one from the right: a.b[i].c -> try a.b[1].c, then element type of a.b
    # does it have [an index]?
    m = re.match(r'^(.*)\[[^\]]*\](.*)$', t)
    # the part before the index and after it
    if m:
        # any known member that matches with a different index, e.g. Ready[1] for Ready[tUnit]
        base, rest = m.group(1), m.group(2)
        # found one -> its type
        cand = [k for k in types if k.startswith(base + '[') and k.endswith(rest) and re.match(re.escape(base) + r'\[[^\]]*\]' + re.escape(rest) + '$', k)]
        if cand:
            # a plain array element: "Array[1..9] of Bool" -> Bool
            return types[cand[0]]
        if not rest and base in types:
            mm = re.search(r'\bof\s+(.+)$', types[base])
            if mm: return mm.group(1).strip()
        # otherwise work out the base's type the same way, then take the element type
        bt = type_of(base, types)
        if bt and rest == '':
            mm = re.search(r'\bof\s+(.+)$', bt)
            if mm: return mm.group(1).strip()
    # unknown
    return None
