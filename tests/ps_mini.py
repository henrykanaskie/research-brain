"""A small PostScript interpreter for the tests of the EPS export (tests/test_figeps.py): enough of the language to
run an EPS the app writes (paths, paint, clips, the graphics state, procedures, dictionaries, matrices), drawing
through reportlab into a PDF that PDFium then renders. No Ghostscript is needed (macOS has had no PostScript reader
since 14). The operators behave as the PostScript Language Reference says; one it does not know raises, so a test
fails rather than passing on a file it could not read. Pictures (the image operator) are not run: the test that has
one reads its data instead.

    render(eps_bytes) -> (pdf bytes, the interpreter: .counts says how often each operator ran)
    header(eps_bytes) -> (text, BoundingBox, HiResBoundingBox)
"""
from __future__ import annotations

import io
import re

TOKEN = re.compile(r"%[^\n]*|<<|>>|[\[\]{}]|/?[^\s\[\]{}<>/%()]+|\S")

class Name(str):
    pass

class Lit(str):
    pass

def tokens(text):
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t.startswith("%"):
            continue
        yield t

def parse(toks):
    """Tokens into objects: numbers, Lit (a /name), Name (to execute), list (procedure, tagged) ..."""
    out, stack = [], []
    for t in toks:
        if t == "{":
            stack.append(out); out = []
        elif t == "}":
            proc = ("proc", out); out = stack.pop(); out.append(proc)
        elif t.startswith("/"):
            out.append(Lit(t[1:]))
        else:
            try:
                out.append(float(t) if re.search(r"[.eE]", t) else int(t))
            except ValueError:
                out.append(Name(t))
    assert not stack, "an unclosed procedure"
    return out

def mul(a, b):  # b first, then a
    return (a[0]*b[0]+a[2]*b[1], a[1]*b[0]+a[3]*b[1], a[0]*b[2]+a[2]*b[3], a[1]*b[2]+a[3]*b[3], a[0]*b[4]+a[2]*b[5]+a[4], a[1]*b[4]+a[3]*b[5]+a[5])

class PS:
    def __init__(self, canvas):
        self.c = canvas
        self.st, self.dicts = [], [{}]
        self.ctm = (1, 0, 0, 1, 0, 0)
        self.path = []
        self.gstack = []
        self.ops = 0
        self.counts = {}

    def look(self, n):
        for d in reversed(self.dicts):
            if n in d:
                return d[n]
        return None

    def run(self, prog):
        for o in prog:
            self.exec_obj(o)

    def exec_obj(self, o):
        if isinstance(o, Name):
            v = self.look(o)
            if v is not None:
                if isinstance(v, tuple) and v and v[0] == "proc":
                    self.run(v[1])
                else:
                    self.st.append(v)
                return
            f = getattr(self, "op_" + {"[": "mark", "]": "array", "<<": "mark", ">>": "dictend"}.get(o, o), None)
            if f is None:
                raise ValueError(f"PostScript operator not understood: {o}")
            self.counts[o] = self.counts.get(o, 0) + 1
            f()
        else:
            self.st.append(o)

    def pop(self, n=1):
        v = self.st[-n:]; del self.st[-n:]
        return v if n > 1 else v[0]

    # -- stack, dictionaries, control
    def op_mark(self): self.st.append("MARK")
    def op_array(self):
        i = len(self.st) - 1 - self.st[::-1].index("MARK")
        a = self.st[i + 1:]; del self.st[i:]; self.st.append(list(a))
    def op_dictend(self):
        i = len(self.st) - 1 - self.st[::-1].index("MARK")
        a = self.st[i + 1:]; del self.st[i:]; self.st.append(dict(zip(a[::2], a[1::2])))
    def op_dict(self): self.pop(); self.st.append({})
    def op_begin(self): self.dicts.append(self.pop())
    def op_end(self): self.dicts.pop()
    def op_def(self): k, v = self.pop(2); self.dicts[-1][str(k)] = v
    def op_bind(self): pass
    def op_exch(self): a, b = self.pop(2); self.st += [b, a]
    def op_roll(self):
        n, j = self.pop(2); j %= n
        if j: self.st[-n:] = self.st[-j:] + self.st[-n:-j]
    def op_exec(self):
        p = self.pop(); self.run(p[1])
    # -- matrices
    def op_matrix(self): self.st.append([1, 0, 0, 1, 0, 0])
    def op_currentmatrix(self): self.pop(); self.st.append(list(self.ctm))
    def op_setmatrix(self): self.ctm = tuple(self.pop())
    def op_concat(self): self.ctm = mul(self.ctm, tuple(self.pop()))
    # -- paths (points go through the matrix when they are added, as PostScript does)
    def pt(self, x, y): m = self.ctm; return (m[0]*x + m[2]*y + m[4], m[1]*x + m[3]*y + m[5])
    def op_newpath(self): self.path = []
    def op_moveto(self): x, y = self.pop(2); self.path.append(("M",) + self.pt(x, y))
    def op_lineto(self): x, y = self.pop(2); self.path.append(("L",) + self.pt(x, y))
    def op_curveto(self):
        v = self.pop(6); self.path.append(("C",) + self.pt(v[0], v[1]) + self.pt(v[2], v[3]) + self.pt(v[4], v[5]))
    def op_closepath(self): self.path.append(("Z",))
    def rl(self):
        p = self.c.beginPath()
        for s in self.path:
            if s[0] == "M": p.moveTo(s[1], s[2])
            elif s[0] == "L": p.lineTo(s[1], s[2])
            elif s[0] == "C": p.curveTo(*s[1:])
            else: p.close()
        return p
    def op_fill(self): self.c.drawPath(self.rl(), stroke=0, fill=1, fillMode=1); self.path = []
    def op_eofill(self): self.c.drawPath(self.rl(), stroke=0, fill=1, fillMode=0); self.path = []
    def op_stroke(self): self.c.drawPath(self.rl(), stroke=1, fill=0); self.path = []
    def op_clip(self): self.c.clipPath(self.rl(), stroke=0, fill=0, fillMode=1)
    def op_eoclip(self): self.c.clipPath(self.rl(), stroke=0, fill=0, fillMode=0)
    # -- graphics state
    def op_gsave(self): self.c.saveState(); self.gstack.append((self.ctm, list(self.path)))
    def op_grestore(self): self.c.restoreState(); self.ctm, self.path = self.gstack.pop()
    def op_setrgbcolor(self):
        r, g, b = self.pop(3); assert all(0 <= v <= 1 for v in (r, g, b)); self.c.setFillColorRGB(r, g, b); self.c.setStrokeColorRGB(r, g, b)
    def op_setlinewidth(self): self.c.setLineWidth(self.pop())
    def op_setlinecap(self): self.c.setLineCap(self.pop())
    def op_setlinejoin(self): self.c.setLineJoin(self.pop())
    def op_setmiterlimit(self): self.c.setMiterLimit(self.pop())
    def op_setdash(self):
        a, ph = self.pop(2); assert not a or sum(a) > 0; self.c.setDash(a, ph)
    def op_showpage(self): pass


def header(eps: bytes):
    text = eps.decode("ascii")
    assert text.startswith("%!PS-Adobe-3.0 EPSF-3.0\n")
    bb = [int(v) for v in re.search(r"^%%BoundingBox: (-?\d+) (-?\d+) (-?\d+) (-?\d+)$", text, re.M).groups()]
    hi = [float(v) for v in re.search(r"^%%HiResBoundingBox: (\S+) (\S+) (\S+) (\S+)$", text, re.M).groups()]
    return text, bb, hi


def render(eps: bytes):
    """The EPS run and drawn into a PDF the size of its bounding box: (pdf bytes, the interpreter)."""
    from reportlab.pdfgen import canvas as rl
    text, bb, hi = header(eps)
    assert max(len(l) for l in text.split("\n")) <= 255
    buf = io.BytesIO()
    c = rl.Canvas(buf, pagesize=(hi[2], hi[3]))
    ps = PS(c)
    ps.run(parse(tokens(text)))
    assert not ps.st and not ps.gstack and len(ps.dicts) == 1, (ps.st[:5], len(ps.gstack), len(ps.dicts))
    c.showPage(); c.save()
    return buf.getvalue(), ps
