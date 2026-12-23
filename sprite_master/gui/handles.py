"""挙動のプレビュー上の補助線とハンドル。"""

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QObject, Signal
from PySide6.QtGui import QPen

from ..core.model import Problem
from . import theme

REACH = 72       # 方向を示す線の長さ（画面 px）
APART = 20       # 重なりやすい点どうしを離す距離（画面 px）
GRAB = 9         # ハンドルをつかめる半径（画面 px）
HINT = dict(radius="半径", inner="内側の半径", corner="幅と高さ", direction="方向", spread="広がり",
            offset="発生位置", origin="発生原点")


class Handles(QObject):
    changed = Signal()
    moved_origin = Signal()

    def __init__(self, preview):
        super().__init__(preview)
        self.preview = preview
        self.active = None
        self.moved = False

    def origin(self):
        w, h = self.preview.canvas_size()
        return np.array(self.preview.session.play.origin or (w/2, h/2), float)

    def center(self, e):
        return self.origin()+[e["offset"]["x"], e["offset"]["y"]]

    def tip(self, e, angle, reach):
        base = self.preview.screen(self.center(e))
        radians = math.radians(angle)
        return base+QPointF(math.cos(radians)*reach, -math.sin(radians)*reach)

    def points(self):
        """操作できる点を、重なったときに優先する順で返す。"""
        play = self.preview.session.play
        e = play.emitter_of()
        screen = self.preview.screen
        result = []
        if e:
            base, shape, start = self.center(e), e["shape"], e["initial"]
            if shape["type"] == "Circle":
                # 半径が小さくても、中心の点と重ならない位置に置く。
                near = APART/self.preview.zoom
                result.append(("radius", screen(base+[max(near, shape["radius"]), 0])))
                result.append(("inner", screen(base-[max(near, shape["innerRadius"]), 0])))
            elif shape["type"] == "Rectangle":
                near = APART/self.preview.zoom
                result.append(("corner", screen(base+[max(near, shape["width"]/2), max(near, shape["height"]/2)])))
            if start["directionMode"] == "Fixed":
                result.append(("direction", self.tip(e, start["direction"], REACH)))
                result.append(("spread", self.tip(e, start["direction"]+start["spread"], REACH*.7)))
            result.append(("offset", screen(base)))
        result.append(("origin", screen(self.origin())+QPointF(0, APART)))
        return result

    def paint(self, painter):
        e = self.preview.session.play.emitter_of()
        points = dict(self.points())
        if e:
            self.paint_shape(painter, e)
        for name, point in points.items():
            if name == "origin":
                painter.setPen(QPen(theme.color("anchor"), 2))
                center = point-QPointF(0, APART)
                painter.drawLine(center-QPointF(9, 0), center+QPointF(9, 0))
                painter.drawLine(center-QPointF(0, 9), point-QPointF(0, 4))
                painter.drawRect(QRectF(point.x()-4, point.y()-4, 8, 8))
            else:
                painter.setPen(QPen(theme.color("pivot"), 2))
                painter.setBrush(theme.color("canvas"))
                painter.drawEllipse(point, 4, 4)
                painter.setBrush(Qt.BrushStyle.NoBrush)

    def paint_shape(self, painter, e):
        base, zoom = self.preview.screen(self.center(e)), self.preview.zoom
        shape, start = e["shape"], e["initial"]
        painter.setPen(QPen(theme.color("pivot"), 1, Qt.PenStyle.DashLine))
        if shape["type"] == "Circle":
            for radius in (shape["radius"], shape["innerRadius"]):
                if radius:
                    painter.drawEllipse(base, radius*zoom, radius*zoom)
        elif shape["type"] == "Rectangle":
            w, h = shape["width"]*zoom, shape["height"]*zoom
            painter.drawRect(QRectF(base.x()-w/2, base.y()-h/2, w, h))
        if start["directionMode"] != "Fixed":
            return
        angle, spread = start["direction"], start["spread"]
        painter.drawLine(base, self.tip(e, angle-spread, REACH*.7))
        painter.drawLine(base, self.tip(e, angle+spread, REACH*.7))
        reach = REACH*.7
        # Qt の円弧は 1/16 度単位。
        painter.drawArc(QRectF(base.x()-reach, base.y()-reach, reach*2, reach*2),
                        round((angle-spread)*16), round(spread*32))
        painter.setPen(QPen(theme.color("pivot"), 2))
        painter.drawLine(base, self.tip(e, angle, REACH))

    def press(self, pos):
        if self.preview.session.mode != "Behavior" or not self.preview.guides:
            return False
        near = [(math.dist(point.toTuple(), pos.toTuple()), name) for name, point in self.points()]
        near = [row for row in near if row[0] <= GRAB]
        if not near:
            return False
        shortest = min(near)[0]
        self.active = next(name for distance, name in near if distance <= shortest+.5)
        self.start, self.moved = pos, False
        self.base = self.origin()
        self.preview.notice.emit(HINT[self.active])
        return True

    def move(self, pos):
        if not self.moved and math.dist(self.start.toTuple(), pos.toTuple()) < 3:
            return
        self.moved = True
        preview = self.preview
        session = preview.session
        try:
            if self.active == "origin":
                point = self.base+preview.logical(pos)-preview.logical(self.start)
                session.play.move_origin(np.round(point) if preview.integer_snap else point, preview.canvas_size())
            else:
                session.stage_operations([self.operation(pos)])
            preview.request()
            self.changed.emit()
        except Problem as exc:
            preview.problem.emit(str(exc))

    def operation(self, pos):
        preview = self.preview
        play = preview.session.play
        e = play.emitter_of(preview.session.doc)
        # 変更前の設定と押した位置を基準とし、つかんだだけでは値が動かないようにする。
        delta, first = (preview.logical(p)-self.center(e) for p in (pos, self.start))
        stretch = math.hypot(*delta)-math.hypot(*first)
        digits = 0 if preview.integer_snap else 4

        def value(number, low=0):
            return max(low, round(float(number), digits))

        name = self.active
        if name == "offset":
            point = delta-first+[e["offset"]["x"], e["offset"]["y"]]
            values = dict(offset=dict(x=value(point[0], -1e9), y=value(point[1], -1e9)))
        elif name == "radius":
            radius = value(e["shape"]["radius"]+stretch)
            values = dict(shape=dict(type="Circle", radius=radius, innerRadius=min(radius, e["shape"]["innerRadius"])))
        elif name == "inner":
            values = dict(shape=e["shape"] | dict(innerRadius=min(e["shape"]["radius"], value(e["shape"]["innerRadius"]+stretch))))
        elif name == "corner":
            width, height = ([e["shape"]["width"], e["shape"]["height"]]+(np.abs(delta)-np.abs(first))*2)
            values = dict(shape=dict(type="Rectangle", width=value(width), height=value(height)))
        else:
            angle = math.degrees(math.atan2(delta[1], delta[0]))
            if name == "direction":
                values = dict(initial=dict(direction=round(angle, digits) % 360))
            else:
                gap = abs((angle-e["initial"]["direction"]+180) % 360-180)
                values = dict(initial=dict(spread=value(gap)))
        return dict(type="SetEmitter", behaviorId=play.behavior, emitterId=play.emitter, values=values)

    def release(self):
        name, self.active = self.active, None
        if not self.moved:
            return
        if name == "origin":
            self.moved_origin.emit()
            return
        session = self.preview.session
        try:
            session.commit()
        except Problem as exc:
            session.cancel()
            self.preview.problem.emit(str(exc))
        self.preview.request()
        self.changed.emit()
