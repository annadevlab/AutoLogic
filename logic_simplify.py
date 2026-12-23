"""logic_simplify.py - tidies the model read from the PDF before it is drawn.

    prepare_model  whole block: leaves out the WC_VARIANT_COPY networks, renames t-copies back to
                   their iq originals, turns negated outputs into NOT blocks, '/=' into NOT + output
    simplify       one network: works out which wire feeds which pin, drops single-input gates,
                   turns negated single inputs into NOT gates, and so on
    tag_col        which column a tag goes in (B or C on the left, S or T on the right)
"""
# "re" finds patterns in text
import re
# defaultdict = a dictionary that starts every new entry as an empty list
from collections import defaultdict
# CMP_IMG = comparison types; IN_B/IN_C/OUT_S/OUT_T = tag column numbers
from logic_grid import CMP_IMG, IN_B, IN_C, OUT_S, OUT_T


# ---------------------------------------------------------------- model simplification
def simplify(n, iface):
    """Turn the raw PDF network into drawable nodes:
    sources/sinks per net, collapse 1-input AND/OR, coils -> output tags, negations -> NOT marks."""
    # start with any warnings the PDF reader already had
    warn = list(n['warnings'])
    # for every wire: what drives it ('src') and what it feeds ('sinks')
    nets = {x['id']: {'kind': x['kind'], 'src': None, 'sinks': []} for x in n['nets']}
    # "continues on next line" flags: wires going in / coming out of each flag
    conn_in, conn_out = defaultdict(list), defaultdict(list)
    # first the tag ends ("terms") found in the PDF
    for t in n['terms']:
        # a tag on a wire we don't know - skip it
        if t['net'] not in nets:
            continue
        # a flag: remember which side of it this wire is on
        if t.get('conn'):   # TIA flag connector: the wire continues elsewhere in the network
            (conn_in if t['side'] == 'in' else conn_out)[t['conn']].append(t['net'])
            continue
        # a tag at the left end of a wire drives the wire
        if t['side'] == 'in':
            nets[t['net']]['src'] = ('term', t)
        # a tag at the right end of a wire is written by the wire
        elif t['text']:
            nets[t['net']]['sinks'].append(('term', t))
    # now the block pins
    for b in n['blocks']:
        # every input pin is fed by its wire
        for p in b['inputs']:
            nets[p['net']]['sinks'].append(('pin', b, p))
        # every output pin drives its wire
        for p in b['outputs']:
            # two block outputs on the same wire would be a mistake - note it
            if nets[p['net']]['src'] is not None and nets[p['net']]['src'][0] == 'pin':
                warn.append(f"two drivers on one wire near {b['type']}")
            nets[p['net']]['src'] = ('pin', b, p)
    # join wires carried across a flag connector into one signal
    # join wires carried across a flag connector into one signal
    # each flag...
    for cid, ins_ in conn_in.items():
        # ...the wire(s) that leave it
        outs_ = conn_out.get(cid, [])
        # a flag with nothing leaving it - note it and move on
        if not outs_:
            warn.append(f"connector flag {cid} has no matching start"); continue
        # keep the first wire; join the others onto it
        keep = outs_[0]
        for nid in ins_:
            if nid == keep: continue
            # move everything the other wire fed onto the kept wire
            for s in nets[nid]['sinks']:
                nets[keep]['sinks'].append(s)
                # (and tell each pin or tag about its new wire)
                if s[0] == 'pin': s[2]['net'] = keep
                else: s[1]['net'] = keep
            # the other wire is now empty - mark it as not needed ("dead")
            nets[nid]['sinks'] = []; nets[nid]['dead'] = True
    # a flag that nothing comes into - note it
    for cid in conn_out:
        if cid not in conn_in: warn.append(f"connector flag {cid} has no matching end")
    # timers: the preset time becomes the box text; the ET display is dropped
    # timers: the preset time becomes the box text; the ET display is dropped
    for b in n['blocks']:
        # TON / TOF / TP
        if b['type'] in ('TON', 'TOF', 'TP'):
            # look at each input
            for p in list(b['inputs']):
                # PT = the preset time
                if p['pin'] == 'PT':
                    # what feeds it
                    src = nets[p['net']]['src']
                    # a written value, e.g. T#5s
                    if src and src[0] == 'term':
                        # the text of it
                        txt = (src[1]['text'] or src[1].get('value') or '')
                        # store "5s" (without the T#) to write in the timer
                        b['time'] = re.sub(r'(?i)^t#', '', txt)
                    # the PT wire isn't drawn
                    nets[p['net']]['dead'] = True
                    # remove the PT pin
                    b['inputs'].remove(p)
            # look at each output
            for p in list(b['outputs']):
                # ET = elapsed time (just a display in TIA) - not drawn
                if p['pin'] == 'ET':
                    nets[p['net']]['sinks'] = []; nets[p['net']]['dead'] = True
                    # remove the ET pin
                    b['outputs'].remove(p)
    # timers and edge boxes are drawn on a single row: their output sits level with their input
    # timers and edge boxes are drawn on a single row: their output sits level with their input
    for b in n['blocks']:
        # timers and edges
        if b['type'] in ('TON', 'TOF', 'TP', 'P_TRIG', 'N_TRIG'):
            # the main input (IN or CLK), or any input
            ins = [p for p in b['inputs'] if p['pin'] in ('IN', 'CLK')] or b['inputs']
            if ins:
                for p in b['outputs']:
                    # put the output at the same height as that input
                    if p['pin'] in ('Q', 'OUT'): p['y'] = ins[0]['y']
    # coils/boxes with an unconnected ('...') input always execute: show ALWAYS_ON like the hand sheets
    # coils/boxes with an unconnected ('...') input always execute: show ALWAYS_ON like the hand sheets
    # each wire
    for nid, ne in nets.items():
        # fed by "..." (nothing) and feeding a coil:
        if ne['src'] and ne['src'][0] == 'term' and ne['src'][1]['text'] == '...' and \
                any(s[0] == 'pin' and s[1]['type'] in ('R', 'S', '=') for s in ne['sinks']):
            # call it ALWAYS_ON
            ne['src'][1]['text'] = 'ALWAYS_ON'
            # and mark it as made up by us (not in the PDF)
            ne['src'][1]['synthetic'] = True
    # drop unconnected EN ('...') inputs
    # drop unconnected EN ('...') inputs
    # each wire
    for nid, ne in nets.items():
        # fed by "..." (nothing):
        if ne['src'] and ne['src'][0] == 'term' and ne['src'][1]['text'] == '...':
            # everything it feeds...
            for s in ne['sinks']:
                # ...that is a block pin:
                if s[0] == 'pin':
                    # the block and the pin
                    b, en = s[1], s[2]
                    # remove that pin from the block
                    b['inputs'] = [p for p in b['inputs'] if p is not en]
                    # is the block's ENO used?
                    eno_used = any(q['pin'] == 'ENO' and nets.get(q['net'], {}).get('sinks') for q in b['outputs'])
                    # the pin was EN, and ENO isn't used:
                    if en['pin'] == 'EN' and b['inputs'] and not eno_used:
                        # how far the EN pin sat above the first real input
                        shift = min(p['y'] for p in b['inputs']) - en['y']
                        # move the outputs down the same amount so they line up with the inputs
                        if shift > 0:
                            for p in b['outputs']:
                                if p['pin'] != 'ENO': p['y'] = round(p['y'] + shift, 1)
            # this wire is no longer needed
            ne['sinks'] = []; ne['dead'] = True
    # house pin conventions (from the hand-drawn Main):
    # house pin conventions (from the hand-drawn Main):
    # OUT_RANGE / IN_RANGE: the output sits on the VAL row; MOVE_BLK: OUT on the EN row, ENO on the COUNT row
    #  OUT_RANGE / IN_RANGE: the output sits on the VAL row; MOVE_BLK: OUT on the EN row, ENO on the COUNT row
    # each block
    for b in n['blocks']:
        # its inputs by pin name
        ins = {p['pin']: p for p in b['inputs']}
        # range checks: the output goes on the VAL row
        if b['type'] in ('OUT_RANGE', 'IN_RANGE') and 'VAL' in ins:
            for p in b['outputs']:
                if p['pin'] != 'ENO': p['y'] = ins['VAL']['y']
        # block moves: data output on the top row, ENO on the bottom row
        if b['type'] in ('MOVE_BLK', 'UMOVE_BLK', 'FILL_BLK') and b['inputs']:
            # top and bottom input heights
            top = min(p['y'] for p in b['inputs']); bot = max(p['y'] for p in b['inputs'])
            for p in b['outputs']:
                p['y'] = bot if p['pin'] == 'ENO' else top
    # two outputs on one row would overprint: data outputs go to the top input row, ENO to the bottom one
    # two outputs on one row would overprint: data outputs go to the top input row, ENO to the bottom one
    # each block
    for b in n['blocks']:
        # the heights of the outputs that are used
        ys = [round(p['y']) for p in b['outputs'] if nets.get(p['net'], {}).get('sinks')]
        # two used outputs at the same height:
        if len(ys) != len(set(ys)) and b['inputs']:
            # top and bottom input heights
            top = min(p['y'] for p in b['inputs']); bot = max(p['y'] for p in b['inputs'])
            # the outputs that aren't ENO
            data = [p for p in b['outputs'] if p['pin'] != 'ENO']
            # only one: data output at the top, ENO at the bottom
            if len(data) == 1:
                for p in b['outputs']:
                    p['y'] = bot if p['pin'] == 'ENO' else top
                # only one input row: ENO gets its own row underneath
                if top == bot:      # only one input: ENO gets its own row underneath
                    for p in b['outputs']:
                        if p['pin'] == 'ENO': p['y'] = bot + 10
            # more than one data output - can't fix it, note it
            else:
                n.setdefault('_pinwarn', []).append(f"{b['type']}: two outputs share a row - check the pin order")
    # a single-input AND/OR with a negated input is just a NOT
    # a single-input AND/OR with a negated input is just a NOT
    # each block
    for b in n['blocks']:
        # an AND/OR with only one input, which is negated:
        if b['type'] in ('&', '>=1') and len(b['inputs']) == 1 and b['inputs'][0]['negated'] and len(b['outputs']) == 1:
            # it becomes a NOT gate (and the input is no longer marked negated)
            b['type'] = 'NOT'; b['inputs'][0]['negated'] = False
    # collapse single-input, non-negated AND/OR
    # collapse single-input, non-negated AND/OR
    # each block (a copy of the list, since blocks get removed)
    for b in list(n['blocks']):
        # an AND/OR with one plain input does nothing - remove it and join its wires:
        if b['type'] in ('&', '>=1') and len(b['inputs']) == 1 and not b['inputs'][0]['negated'] and len(b['outputs']) == 1:
            # the wire in and the wire out
            nin, nout = b['inputs'][0]['net'], b['outputs'][0]['net']
            # what drives the wire in
            src = nets[nin]['src']
            # everything the wire out fed...
            for s in nets[nout]['sinks']:
                # ...is now fed by the wire in
                nets[nin]['sinks'].append(s)
                if s[0] == 'pin': s[2]['net'] = nin
                else: s[1]['net'] = nin
            # the wire in no longer feeds the removed gate
            nets[nin]['sinks'] = [s for s in nets[nin]['sinks'] if not (s[0] == 'pin' and s[1] is b)]
            # the wire out is no longer needed
            nets[nout]['dead'] = True
            # keep the terminal on the output row
            if src and src[0] == 'term':  # keep the terminal on the output row
                src[1]['y'] = b['outputs'][0]['y']
            # remove the gate
            n['blocks'].remove(b)
    # a variant-copy OK flag into an AND (always true once the copy network is gone): drop that input only.
    # a variant-copy OK flag into an AND (always true once the copy network is gone): drop that input only.
    # ALWAYS_ON itself stays - only TIA's lone single-input AND is removed (the collapse above)
    # ALWAYS_ON itself stays - only TIA's lone single-input AND is removed (the collapse above)
    # (no input is marked this way at the moment, so this step does nothing now)
    for b in n['blocks']:
        # each AND with 2+ inputs
        if b['type'] == '&' and len(b['inputs']) >= 2:
            # each input
            for p in list(b['inputs']):
                # what drives it
                src = nets[p['net']]['src']
                # driven by the special "always true" marker:
                if not p['negated'] and src and src[0] == 'term' and (src[1]['text'] or '') == COPY_OK_TRUE \
                        and len(b['inputs']) >= 2:
                    # remove the input
                    nets[p['net']]['sinks'] = [s for s in nets[p['net']]['sinks'] if not (s[0] == 'pin' and s[2] is p)]
                    if not nets[p['net']]['sinks']: nets[p['net']]['dead'] = True
                    b['inputs'].remove(p)
    # again: a single negated input AND/OR is just a NOT
    for b in n['blocks']:
        if b['type'] in ('&', '>=1') and len(b['inputs']) == 1 and b['inputs'][0]['negated'] and len(b['outputs']) == 1:
            b['type'] = 'NOT'; b['inputs'][0]['negated'] = False
    # collapse again (gates left with one input after dropping ALWAYS_ON)
    # collapse again (gates left with one input after dropping ALWAYS_ON)
    # (same steps as above)
    for b in list(n['blocks']):
        if b['type'] in ('&', '>=1') and len(b['inputs']) == 1 and not b['inputs'][0]['negated'] and len(b['outputs']) == 1:
            nin, nout = b['inputs'][0]['net'], b['outputs'][0]['net']
            src = nets[nin]['src']
            for s in nets[nout]['sinks']:
                nets[nin]['sinks'].append(s)
                if s[0] == 'pin': s[2]['net'] = nin
                else: s[1]['net'] = nin
            nets[nin]['sinks'] = [s for s in nets[nin]['sinks'] if not (s[0] == 'pin' and s[1] is b)]
            nets[nout]['dead'] = True
            if src and src[0] == 'term':  # keep the terminal on the output row
                src[1]['y'] = b['outputs'][0]['y']
            n['blocks'].remove(b)
    # coils
    # coils
    # each block
    for b in list(n['blocks']):
        # a coil (= assign, R reset, S set) with a variable above it:
        if b['type'] in ('=', 'R', 'S') and b['operand']:
            # a coil should have exactly one input
            if len(b['inputs']) != 1:
                # more or fewer - note it and skip
                warn.append(f"coil {b['type']} {b['operand']} has {len(b['inputs'])} inputs"); continue
            # the coil's input pin
            pin = b['inputs'][0]
            # the coil's outputs aren't needed unless something is chained after it
            for p in b['outputs']:
                nets[p['net']]['dead'] = not nets[p['net']]['sinks']
            # "=" (assign): just draw the variable as an output tag on the wire
            if b['type'] == '=':
                # anything chained after the assignment is fed by the same signal
                # anything chained after the assignment is fed by the same signal
                for p in b['outputs']:
                    for s in nets[p['net']]['sinks']:
                        nets[pin['net']]['sinks'].append(s)
                        if s[0] == 'pin': s[2]['net'] = pin['net']
                        else: s[1]['net'] = pin['net']
                    # the chained output wire isn't needed any more
                    nets[p['net']]['sinks'] = []; nets[p['net']]['dead'] = True
                # make an output tag with the variable's name on the input wire
                t = {'net': pin['net'], 'side': 'out', 'text': b['operand'], 'y': pin['y'], 'x': b['x']}
                # the wire no longer feeds the coil...
                nets[pin['net']]['sinks'] = [s for s in nets[pin['net']]['sinks'] if not (s[0] == 'pin' and s[1] is b)]
                # ...it feeds the tag instead
                nets[pin['net']]['sinks'].append(('term', t))
                # the coil block itself is no longer needed
                n['blocks'].remove(b)
            # S / R (set / reset): keep the coil as a block
            else:
                # mark it as a coil
                b['coil'] = True
                # coil drives its own output tag
                # coil drives its own output tag
                # a new wire from the coil to its tag
                oid = b['id'] + '_q'
                # the coil's output pin, at the same height as its input
                qpin = {'pin': 'Q', 'y': pin['y'], 'net': oid}
                # the new wire: Bool, driven by the coil
                nets[oid] = {'kind': 'bool', 'src': ('pin', b, qpin), 'sinks': []}
                # the output tag with the variable's name
                t = {'net': oid, 'side': 'out', 'text': b['operand'], 'y': pin['y'], 'x': b['x']}
                # the new wire feeds the tag
                nets[oid]['sinks'].append(('term', t))
                # in FBD a set/reset coil passes its input straight on: whatever is chained after it
                # in FBD a set/reset coil passes its input straight on: whatever is chained after it
                # is really fed by the coil's own input signal
                # is really fed by the coil's own input signal
                for p in b['outputs']:
                    for s in nets[p['net']]['sinks']:
                        nets[pin['net']]['sinks'].append(s)
                        if s[0] == 'pin': s[2]['net'] = pin['net']
                        else: s[1]['net'] = pin['net']
                    nets[p['net']]['sinks'] = []; nets[p['net']]['dead'] = True
                # the coil now has just the one output (to its tag)
                b['outputs'] = [qpin]
    # SR / RS latch blocks with a variable above them
    for b in list(n['blocks']):
        if b['type'] in ('SR', 'RS') and b['operand']:
            # mark it as a latch
            b['latch'] = True
            # a new wire from the latch to its tag
            oid = b['id'] + '_q'
            # the height of its first input
            y0 = b['inputs'][0]['y'] if b['inputs'] else b['y']
            # the new wire
            nets[oid] = {'kind': 'bool', 'src': None, 'sinks': []}
            # the latch's output pin
            qpin = {'pin': 'Q', 'y': y0, 'net': oid}
            # driven by the latch
            nets[oid]['src'] = ('pin', b, qpin)
            # feeding a tag with the variable's name
            nets[oid]['sinks'].append(('term', {'net': oid, 'side': 'out', 'text': b['operand'], 'y': y0, 'x': b['x']}))
            # anything the latch's Q fed is moved to the new wire
            for p in b['outputs']:
                for s in nets[p['net']]['sinks']:
                    nets[oid]['sinks'].append(s)
                    if s[0] == 'pin': s[2]['net'] = oid
                    else: s[1]['net'] = oid
                nets[p['net']]['sinks'] = []; nets[p['net']]['dead'] = True
            # the latch now has just the one output
            b['outputs'] = [qpin]
    # dangling outputs (ENO etc.)
    # dangling outputs (ENO etc.)
    # each wire
    for nid, ne in nets.items():
        # driven by a block but feeding nothing:
        if ne['src'] and ne['src'][0] == 'pin' and not ne['sinks']:
            # the block and the pin
            b, p = ne['src'][1], ne['src'][2]
            # not a gate or comparator (those keep their output) -> remove the pin
            if p in b['outputs'] and b['type'] not in ('&', '>=1', 'x') and not CMP_IMG.get(b['type']):
                b['outputs'] = [q for q in b['outputs'] if q is not p]
            # the wire isn't needed
            ne['dead'] = True
    # wires starting with no tag, no value and feeding nothing aren't needed either
    for nid, ne in nets.items():
        if not ne.get('dead') and ne['src'] and ne['src'][0] == 'term' and not ne['src'][1]['text'] \
                and not ne['src'][1].get('value') and not ne['sinks']:
            ne['dead'] = True
    # report anything odd left over
    for nid, ne in nets.items():
        # a wire with nothing driving it
        if not ne.get('dead') and ne['src'] is None and ne['sinks']:
            warn.append(f"wire with no source feeding {len(ne['sinks'])} point(s)")
        # a wire starting at a tag with no name
        if not ne.get('dead') and ne['src'] is not None and ne['src'][0] == 'term' and not ne['src'][1]['text']:
            warn.append("unlabelled input wire")
    # keep only the wires still needed
    n['_nets'] = {k: v for k, v in nets.items() if not v.get('dead')}
    # and the warnings
    n['_warn'] = warn
    # the tidied network
    return n


def tag_col(text, side, iface):
    """Internal tags (static s.../temp t...) go in the narrow internal columns,
    everything else (i, q, iq, constants, globals) in the wide input/output columns."""
    # the tag name without any .member or [index]
    base = re.split(r'[.\[]', text.strip('"'))[0]
    # is it a constant (number, TRUE/FALSE, time, hex, text)?
    literal = re.match(r'^(-?[0-9.]+|TRUE|FALSE|T#.*|16#.*|\'.*\')$', text, re.I) is not None
    # an internal tag starts with s (static) or t (temp)
    internal = re.match(r'^[st][A-Z0-9_]', base) is not None
    # an input tag:
    if side == 'in':
        # constants get their own box
        if literal: return 'lit'
        # internal tags in C, everything else in B
        return IN_C if internal else IN_B
    # an output tag: internal in S, everything else in T
    return OUT_S if internal else OUT_T



# the name of TIA's variant-copy block
VARIANT_COPY = 'WC_VARIANT_COPY'
# a special marker meaning "always true" (not used at the moment)
COPY_OK_TRUE = '__COPY_OK_TRUE__'


def is_fb_call(b):
    """True if the block is a call of another function block (a sub-module)."""
    # a %FB... block, or a block named WC_... (but not the variant-copy block itself)
    return b['type'].startswith('%FB') or (b.get('name') or '').startswith('WC_') and (b.get('name') or '') != VARIANT_COPY


def prepare_model(model, S):
    """Model-wide rewrites before layout:
    - WC_VARIANT_COPY networks (READ/WRITE INOUT VARIANTS) are skipped; each t-copy is put back to
      its original iq variable everywhere else, and the copy-OK flags count as always true.
    - a negated assignment (/=) becomes NOT + output."""
    # t-copy -> its iq original; copy-OK flags; networks to leave out
    mapping, okflags, skip = {}, set(), set()
    # first pass: find the variant-copy networks
    for n in model['networks']:
        # the variant-copy blocks in this network
        vcs = [b for b in n['blocks'] if (b.get('name') or '').upper() == VARIANT_COPY]
        # none - next network
        if not vcs: continue
        # leave this network out
        skip.add(n['number'])
        # wire -> the tag names on it
        term_of = defaultdict(list)
        for t in n['terms']:
            if t.get('text'): term_of[t['net']].append(t['text'])
        # each variant-copy block
        for b in vcs:
            # its pins by name
            pin = {p['pin']: p for p in b['inputs'] + b['outputs']}
            # the tag copied from
            src = (term_of.get(pin.get('iSource', {}).get('net')) or [None])[0]
            # the tag copied to
            dst = (term_of.get(pin.get('iqDestination', {}).get('net')) or [None])[0]
            # the "copy OK" flag
            ok = (term_of.get(pin.get('Ret_Val', {}).get('net')) or [None])[0]
            # only temporary copies (t...) are put back to their iq original
            if src and dst:      # only temporary copies (t...) are put back to their iq original
                # iq copied into t -> show t as iq
                if src.startswith('iq') and dst.startswith('t'): mapping[dst] = src
                # t copied into iq -> show t as iq
                elif dst.startswith('iq') and src.startswith('t'): mapping[src] = dst
            # remember the copy-OK flag
            if ok: okflags.add(ok)
        # also any output tag ending in "CopyOk"
        for t in n['terms']:
            if t['side'] == 'out' and t.get('text') and re.search(r'CopyOk$', t['text']): okflags.add(t['text'])
        # and any "=" coil writing a ...CopyOk variable
        for b in n['blocks']:
            if b['type'] == '=' and b.get('operand') and re.search(r'CopyOk$', b['operand']): okflags.add(b['operand'])
    # second pass: change every other network
    for n in model['networks']:
        n['_skip'] = n['number'] in skip
        # mark the networks to leave out
        if n['_skip']: continue
        for t in n['terms']:
            # each tag in the network
            tx = t.get('text')
            if not tx: continue
            base = re.split(r'[.\[]', tx)[0]
            # the tag name without any .member or [index]
            if base in mapping:
                # a t-copy -> rename it to the iq original (keeping any .member or [index])
                t['text'] = mapping[base] + tx[len(base):]
                n.setdefault('_prep', []).append(('INFO', 'Variant copy', f'{tx} shown as its original variable {t["text"]}'))
            # note the rename on the Debug sheet
            elif tx in okflags and t['side'] == 'in':
                # a copy-OK flag used as an input -> kept, with a note
                n.setdefault('_prep', []).append(('INFO', 'Variant copy', f'{tx} (copy OK flag) kept as a tag - its variant copy network is left out'))
        # a negated block output (circle on Q) -> NOT straight after the block
        # a negated block output (circle on Q) -> NOT straight after the block
        for b in list(n['blocks']):
            # each block
            for q in b['outputs']:
                # each output
                if q.get('negated'):
                    # negated:
                    nid = q['net'] + '_pre'
                    # a new wire between the block and the NOT
                    n['nets'].append({'id': nid, 'kind': 'bool'})
                    inv = {'id': b['id'] + '_qn', 'type': '&', 'x': b['x'] + b.get('w', 40) + 5, 'y': q['y'], 'w': 20, 'h': 20,
                           # a new 1-input AND with a negated input (it becomes a NOT gate later),
                           'operand': None, 'value': None, 'dtype': None, 'formula': None, 'name': None,
                           # just right of the block
                           'inputs': [{'pin': None, 'y': q['y'], 'net': nid, 'negated': True}],
                           'outputs': [{'pin': None, 'y': q['y'], 'net': q['net']}]}
                    # the block's output now goes to the new wire, not negated
                    q['net'] = nid; q['negated'] = False
                    n['blocks'].append(inv)
        # add the NOT
        # /= : negated assignment -> NOT feeding a normal output
        # /= : negated assignment -> NOT feeding a normal output
        for b in list(n['blocks']):
            # each block
            if b['type'] == '/=' and b['inputs']:
                # a "/=" coil:
                inp = b['inputs'][0]
                # its input
                nid = b['id'] + '_inv'
                # a new wire between the NOT and the coil
                n['nets'].append({'id': nid, 'kind': 'bool'})
                inv = {'id': b['id'] + '_n', 'type': '&', 'x': b['x'] - 25, 'y': b['y'], 'w': 30, 'h': 20,
                       # a new 1-input AND with the input flipped (it becomes a NOT gate later), just left of the coil
                       'operand': None, 'value': None, 'dtype': None, 'formula': None, 'name': None,
                       'inputs': [{'pin': None, 'y': inp['y'], 'net': inp['net'], 'negated': not inp.get('negated')}],
                       'outputs': [{'pin': None, 'y': inp['y'], 'net': nid}]}
                b['type'] = '='
                # the coil becomes a normal "="
                b['inputs'] = [{'pin': None, 'y': inp['y'], 'net': nid, 'negated': False}]
                # fed by the new wire
                n['blocks'].insert(n['blocks'].index(b), inv)
    # add the NOT just before it
    return skip
# the numbers of the networks left out


