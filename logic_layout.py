"""logic_layout.py - lays out and draws one network.

    tree_rows       decides the row of every block: inputs stacked top-down, each block lined up
                    with what feeds it so wires run straight, AND/OR outputs in the middle of
                    their inputs
    layout_network  everything else for one network: columns, tags, the wires (as cell borders,
                    with branch dots and crossing gaps), then the shapes for every block
"""
# "re" finds patterns in text
import re
# defaultdict = a dictionary that starts every new entry empty
from collections import defaultdict
# type_of = the data type of a tag (Bool, Int...)
from understandpdf import type_of
# column numbers, row height and pixel positions
from logic_grid import OUT_S, OUT_T, ROW_PX, WIRE_FIRST, xpos, ypos
# is_fb_call = is it a sub-module call; tag_col = which column a tag goes in
from logic_simplify import is_fb_call, tag_col
# block types, sizes and the Debug-sheet note
from logic_blocks import CMP_TXT, FB_COL, FB_COLS, GATES, KNOWN_BOXES, item_cols, item_kind, item_rect, note
# draws a call box with cell borders
from logic_fb import draw_fb_cells


def tree_rows(n, S, blocks, nets, base, lev, row_of):
    """Rows the way the hand-drawn tabs do it: every block's inputs are stacked top to bottom (TIA
    order); a block that feeds it is laid out in place of that input, so its line runs straight in;
    tag inputs take their own row (above a feeding block when TIA has them above), and the gate is
    stretched to reach them.  AND/OR/compare outputs come out at the middle of their inputs; boxes keep
    their labelled pin order.  Shared tags (ALWAYS_ON...) are drawn once and branched.  Sibling groups
    and separate outputs are one blank row apart."""
    # nothing to place
    if not blocks and not nets:
        return
    # all the pins of a block (inputs then outputs)
    def pins(b): return b['inputs'] + b['outputs']
    # for each input pin: what drives it (a tag, or another block's output)
    drv = {}                                  # id(input pin) -> net src
    # for each block: the blocks it feeds
    cons = defaultdict(list)                  # block id -> consumers
    # for each output pin: the output tags it writes to
    outterms = defaultdict(list)              # id(output pin) -> output tags
    # go through every wire
    for ne in nets.values():
        # skip unused wires and wires with nothing driving them
        if ne.get('dead') or not ne['src']: continue
        # everything the wire feeds
        for s in ne['sinks']:
            # a block pin:
            if s[0] == 'pin':
                # remember what drives that pin
                drv[id(s[2])] = ne['src']
                # if a block drives it, remember that this block feeds the other one
                if ne['src'][0] == 'pin': cons[ne['src'][1]['id']].append(s[1])
            # an output tag:
            elif ne['src'][0] == 'pin':
                # remember which block output writes it
                outterms[id(ne['src'][2])].append(s[1])
    # blocks placed so far, and rows already used by output tags on the right
    placed, right = set(), set()
    def levels(b):
        """The pin heights of a block, grouped into rows."""
        # pin heights in order, and the groups of heights
        ys = sorted(p['y'] for p in pins(b)); lv = []
        # each height...
        for y in ys:
            # ...more than 3 points below the last group -> a new row
            if not lv or y - lv[-1][-1] > 3.0: lv.append([y])
            # ...otherwise it is in the same row as the last group
            else: lv[-1].append(y)
        return lv
    def rank(b, p):
        """Which row (0, 1, 2...) of its block a pin is on."""
        lv = levels(b)
        # find the group (row) the pin's height falls in
        return next(i for i, l in enumerate(lv) if l[0] - 0.1 <= p['y'] <= l[-1] + 0.1)
    def feed(p, r, stack, last):
        """Row for input pin p, starting at row r. Returns (pin row, next free row)."""
        # what drives this pin
        src = drv.get(id(p))
        # another block that hasn't been placed yet (and isn't already being placed - avoids loops):
        if src and src[0] == 'pin' and src[1]['id'] not in placed and src[1]['id'] not in stack:
            # place that block first, starting at this row
            bottom = place(src[1], r, stack)
            # this pin goes on the row of that block's output (so the wire runs straight)
            pr = src[2]['_row']
            # remember how deep that went
            sub_bottom[0] = max(sub_bottom[0], bottom)
            # the next input starts 3 rows below everything just placed
            return pr, max(bottom, pr) + 3
        # a tag that hasn't got a row yet:
        if src and src[0] == 'term' and src[1].get('_prow') is None:
            # put the tag on this row
            src[1]['_prow'] = r
        # remember how deep this went
        sub_bottom[0] = max(sub_bottom[0], r)
        # the pin is on this row; the next input starts 2 rows down
        return r, r + 2
    # (a list with one number, so the inner functions can change it)
    sub_bottom = [0]           # deepest row used by everything placed so far in the current group
    def place(b, r, stack):
        """Place a block and, first, everything feeding it, so wires come in straight."""
        # the blocks being placed right now (to avoid going round in circles)
        stack = stack | {b['id']}
        # remember how deep this went
        sub_bottom[0] = max(sub_bottom[0], r)
        # mark this block placed
        placed.add(b['id'])
        # what kind of block it is
        k = item_kind(b)
        # a sub-module call box:
        if k == 'fb':
            # call box: title row, then inputs top-down (stretched where a gate feeds one) and the
            # outputs listed from the top, one row apart
            # the pins start 2 rows below the box's title
            cur = r + 2
            # inputs top to bottom
            for p in sorted(b['inputs'], key=lambda p: p['y']):
                # place whatever feeds the input
                pr, nxt = feed(p, cur, stack, True)
                # remember its row; the next input goes below
                p['_row'] = pr; cur = nxt
            # outputs listed from the top, one row apart
            for j, q in enumerate(sorted(b['outputs'], key=lambda p: p['y'])):
                q['_row'] = r + 2 + 2 * j
            # the box's lowest row
            bottom = max([p['_row'] for p in pins(b)] + [r + 2])
        # a box (MOVE, ADD...):
        elif k == 'box':
            # labelled pins: keep their order (TIA levels), stretch where a feeding block needs room
            # group the pins by which TIA row they're on
            groups = defaultdict(lambda: ([], []))
            # inputs by row
            for p in b['inputs']: groups[rank(b, p)][0].append(p)
            # outputs by row
            for q in b['outputs']: groups[rank(b, q)][1].append(q)
            # start row
            cur = r + (2 if k == 'fb' else 0)        # call box: its title row comes first
            # the lowest row so far
            bottom = cur
            # each row of the box in turn
            for gi in sorted(groups):
                # that row's inputs and outputs
                ins, outs = groups[gi]
                # the sheet row this group ends up on
                row = None
                # place each input (and whatever feeds it)
                for p in sorted(ins, key=lambda p: p['y']):
                    pr, nxt = feed(p, cur, stack, True)
                    # remember its row
                    p['_row'] = pr
                    # the first input sets the group's row
                    if row is None: row = pr
                    # track the lowest row and where the next input goes
                    bottom = max(bottom, nxt - 2); cur = nxt
                # a row with only outputs:
                if row is None:
                    # it takes the next free row
                    row = cur; cur += 2
                # outputs go on their group's row
                for q in outs: q['_row'] = row
                bottom = max(bottom, row)
        # anything else (gates, comparators, timers, edges, coils...):
        else:
            # start row, rows of the inputs, and "was the last input a plain tag"
            cur, rows, last = r, [], True
            # each input, top to bottom
            for p in sorted(b['inputs'], key=lambda p: p['y']):
                # place it (and whatever feeds it)
                pr, nxt = feed(p, cur, stack, last)
                # was it a plain tag (only took 2 rows)?
                last = nxt - pr <= 2
                # remember its row; the next input goes below
                p['_row'] = pr; rows.append(pr); cur = nxt
            # no inputs at all -> use the start row
            if not rows: rows = [r]
            # AND/OR and comparators: output in the middle of their inputs; others: on the first input's row
            mid = (min(rows) + max(rows) + 1) // 2 if k in ('gate', 'cmp') else rows[0]
            # put every output there
            for q in b['outputs']: q['_row'] = mid
            # the lowest input row
            bottom = max(rows)
        # the lowest row used by anything placed
        bottom = max(bottom, sub_bottom[0])
        # output tags: on the output's own row; more tags on the same output go below it
        # output tags: on the output's own row; more tags on the same output go below it
        # each output
        for q in b['outputs']:
            # its row
            rr = q['_row']
            # each tag it writes
            for i, t in enumerate(outterms.get(id(q), [])):
                # already placed - skip
                if t.get('_prow') is not None: continue
                # a second (third...) tag on the same output:
                if i:
                    # goes 2 rows further down
                    rr += 2
                    # ...and further still if that row is already used on the right
                    while {rr - 1, rr, rr + 1} & right: rr += 2
                # give the tag its row and mark it used
                t['_prow'] = rr; right.add(rr)
                # track the lowest row
                bottom = max(bottom, rr)
        # how deep this block (with everything feeding it) went
        return bottom
    # "roots" = blocks that feed nothing else (the end of each chain)
    roots = [b for b in blocks if pins(b) and not cons[b['id']]]
    # sort them top to bottom as TIA had them
    roots.sort(key=lambda b: (min(p['y'] for p in pins(b)), b['x']))
    # start at the network's first row
    cur = base
    # place each root (and, through it, everything feeding it)
    for b in roots:
        # already placed as part of another chain
        if b['id'] in placed: continue
        # the next chain starts 3 rows below
        cur = place(b, cur, set()) + 3
    # anything not placed yet (e.g. logic that loops back on itself)
    for b in sorted(blocks, key=lambda b: min([p['y'] for p in pins(b)] or [0])):   # anything left (loops)
        if b['id'] not in placed and pins(b):
            cur = place(b, cur, set()) + 3
    # tags wired straight through to tags: one row each, the output tags under one another
    # tags wired straight through to tags: one row each, the output tags under one another
    for ne in sorted(nets.values(), key=lambda ne: ne['src'][1]['y'] if ne['src'] and ne['src'][0] == 'term' else 0):
        # skip unused wires and wires not starting at a tag
        if ne.get('dead') or not ne['src'] or ne['src'][0] != 'term': continue
        # output tags on this wire that have no row yet
        tsinks = [s[1] for s in ne['sinks'] if s[0] == 'term' and s[1].get('_prow') is None]
        # none - next wire
        if not tsinks: continue
        # the input tag's row
        r = ne['src'][1].get('_prow')
        # no row yet:
        if r is None:
            # put it on the next free row
            r = cur; ne['src'][1]['_prow'] = r
        # each output tag
        for i, t in enumerate(tsinks):
            # one under another, 2 rows apart
            rr = r + 2 * i
            # skip rows already used on the right
            while {rr - 1, rr, rr + 1} & right: rr += 2
            # give the tag its row and mark it used
            t['_prow'] = rr; right.add(rr)
            # the next free row
            cur = max(cur, rr + 3)



def layout_network(S, n, iface, row0, pieces, types):
    """Draw one network starting at row0. Returns next free row."""
    # the wires of this network
    nets = n['_nets']
    # remember the network's first row
    S.net_row[n['number']] = row0
    # the title goes in column B on the first row
    S.text[(row0, 2)] = (n['_title'], 'title')
    # a network with a jump label:
    if n['label']:
        # a box wide enough for the label text
        w = max(50, 6 * len(n['label']) + 10)
        # drawn next to the title
        S.dr.textbox(xpos(6, 2), ypos(row0, 1), w, 12, n['label'], border=True, name='Label')
    # the blocks of this network
    blocks = n['blocks']
    # one ALWAYS_ON per network: every other ALWAYS_ON input is a branch of the first
    # one ALWAYS_ON per network: every other ALWAYS_ON input is a branch of the first
    # the wires that start at an ALWAYS_ON / ALWAYS_TRUE tag
    aon = [nid for nid, ne in nets.items() if not ne.get('dead') and ne['src'] and ne['src'][0] == 'term'
           and (ne['src'][1].get('text') or '').strip('#"').upper() in ('ALWAYS_ON', 'ALWAYS_TRUE')]
    # more than one:
    if len(aon) > 1:
        # keep the one highest up in TIA
        keep = min(aon, key=lambda k: nets[k]['src'][1]['y'])
        # move the others onto it
        for nid in aon:
            if nid == keep: continue
            # everything the other one fed...
            for s in nets[nid]['sinks']:
                # ...is now fed by the kept one
                if s[0] == 'pin': s[2]['net'] = keep
                else: s[1]['net'] = keep
                nets[keep]['sinks'].append(s)
            # the other one is no longer needed
            nets[nid]['sinks'] = []; nets[nid]['dead'] = True
    # sub-module calls: show every pin even if nothing is wired to it
    for b in blocks:
        if is_fb_call(b):
            # each input pin of the call
            for p in list(b['inputs']):
                # its wire
                ne = nets.get(p['net'])
                # what drives it
                src = ne['src'] if ne else None
                # nothing (or "...") drives it:
                if not src or (src[0] == 'term' and (src[1].get('text') in (None, '', '...'))):
                    # detach the pin from that wire
                    if ne: ne['sinks'] = [s for s in ne['sinks'] if not (s[0] == 'pin' and s[2] is p)]
                    # EN with nothing on it is simply left out
                    if p['pin'] == 'EN': b['inputs'].remove(p)
                    # any other pin: shown on the box, nothing wired
                    else: p['net'] = None          # pin shown on the box, nothing wired
            # each output pin of the call
            for p in list(b['outputs']):
                # its wire
                ne = nets.get(p['net'])
                # what it really feeds (ignoring TRUE/FALSE)
                live = [s for s in (ne['sinks'] if ne else []) if s[0] == 'pin' or (s[1].get('text') and not re.match(r'^(true|false)$', s[1]['text']))]
                # nothing:
                if not live:
                    # the wire isn't needed
                    if ne: ne['dead'] = True
                    # ENO with nothing on it is left out
                    if p['pin'] == 'ENO': b['outputs'].remove(p)
                    # any other pin: shown on the box, nothing wired
                    else: p['net'] = None          # pin shown on the box, nothing wired
                # it feeds something:
                else:
                    # keep only the real destinations
                    ne['sinks'] = live
    # blocks we have no drawing for yet
    for b in blocks:
        k = item_kind(b)
        # a box type that isn't in the list:
        if k == 'box' and b['type'] not in KNOWN_BOXES:
            # note it - it is drawn as a plain box with its TIA pin names
            note(S, n, 'WARN', 'New block needed', f"'{b['type']}' has no BANK entry - drawn as a generic box with its TIA pins")
    # ---- rows from PDF y levels (2 sheet rows per level, so items never sit on adjacent rows)
    # ---- rows from PDF y levels (2 sheet rows per level, so items never sit on adjacent rows)
    # every pin and tag height in the PDF
    ys = []
    for nid, ne in nets.items():
        # what drives the wire
        if ne['src']:
            # its height
            ys.append(ne['src'][2]['y'] if ne['src'][0] == 'pin' else ne['src'][1]['y'])
        # what the wire feeds
        for s in ne['sinks']:
            # their heights
            ys.append(s[2]['y'] if s[0] == 'pin' else s[1]['y'])
    # and every block pin
    for b in blocks:
        for p in b['inputs'] + b['outputs']: ys.append(p['y'])
    # group heights into levels (rows), like levels() above
    levels = []
    for y in sorted(ys):
        if not levels or y - levels[-1][-1] > 3.0: levels.append([y])
        else: levels[-1].append(y)
    # room under a network label
    base = row0 + (3 if n['label'] else 2)     # room under a network label
    def lev(y):
        """Which TIA row level a y position belongs to."""
        for i, lv in enumerate(levels):
            # the level this height is in
            if lv[0] - 0.1 <= y <= lv[-1] + 0.1: return i
        # not found -> the first level
        return 0
    # boxes stacked straight under each other in TIA would touch: add room above the lower one
    # boxes stacked straight under each other in TIA would touch: add room above the lower one
    # extra rows to add above each level
    extra = [0] * (len(levels) + 1)
    # for every 2-column box: its first and last level
    spans = [(lev(min(p['y'] for p in b['inputs'] + b['outputs'])), lev(max(p['y'] for p in b['inputs'] + b['outputs'])), b)
             for b in blocks if item_cols(b) == 2 and b['inputs'] + b['outputs']]
    # compare every pair of boxes
    for t0, t1, b in spans:
        for u0, u1, a in spans:
            # box a ends right above box b, in the same place across -> give b 2 extra rows
            if a is not b and u1 in (t0 - 1, t0) and u0 < t0 and abs(a['x'] - b['x']) < 40:
                extra[t0] = 2
    # add the extra rows up level by level
    acc, offs = 0, []
    for i in range(len(levels)):
        acc += extra[i]; offs.append(acc)
    def row_of(y):
        """The sheet row for a TIA y position."""
        # its level
        i = lev(y)
        # 2 sheet rows per level, plus any extra rows
        return base + 2 * i + (offs[i] if offs else 0)
    def prow(p):
        """The sheet row of a pin (its own if it has been placed, otherwise from its y)."""
        # its placed row, or worked out from its height
        return p.get('_row') or row_of(p['y'])
    # ---- block columns: cluster PDF x, give each level its width (+ a NOT column when needed) and a routing gap
    # ---- block columns: cluster PDF x, give each level its width (+ a NOT column when needed) and a routing gap
    # the distinct x positions of the blocks in TIA (left to right)
    xs = []
    for b in sorted(blocks, key=lambda b: b['x']):
        # more than 8 points from the last one -> a new column
        if not xs or b['x'] - xs[-1] > 8: xs.append(b['x'])
    # block -> which of those columns (levels) it is in
    lev_of = {}
    for b in blocks:
        # the closest column to the block's x
        lev_of[b['id']] = min(range(len(xs)), key=lambda i: abs(xs[i] - b['x'])) if xs else 0
    # a block must sit to the right of every block that feeds it (TIA sometimes starts a
    # a block must sit to the right of every block that feeds it (TIA sometimes starts a
    # second branch back at the left edge): push it one level past its source
    # second branch back at the left edge): push it one level past its source
    # repeat until nothing moves
    for _ in range(len(blocks) + 1):
        moved = False
        # each wire driven by a block
        for ne in nets.values():
            if not ne['src'] or ne['src'][0] != 'pin' or ne['src'][1]['id'] not in lev_of: continue
            # the block driving it
            a = ne['src'][1]
            # each block it feeds...
            for s in ne['sinks']:
                # ...that isn't to the right of the driver -> move it one level right of the driver
                if s[0] == 'pin' and s[1]['id'] in lev_of and lev_of[s[1]['id']] <= lev_of[a['id']]:
                    lev_of[s[1]['id']] = lev_of[a['id']] + 1; moved = True
        # nothing moved - done
        if not moved: break
    # the levels actually used
    used = sorted(set(lev_of.values()))
    # renumber them 0, 1, 2...
    remap = {v: i for i, v in enumerate(used)}
    lev_of = {k: remap[v] for k, v in lev_of.items()}
    # how many levels
    L = max(1, len(used))
    # blocks go in columns E (5) to P (16), so the last one ends in Q
    FIRST, LAST = 5, 16          # blocks straddle the boundary after their slot, so the last one ends in Q
    # how many columns that is
    avail = LAST - FIRST + 1
    def widths(lev_of, L):
        """How many columns each level needs, and the gap in front of it."""
        # each level is 1 column wide unless a block needs more; "pre" = room for a NOT in front
        width = [1] * L; pre = [0] * L
        # each block
        for b in blocks:
            # its level
            li = lev_of[b['id']]
            # the widest block in the level sets its width
            width[li] = max(width[li], item_cols(b))
            # a negated input: NOT, then a free column, then the gate
            if any(p.get('negated') for p in b['inputs']): pre[li] = 2    # NOT, then a free column, then the gate
        # widths and NOT room per level
        return width, pre
    # work them out
    width, pre = widths(lev_of, L)
    # too wide with a free column after each NOT?
    if sum(width) + sum(pre) + (L - 1) > avail:
        # tight: NOT straight in front of its gate
        pre = [min(p, 1) for p in pre]          # tight: NOT straight in front of its gate
    # still too wide with 2-column gaps between levels?
    if sum(width) + sum(pre) + 2 * (L - 1) > avail:
        # TIA's own x positions do not fit: lay the blocks out by signal flow instead
        # TIA's own x positions do not fit: lay the blocks out by signal flow instead
        # (each block one level after the latest block feeding it)
        # (each block one level after the latest block feeding it)
        # block -> the blocks that feed it
        feeders = defaultdict(set)
        for ne in nets.values():
            if ne['src'] and ne['src'][0] == 'pin' and ne['src'][1]['id'] in lev_of:
                for s in ne['sinks']:
                    if s[0] == 'pin' and s[1]['id'] in lev_of and s[1] is not ne['src'][1]:
                        feeders[s[1]['id']].add(ne['src'][1]['id'])
        # block -> its level by signal flow
        topo = {}
        def depth(i, seen=()):
            """How far along the signal path a block is (for blocks TIA gave no position)."""
            # already worked out
            if i in topo: return topo[i]
            # a loop - stop here
            if i in seen: return 0
            # one level after the deepest block feeding it
            topo[i] = 1 + max([depth(f, seen + (i,)) for f in feeders[i]], default=-1)
            return topo[i]
        # work it out for every block
        for b in blocks: depth(b['id'])
        # how many levels that gives
        L2 = max(topo.values()) + 1 if topo else 1
        # widths for that arrangement
        w2, p2 = widths(topo, L2)
        # narrower than TIA's arrangement -> use it
        if sum(w2) + sum(p2) + 2 * (L2 - 1) < sum(width) + sum(pre) + 2 * (L - 1):
            lev_of, L, width, pre = topo, L2, w2, p2
            # note it on the Debug sheet
            note(S, n, 'INFO', 'Layout', 'too wide to follow the TIA block positions - blocks arranged by signal flow instead')
    # total columns needed for a given gap between levels
    need = lambda gap: sum(width) + sum(pre) + gap * (L - 1)
    # start with 3 columns between levels
    gap = 3
    # shrink the gap (down to 1) until it fits
    while gap > 1 and need(gap) > avail - 1: gap -= 1
    # still doesn't fit:
    if need(gap) > avail:
        # gap of 1
        gap = 1
        # note it - the network will look squeezed
        note(S, n, 'WARN', 'Layout', f'{L} block columns do not fit the sheet width - squeezed, check spacing')
    # spread the levels evenly over E..Q: spare columns split between the left margin, the gaps
    # spread the levels evenly over E..Q: spare columns split between the left margin, the gaps
    # between levels and the right margin
    # between levels and the right margin
    # if a gap of 1 fits, start from 1 and share out the spare room evenly
    gap = 1 if need(1) <= avail else gap
    # the gap in front of each level
    gaps = [gap] * L
    # spare columns
    spare = max(0, avail - need(gap))
    # how many each gap (and the margins) gets
    each = spare // (L + 1)
    # add them to the gaps between levels
    for i in range(1, L): gaps[i] += each
    # any left over...
    rest = spare - each * (L + 1)
    # ...goes one at a time to the gaps, left to right
    for i in range(1, L):
        if rest <= 0: break
        gaps[i] += 1; rest -= 1
    # the first level starts after the left margin
    start = FIRST + each
    # the column of each level, and of its NOT (if any)
    col_of_level, not_col = [], []
    c = start
    # work across from left to right
    for i in range(L):
        # add the gap (not before the first level)
        if i: c += gaps[i]
        # the NOT's column, if this level has one
        not_col.append(c if pre[i] else None)
        # skip past the NOT room
        c += pre[i]
        # the level starts here
        col_of_level.append(c)
        # skip past the level
        c += width[i]
    # give every block its column
    for b in blocks:
        # its level
        li = lev_of[b['id']]
        # its column (never past the last column)
        b['_slot'] = min(col_of_level[li], LAST)
        # keep the NOT left of the block
        if not_col[li] and not_col[li] >= b['_slot']: not_col[li] = b['_slot'] - 1
        # remember the NOT's column
        b['_not_col'] = not_col[li]
        # remember how many columns it takes
        b['_cols'] = item_cols(b)
    # a sub-module call is fixed on G..L: logic feeding it fits in E..F, logic after it in M..Q
    # a sub-module call is fixed on G..L: logic feeding it fits in E..F, logic after it in M..Q
    # the call boxes in this network
    fbb = [b for b in blocks if item_kind(b) == 'fb']
    # there is one:
    if fbb:
        # its level
        fl = lev_of[fbb[0]['id']]
        # always in column G
        for b in fbb: b['_slot'] = FB_COL
        # the levels before it (nearest first)
        before = sorted({lev_of[b['id']] for b in blocks if lev_of[b['id']] < fl}, reverse=True)
        # the levels after it
        after = sorted({lev_of[b['id']] for b in blocks if lev_of[b['id']] > fl})
        # level -> (column, NOT column)
        pos = {}
        # do any of the levels before it have NOTs?
        anypre = any(pre[li] for li in before)
        # everything feeding the call shares the E|F boundary
        for li in before:                     # everything feeding the call shares the E|F boundary
            pos[li] = (FB_COL - 2, FB_COL - 3 if anypre else None)
        # logic in front of the call that feeds other logic in front of it (doesn't fit well)
        chained = any(ne['src'] and ne['src'][0] == 'pin' and lev_of.get(ne['src'][1]['id'], fl) < fl and
                      any(s[0] == 'pin' and lev_of.get(s[1]['id'], fl) < fl for s in ne['sinks']) for ne in nets.values())
        # note it
        if chained:
            note(S, n, 'WARN', 'Layout', 'chained logic in front of the sub-module call - squeezed into E..F, check it')
        # the first free column after the box (M)
        c = FB_COL + FB_COLS
        # how many columns the levels after it need
        span = sum(width[li] + pre[li] for li in after) + max(0, len(after) - 1)
        # spread the spare room evenly
        extra = max(0, (LAST - c + 1) - span) // (len(after) + 1) if after else 0
        c += extra
        # each level after the box, left to right
        for li in after:
            # its NOT column (if any)
            nc = c if pre[li] else None
            # skip the NOT room, place the level, move on
            c += pre[li]; pos[li] = (c, nc); c += width[li] + 1 + extra
        # apply the new columns to the blocks
        for b in blocks:
            li = lev_of[b['id']]
            if li in pos:
                # (kept between the first and last column)
                b['_slot'], b['_not_col'] = max(FIRST - 1, min(pos[li][0], LAST)), pos[li][1]
    # coils fed by the same signal line up in one column (the right-most of them)
    # coils fed by the same signal line up in one column (the right-most of them)
    # input wire -> the coils on it
    by_in = defaultdict(list)
    for b in blocks:
        if b.get('coil') and b['inputs']: by_in[b['inputs'][0]['net']].append(b)
    # each group of coils on one wire
    for grp in by_in.values():
        # more than one:
        if len(grp) > 1:
            # the right-most column
            c = max(b['_slot'] for b in grp)
            # move them all there
            for b in grp: b['_slot'] = c
    # ---- terminal columns
    # ---- terminal columns
    # every wire
    for nid, ne in nets.items():
        # a tag driving it: which column (B, C or a constant)
        if ne['src'] and ne['src'][0] == 'term':
            ne['src'][1]['_col'] = tag_col(ne['src'][1]['text'] or '', 'in', iface)
        # every output tag it writes:
        for s in ne['sinks']:
            if s[0] == 'term':
                # which column (S or T)
                s[1]['_col'] = tag_col(s[1]['text'] or '', 'out', iface)

    # ---- vertical placement: blocks are placed in signal order; each lines up with what drives it
    # ---- vertical placement: blocks are placed in signal order; each lines up with what drives it
    # (straight lines) and moves down only as far as needed to stay clear of every block, every
    # (straight lines) and moves down only as far as needed to stay clear of every block, every
    # reserved line and every tag already on the left/right edge
    # reserved line and every tag already on the left/right edge
    tree_rows(n, S, blocks, nets, base, lev, row_of)
    # ---- output tag rows first (so latches can sit on their own output row)
    # ---- output tag rows first (so latches can sit on their own output row)
    # wires in order of their highest output tag
    for nid, ne in sorted(nets.items(), key=lambda kv: min([s[1]['y'] for s in kv[1]['sinks'] if s[0] == 'term'] or [0])):
        # rows used on this wire
        taken = set()
        # each output tag
        for s in ne['sinks']:
            if s[0] != 'term': continue
            # the tag, its column, and its row (placed or from its height)
            t = s[1]; oc = t['_col']; r = t.get('_prow') or row_of(t['y'])
            # one block output -> one tag: keep the line straight
            if ne['src'] and ne['src'][0] == 'pin' and len(ne['sinks']) == 1 and not ne['src'][1].get('coil'):
                r = prow(ne['src'][2])          # one block output -> one tag: keep the line straight
            # move down 2 rows while that cell (or the other output column, or a cell next to it) is taken
            while (r, oc) in S.text or (r, OUT_S if oc == OUT_T else OUT_T) in S.text or r in taken \
                    or (r - 1, oc) in S.text or (r + 1, oc) in S.text:
                r += 2
            # write the tag name in the cell and remember its row
            S.text[(r, oc)] = (t['text'], 'out'); t['_row'] = r; taken.add(r)
    # S / R coils: put the coil on its tag's row
    for b in blocks:
        if b.get('coil'):
            # the coil's own output wire
            q = nets.get(b['id'] + '_q')
            # the row of its tag
            rows_q = [s[1]['_row'] for s in (q or {}).get('sinks', []) if s[0] == 'term' and s[1].get('_row')]
            if rows_q:
                # the coil's pins go on that row
                for p in b['inputs'] + b['outputs']: p['_row'] = rows_q[0]
    # ---- block geometry (px) for routing checks
    # ---- block geometry (px) for routing checks
    def block_rect(b):
        """The rectangle (in cells) a block covers, used to keep wires off it."""
        # call box: its full box
        if item_kind(b) == 'fb':
            return item_rect(b, prow)
        # the rows of its pins
        rr = [prow(p) for p in b['inputs'] + b['outputs']] or [base]
        # its column
        s = b['_slot']
        # wide blocks: 34 px before to 30 px after the column boundaries
        if b['_cols'] >= 2: x0, x1 = xpos(s + 1) - 34, xpos(s + b['_cols'] - 1) + 30
        # narrow blocks: 25 px either side
        else: x0, x1 = xpos(s + 1) - 25, xpos(s + 1) + 25
        # top: above the first pin (more for a formula or a header)
        top = ypos(min(rr) + 1) - (36 if b.get('formula') else 24 if b['_cols'] >= 2 else 12)
        # bottom: just below the last pin
        bot = ypos(max(rr) + 1) + (9 if b['_cols'] >= 2 else 12)
        # timers are 33 px tall around their pins
        if item_kind(b) == 'timer': top, bot = ypos(min(rr) + 1) - 17, ypos(max(rr) + 1) + 17
        # (left, top, right, bottom) in pixels
        return x0, top, x1, bot
    # every block's rectangle
    rects = {b['id']: block_rect(b) for b in blocks}
    # col -> [(r0,r1)] rows where a vertical may not run (block bodies)
    busy = defaultdict(list)  # col -> [(r0,r1)] rows where a vertical may not run (block bodies)
    # mark the columns each block covers as busy
    for b in blocks:
        x0, top, x1, bot = rects[b['id']]
        # every column boundary...
        for cc in range(1, 30):
            # ...that falls inside the block
            if xpos(cc) > x0 + 2 and xpos(cc) < x1 - 2:
                # is busy over the block's rows
                busy[cc].append((top // ROW_PX, bot // ROW_PX + 1))
        # a NOT in front of the block:
        if b['_not_col']:
            # each negated input
            for r, p in [(prow(p), p) for p in b['inputs'] if p.get('negated')]:
                # a vertical wire must not run through the NOT box either
                busy[b['_not_col'] + 1].append((r - 1, r + 1))
    def bus_free(cc, r0, r1):
        """True if column cc is free between rows r0 and r1 for a vertical wire."""
        # free if none of the busy stretches in this column overlap these rows
        return all(r1 < a or r0 > b_ for a, b_ in busy[cc])
    # the lowest row used so far
    last_row = base
    # ---- wire type from the IO list (Bool = solid, anything else = dashed); TIA colour only as fallback
    # ---- wire type from the IO list (Bool = solid, anything else = dashed); TIA colour only as fallback
    # every wire
    for nid, ne in nets.items():
        # the tag names on this wire
        tags = []
        # the tag driving it
        if ne['src'] and ne['src'][0] == 'term' and ne['src'][1]['text']: tags.append(ne['src'][1]['text'])
        # the tags it writes
        tags += [s[1]['text'] for s in ne['sinks'] if s[0] == 'term' and s[1]['text']]
        # plain numbers
        lits = [t for t in tags if re.match(r'^-?[0-9.]+$', t)]
        # real tag names
        named = [t for t in tags if t not in lits and t != '...']
        # look up each name's data type
        known = [(t, type_of(t, types)) for t in named]
        # keep the ones we found a type for
        known = [(t, ty) for t, ty in known if ty]
        # we know a type:
        if known:
            # Bool -> solid line, anything else -> dashed
            kind = 'bool' if known[0][1].strip().lower() == 'bool' else 'analog'
            # the PDF's colour disagrees with the IO list:
            if kind != ne['kind']:
                # note it (the IO list wins)
                note(S, n, 'INFO', 'Line type', f"'{known[0][0]}' is {known[0][1]} in the IO list but TIA draws it as {'Bool' if ne['kind']=='bool' else 'non-Bool'} - IO list used")
            # use the IO list's type
            ne['kind'] = kind
        # only numbers on the wire:
        elif lits and not named:
            # a number is dashed unless it feeds a Boolean input
            # a number is dashed unless it feeds a Boolean input
            # (a gate input, or a timer/edge's EN, CLK or IN)
            boolsink = any(s[0] == 'pin' and (item_kind(s[1]) == 'gate' or s[2]['pin'] in ('EN', 'CLK', 'IN') and item_kind(s[1]) in ('timer', 'edge')) for s in ne['sinks'])
            ne['kind'] = 'bool' if boolsink else 'analog'
        # names we couldn't find a type for:
        elif named:
            # note it - the PDF's line colour is used
            note(S, n, 'WARN', 'Tag not in IO list', f"'{named[0]}' is not in the IO list - line type taken from the TIA wire colour")
    # ---- route nets (draw every wire)
    # ---- route nets
    # each wire
    for nid, ne in nets.items():
        # solid border for Bool, dashed for anything else
        style = 'medium' if ne['kind'] == 'bool' else 'mediumDashed'
        # what drives it
        src = ne['src']
        # nothing drives it - skip
        if src is None:
            continue
        # it starts at a tag (or constant):
        if src[0] == 'term':
            # the tag, its row and its column
            t = src[1]; srow = t.get('_prow') or row_of(t['y']); col = t['_col']
            # a constant:
            if col == 'lit':
                # its wire starts in column C
                scol = 3
                # move down 2 rows while that spot is taken
                while (srow, 3) in S.consts or (t.get('_prow') is None and any((srow, cc) in S.bottom for cc in range(3, 6))):
                    srow += 2
                # claim the spot
                S.consts.add((srow, 3))
                # TRUE/FALSE in capitals
                val = t['text'].upper() if re.match(r'^(true|false)$', t['text'], re.I) else t['text']
                # house size 37 x 10, wider only for long numbers
                bw = max(37, 6 * len(val) + 8)          # house size 37 x 10, wider only for long numbers
                # the constant box sits on the line, inside column C, starting at the B/C edge
                # the constant box sits on the line, inside column C, starting at the B/C edge
                S.dr.textbox(xpos(3, 1), ypos(srow + 1) - 5, bw, 10, val, border=True, name='Const')
            # a tag name:
            else:
                # the column the wire starts in
                scol = WIRE_FIRST[col]
                # was its row already planned?
                planned = t.get('_prow') is not None
                # move down 2 rows while the cell (or one next to it, or the wire's start) is taken
                while (srow, col) in S.text or (not planned and ((srow - 1, col) in S.text or (srow + 1, col) in S.text
                        or any((srow, cc) in S.bottom for cc in range(scol, scol + 3)))):
                    srow += 2
                # write the tag name
                S.text[(srow, col)] = (t['text'], 'in')
                # the short upright tag bar
                S.left[(srow, scol)] = 'medium'
                # the flat line on top of the tag bar (fixed 28 px)
                S.dr.line(xpos(scol) - 14, ypos(srow), xpos(scol) + 14, ypos(srow))
        # it starts at a block's output:
        else:
            # the block
            b = src[1]
            # the block was removed earlier - can't draw this one
            if '_slot' not in b:
                note(S, n, 'WARN', 'Wiring', f"wire from a removed {b['type']} block - check by hand"); continue
            # start on the output pin's row, just right of the block
            srow = prow(src[2]); scol = b['_slot'] + (b['_cols'] if item_kind(b) == 'fb' else b['_cols'] - 1 if b['_cols'] >= 2 else 1)
        # track the lowest row
        last_row = max(last_row, srow)
        # an output line that would run behind a block takes the nearest clear row instead
        # an output line that would run behind a block takes the nearest clear row instead
        def crosses(r, c0, c1, skip):
            """True if a horizontal wire on row r between columns c0..c1 would cross something."""
            # the height of the line
            y = ypos(r + 1)
            # check every block
            for bb in blocks:
                # (except the one it comes from)
                if bb is skip: continue
                # the block's rectangle
                x0_, t_, x1_, b_ = rects[bb['id']]
                # the line is level with the block and overlaps it left-to-right
                if t_ - 4 < y < b_ + 4 and xpos(c0) < x1_ and xpos(c1 + 1) > x0_:
                    return True
            # no block in the way
            return False
        # the wire comes from a block:
        if src[0] == 'pin':
            # each output tag on it
            for s in ne['sinks']:
                if s[0] != 'term': continue
                # the tag, its column and row
                t = s[1]; oc = t['_col']; r = t['_row']
                # the straight line to it is clear - fine
                if not crosses(r, scol + 1, oc - 1, src[1]): continue
                # a row is "free" if the tag cell and its neighbours are empty, no other wire uses it,
                # and the line along it would not run behind a block
                free = lambda rr: ((rr, oc) not in S.text and (rr - 1, oc) not in S.text and (rr + 1, oc) not in S.text
                                   and (rr, OUT_S if oc == OUT_T else OUT_T) not in S.text
                                   and not any((rr, cc) in S.bottom for cc in range(scol + 2, oc))
                                   and not crosses(rr, scol + 2, oc - 1, src[1]))
                # rows to try, nearest first
                cand = sorted(range(row0 + 1, last_row + 40), key=lambda rr: (abs(rr - r), rr))
                # the first free one
                nr = next((rr for rr in cand if free(rr)), None)
                # none free - leave it
                if nr is None:
                    continue
                # move the tag to the free row
                del S.text[(r, oc)]
                S.text[(nr, oc)] = (t['text'], 'out'); t['_row'] = nr
        # where each destination of the wire is: (row, column it ends in, block, pin/tag)
        targets = []
        for s in ne['sinks']:
            # a block input:
            if s[0] == 'pin':
                # the block and the pin
                blk, p = s[1], s[2]
                # a one-column item is narrower than its column: the border stops at the column edge
                # a one-column item is narrower than its column: the border stops at the column edge
                # and a short line bridges to the item (no stub showing past its right side)
                # and a short line bridges to the item (no stub showing past its right side)
                targets.append((prow(p), blk['_slot'] - (1 if item_kind(blk) == 'fb' else 0), blk, p))
            # an output tag:
            else:
                # its column
                t = s[1]; oc = t['_col']
                # the line ends just before the tag's column
                targets.append((t['_row'], oc - 1, None, t))
        # nothing to draw to
        if not targets:
            continue
        # destinations on the same row as the start (a straight line)
        same = [t for t in targets if t[0] == srow]
        # destinations on other rows (need an upright branch)
        other = [t for t in targets if t[0] != srow]
        # how far right the straight line goes
        reach = max([t[1] for t in same], default=scol - 1)
        # there are branches:
        if other:
            # the left-most column the branch lines must reach
            first_col = min(t[1] - (1 if t[2] is not None and t[2]['_not_col'] and t[3].get('negated') else 0) for t in targets)
            # destinations on the start row that are blocks
            same_first = [t[1] for t in same if t[2] is not None]
            if same_first: first_col = min(first_col, min(same_first))
            # the rows the upright line must cover
            rows = [srow] + [t[0] for t in other]
            # top and bottom of the upright line
            r0, r1 = min(rows), max(rows)
            # the column the upright line will use
            bc = None
            def lane_ok(cc):
                # the vertical must not touch another net's vertical (end to end looks joined) ...
                """True if a vertical wire can use column cc without touching other nets or blocks."""
                if any((rr, cc) in S.left and S.lown.get((rr, cc)) != nid for rr in range(r0, r1 + 2)):
                    return False
                # ... and its horizontals must not run along a row another net already uses
                # the flat pieces this branch would draw
                segs = [(srow, scol, cc - 1)] + [(r, cc, cto) for (r, cto, blk, p) in other]
                for r, a, z in segs:
                    # another wire already uses this border -> not allowed
                    if any((r, c) in S.bottom and S.bown.get((r, c)) != nid for c in range(a, z + 1)):
                        return False
                # ... nor run behind a block on the way
                # the blocks this wire is meant to touch
                own = {id(blk) for (r, cto, blk, p) in other if blk is not None}
                if src[0] == 'pin': own.add(id(src[1]))
                # check the flat pieces against every other block
                for r, a, z in segs:
                    y = ypos(r + 1)
                    for bb in blocks:
                        # skip its own blocks
                        if id(bb) in own or bb['id'] not in rects: continue
                        X0, T, X1, B = rects[bb['id']]
                        # the line would run behind this block
                        if T - 2 < y < B + 2 and xpos(a) < X1 - 2 and xpos(z + 1) > X0 + 2:
                            return False
                # all good
                return True
            # columns to try for the upright line (right to left)
            lanes = list(range(first_col, scol, -1))
            # from a tag: try the columns nearest the tag first (starting from E)
            if src[0] == 'term':
                lo = max(scol + 1, 5)
                lanes = [cc for cc in range(lo, first_col + 1)] + [cc for cc in lanes if cc < lo]
            # from a block output: try columns midway between the block and its targets first
            else:      # a block output fanning out branches midway between the block and its targets
                mid = (scol + 1 + first_col) / 2
                lanes = sorted(lanes, key=lambda cc: (abs(cc - mid), -cc))
            # first try strictly (no touching other wires), then loosely
            for strict in (True, False):
                for cc in lanes:
                    # the column is free of blocks and upright lines, and the branch fits
                    if bus_free(cc, r0, r1) and all((rr, cc) not in S.left for rr in range(r0 + 1, r1 + 1)) \
                            and (lane_ok(cc) or not strict):
                        # use it
                        bc = cc; break
                if bc is not None: break
            # nothing clear: at least never lay this line over another net's line
            if bc is None:   # nothing clear: at least never lay this line over another net's line
                for cc in lanes:
                    if all((rr, cc) not in S.left for rr in range(r0, r1 + 2)):
                        bc = cc; break
            # still nothing:
            if bc is None:
                # use the column just before the targets
                bc = max(scol + 1, first_col - 1)
                # note it - lines may cross a block
                note(S, n, 'WARN', 'Layout', f'no clear column for a branch near row {srow} - lines may cross a block', srow)
            # the column is now busy
            busy[bc].append((r0, r1))
            # the straight line must reach the branch column
            reach = max(reach, bc - 1)
            # draw the upright line (left borders)
            S.vwire(bc, r0, r1, style, nid)
            # draw each branch out to its destination (bottom borders)
            for (r, cto, blk, p) in other:
                S.hwire(r, bc, cto, style, nid)
                last_row = max(last_row, r)
            # the rows where a branch leaves the upright line
            branch_rows = set(t[0] for t in other)
            # a junction dot where 3 or more lines meet:
            for r in sorted(set(rows)):
                # count the lines meeting at this row of the upright line
                deg = (r == srow) + (r == srow and any(t[1] >= bc for t in same)) + (r in branch_rows) + (r > r0) + (r < r1)
                if deg >= 3:
                    # draw a black dot there
                    S.dr.dot(xpos(bc), ypos(r + 1))
        # draw the straight line from the start
        S.hwire(srow, scol, reach, style, nid)
        # each destination
        for (r, cto, blk, p) in targets:
            # an output tag:
            if blk is None:
                # its column
                oc = p['_col']
                # the short upright tag bar
                S.left[(r, oc)] = 'medium'
                # the flat line on top of the tag bar
                S.dr.line(xpos(oc) - 14, ypos(r), xpos(oc) + 14, ypos(r))
            # track the lowest row
            last_row = max(last_row, r)
    # ---- draw blocks
    # ---- draw blocks
    # each block
    for b in blocks:
        # its column, type and kind
        s = b['_slot']; typ = b['type']; k = item_kind(b)
        # its rectangle and width
        x0, top, x1, bot = rects[b['id']]; w = x1 - x0
        # its input pins and their rows
        ins = [(prow(p), p) for p in b['inputs']]
        # its output pins and their rows
        outs = [(prow(p), p) for p in b['outputs']]
        # all its pin rows
        rr = [r for r, _ in ins + outs] or [base]
        # the heights of its first and last pin
        wy0, wy1 = ypos(min(rr) + 1), ypos(max(rr) + 1)
        # each input
        for r, p in ins:
            # a negated input:
            if p.get('negated'):
                # the NOT's column
                nc = b['_not_col'] or s - 1
                # draw a NOT box in front of the block
                S.dr.textbox(xpos(nc + 1) - 24, ypos(r + 1) - 9, 48, 18, 'NOT', name='NOT')
        # track the lowest row
        last_row = max(last_row, bot // ROW_PX + 1)
        # remember where the block is
        S.boxes.append((x0, top, x1, bot))
        # a sub-module call box (drawn with cell borders)
        if k == 'fb':
            draw_fb_cells(S, n, b, min(rr) - 2, max(rr) + 1, ins, outs, getattr(S, 'sheets', []))
            continue
        # a set / reset coil:
        if k == 'coil':
            # its row
            r = rr[0]
            # coil_R or coil_S
            key = 'coil_' + typ
            # we have the BANK shape for it:
            if key in pieces:
                # copy it into place
                S.dr.raw_clone(pieces[key], x0 + 6, ypos(r + 1) - 14, 37, 28)
            # otherwise draw a plain box
            else:
                S.dr.textbox(x0 + 6, ypos(r + 1) - 14, 37, 28, typ + ' L', name='Latch')
            continue
        # AND / OR / XOR / NOT / RET / JMP:
        if k == 'gate':
            # from just above the first pin to just below the last (gates stretch)
            h0, h1 = wy0 - 10, wy1 + 10
            # a box with the gate's word in it
            S.dr.textbox(x0, h0, 50, h1 - h0, GATES[typ], name=GATES[typ])
            # JMP / RET have a target or value:
            if b['operand'] or b['value']:
                # write it above the gate
                S.dr.textbox(x0 - 15, h0 - 13, 80, 11, b['operand'] or b['value'], border=False, fill=False, name='Target')
            continue
        # a comparator:
        if k == 'cmp':
            # a bit taller than its pins
            h0, h1 = wy0 - 12, wy1 + 12
            # the box with e.g. "a ≥ b"
            kids = [S.dr.tb_xml(x0, h0, 50, h1 - h0, CMP_TXT[typ], name='Compare')]
            # each input pin
            for r, p in ins:
                # IN1 is "a", IN2 is "b"
                lab = {'IN1': 'a', 'IN2': 'b'}.get(p['pin'] or '', '')
                if lab:
                    # a small a/b label next to the pin
                    kids.append(S.dr.tb_xml(x0 + 3, ypos(r + 1) - 6, 10, 11, lab, border=False, fill=False, sz=700, algn='l', name='Pin'))
            # put them together as one group
            S.dr.group(x0, h0, 50, h1 - h0, kids, name='Compare')
            continue
        # a timer:
        if k == 'timer':
            # its row and height
            r = rr[0]; y = ypos(r + 1)
            # draw the timer (37 x 33) with its preset time
            S.dr.timer(xpos(s + 1) - 18, y - 16, 37, 33, b.get('time') or '?', typ)
            # no time found - note it
            if not b.get('time'): note(S, n, 'WARN', 'Timer', f'{typ} preset time not found')
            continue
        # an edge (P_TRIG / N_TRIG):
        if k == 'edge':
            # its row and height
            r = rr[0]; y = ypos(r + 1)
            # draw it
            S.dr.edge(x0 + 6, y - 17, 34, 34, typ == 'P_TRIG')
            continue
        # generic box: title + pins (also RS / SR)
        # generic box: title + pins (also RS / SR)
        # the white body
        kids = [S.dr.tb_xml(x0, top, w, bot - top, '', name='Body')]
        # the type written at the top
        kids.append(S.dr.tb_xml(x0 + 2, top + 2, w - 4, 12, typ, border=False, fill=False, name='Title'))
        # a CALCULATE box:
        if b.get('formula'):
            # the formula box width
            fw = max(w - 6, 6 * len(b['formula']) + 4)
            # the formula under the title
            kids.append(S.dr.tb_xml(x0 + (w - fw) // 2, top + 14, fw, 12, b['formula'], border=True, name='Formula'))
        # does it have just one real output?
        single_out = len([1 for _, p in outs if p['pin'] != 'ENO']) == 1
        # each input pin
        for r, p in ins:
            if p['pin']:
                # its name on the left
                kids.append(S.dr.tb_xml(x0 + 3, ypos(r + 1) - 7, 30, 13, p['pin'], border=False, fill=False, algn='l', name='Pin'))
        # each output pin
        for r, p in outs:
            # its name
            nm = p['pin'] or ''
            # OUT1 on a single-output box is just called OUT
            if nm == 'OUT1' and single_out: nm = 'OUT'
            if nm:
                # its name on the right
                kids.append(S.dr.tb_xml(x1 - 33, ypos(r + 1) - 7, 30, 13, nm, border=False, fill=False, algn='r', name='Pin'))
        # put them together as one group
        S.dr.group(x0, top, w, bot - top, kids, name=typ)
    # ---- crossings that are not connections get a white dot
    # ---- crossings that are not connections get a white dot
    # each upright line piece
    for (r, cc), own in list(S.lown.items()):
        # only within this network
        if not (row0 <= r <= last_row + 2): continue
        # the upright line carries on below this row...
        if (r + 1, cc) not in S.left or S.lown.get((r + 1, cc)) != own:
            continue
        # the flat line pieces either side of it
        hl, hr = S.bown.get((r, cc - 1), 'x'), S.bown.get((r, cc), 'x')
        # a flat line crosses straight through, and it belongs to a different wire -> white gap
        if (r, cc - 1) in S.bottom and (r, cc) in S.bottom and hl == hr and hl != own:
            S.dr.white_dot(xpos(cc), ypos(r + 1))
    # ---- lines must not run behind blocks
    # ---- lines must not run behind blocks
    # each block's pin rows (its own wires may touch it there)
    pin_rows = {b['id']: {prow(p) for p in b['inputs'] + b['outputs']} for b in blocks}
    # each block
    for b in blocks:
        # its rectangle
        x0, top, x1, bot = rects[b['id']]
        # each flat line piece
        for (r, cc), own in S.bown.items():
            # its height
            y = ypos(r + 1)
            # not level with the block's inside, or on its own pin row - fine
            if not (top + 2 < y < bot - 2) or r in pin_rows[b['id']]: continue
            # overlaps the block left-to-right -> note it
            if xpos(cc) < x1 - 3 and xpos(cc + 1) > x0 + 3:
                note(S, n, 'WARN', 'Layout', f"a line runs behind the {b['type']} block at row {r}", r); break
        # each upright line piece
        for (r, cc), own in S.lown.items():
            # running through the block -> note it
            if top // ROW_PX < r <= bot // ROW_PX and x0 + 2 < xpos(cc) < x1 - 2:
                note(S, n, 'WARN', 'Layout', f"a vertical line runs through the {b['type']} block near row {r}", r); break
    # anything the PDF reader or the tidying noticed goes on the Debug sheet
    for w in dict.fromkeys(n['_warn'] + n.get('_pinwarn', [])):
        note(S, n, 'WARN', 'Reading the PDF', w)
    # the next network starts 3 rows below the lowest thing drawn
    return last_row + 3


