"""アニメーションステートの図。1 つのレイヤーのステートと遷移を示し、操作を信号で伝える。データは変えない。"""

from math import hypot

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QContextMenuEvent, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QMenu, QWidget

from ..core.states import ANY
from .theme import color

WIDTH, HEIGHT = 156, 54
EDGE = 12               # この幅の縁から、遷移を引き出す
STEP = 10               # 置く位置の刻み
DRAG = 16               # 右ボタンを押したまま、これだけ動かすとスクロールとする
FLASH = 24              # 使った遷移を強調するフレーム数
LABEL_WIDTH = 170
MIME = "application/x-spritemaster-animation"


def near(point, a, b):
    """点と線分の距離。"""
    size = (b.x()-a.x())**2+(b.y()-a.y())**2 or 1
    rate = max(0, min(1, ((point.x()-a.x())*(b.x()-a.x())+(point.y()-a.y())*(b.y()-a.y()))/size))
    spot = a+(b-a)*rate
    return hypot(spot.x()-point.x(), spot.y()-point.y())


def crossing(rect, inside, outside):
    """rect の中の点から外の点へ向かう線が、縁と交わる位置。"""
    delta, rates = outside-inside, [1.]
    for size, start, low, high in ((delta.x(), inside.x(), rect.left(), rect.right()),
                                   (delta.y(), inside.y(), rect.top(), rect.bottom())):
        if size:
            rates.append(((high if size > 0 else low)-start)/size)
    return inside+delta*min(rate for rate in rates if rate >= 0)


class Graph(QWidget):
    """選択は None、("state", ID)、("edge", (元, 先), 同じ向きの何本目か) のどれか。"""

    chosen = Signal(object)
    state_added = Signal(object, int, int)      # アニメーション（なしは None）と位置
    edge_added = Signal(str, str)
    moved = Signal(str, int, int)
    command = Signal(str, str)                  # 操作の名前と、対象のステート
    pasted = Signal(int, int)
    removed = Signal()

    def __init__(self):
        super().__init__()
        self.row = self.machine = self.choice = None
        self.titles, self.notes, self.animations = {}, {}, {}
        self.describe = lambda transition: ""
        self.hint, self.can_paste = "", False
        self.used = None                        # 最後に使った遷移の番号と時刻
        self.scale, self.origin, self.fitting = 1., QPointF(80, 60), True
        self.any_wanted, self.any_place = False, None
        self.mode, self.held, self.carried, self.hover = None, None, None, None
        self.press, self.mouse, self.shift = QPointF(), QPointF(), QPointF()
        self.panning = None                     # スクロールを始めたボタン
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(240, 160)

    # --- 位置

    def nodes(self):
        """{ステートか *: 枠}。動かしている間は、仮の位置を使う。"""
        if not self.row:
            return {}
        found = {s["id"]: QRectF(s["x"], s["y"], WIDTH, HEIGHT) for s in self.row["states"]}
        if self.any_wanted or any(t["from"] == ANY for t in self.row["transitions"]):
            left = min((rect.left() for rect in found.values()), default=0)
            top = min((rect.top() for rect in found.values()), default=0)
            found[ANY] = QRectF(*(self.any_place or (left, top-110)), WIDTH, HEIGHT)
        if self.carried and self.held in found:
            found[self.held].moveTo(*self.carried)
        return found

    def edges(self):
        """{(元, 先): [遷移の番号]}"""
        found = {}
        for index, item in enumerate(self.row["transitions"] if self.row else ()):
            found.setdefault((item["from"], item["to"]), []).append(index)
        return found

    def scene(self, point):
        return (QPointF(point)-self.origin)/self.scale

    @staticmethod
    def line(key, nodes):
        """矢印が通る点。往復の 2 本は、重ならないよう進む向きの左へずらす。"""
        a, b = nodes[key[0]], nodes[key[1]]
        if key[0] == key[1]:
            left, right, top = a.left()+40, a.right()-40, a.top()
            return [QPointF(left, top), QPointF(left, top-26), QPointF(right, top-26), QPointF(right, top)]
        start, end = a.center(), b.center()
        length = hypot(end.x()-start.x(), end.y()-start.y()) or 1
        side = QPointF((end.y()-start.y())/length, -(end.x()-start.x())/length)*11
        return [crossing(a, start+side, end+side), crossing(b, end+side, start+side)]

    def node_at(self, point):
        return next((name for name, rect in reversed(self.nodes().items()) if rect.contains(point)), None)

    def edge_at(self, point):
        nodes = self.nodes()
        for key in self.edges():
            points = self.line(key, nodes)
            if min(near(point, a, b) for a, b in zip(points, points[1:])) < 9/self.scale:
                return key
        return None

    def on_border(self, name, point):
        return not self.nodes()[name].adjusted(EDGE, EDGE, -EDGE, -EDGE).contains(point)

    def fit(self):
        self.fitting = True
        self.update()

    def fit_now(self):
        self.fitting, area = False, QRectF()
        for rect in self.nodes().values():
            area |= rect
        if area.isEmpty():
            self.scale, self.origin = 1., QPointF(80, 60)
            return
        area.adjust(-50, -50, 50, 50)
        self.scale = max(.3, min(1.4, self.width()/area.width(), self.height()/area.height()))
        self.origin = QPointF(self.width()/2, self.height()/2)-area.center()*self.scale

    def resizeEvent(self, event):
        """タイムラインを出して低くなったとき、選んだものが隠れないようにする。"""
        if self.choice and not self.fitting and event.size().height() < event.oldSize().height():
            nodes, keys = self.nodes(), [self.choice[1]] if self.choice[0] == "state" else self.choice[1]
            if all(key in nodes for key in keys):
                bottom = max(nodes[key].bottom() for key in keys)*self.scale+self.origin.y()
                self.origin.setY(self.origin.y()-max(0, bottom+20-self.height()))

    # --- 描画

    def paintEvent(self, event):
        if self.fitting and self.row:
            self.fit_now()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), color("canvas"))
        if self.row:
            painter.translate(self.origin)
            painter.scale(self.scale, self.scale)
            self.paint_grid(painter)
            nodes = self.nodes()
            playing = self.playing()
            labels = [self.paint_edge(painter, key, items, nodes) for key, items in self.edges().items()]
            if self.mode == "connect":
                self.paint_arrow(painter, [nodes[self.held].center(), self.scene(self.mouse)],
                                 QPen(color("key_active"), 2, Qt.PenStyle.DashLine))
            for name, rect in nodes.items():
                self.paint_node(painter, name, rect, playing)
            for label in labels:
                self.paint_label(painter, *label)
            painter.resetTransform()
        if self.hint:
            painter.setPen(color("message"))
            painter.drawText(self.rect().adjusted(20, 20, -20, -20),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.hint)
        painter.end()

    def playing(self):
        """このレイヤーの再生。"""
        if self.machine is None:
            return None
        return next((item for item in self.machine.layers if item.data["layer"] == self.row["layer"]), None)

    def paint_grid(self, painter):
        first, last = self.scene(QPointF(0, 0)), self.scene(QPointF(self.width(), self.height()))
        painter.setPen(QPen(color("grid"), 0))
        for step in range(int(first.x()//60), int(last.x()//60)+1):
            painter.drawLine(QPointF(step*60, first.y()), QPointF(step*60, last.y()))
        for step in range(int(first.y()//60), int(last.y()//60)+1):
            painter.drawLine(QPointF(first.x(), step*60), QPointF(last.x(), step*60))

    def paint_edge(self, painter, key, items, nodes):
        """矢印を描き、後で重ねる文字の (位置, 文字, 色) を返す。"""
        chosen = self.choice is not None and self.choice[:2] == ("edge", key)
        used = (self.machine is not None and self.used is not None and self.used[0] in items
                and self.machine.now-self.used[1] < FLASH)
        tone = color("event" if used else "key_active" if chosen else "accent" if self.hover == key else "row_off")
        points = self.line(key, nodes)
        self.paint_arrow(painter, points, QPen(tone, 4 if used else 3 if chosen else 2))
        text = self.describe(self.row["transitions"][items[0]])
        text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, LABEL_WIDTH)
        if len(items) > 1:
            text += f"　ほか {len(items)-1}"
        # 往復と交差で重ならないよう、元のステートの近くに置く
        a, b = points[-3:-1] if len(points) > 2 else points
        return a*.5+b*.5 if len(points) > 2 else a*.7+b*.3, text, tone

    @staticmethod
    def paint_label(painter, middle, text, tone):
        width = painter.fontMetrics().horizontalAdvance(text)+10
        box = QRectF(middle.x()-width/2, middle.y()-10, width, 20)
        painter.setPen(QPen(tone, 1))
        painter.setBrush(color("canvas"))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(color("text"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    @staticmethod
    def paint_arrow(painter, points, pen):
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(points))
        a, b = points[-2:]
        along = (b-a)/(hypot(b.x()-a.x(), b.y()-a.y()) or 1)
        side = QPointF(-along.y(), along.x())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pen.color())
        painter.drawPolygon(QPolygonF([b, b-along*13+side*6, b-along*13-side*6]))

    def paint_node(self, painter, name, rect, playing):
        first, chosen = name == self.row["initial"], self.choice == ("state", name)
        current = playing is not None and playing.state["id"] == name
        edge = "event" if current else "key_active" if chosen else "checked_edge" if first else "button_edge"
        painter.setBrush(color("checked" if first else "button"))
        painter.setPen(QPen(color(edge), 3 if chosen or current else 1.5))
        painter.drawRoundedRect(rect, 6, 6)
        font = self.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(color("button_text"))

        def write(text, top, bottom):
            text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()-12))
            painter.drawText(rect.adjusted(6, top, -6, bottom), Qt.AlignmentFlag.AlignCenter, text)

        if name == ANY:
            write("どのステートからでも", 0, 0)
        else:
            write(self.titles.get(name, name), 6, -26)
        font.setBold(False)
        painter.setFont(font)
        if name != ANY:
            painter.setPen(color("label"))
            write(self.notes.get(name, ""), 25, -8)
        if current:
            at, length = playing.position(self.machine.now), playing.length
            bar = QRectF(rect.left()+8, rect.bottom()-8, rect.width()-16, 4)
            painter.fillRect(bar, color("bar_off"))
            painter.fillRect(QRectF(bar.left(), bar.top(), bar.width()*(at/length if length else 0), 4), color("event"))
        if chosen and current:
            painter.setPen(QPen(color("key_active"), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 8, 8)
        if self.hover == name and self.mode is None and self.on_border(name, self.scene(self.mouse)):
            path = QPainterPath()
            path.addRoundedRect(rect, 6, 6)
            path.addRect(rect.adjusted(EDGE, EDGE, -EDGE, -EDGE))
            tone = color("key_active")
            tone.setAlpha(90)
            painter.fillPath(path, tone)

    # --- 操作

    def choose(self, choice):
        self.choice = choice
        self.chosen.emit(choice)
        self.update()

    def cancel(self):
        """ドラッグをやめて、始める前に戻す。"""
        if self.mode == "pan":
            self.origin = self.shift
            self.unsetCursor()
        self.mode = self.held = self.carried = None
        self.update()

    def mousePressEvent(self, event):
        if not self.row or self.mode:
            return
        self.press = self.mouse = event.position()
        point = self.scene(self.press)
        name = self.node_at(point)
        if event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            # 右は、しきい値まで動かすとスクロール、動かさずに離すとメニューとする
            self.mode, self.shift = "right" if event.button() == Qt.MouseButton.RightButton else "pan", QPointF(self.origin)
            self.hover, self.panning = None, event.button()
            if self.mode == "pan":
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.LeftButton and name is not None:
            self.held = name
            if self.on_border(name, point):
                self.mode = "connect"
            else:
                self.mode, self.shift = "move", point-self.nodes()[name].topLeft()
                self.choose(("state", name) if name != ANY else None)
        elif event.button() == Qt.MouseButton.LeftButton:
            key = self.edge_at(point)
            if key is None or self.choice is None or self.choice[:2] != ("edge", key):
                self.choose(("edge", key, 0) if key else None)
        self.update()

    def mouseMoveEvent(self, event):
        if not self.row:
            return
        self.mouse = event.position()
        point = self.scene(self.mouse)
        moved = self.mouse-self.press
        if self.mode == "right" and moved.x()**2+moved.y()**2 >= DRAG**2:
            self.mode = "pan"
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self.mode in ("pan", "right"):
            if self.mode == "pan":
                self.origin = self.shift+moved
            self.update()
            return
        if self.mode == "move" and (self.carried or (self.mouse-self.press).manhattanLength() > 3):
            place = point-self.shift
            self.carried = tuple(round(v/STEP)*STEP for v in (place.x(), place.y()))
        self.hover = self.node_at(point) or self.edge_at(point)
        border = isinstance(self.hover, str) and self.on_border(self.hover, point)
        self.setCursor(Qt.CursorShape.CrossCursor if border and self.mode is None or self.mode == "connect" else
                       Qt.CursorShape.PointingHandCursor if self.hover else Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, event):
        mode, name, place = self.mode, self.held, self.carried
        button = {"right": Qt.MouseButton.RightButton, "pan": self.panning}.get(mode, Qt.MouseButton.LeftButton)
        if mode is None or event.button() != button:
            return
        target = self.node_at(self.scene(event.position())) if mode == "connect" else None
        self.mode = self.held = self.carried = None
        if mode == "pan":
            self.unsetCursor()
        elif mode == "right":
            self.show_menu(event.position(), event.globalPosition().toPoint())
        elif mode == "connect" and target == name:
            self.choose(("state", name) if name != ANY else None)       # 縁を押しただけなら、選ぶ
        elif target not in (None, ANY):
            self.edge_added.emit(name, target)
        elif mode == "move" and place:
            if name == ANY:
                self.any_place = place
            else:
                self.moved.emit(name, *place)
        self.update()

    def leaveEvent(self, event):
        self.hover = None
        self.update()

    def wheelEvent(self, event):
        point = self.scene(event.position())
        self.scale = max(.3, min(2.5, self.scale*1.15**(event.angleDelta().y()/120)))
        self.origin = event.position()-point*self.scale
        self.update()

    def corner(self, point):
        """点を中心に置くときの、左上の位置。"""
        return round((point.x()-WIDTH/2)/STEP)*STEP, round((point.y()-HEIGHT/2)/STEP)*STEP

    def menu(self, point):
        """図の中の位置に合う操作の一覧。"""
        name, key, menu = self.node_at(point), self.edge_at(point), QMenu(self)
        if name == ANY:
            return menu
        if name is not None:
            self.choose(("state", name))
            for text, code in (("最初のステートにする", "initial"), ("ここから再生", "play"), ("コピー", "copy"),
                               ("複製", "duplicate"), ("削除", "delete")):
                menu.addAction(text).triggered.connect(lambda _, c=code: self.command.emit(c, name))
        elif key is not None:
            self.choose(("edge", key, 0))
            menu.addAction("遷移を削除").triggered.connect(lambda: self.removed.emit())
        else:
            place = self.corner(point)
            add = menu.addMenu("ステートを追加")
            for animation, text in [*self.animations.items(), (None, "なし（再生しない）")]:
                add.addAction(text).triggered.connect(lambda _, a=animation: self.state_added.emit(a, *place))
            menu.addAction("貼り付け").triggered.connect(lambda: self.pasted.emit(*place))
            menu.actions()[-1].setEnabled(self.can_paste)
            menu.addAction("「どのステートからでも」を置く").triggered.connect(lambda: self.put_any(place))
        return menu

    def put_any(self, place):
        self.any_wanted, self.any_place = True, place
        self.update()

    def show_menu(self, point, place):
        menu = self.menu(self.scene(point))
        if menu.actions():
            menu.exec(place)

    def contextMenuEvent(self, event):
        # マウスでは、スクロールと区別するため、ボタンを離したときに開く
        if self.row and self.mode is None and event.reason() != QContextMenuEvent.Reason.Mouse:
            self.show_menu(QPointF(event.pos()), event.globalPos())

    def dragEnterEvent(self, event):
        if self.row and event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        key = bytes(event.mimeData().data(MIME)).decode()
        event.acceptProposedAction()
        self.state_added.emit(key, *self.corner(self.scene(event.position())))
