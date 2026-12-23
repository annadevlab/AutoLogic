"""logic_shapes.py - the Excel shapes (text boxes, lines, dots, timers...) as drawing XML.

A grey tab's blocks are Excel shapes; Excel stores them as XML in a "drawing" file inside the xlsx.
The Drawing class collects that XML, and logic.py puts it into the finished file.
load_shapes() reads the ready-made coil / latch shapes kept in resources/shapes.
"""
# "os" works with files and folders
import os
# "re" finds and replaces patterns in text
import re
# EMU = Excel's tiny unit (9525 per pixel); cell_of = which cell a pixel is in
from logic_grid import EMU, cell_of


# ---------------------------------------------------------------- drawing XML helpers
# the "name tags" Excel's drawing XML needs at the top (just copied from a real Excel file)
NS = ('xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
# a standard plain style for text boxes (no theme colours)
STYLE0 = ('<xdr:style><a:lnRef idx="0"><a:scrgbClr r="0" g="0" b="0"/></a:lnRef><a:fillRef idx="0"><a:scrgbClr r="0" g="0" b="0"/></a:fillRef>'
          '<a:effectRef idx="0"><a:scrgbClr r="0" g="0" b="0"/></a:effectRef><a:fontRef idx="minor"><a:schemeClr val="tx1"/></a:fontRef></xdr:style>')


def esc(s):
    """Make text safe to put inside XML."""
    # & < > " have special meanings in XML, so they are written as codes
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


class Drawing:
    """All the shapes of a tab (text boxes, groups, lines, dots), kept as Excel drawing XML."""
    def __init__(self):
        """No shapes yet."""
        # the list of shapes (as XML text) and the next shape number (Excel needs each to be unique)
        self.items, self.nid = [], 2

    def _id(self):
        """A new shape number."""
        # count up by one and hand that number out
        self.nid += 1; return self.nid

    def anchor(self, x, y, w, h, body):
        """Wrap a shape so it is tied to the cells under it (moves and sizes with them)."""
        # the cell (and offset inside it) of the top-left corner
        c0, o0, r0, ro0 = cell_of(x, y)
        # the cell of the bottom-right corner
        c1, o1, r1, ro1 = cell_of(x + w, y + h)
        # tie the shape to those two cells (so it moves with the cells)
        return (f'<xdr:twoCellAnchor editAs="oneCell"><xdr:from><xdr:col>{c0}</xdr:col><xdr:colOff>{o0*EMU}</xdr:colOff><xdr:row>{r0}</xdr:row><xdr:rowOff>{ro0*EMU}</xdr:rowOff></xdr:from>'
                f'<xdr:to><xdr:col>{c1}</xdr:col><xdr:colOff>{o1*EMU}</xdr:colOff><xdr:row>{r1}</xdr:row><xdr:rowOff>{ro1*EMU}</xdr:rowOff></xdr:to>'
                f'{body}<xdr:clientData/></xdr:twoCellAnchor>')

    def tb_xml(self, x, y, w, h, text, border=True, fill=True, sz=800, algn='ctr', anchor='ctr', name='TextBox'):
        """XML of one text box (a block body, a label, a pin name...)."""
        # a new shape number
        i = self._id()
        # a thin black outline, or no outline
        ln = '<a:ln w="9525"><a:solidFill><a:sysClr val="windowText" lastClr="000000"/></a:solidFill></a:ln>' if border else '<a:ln w="9525"><a:noFill/></a:ln>'
        # filled white, or see-through
        fl = '<a:solidFill><a:schemeClr val="bg1"/></a:solidFill>' if fill else '<a:noFill/>'
        # one paragraph per line of text (or an empty paragraph if there is no text)
        paras = ''.join(f'<a:p><a:pPr algn="{algn}"/><a:r><a:rPr lang="en-AU" sz="{sz}"/><a:t>{esc(t)}</a:t></a:r></a:p>' for t in text.split('\n')) if text else '<a:p><a:endParaRPr lang="en-AU" sz="800"/></a:p>'
        # the text box XML: its number and name,
        return (f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{i}" name="{esc(name)} {i}"/><xdr:cNvSpPr txBox="1"/></xdr:nvSpPr>'
                # its position and size (in EMU), rectangle shape, fill and outline,
                f'<xdr:spPr><a:xfrm><a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{w*EMU}" cy="{h*EMU}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{fl}{ln}</xdr:spPr>'
                # the style, and the text (no padding, centred or as asked)
                f'{STYLE0}<xdr:txBody><a:bodyPr vertOverflow="overflow" horzOverflow="overflow" wrap="none" lIns="0" tIns="0" rIns="0" bIns="0" rtlCol="0" anchor="{anchor}"><a:noAutofit/></a:bodyPr><a:lstStyle/>{paras}</xdr:txBody></xdr:sp>')

    def textbox(self, x, y, w, h, text, **kw):
        """Add a text box."""
        # make the text box, tie it to the cells, and add it to the list
        self.items.append(self.anchor(x, y, w, h, self.tb_xml(x, y, w, h, text, **kw)))

    def group(self, x, y, w, h, children, name='Group'):
        """Add several shapes grouped together (moved as one)."""
        # a new shape number
        i = self._id()
        # a group: its number and name,
        body = (f'<xdr:grpSp><xdr:nvGrpSpPr><xdr:cNvPr id="{i}" name="{esc(name)} {i}"/><xdr:cNvGrpSpPr/></xdr:nvGrpSpPr>'
                # its position and size (the children use the same coordinates, so nothing is stretched)
                f'<xdr:grpSpPr><a:xfrm><a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{w*EMU}" cy="{h*EMU}"/><a:chOff x="{x*EMU}" y="{y*EMU}"/><a:chExt cx="{w*EMU}" cy="{h*EMU}"/></a:xfrm></xdr:grpSpPr>'
                # then all the shapes inside it
                + ''.join(children) + '</xdr:grpSp>')
        # tie the group to the cells and add it
        self.items.append(self.anchor(x, y, w, h, body))

    def ln_xml(self, x1, y1, x2, y2, w=9525, arrow=False):
        """XML of one straight line."""
        # a new shape number
        i = self._id()
        # the line's box: top-left corner, width and height
        x, y, cx, cy = min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)
        # a line going up-right needs "flipV" so Excel draws it the right way round
        flip = (' flipV="1"' if (y2 < y1) != (x2 < x1) and cx and cy else '') + (' flipV="1"' if not cx and y2 < y1 else '')
        # an arrow head on the end if asked for
        head = '<a:tailEnd type="triangle" w="sm" len="sm"/>' if arrow else ''
        # the line XML: its number,
        return (f'<xdr:cxnSp macro=""><xdr:nvCxnSpPr><xdr:cNvPr id="{i}" name="Line {i}"/><xdr:cNvCxnSpPr/></xdr:nvCxnSpPr>'
                # position and size,
                f'<xdr:spPr><a:xfrm{flip}><a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{cx*EMU}" cy="{cy*EMU}"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom>'
                # thickness, black colour, and the arrow if any
                f'<a:ln w="{w}"><a:solidFill><a:sysClr val="windowText" lastClr="000000"/></a:solidFill>{head}</a:ln></xdr:spPr></xdr:cxnSp>')

    def timer(self, x, y, w, h, text, typ):
        """TON / TOF / TP as in the BANK (37 x 33): a step with the preset time in 8 pt sitting
        just above the step's low line (TON) or just under its raised line (TOF)."""
        # X(0.5) = halfway across the timer box, in pixels
        X = lambda f: x + round(w * f)
        # Y(0.5) = halfway down
        Y = lambda f: y + round(h * f)
        # the timer's white box
        kids = [self.tb_xml(x, y, w, h, '', name='Body')]
        # TOF (off delay): high line, drops down, low line
        if typ == 'TOF':
            kids += [self.ln_xml(X(.13), Y(.34), X(.66), Y(.34)), self.ln_xml(X(.66), Y(.34), X(.66), Y(.87)),
                     self.ln_xml(X(.66), Y(.87), X(.84), Y(.87))]
            # the time text sits just under the high line
            ty = Y(.40)
        # TP (pulse): low, up, across, down, low again
        elif typ == 'TP':
            kids += [self.ln_xml(X(.13), Y(.66), X(.45), Y(.66)), self.ln_xml(X(.45), Y(.66), X(.45), Y(.13)),
                     self.ln_xml(X(.45), Y(.13), X(.66), Y(.13)), self.ln_xml(X(.66), Y(.13), X(.66), Y(.66)),
                     self.ln_xml(X(.66), Y(.66), X(.84), Y(.66))]
            # the time text sits under the high part
            ty = Y(.22)
        # TON (on delay): low line, steps up, high line
        else:
            kids += [self.ln_xml(X(.13), Y(.66), X(.66), Y(.66)), self.ln_xml(X(.66), Y(.66), X(.66), Y(.12)),
                     self.ln_xml(X(.66), Y(.13), X(.84), Y(.13))]
            # the time text sits just above the low line
            ty = Y(.22)
        # the preset time (e.g. "5s") in 8 pt, no box around it
        kids.append(self.tb_xml(X(.13), ty, round(w * .5), round(h * .39), text, border=False, fill=False,
                                sz=800, algn='l', anchor='b', name='Time'))
        # put the box, step lines and time together as one group
        self.group(x, y, w, h, kids, name=typ)

    def edge(self, x, y, w, h, rising=True):
        """P_TRIG: step with an up arrow; N_TRIG: step with a down arrow."""
        # the edge block's white box
        kids = [self.tb_xml(x, y, w, h, '', name='Body')]
        # middle of the box, low height, high height
        cx, lo, hi = x + w // 2, y + h - 7, y + 7
        # P_TRIG (rising edge): low line, arrow pointing up, high line
        if rising:
            kids += [self.ln_xml(x + 6, lo, cx, lo), self.ln_xml(cx, lo, cx, hi, arrow=True), self.ln_xml(cx, hi, x + w - 6, hi)]
        # N_TRIG (falling edge): high line, arrow pointing down, low line
        else:
            kids += [self.ln_xml(x + 6, hi, cx, hi), self.ln_xml(cx, hi, cx, lo, arrow=True), self.ln_xml(cx, lo, x + w - 6, lo)]
        # put them together as one group
        self.group(x, y, w, h, kids, name='P_TRIG' if rising else 'N_TRIG')

    def line(self, x1, y1, x2, y2, w=12700, dash=False):
        """Add a straight line (solid or dashed)."""
        DASH = '<a:prstDash val="dash"/>'      # (kept outside the f-string: Python 3.11 needs that)
        # a new shape number
        i = self._id()
        # the line's box: top-left corner, width and height
        x, y, cx, cy = min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)
        # the line XML ("Straight Connector" - the same kind of line used on the hand-made tabs):
        body = (f'<xdr:cxnSp macro=""><xdr:nvCxnSpPr><xdr:cNvPr id="{i}" name="Straight Connector {i}"/><xdr:cNvCxnSpPr/></xdr:nvCxnSpPr>'
                # position, size, thickness, black, dashed if asked
                f'<xdr:spPr><a:xfrm><a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{cx*EMU}" cy="{cy*EMU}"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:ln w="{w}"><a:solidFill><a:sysClr val="windowText" lastClr="000000"/></a:solidFill>{DASH if dash else ""}</a:ln></xdr:spPr>'
                # the standard line style
                '<xdr:style><a:lnRef idx="1"><a:schemeClr val="dk1"/></a:lnRef><a:fillRef idx="0"><a:schemeClr val="dk1"/></a:fillRef><a:effectRef idx="0"><a:schemeClr val="dk1"/></a:effectRef><a:fontRef idx="minor"><a:schemeClr val="tx1"/></a:fontRef></xdr:style></xdr:cxnSp>')
        # tie it to the cells and add it
        self.items.append(self.anchor(x, y, max(cx, 0), max(cy, 0), body))

    def dot(self, cx, cy, d=8):
        """Add a black junction dot."""
        # a new shape number
        i = self._id()
        # top-left corner of the dot (cx, cy is its centre)
        x, y = cx - d // 2, cy - d // 2
        # a black filled circle with a thin black outline
        body = (f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{i}" name="Oval {i}"/><xdr:cNvSpPr/></xdr:nvSpPr>'
                f'<xdr:spPr><a:xfrm><a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{d*EMU}" cy="{d*EMU}"/></a:xfrm><a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>'
                '<a:solidFill><a:srgbClr val="000000"/></a:solidFill><a:ln w="6350"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln></xdr:spPr></xdr:sp>')
        # tie it to the cells and add it
        self.items.append(self.anchor(x, y, d, d, body))

    def white_dot(self, cx, cy):
        """White oval over a crossing where the wires do NOT connect (as on the hand-made sheets)."""
        # a new shape number
        i = self._id()
        # a circle centred on the crossing
        w = h = 10                      # a circle centred on the crossing
        # its top-left corner
        x, y = cx - w // 2, cy - h // 2
        # a white filled circle with a white outline - hides the wire underneath, showing a gap
        body = (f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{i}" name="Oval {i}"/><xdr:cNvSpPr/></xdr:nvSpPr>'
                f'<xdr:spPr><a:xfrm><a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{w*EMU}" cy="{h*EMU}"/></a:xfrm><a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>'
                '<a:solidFill><a:schemeClr val="bg1"/></a:solidFill><a:ln><a:solidFill><a:schemeClr val="bg1"/></a:solidFill></a:ln></xdr:spPr></xdr:sp>')
        # tie it to the cells and add it
        self.items.append(self.anchor(x, y, w, h, body))

    def raw_clone(self, xml, x, y, w, h):
        """Clone a BANK group/shape: re-anchor it, keep its own internals (they scale via the group xfrm)."""
        # give every shape inside the copy a new number
        xml = re.sub(r'<xdr:cNvPr id="\d+"', lambda m: f'<xdr:cNvPr id="{self._id()}"', xml)
        # remove Excel's internal ids (they must not repeat)
        xml = re.sub(r'<a16:creationId[^>]*/>', '', xml)
        # remove empty leftovers of those ids
        xml = re.sub(r'<a:extLst><a:ext uri="\{FF2B5EF4[^}]*\}">\s*</a:ext></a:extLst>', '', xml)
        # set group/shape top-level off/ext
        # set group/shape top-level off/ext
        # move and size the copy to the new place (the shapes inside scale with it)
        xml = re.sub(r'(<a:xfrm[^>]*>)<a:off x="\d+" y="\d+"/><a:ext cx="\d+" cy="\d+"/>',
                     lambda m: f'{m.group(1)}<a:off x="{x*EMU}" y="{y*EMU}"/><a:ext cx="{w*EMU}" cy="{h*EMU}"/>', xml, count=1)
        # tie it to the cells and add it
        self.items.append(self.anchor(x, y, w, h, xml))

    def xml(self):
        """The whole drawing as one piece of XML."""
        # the XML header, the name tags, then every shape
        return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<xdr:wsDr {NS}>' + ''.join(self.items) + '</xdr:wsDr>'


def load_shapes(folder):
    """Read the ready-made coil / latch shapes kept in resources/shapes.

    Each .xml file there is one Excel shape group copied from the BANK
    (coil_R = reset coil, coil_S = set coil, latch_SR = SR latch).
    Returns {'coil_R': '<xdr:grpSp>...', ...}.
    """
    # shape name -> XML
    pieces = {}
    # every file in the folder (in name order)
    for f in sorted(os.listdir(folder)):
        # only the .xml files
        if f.endswith('.xml'):
            # read it as text
            with open(os.path.join(folder, f), encoding='utf-8') as fh:
                # store it under its file name without ".xml" (e.g. "coil_R")
                pieces[f[:-4]] = fh.read()
    return pieces
