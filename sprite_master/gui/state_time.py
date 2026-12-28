"""選んだ遷移のタイムライン。元と先のアニメーションを上下の帯で示し、タイミングとブレンドを動かす。

時刻の計算は core の Trial の値を使う。データは変えず、動かした値を信号で伝える。
"""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import color

LEFT, RIGHT = 130, 16       # 名前を示す幅と、右の余白
RULER = 18
TOP, LOW, BAND = 30, 84, 30
HANDLE = 73                 # ブレンドの長さを変えるつまみの高さ
LIMIT = 600


class TransitionTime(QWidget):
    """動かせるのは、先の帯（start）、ブレンドの端（blend）、再生位置（head）。"""

    moved = Signal(str, int)            # start は遷移する時刻、blend はブレンドの値
    released = Signal()
    headed = Signal(float)

    def __init__(self):
        super().__init__()
        self.trial = self.item = self.head = self.held = self.span = None
        self.names, self.events = ("", ""), ((), ())
        self.movable = self.editable = False
        self.message = ""
        self.setMouseTracking(True)
        self.setMinimumSize(240, 146)

    def show_trial(self, trial, item, names, events, editable, message=""):
        """names は (ステート, アニメーション) の名前の、元と先の組。events はそれぞれの [(時刻, 名前)]。"""
        self.trial, self.item, self.names, self.events = trial, item, names, events
        self.editable, self.message = editable, message
        # 「すぐ」は試す時刻だけを変えるため、読み取り専用でも動かせる
        self.movable = trial is not None and trial.at is not None and (
            item["when"] == "Immediate" or item["when"] == "Marker" and editable) and trial.length > 0
        self.update()

    # --- 位置

    def range(self):
        """示す時刻の範囲。動かしている間は変えない。"""
        if self.span:
            return self.span
        t = self.trial
        return min(0, t.begin), max(t.length, t.end, t.start+t.target_length)+4

    def x(self, frame):
        low, high = self.range()
        return LEFT+(frame-low)*(self.width()-LEFT-RIGHT)/(high-low)

    def frame(self, x):
        low, high = self.range()
        return low+(x-LEFT)*(high-low)/max(1, self.width()-LEFT-RIGHT)

    def block(self, start, end, top):
        left, right = self.x(start), self.x(end)
        return QRectF(left, top, max(2, right-left), BAND)

    def part(self, point):
        if self.trial is None or self.trial.at is None or point.x() < LEFT-8:
            return None
        t = self.trial
        edge = self.x(t.at+abs(t.blend))
        if self.editable and abs(point.x()-edge) < 9 and abs(point.y()-HANDLE) < 11:
            return "blend"
        shown = self.block(t.start, max(t.start+t.target_length, t.start+1), LOW)
        if self.movable and (shown.contains(point) or abs(point.x()-self.x(t.at)) < 6 and point.y() > RULER):
            return "start"
        return "head"

    # --- 描画

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), color("cells"))
        if self.trial is None or self.trial.at is None:
            painter.setPen(color("message"))
            painter.drawText(self.rect().adjusted(12, 0, -12, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            painter.end()
            return
        t = self.trial
        self.paint_ruler(painter)
        left, right = self.x(t.at), self.x(t.at+abs(t.blend))
        zone = color("key_active")
        zone.setAlpha(60)
        painter.fillRect(QRectF(left, RULER, right-left, self.height()-RULER), zone)
        self.paint_band(painter, 0, TOP, 0, t.length, "row_off", self.trial.source, t.begin, t.at+max(0, t.blend))
        self.paint_band(painter, 1, LOW, t.start, t.target_length, "bar", self.trial.target, t.start, self.range()[1])
        painter.setPen(QPen(color("key_active"), 2))
        painter.drawLine(QPointF(left, RULER), QPointF(left, self.height()))
        if t.blend:
            painter.setPen(QPen(color("key_active"), 2, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(right, RULER), QPointF(right, self.height()))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("key_active" if self.editable else "row_off"))
        painter.drawEllipse(QPointF(right, HANDLE), 6, 6)
        self.paint_note(painter, right)
        if self.head is not None:
            painter.setPen(QPen(color("playhead"), 2))
            painter.drawLine(QPointF(self.x(self.head), RULER-6), QPointF(self.x(self.head), self.height()))
        painter.end()

    def paint_ruler(self, painter):
        low, high = self.range()
        # 数字が重ならない間隔を選ぶ
        step = next((n for n in (5, 10, 30, 60, 120, 300) if n*(self.width()-LEFT-RIGHT)/(high-low) >= 32), 600)
        for frame in range(int(-(-low//step))*step, int(high)+1, step):
            painter.setPen(QPen(color("cell_line"), 1))
            painter.drawLine(QPointF(self.x(frame), RULER), QPointF(self.x(frame), self.height()))
            painter.setPen(color("header_text"))
            painter.drawText(QPointF(self.x(frame)+2, RULER-5), str(frame))

    def paint_band(self, painter, side, top, start, length, tone, state, first, last):
        """1 本の帯。ループと「なし」は、続けて使う間も薄く示す。"""
        name, title = self.names[side]
        metrics = painter.fontMetrics()
        painter.setPen(color("label"))
        painter.drawText(QRectF(8, top, LEFT-16, BAND), Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(name, Qt.TextElideMode.ElideRight, LEFT-16))
        painter.setPen(Qt.PenStyle.NoPen)
        repeated = state.get("loop") or not length
        if repeated and last > first:
            faint = color(tone)
            faint.setAlpha(90)
            painter.setBrush(faint)
            painter.drawRect(self.block(first, last, top))
        painter.setBrush(color(tone))
        band = self.block(start, start+length, top)
        if length:
            painter.drawRoundedRect(band, 4, 4)
        else:
            band = self.block(first, last, top)
        painter.save()
        painter.setClipRect(QRectF(LEFT, 0, self.width()-LEFT, self.height()))
        painter.setPen(color("playhead"))
        text = QRectF(band.left()+8, top, max(band.width(), metrics.horizontalAdvance(title)+30), BAND)
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter, title+("  ↻" if state.get("loop") else ""))
        for frame, label in self.events[side]:
            x = self.x(start+frame)
            chosen = not side and self.item["when"] == "Marker" and label == self.item["marker"] and frame == self.trial.marker
            painter.setPen(QPen(color("key_active" if chosen else "event"), 3 if chosen else 2))
            painter.drawLine(QPointF(x, top), QPointF(x, top+BAND+3))
            painter.drawText(QPointF(x+4, top+BAND+13), label)
        painter.restore()

    def paint_note(self, painter, right):
        """ブレンドの長さ。つまみの近くの、空いている側に示す。"""
        size = self.trial.blend
        text = (f"{'遅らせてつなぐ' if size < 0 else 'ブレンド'} {abs(size)} f（{abs(size)/60:.2f} 秒）" if size else "すぐに切り替え")
        width = painter.fontMetrics().horizontalAdvance(text)+10
        left = right+10 if right+10+width < self.width() else right-10-width
        box = QRectF(left, HANDLE-9, width, 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("cells"))
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(color("text"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    # --- 操作

    def cancel(self):
        self.held = self.span = None
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.held = self.part(event.position())
        if self.held:
            self.span = self.range()
            self.grabbed = self.frame(event.position().x()), self.trial.at, self.trial.blend
            if self.held == "head":
                self.seek(event.position().x())

    def seek(self, x):
        self.headed.emit(max(self.trial.begin, min(self.trial.end, self.frame(x))))

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.held is None:
            part = self.part(event.position())
            self.setCursor(Qt.CursorShape.SizeHorCursor if part in ("blend", "start") else Qt.CursorShape.ArrowCursor)
            return
        begun, at, blend = self.grabbed
        shift = round(self.frame(x)-begun)
        if self.held == "head":
            self.seek(x)
        elif self.held == "blend":
            # 符号は「遅らせてつなぐ」で変えるため、つまみでは保つ
            size = max(int(blend < 0), min(LIMIT, abs(blend)+shift))
            self.moved.emit("blend", -size if blend < 0 else size)
        else:
            self.moved.emit("start", max(0, min(int(self.trial.length), at+shift)))

    def mouseReleaseEvent(self, event):
        if self.held and event.button() == Qt.MouseButton.LeftButton:
            changed = self.held != "head"
            self.cancel()
            if changed:
                self.released.emit()
