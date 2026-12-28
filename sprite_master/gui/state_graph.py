"""アニメーションステートの図。1 つのレイヤーのステートと遷移を示し、操作を信号で伝える。データは変えない。"""

from math import hypot

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QContextMenuEvent, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QMenu, QWidget

from ..core.states import ANY
from .theme import color
from .tips import finder

WIDTH, HEIGHT = 156, 54
EDGE = 12               # この幅の縁から、遷移を引き出す
STEP = 10               # 置く位置の刻み
DRAG = 16               # 右ボタンを押したまま、これだけ動かすとスクロールとする
FLASH = 24              # 使った遷移を強調するフレーム数
LABEL_WIDTH, LABEL_HEIGHT = 170, 16
LABEL_SMALLER = 4       # 矢印の文字を、ほかの文字より小さくする分
NODE_SMALLER = 2        # ステートの中の文字を、ほかの文字より小さくする分（px）
MIME = "application/x-spritemaster-animation"
BORDER_TIP = "ドラッグすると、遷移の矢印を引けます"
LEGEND = 26             # 図の下端の、色の見方の高さ
FILLS = dict(once="once_fill", loop="loop_fill", still="still_fill")      # 種類ごとの、箱の中の色
# 色の見方。(ステートか, 配色の名前, 説明)
KINDS = ((True, "once", "1 回だけ再生"), (True, "loop", "ループ"), (True, "still", "再生しない"),
         (False, "once", "自動"), (False, "signal", "アニメの変数"), (False, "loop", "指示を待つ"),
         (False, "still", "再生しないものから"))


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
    traced = Signal(object)                     # (元, 先)。変数をオンにしている場所を示す

    def __init__(self):
        super().__init__()
        self.row = self.machine = self.choice = None
        self.titles, self.notes, self.animations = {}, {}, {}
        self.source_tip = lambda key: ""        # 矢印の変数をオンにしている場所の説明
        self.labels, self.pressed = {}, None    # 矢印の文字の枠と、左ボタンで最後に押した矢印
        self.signals = set()                    # グループの中のステートが、アニメーションイベントでオンにする変数
        self.describe = lambda transition: ""
        self.hint, self.can_paste = "", False
        self.used = None                        # 最後に使った遷移の番号と時刻
        self.scale, self.origin, self.fitting = 1., QPointF(80, 60), True
        self.any_wanted, self.any_place = False, None
        self.mode, self.held, self.carried, self.hover = None, None, None, None
        self.press, self.mouse, self.shift = QPointF(), QPointF(), QPointF()
        self.tipped = None                      # 縁の説明を出しているステート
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

    def state_kind(self, state):
        """ステートの種類を、配色の名前で返す。アニメーションがなければ、再生しないものとする。"""
        return "still" if state["animation"] not in self.animations else "loop" if state.get("loop") else "once"

    def edge_kind(self, item):
        """遷移の種類を、配色の名前で返す。条件がなければ自動で、アニメーションがオンにする変数だけならその変数で移る。"""
        source = next((s for s in self.row["states"] if s["id"] == item["from"]), None)
        if source is not None and self.state_kind(source) == "still":
            return "still"
        return "once" if not item.get("conditions") else "signal" if self.by_signal(item) else "loop"

    def by_signal(self, item):
        """ゲームの指示がなくても、アニメーションがオンにする変数だけで条件がそろうか。"""
        return bool(item.get("conditions")) and all(c["parameter"] in self.signals for c in item["conditions"])

    def edge_text(self, item):
        """矢印に添える文字。色が見分けられなくても、何で移るかが分かるようにする。"""
        return ("自動: " if not item.get("conditions") else "アニメ: " if self.by_signal(item) else "指示: ")+self.describe(item)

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

    def label_at(self, point):
        """文字の札が指す矢印。札は図のいちばん手前にある。"""
        return next((key for key, box in reversed(self.labels.items()) if box.contains(point) and key in self.edges()), None)

    def edge_at(self, point):
        if key := self.label_at(point):
            return key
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

    def show_node(self, name):
        """ステートが図の外に隠れていれば、全体を表示する。"""
        rect = self.nodes()[name]
        area = QRectF(rect.topLeft()*self.scale+self.origin, rect.size()*self.scale)
        if not QRectF(0, 0, self.width(), self.height()-LEGEND).contains(area):
            self.fit()

    def fit_now(self):
        self.fitting, area = False, QRectF()
        for rect in self.nodes().values():
            area |= rect
        if area.isEmpty():
            self.scale, self.origin = 1., QPointF(80, 60)
            return
        area.adjust(-50, -50, 50, 50)
        height = self.height()-LEGEND
        self.scale = max(.3, min(1.4, self.width()/area.width(), height/area.height()))
        self.origin = QPointF(self.width()/2, height/2)-area.center()*self.scale

    def resizeEvent(self, event):
        """タイムラインを出して低くなったとき、選んだものが隠れないようにする。"""
        if self.choice and not self.fitting and event.size().height() < event.oldSize().height():
            nodes, keys = self.nodes(), [self.choice[1]] if self.choice[0] == "state" else self.choice[1]
            if all(key in nodes for key in keys):
                bottom = max(nodes[key].bottom() for key in keys)*self.scale+self.origin.y()
                self.origin.setY(self.origin.y()-max(0, bottom+20+LEGEND-self.height()))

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
            painter.setFont(self.label_font())
            labels = [self.paint_edge(painter, key, items, nodes) for key, items in self.edges().items()]
            if self.mode == "connect":
                self.paint_arrow(painter, [nodes[self.held].center(), self.scene(self.mouse)],
                                 QPen(color("key_active"), 2, Qt.PenStyle.DashLine))
            for name, rect in nodes.items():
                self.paint_node(painter, name, rect, playing)
            painter.setFont(self.label_font())
            self.labels = {key: self.paint_label(painter, *label) for key, label in zip(self.edges(), labels)}
            painter.resetTransform()
            if nodes:
                self.paint_legend(painter)
        if self.hint:
            painter.setPen(color("message"))
            painter.drawText(self.rect().adjusted(20, 20, -20, -20),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.hint)
        painter.end()

    def label_font(self, smaller=LABEL_SMALLER):
        font = QFont(self.font())
        if font.pixelSize() > 0:
            font.setPixelSize(font.pixelSize()-smaller)
        else:
            font.setPointSizeF(font.pointSizeF()-smaller*.75)
        return font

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
        kinds = list(dict.fromkeys(self.edge_kind(self.row["transitions"][n]) for n in items))
        points = self.line(key, nodes)
        # 種類の色を保つため、選択などは外側の縁取りで示す
        halo = "event" if used else "key_active" if chosen else "accent" if self.hover == key else None
        if halo:
            painter.setPen(QPen(color(halo), 8 if used else 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawPolyline(QPolygonF(points))
        tone = color(kinds[0])
        self.paint_arrow(painter, points, QPen(tone, 3, Qt.PenStyle.DotLine if kinds[0] == "still" else Qt.PenStyle.SolidLine))
        if len(kinds) > 1:              # 種類の違う遷移をまとめた矢印は、2 色の縞にする
            stripe = QPen(color(kinds[1]), 3, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.FlatCap)
            stripe.setDashPattern([4, 4])
            painter.setPen(stripe)
            painter.drawPolyline(QPolygonF(points[:-1]+[points[-1]*.9+points[-2]*.1]))
        text = self.edge_text(self.row["transitions"][items[0]])
        text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, LABEL_WIDTH)
        if len(items) > 1:
            text += f"　ほか {len(items)-1}"
        a, b = points[-3:-1] if len(points) > 2 else points
        middle = a*.5+b*.5 if len(points) > 2 else self.label_place(
            a, b, painter.fontMetrics().horizontalAdvance(text)+10, [nodes[name] for name in key])
        return middle, text, color(halo) if halo else tone

    @staticmethod
    def label_place(a, b, width, rects):
        """文字の札の中心。往復と交差で重ならないよう、元のステートの近くに置く。

        ステートに重なるなら先へずらし、間が狭くて収まらなければ、矢印を隠さないよう線の外側へ離す。
        """
        def free(point):
            box = QRectF(point.x()-width/2, point.y()-LABEL_HEIGHT/2, width, LABEL_HEIGHT).adjusted(-3, -3, 3, 3)
            return not any(box.intersects(rect) for rect in rects)

        for part in (.3, .4, .5, .6, .7):
            if free(a*(1-part)+b*part):
                return a*(1-part)+b*part
        length = hypot(b.x()-a.x(), b.y()-a.y()) or 1
        away = QPointF(b.y()-a.y(), a.x()-b.x())/length        # 往復の 2 本が離れる向き
        middle = a*.5+b*.5
        return next((middle+away*step for step in range(16, 160, 4) if free(middle+away*step)), middle)

    def paint_legend(self, painter):
        """色の見方。図の下端に重ねる。"""
        painter.setFont(self.font())
        back = color("canvas")
        back.setAlpha(225)
        middle, x = self.height()-LEGEND/2, 10
        painter.fillRect(QRectF(0, self.height()-LEGEND, self.width(), LEGEND), back)
        for node, kind, text in KINDS:
            style = Qt.PenStyle.DotLine if kind == "still" else Qt.PenStyle.SolidLine
            if node:
                painter.setPen(QPen(color(kind), 1.5, style))
                painter.setBrush(color(FILLS[kind]))
                painter.drawRoundedRect(QRectF(x, middle-6, 20, 12), 3, 3)
            else:
                self.paint_arrow(painter, [QPointF(x, middle), QPointF(x+26, middle)], QPen(color(kind), 3, style))
            x += 26 if node else 32
            painter.setPen(color("label"))
            width = painter.fontMetrics().horizontalAdvance(text)
            painter.drawText(QRectF(x, middle-10, width+4, 20), Qt.AlignmentFlag.AlignVCenter, text)
            x += width+18

    @staticmethod
    def paint_label(painter, middle, text, tone, back="canvas", ink="text", height=LABEL_HEIGHT):
        width = painter.fontMetrics().horizontalAdvance(text)+10
        box = QRectF(middle.x()-width/2, middle.y()-height/2, width, height)
        painter.setPen(QPen(tone, 1))
        painter.setBrush(color(back))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(color(ink))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        return box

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

    @staticmethod
    def paint_motion(painter, rect, text):
        """アニメーションの名前を、フィルムの絵を左に添えて中央に書く。"""
        metrics, width, height, gap = painter.fontMetrics(), 16, 11, 5
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()-width-gap))
        left = rect.center().x()-(width+gap+metrics.horizontalAdvance(text))/2
        ink = painter.pen().color()
        top = rect.center().y()-height/2
        # 縦に送るフィルムの 1 コマ。左右の帯に送り穴を開け、間のコマは薄く塗る
        film = QPainterPath()
        film.setFillRule(Qt.FillRule.OddEvenFill)
        for x in (left, left+width-3.5):
            film.addRect(QRectF(x, top, 3.5, height))
            for n in range(4):
                film.addRect(QRectF(x+.9, top+.7+n*2.75, 1.7, 1.4))
        painter.fillPath(film, ink)
        frame = QColor(ink)
        frame.setAlpha(110)
        painter.fillRect(QRectF(left+3.5, top, width-7, height), frame)
        painter.drawText(QRectF(left+width+gap, rect.top(), rect.right()-left-width-gap+2, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    def paint_node(self, painter, name, rect, playing):
        first, chosen = name == self.row["initial"], self.choice == ("state", name)
        current = playing is not None and playing.state["id"] == name
        state = next((s for s in self.row["states"] if s["id"] == name), None)
        kind = self.state_kind(state) if state else None
        edge = "event" if current else "key_active" if chosen else kind or "button_edge"
        painter.setBrush(color(FILLS.get(kind, "button")))
        painter.setPen(QPen(color(edge), 3 if chosen or current else 2,
                            Qt.PenStyle.DotLine if kind == "still" and not (chosen or current) else Qt.PenStyle.SolidLine))
        painter.drawRoundedRect(rect, 6, 6)
        font = self.label_font(NODE_SMALLER)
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
            if kind == "still":
                write(self.notes.get(name, ""), 25, -8)
            else:
                self.paint_motion(painter, rect.adjusted(6, 25, -6, -8), self.notes.get(name, ""))
        if first:                       # 種類の色と重ならないよう、左上の札で示す
            self.paint_label(painter, rect.topLeft()+QPointF(26, 0), "最初", color("label"), "first", "first_text", 18)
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

    def show_tip(self, name):
        """ステートの縁か、矢印の札の説明を出す。None なら消す。同じ場所で動かしている間は、出し直さない。"""
        if name == self.tipped:
            return
        self.tipped, tips = name, finder(self)
        if name is not None:
            border = isinstance(name, str)
            rect = self.nodes()[name] if border else self.labels[name]
            corner = rect.topLeft()*self.scale+self.origin
            tips.show(self, BORDER_TIP if border else self.source_tip(name), QRectF(corner, rect.size()*self.scale).toRect())
        elif tips.target is self:
            tips.hide()

    def mousePressEvent(self, event):
        self.show_tip(None)
        if not self.row or self.mode:
            return
        self.press = self.mouse = event.position()
        point = self.scene(self.press)
        name = None if self.label_at(point) else self.node_at(point)
        self.pressed = None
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
            key = self.pressed = self.edge_at(point)
            if key is None or self.choice is None or self.choice[:2] != ("edge", key):
                self.choose(("edge", key, 0) if key else None)
        self.update()

    def mouseDoubleClickEvent(self, event):
        """矢印なら、変数をオンにしている場所を示す。1 回目の押下で図が動くことがあるため、そのとき押した矢印を使う。"""
        key, near_ = self.pressed, (event.position()-self.press).manhattanLength() < 12
        if event.button() == Qt.MouseButton.LeftButton and self.mode is None and near_ and key in self.edges():
            self.show_tip(None)
            self.traced.emit(key)
        else:
            self.mousePressEvent(event)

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
        label = self.label_at(point)
        self.hover = label or self.node_at(point) or self.edge_at(point)
        border = isinstance(self.hover, str) and self.on_border(self.hover, point)
        self.show_tip(self.hover if (border or label) and self.mode is None else None)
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
        self.show_tip(None)
        self.hover = None
        self.update()

    def wheelEvent(self, event):
        self.show_tip(None)
        point = self.scene(event.position())
        self.scale = max(.3, min(2.5, self.scale*1.15**(event.angleDelta().y()/120)))
        self.origin = event.position()-point*self.scale
        self.update()

    def corner(self, point):
        """点を中心に置くときの、左上の位置。"""
        return round((point.x()-WIDTH/2)/STEP)*STEP, round((point.y()-HEIGHT/2)/STEP)*STEP

    def menu(self, point):
        """図の中の位置に合う操作の一覧。"""
        key, menu = self.edge_at(point), QMenu(self)
        name = None if self.label_at(point) else self.node_at(point)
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
