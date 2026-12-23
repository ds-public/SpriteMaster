"""表示倍率や市松模様を編集画素から分離する。"""

import numpy as np
from PySide6.QtCore import QElapsedTimer, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from ..core.structure import edit
from ..core.painting import region

from ..core.model import Problem, color_at
from .panels import RightPan, checker
from . import theme


CYCLE = (QColor(255, 0, 0), QColor(0, 255, 0), QColor(0, 0, 255))
FADE = .5


def cursor_color(seconds):
    """赤、透明、緑、透明、青、透明の順に、FADE 秒ずつ滑らかに変わる色。"""
    step, rest = divmod(seconds/FADE, 1)
    color = QColor(CYCLE[(int(step)+1)//2 % 3])
    color.setAlphaF(rest if int(step) % 2 else 1-rest)
    return color


DASH = 6                                # 選択範囲の点線の、線と間隔の長さ


def paint_selection(painter, rect, view):
    """選択範囲を、黒で縁取った白い点線と四隅の四角で囲む。線は境界の両側に 1 ピクセルずつ置く。"""
    left, top, right, bottom = rect.x(), rect.y(), rect.x()+rect.width(), rect.y()+rect.height()
    marks = []
    # 拡大すると辺が非常に長くなるため、見える部分の点線だけを作る
    for x in range(left+max(0, view.left()-left)//(2*DASH)*2*DASH, min(right, view.right()+1), 2*DASH):
        marks += [QRect(x, y-1, min(DASH, right-x), 2) for y in (top, bottom)]
    for y in range(top+max(0, view.top()-top)//(2*DASH)*2*DASH, min(bottom, view.bottom()+1), 2*DASH):
        marks += [QRect(x-1, y, 2, min(DASH, bottom-y)) for x in (left, right)]
    half = max(2, min(4, min(rect.width(), rect.height())//4))      # 狭い範囲では、中を隠さないよう小さくする
    corners = [QRect(x-half, y-half, 2*half, 2*half) for x in (left, right) for y in (top, bottom)]
    for group in (marks, corners):
        for mark in group:
            painter.fillRect(mark.adjusted(-1, -1, 1, 1), QColor("black"))
        for mark in group:
            painter.fillRect(mark, QColor("white"))


ZOOMS = [.125, .25, .5, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64]


def level(value, direction=0, *, levels=ZOOMS):
    if direction > 0:
        return next((z for z in levels if z > value), levels[-1])
    return next((z for z in reversed(levels) if z < value or not direction and z == value), levels[0])


class Canvas(QWidget):
    picked = Signal(str)
    cursor_info = Signal(str)
    pointed = Signal(str)                    # 指しているピクセルの座標と色。外に出たら空
    changed = Signal()
    zoomed = Signal(float)

    def __init__(self):
        super().__init__()
        self.session = None
        self.pan = None
        self.right_pan = None
        self.space = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tool = "Stroke"
        self.size_px = 1
        self.grid = self.offset_x = self.offset_y = 0
        self.filled = self.blend = self.mx = self.my = False
        self.selection = self.floating = self.origin = self.dragging = None
        self.reference = None
        self.paths = []
        self.clip = None
        self.axis = None
        self.end_color = "#FFFFFFFF"
        self.pen = "#FFFF0000"
        self.zoom = 1
        self.tile = checker()
        self.setMouseTracking(True)
        self.setMinimumSize(100, 100)
        self.hover = None
        self.clock = QElapsedTimer()
        self.blink = QTimer(self, interval=33)
        self.blink.timeout.connect(self.refresh_cursor)

    def attach(self, session):
        if getattr(self, "target", None) != (session, session.image):
            self.end_right_pan()
            self.selection = self.floating = self.origin = self.dragging = None
            self.offset_x = self.offset_y = 0
            self.reference = None
        self.target = session, session.image
        self.session = session
        self.zoom = getattr(session, "edit_zoom", self.initial_zoom())
        self.zoomed.emit(self.zoom)
        self.update()

    def frame(self):
        return self.session.view()

    def area(self):
        h, w = self.session.pixels.shape[:2]
        w, h = round(w * self.zoom), round(h * self.zoom)
        return QRect((self.width() - w) // 2-self.offset_x, (self.height() - h) // 2-self.offset_y, w, h)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), theme.color("canvas"))
            if not self.session or self.session.pixels is None:
                painter.setPen(theme.color("message"))
                message = "画像付きの要素を選択してください" if self.session else "スプライトを開いてください"
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, message)
                return
            pixels = self.frame()
            h, w = pixels.shape[:2]
            image = QImage(pixels.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
            rect = self.area()
            painter.drawTiledPixmap(rect, self.tile)
            painter.setPen(theme.color("image_edge"))
            painter.drawRect(rect.adjusted(-1, -1, 0, 0))
            painter.drawImage(rect, image)
            if self.reference:
                painter.setOpacity(.4)
                painter.drawImage(rect, self.reference)
                painter.setOpacity(1.)
            if self.grid:
                painter.setPen(QColor(40, 66, 95, 65))
                for x in range(rect.left(), rect.right() + 1, max(1, round(self.zoom*self.grid))):
                    painter.drawLine(x, rect.top(), x, rect.bottom())
                for y in range(rect.top(), rect.bottom() + 1, max(1, round(self.zoom*self.grid))):
                    painter.drawLine(rect.left(), y, rect.right(), y)
            if self.selection:
                paint_selection(painter, self.selection_rect(), self.rect())
            cursor = self.cursor_rect()
            if cursor:
                painter.setPen(cursor_color(self.clock.elapsed()/1000))
                painter.drawRect(cursor)
        except Problem as exc:
            painter.setPen(theme.color("notice"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(exc))
        finally:
            painter.end()

    def selection_rect(self):
        r, area = self.selection, self.area()
        left, top = round(r["x"]*self.zoom), round(r["y"]*self.zoom)
        right, bottom = round((r["x"]+r["width"])*self.zoom), round((r["y"]+r["height"])*self.zoom)
        return QRect(area.x()+left, area.y()+top, right-left, bottom-top)

    def cursor_rect(self):
        """指しているピクセルを囲む枠。ピクセルを隠さないよう、グリッド線と同じ位置に置く。"""
        cell = self.pixel_at(self.hover) if self.hover else None
        if cell is None:
            return None
        area = self.area()
        left, top = (round(n*self.zoom) for n in cell)
        right, bottom = (round((n+1)*self.zoom) for n in cell)
        return QRect(area.x()+left, area.y()+top, max(2, right-left), max(2, bottom-top))

    def refresh_cursor(self):
        rect = self.cursor_rect()
        if rect:
            self.update(rect.adjusted(-1, -1, 2, 2))

    def set_hover(self, pos):
        self.refresh_cursor()
        self.hover = pos
        self.refresh_cursor()
        if pos is None:
            self.pointed.emit("")
            self.blink.stop()
        elif not self.blink.isActive():
            self.clock.start()
            self.blink.start()

    def leaveEvent(self, event):
        self.set_hover(None)
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.set_hover(None)
        super().hideEvent(event)

    def initial_zoom(self):
        if self.session is None or self.session.pixels is None:
            return 1
        h, w = self.session.pixels.shape[:2]
        return level(min(48, (self.width()-8)/w, (self.height()-8)/h))

    def resizeEvent(self, event):
        if self.session and not hasattr(self.session, "edit_zoom"):
            self.zoom = self.initial_zoom()
            self.zoomed.emit(self.zoom)
        if hasattr(self, "adjust_bars"):
            self.adjust_bars()

    def zoom_to(self, target, point=None):
        if not self.session or self.session.pixels is None:
            return
        point = point or self.rect().center()
        pos = point-self.area().topLeft()
        x, y = pos.x()/self.zoom, pos.y()/self.zoom
        if target == "selection" and self.selection:
            r = self.selection
            x, y = r["x"]+r["width"]/2, r["y"]+r["height"]/2
            target = level(min(self.width()/r["width"], self.height()/r["height"]))
        elif isinstance(target, str):
            h, w = self.session.pixels.shape[:2]
            target = level(min(self.width()/w, self.height()/h))
            x, y = w/2, h/2
        self.zoom = self.session.edit_zoom = target
        self.zoomed.emit(target)
        area = self.area()
        self.bars[0].setValue(round(self.offset_x+area.x()+x*target-point.x()))
        self.bars[1].setValue(round(self.offset_y+area.y()+y*target-point.y()))
        self.update()

    def wheelEvent(self, event):
        if self.right_pan:
            return
        if event.angleDelta().y():
            self.zoom_to(level(self.zoom, event.angleDelta().y()), event.position().toPoint())

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Space:
            self.space = True
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()
            return
        dirs = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if key in dirs and self.selection:
            if self.floating is None:
                self.origin = self.selection
                self.floating = self.session.pixels[region(self.session.pixels, self.origin)].copy()
            dx, dy = dirs[key]
            n = 8 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self.float_at(self.selection["x"]+n*dx, self.selection["y"]+n*dy)
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space = False
        super().keyReleaseEvent(event)

    def point(self, event):
        return self.pixel_at(event.position().toPoint())

    def pixel_at(self, pos):
        if self.session and self.session.pixels is not None and self.area().contains(pos):
            relative = pos - self.area().topLeft()
            return int(relative.x() // self.zoom), int(relative.y() // self.zoom)
        return None

    def end_right_pan(self):
        self.right_pan = None
        self.unsetCursor()

    def cancel(self):
        self.end_right_pan()
        self.dragging = self.origin = self.selection = self.floating = None
        if self.session:
            self.session.cancel()
        self.update()

    def finish(self):
        if self.dragging:
            return False
        if self.floating is not None:
            if not self.commit():
                return False
            self.cancel()
        return True

    def commit(self):
        try:
            self.session.commit()
        except Problem as exc:
            if QMessageBox.question(self, "履歴", str(exc)) != QMessageBox.StandardButton.Yes:
                self.cancel()
                self.changed.emit()
                return False
            self.session.commit(True)
        self.changed.emit()
        if self.session.warnings:
            self.cursor_info.emit(" / ".join(self.session.warnings))
        return True

    def stage(self, *ops):
        s = self.session
        s.cancel()
        s.warnings = []
        ctx = dict(buffers={"clip": self.floating}, warnings=s.warnings)
        doc = s.doc
        try:
            for op in ops:
                doc, _ = edit(doc, dict(op, image=s.image), None, [], ctx)
            s.pending = doc
        except Problem as exc:
            self.cancel()
            self.cursor_info.emit(str(exc))
            return
        self.update()
        self.changed.emit()

    def float_at(self, x, y):
        h, w = self.floating.shape[:2]
        self.selection = dict(x=x, y=y, width=w, height=h)
        ops = [dict(type="ClearRegion", rect=self.origin)] if self.origin else []
        self.stage(*ops, dict(type="PasteRegion", buffer="clip", x=x, y=y, blend=self.blend))

    def command(self, action):
        if not self.session or self.session.pixels is None or self.dragging:
            return
        s = self.session
        r = self.selection
        clipboard = QApplication.clipboard()
        if action == "Deselect":
            if self.finish():
                self.cancel()
            return
        if action == "Paste":
            self.setFocus()
            if not self.finish():
                return
            image = clipboard.image().convertToFormat(QImage.Format.Format_RGBA8888)
            if image.isNull():
                return
            self.floating = np.frombuffer(image.bits(), np.uint8).reshape(image.height(), image.width(), 4).copy()
            if self.clip is not None and self.clip_key == clipboard.mimeData():
                self.floating = self.clip.copy()
            self.float_at((r or {}).get("x", 0), (r or {}).get("y", 0))
            return
        value = self.floating if self.floating is not None else s.pixels[region(s.pixels, r)]
        h, w = value.shape[:2]
        if action in ("Copy", "Cut"):
            self.clip = value.copy()
            clipboard.setImage(QImage(self.clip.data, w, h, w*4, QImage.Format.Format_RGBA8888).copy())
            self.clip_key = clipboard.mimeData()
            if action == "Copy":
                return
        if action in ("Clear", "Cut"):
            if self.floating is not None:
                r = self.origin
                self.cancel()
            if r:
                self.stage(dict(type="ClearRegion", rect=r))
                self.commit()
            return
        if action == "All":
            if self.finish():
                h, w = s.pixels.shape[:2]
                self.selection = dict(x=0, y=0, width=w, height=h)
                self.update()
            return
        if not r:
            self.stage(dict(type="FlipRegion", axis=action) if action in ("X", "Y")
                       else dict(type="RotateRegion", degrees=action))
            self.commit()
        else:
            if self.floating is None:
                self.origin = r
            self.floating = (np.flip(value, 1 if action == "X" else 0) if action in ("X", "Y")
                             else np.rot90(value, action//90)).copy()
            self.float_at(r["x"], r["y"])

    def mouseMoveEvent(self, event):
        self.set_hover(event.position().toPoint())
        if self.right_pan:
            self.right_pan.move(event.position())
            return
        if self.pan:
            point, values = self.pan
            delta = point-event.position().toPoint()
            for bar, start, shift in zip(self.bars, values, (delta.x(), delta.y())):
                bar.setValue(start+shift)
            return
        point = self.point(event)
        if point:
            color = color_at(self.session.view(), *point)
            self.pointed.emit(f"X {point[0]}    Y {point[1]}     {color}")
        else:
            self.pointed.emit("")
        if not self.dragging:
            return
        pos = event.position().toPoint()-self.area().topLeft()
        x, y = int(pos.x()//self.zoom), int(pos.y()//self.zoom)
        a, b = self.paths[0]
        if self.dragging == "Move":
            if self.floating is None:
                if (x, y) == (a, b):
                    return
                self.origin = self.selection
                self.floating = self.session.pixels[region(self.session.pixels, self.origin)].copy()
            self.float_at(x-self.offset[0], y-self.offset[1])
            return
        if self.dragging == "Select":
            h, w = self.session.pixels.shape[:2]
            x, y = max(0, min(x, w-1)), max(0, min(y, h-1))
        if self.dragging in ("Line", "Rectangle", "Ellipse"):
            dx, dy = x-a, y-b
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                length = max(abs(dx), abs(dy))
                if self.dragging == "Line" and min(abs(dx), abs(dy)) < length*.41421356:
                    if abs(dx) > abs(dy):
                        y = b
                    else:
                        x = a
                else:
                    x, y = a+(length if dx >= 0 else -length), b+(length if dy >= 0 else -length)
            if self.dragging != "Line" and event.modifiers() & Qt.KeyboardModifier.AltModifier:
                if not dx and not dy:
                    return
                a, b = 2*a-x, 2*b-y
        rect = dict(x=min(x, a), y=min(y, b), width=abs(x-a)+1, height=abs(y-b)+1)
        if self.dragging == "Select":
            self.selection = rect
            self.update()
            return
        op = dict(type=self.dragging, color=self.pen, size=self.size_px, blend=self.blend,
                  mirrorX=self.mx, mirrorY=self.my)
        if self.dragging in ("Stroke", "Erase"):
            if (x, y) != self.paths[-1]:
                self.paths.append((x, y))
            op["points"] = [dict(x=i, y=j) for i, j in self.paths]
        elif self.dragging == "Fill":
            op.update(x=a, y=b)
        elif self.dragging == "Line":
            op.update(x1=a, y1=b, x2=x, y2=y)
        elif self.dragging == "Gradient":
            op.update(rect=rect, startColor=self.pen, endColor=self.end_color,
                      axis=self.axis or ("X" if rect["width"] >= rect["height"] else "Y"))
        else:
            op.update(rect, filled=self.filled)
        self.stage(op)

    def focusOutEvent(self, event):
        self.end_right_pan()
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        self.setFocus()
        if self.right_pan:
            return
        if event.button() == Qt.MouseButton.RightButton:
            if self.session and not self.pan and not self.dragging:
                self.right_pan = RightPan(self, event.position())
                self.pick_point = self.point(event)
            return
        if self.session and self.session.playing:
            self.session.begin_edit()
            self.changed.emit()
        if event.button() == Qt.MouseButton.MiddleButton or self.space:
            self.pan = event.position().toPoint(), [b.value() for b in self.bars]
            return
        point = self.point(event)
        r = self.selection
        if not point:
            self.finish()
            return
        x, y = point
        if self.tool == "Pick" or (event.modifiers() & Qt.KeyboardModifier.AltModifier and self.tool not in ("Rectangle", "Ellipse")):
            self.picked.emit(color_at(self.session.view(), x, y))
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.paths = [point]
        if r and r["x"] <= x < r["x"]+r["width"] and r["y"] <= y < r["y"]+r["height"]:
            self.dragging = "Move"
            self.offset = x-r["x"], y-r["y"]
            return
        if self.floating is not None:
            self.finish()
            return
        self.selection = None
        self.dragging = self.tool
        self.mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            gesture = self.right_pan
            if gesture:
                gesture.move(event.position())
                self.end_right_pan()
                if gesture.dragged or not self.session:
                    return
                if self.selection:
                    self.command("Deselect")
                elif self.pick_point is not None:
                    self.picked.emit(color_at(self.session.view(), *self.pick_point))
            return
        self.pan = None
        if self.dragging in ("Rectangle", "Ellipse") and event.modifiers() & Qt.KeyboardModifier.AltModifier and self.point(event) == self.paths[0]:
            self.picked.emit(color_at(self.session.pixels, *self.paths[0]))
            self.cancel()
            return
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            self.mouseMoveEvent(event)
            kind, self.dragging = self.dragging, None
            if kind and kind not in ("Move", "Select"):
                self.commit()
