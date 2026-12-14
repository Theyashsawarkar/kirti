"""A small line chart drawn as vectors (Gsk paths, no Cairo): one line per
site, a dashed average, and a hover crosshair with the day's numbers."""
from gi.repository import Gdk, Graphene, Gsk, Gtk


def _rgba(hexc, a=1.0):
    c = Gdk.RGBA()
    c.parse(hexc)
    c.alpha = a
    return c


class LineChart(Gtk.Widget):
    """series: [(hex colour, [values])]; labels: x labels (same length); avg: optional dashed line;
    marks: [(index, hex colour)] dots along the top; top: the y scale's top."""

    def __init__(self, series, labels=(), height=120, avg=None, marks=(), fmt=str, on_click=None, top=None, soft=False):
        super().__init__()
        self.soft = soft          # smooth curves, a soft fill under each line and a dot on today (Home's tiles)
        self.series, self.labels, self.avg, self.marks, self.fmt = series, list(labels), avg, list(marks), fmt
        self.top = top            # the y scale's top (the labels beside the chart use the same), else the highest value
        self.hover = None
        self.set_size_request(-1, height)
        self.set_hexpand(True)
        m = Gtk.EventControllerMotion()
        m.connect("motion", lambda _c, x, _y: self._hover(x))
        m.connect("leave", lambda _c: self._hover(None))
        self.add_controller(m)
        if on_click:   # a click on a day: on_click(index of that day)
            g = Gtk.GestureClick()
            g.connect("released", lambda _g, _n, x, _y: (self._hover(x), on_click(self.hover) if self.hover is not None else None))
            self.add_controller(g)
            self.set_cursor(Gdk.Cursor.new_from_name("pointer"))

    def _n(self):
        return max((len(v) for _, v in self.series), default=0)

    def _hover(self, x):
        n = self._n()
        if x is None or n < 2:
            self.hover = None
        else:
            w = self.get_width() - 12
            self.hover = max(0, min(n - 1, round((x - 6) / max(1, w) * (n - 1))))
            parts = [f"{self.labels[self.hover]}" if self.labels else ""]
            parts += [f"{name}: {self.fmt(v[self.hover])}" for (_, v), name in zip(self.series, getattr(self, "names", []))]
            self.set_tooltip_text("\n".join(p for p in parts if p))
        self.queue_draw()

    def do_snapshot(self, snap):
        w, h, n = self.get_width(), self.get_height(), self._n()
        if n < 2 or w < 10:
            return
        top = self.top or max([1] + [max(v) for _, v in self.series if v] + ([self.avg] if self.avg else []))
        x = lambda i: 6 + i * (w - 12) / (n - 1)
        y = lambda v: 6 + (h - 12) * (1 - v / top)
        grid = Gsk.Stroke.new(1)
        for frac in ((1,) if self.soft else (0, 0.5, 1)):
            pb = Gsk.PathBuilder.new()
            pb.move_to(6, 6 + (h - 12) * frac)
            pb.line_to(w - 6, 6 + (h - 12) * frac)
            snap.append_stroke(pb.to_path(), grid, _rgba("#ffffff", 0.06))
        if self.avg:
            pb = Gsk.PathBuilder.new()
            pb.move_to(6, y(self.avg))
            pb.line_to(w - 6, y(self.avg))
            dash = Gsk.Stroke.new(1)
            dash.set_dash([3, 3])
            snap.append_stroke(pb.to_path(), dash, _rgba("#ffffff", 0.22))
        line = Gsk.Stroke.new(2)
        line.set_line_cap(Gsk.LineCap.ROUND)
        line.set_line_join(Gsk.LineJoin.ROUND)
        for colour, vals in reversed(self.series) if self.soft else self.series:   # soft: the first series on top
            if len(vals) < 2:
                continue
            def trace(pb, vals=vals):
                pb.move_to(x(0), y(vals[0]))
                for i, v in enumerate(vals[1:], 1):
                    if self.soft:   # a curve: control points at the midpoint, level with each end (no overshoot)
                        mx = (x(i - 1) + x(i)) / 2
                        pb.cubic_to(mx, y(vals[i - 1]), mx, y(v), x(i), y(v))
                    else:
                        pb.line_to(x(i), y(v))
                return pb
            path = trace(Gsk.PathBuilder.new()).to_path()
            if self.soft:   # the area under the line, fading down
                fb = trace(Gsk.PathBuilder.new())
                fb.line_to(x(n - 1), h - 6)
                fb.line_to(x(0), h - 6)
                fb.close()
                snap.push_fill(fb.to_path(), Gsk.FillRule.WINDING)
                top_c, bottom_c = Gsk.ColorStop(), Gsk.ColorStop()
                top_c.offset, top_c.color = 0, _rgba(colour, 0.20)
                bottom_c.offset, bottom_c.color = 1, _rgba(colour, 0.0)
                snap.append_linear_gradient(Graphene.Rect().init(0, 0, w, h), Graphene.Point().init(0, 6),
                                            Graphene.Point().init(0, h - 6), [top_c, bottom_c])
                snap.pop()
            snap.append_stroke(path, line, _rgba(colour))
            if self.soft:   # today
                pb = Gsk.PathBuilder.new()
                pb.add_circle(Graphene.Point().init(x(n - 1), y(vals[-1])), 3.5)
                snap.append_fill(pb.to_path(), Gsk.FillRule.WINDING, _rgba(colour))
        for i, colour in self.marks:   # dots on top: a post went out that day
            pb = Gsk.PathBuilder.new()
            pb.add_circle(Graphene.Point().init(x(i), 4), 3)
            snap.append_fill(pb.to_path(), Gsk.FillRule.WINDING, _rgba(colour))
        if self.hover is not None:
            pb = Gsk.PathBuilder.new()
            pb.move_to(x(self.hover), 4)
            pb.line_to(x(self.hover), h - 4)
            snap.append_stroke(pb.to_path(), Gsk.Stroke.new(1), _rgba("#ffffff", 0.35))
            for colour, vals in self.series:
                if self.hover < len(vals):
                    pb = Gsk.PathBuilder.new()
                    pb.add_circle(Graphene.Point().init(x(self.hover), y(vals[self.hover])), 4)
                    snap.append_fill(pb.to_path(), Gsk.FillRule.WINDING, _rgba(colour))


def _round_rect(snap, x, y, w, h, r, colour):
    if w <= 0 or h <= 0:
        return
    pb = Gsk.PathBuilder.new()
    rr = Gsk.RoundedRect()
    rr.init_from_rect(Graphene.Rect().init(x, y, w, h), min(r, w / 2, h / 2))
    pb.add_rounded_rect(rr)
    snap.append_fill(pb.to_path(), Gsk.FillRule.WINDING, colour)


class PairBars(Gtk.Widget):
    """Groups of two bars side by side (e.g. each week: sent, accepted), one scale for all; the last
    group drawn brightest. pairs: [(a, b)]; colours: (a's, b's); tips: a line per group."""

    def __init__(self, pairs, colours, tips=(), height=70):
        super().__init__()
        self.pairs, self.colours, self.tips = list(pairs), colours, list(tips)
        self.set_size_request(-1, height)
        self.set_hexpand(True)
        m = Gtk.EventControllerMotion()
        m.connect("motion", lambda _c, x, _y: self._tip(x))
        self.add_controller(m)

    def _tip(self, x):
        if self.tips and self.pairs:
            i = max(0, min(len(self.pairs) - 1, int(x / max(1, self.get_width()) * len(self.pairs))))
            self.set_tooltip_text(self.tips[i])

    def do_snapshot(self, snap):
        w, h, n = self.get_width(), self.get_height(), len(self.pairs)
        if not n or w < 10:
            return
        top = max([1] + [v for p in self.pairs for v in p])
        gw = w / n
        bw = min(26, gw * 0.3)
        for i, (a, b) in enumerate(self.pairs):
            x0 = i * gw + (gw - 2 * bw - 4) / 2
            alpha = 1.0 if i == n - 1 else 0.6
            for j, v in enumerate((a, b)):
                bh = max(3, v / top * (h - 2)) if v else 3
                c = _rgba(self.colours[j], alpha if v else 0.12)
                _round_rect(snap, x0 + j * (bw + 4), h - bh, bw, bh, 6, c)


class SplitBar(Gtk.Widget):
    """One thin bar split in two by share (LinkedIn's part, then X's)."""

    def __init__(self, a, b, colours, height=6):
        super().__init__()
        self.a, self.b, self.colours = a, b, colours
        self.set_size_request(-1, height)
        self.set_hexpand(True)

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        tot = self.a + self.b
        if not tot or w < 4:
            _round_rect(snap, 0, 0, w, h, h / 2, _rgba("#ffffff", 0.08))
            return
        wa = (w - (2 if self.a and self.b else 0)) * self.a / tot
        _round_rect(snap, 0, 0, wa, h, h / 2, _rgba(self.colours[0]))
        if self.b:
            _round_rect(snap, wa + (2 if self.a else 0), 0, w - wa - (2 if self.a else 0), h, h / 2, _rgba(self.colours[1]))
