"""世代照合付きの基本姿勢プレビューと画面座標での選択。"""

import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import Qt, Signal, QTimer, QPointF, QRectF
from PySide6.QtGui import QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget, QMenu, QMessageBox

from ..core.model import Problem, Snapshot
from ..core.rendering import draw
from ..core.scene import Scene, pair, snap, xy
from ..core.motion import evaluate, duration
from ..core.particle_scene import ParticleScene
from ..core.particles import solo
from .canvas import ZOOMS, level
from .handles import Handles
from .inspector import snap_transform
from .panels import RightPan
from . import theme

_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview")
PREVIEW_ZOOMS = tuple(zoom for zoom in ZOOMS if .25 <= zoom <= 16)
PREVIEW_SIZE = (1920, 1080)
PREVIEW_LIMIT = 2560                       # 画面に描く各辺の上限


def draw_preview(scene, options):
    if options.get("additive") or options.get("background") is not None:
        return draw(scene, **options)
    _, _, width, height = scene.screen
    result = np.zeros((height, width, 4), np.uint8)
    if scene.geometry:
        left, bottom, right, top = scene.geometry
        box = max(0, left), max(0, bottom), min(width, right), min(height, top)
        x0, y0, x1, y1 = box
        if x0 < x1 and y0 < y1:
            result[height-y1:height-y0, x0:x1] = draw(scene, box, **options)
    return result


def compute(doc, size, options):
    options = options.copy()
    snap = options.pop("pixel_snap")
    scene = Scene(doc, *size, pixel_snap=snap) if isinstance(doc, Snapshot) else doc.scene(*size, snap)
    ghosts = options.pop("ghosts", ())
    result = draw_preview(scene, options)
    if ghosts:
        result = result.copy()
        for ghost, tint, opacity in ghosts:
            layer = draw_preview(Scene(ghost, *size, pixel_snap=snap), dict(linear=options.get("linear", False)))
            alpha = layer[..., 3:]/255*opacity
            result[..., :3] = np.floor(result[..., :3]*(1-alpha)+np.array(tint)*alpha+.5)
            result[..., 3:] = np.floor(result[..., 3:]*(1-alpha)+255*alpha+.5)
    return scene, result


class Preview(QWidget):
    select = Signal(str)
    notice = Signal(str)
    problem = Signal(str)
    zoomed = Signal(float)
    drawn = Signal()
    emitter = Signal(str)

    def __init__(self):
        super().__init__()
        self.session = None
        self.project = dict                 # 未保存の変更を含むプロジェクト設定を返す関数
        self.fitted = None
        self.grid = self.offset_x = self.offset_y = 0
        self.zoom = 1
        self.onion = False
        self.plain = True                   # 再生中は、絵のほかを描かない
        self.ghosts = (1, 1, 1, .25)
        self.options = dict(pixel_snap=True, linear=False, opacity=1., factor=0., blend=(255, 255, 255))
        self.mode = "保存値"
        self.background = None
        self.transparent = True
        self.integer_snap = True
        self.guides = True
        self.bones = self.anchors = self.pivots = True
        self.space = False
        self.right_pan = None
        self.pan = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.safe_margin = 0
        self.tool = "移動"
        self.press = self.job = self.cache = None
        self.cache_input = None
        self.serial = 0
        self.timer = QTimer(self, interval=4)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.poll)
        self.menu_point = None
        self.menu_timer = QTimer(self, singleShot=True)     # 右ダブルクリックと区別するまで候補一覧を待つ
        self.menu_timer.timeout.connect(self.open_menu)
        self.handles = Handles(self)
        self.setMinimumSize(120, 120)

    def attach(self, session):
        self.cancel()
        self.session = session
        self.zoom = level(getattr(session, "preview_zoom", 1), levels=PREVIEW_ZOOMS)
        if session:
            self.zoom_to("center")
            self.fitted = self.canvas_size()
        else:
            self.zoomed.emit(self.zoom)
        self.cache = None
        self.cache_input = None
        self.request()

    @property
    def bare(self):
        """絵だけを示している間か。挙動の再生には使わない。"""
        s = self.session
        return bool(self.plain and s and s.mode != "Behavior" and s.animation and s.playing)

    def inputs(self):
        if self.session.mode == "Behavior":
            shot = self.session.play.shot()
            additive = dict(保存値=None, 通常=False, 加算=True)[self.mode]
            # 透明なままでは加算を表せないため、指定がなければ黒の上に描く。ソロでも背景は変えない。
            glows = shot.glows if additive is None else additive
            background = (0, 0, 0, 255) if self.background is None and glows else self.background
            return shot, self.canvas_size(), dict(self.options, additive=additive, background=background)
        doc = self.session.shown()
        additive = (doc.definition.get("blendMode") == "Additive" if self.mode == "保存値"
                    else self.mode == "加算")
        options = dict(self.options, additive=additive, background=self.background)
        s = self.session
        if self.onion and s.animation and not s.playing:
            past, future, step, opacity = self.ghosts
            end = duration(doc.animations[s.animation])
            source = solo(s.doc, s.selected) if s.play else s.doc
            options["ghosts"] = [(evaluate(source, s.animation, s.frame+i*step),
                                  (255, 64, 64) if i < 0 else (48, 128, 255), opacity)
                                 for i in range(-past, future+1)
                                 if i and 0 <= s.frame+i*step <= end]
        return doc, self.canvas_size(), options

    def canvas_size(self):
        saved = self.project().get("preview", {})
        size = saved.get("width", PREVIEW_SIZE[0]), saved.get("height", PREVIEW_SIZE[1])
        limit = min(PREVIEW_LIMIT, self.session.doc.limit) if self.session else PREVIEW_LIMIT
        return tuple(min(side, limit) for side in size)

    def fit_canvas(self):
        """解像度が変わっていれば、画面の中央から見た表示位置と倍率を保って描き直す。"""
        old, size = self.fitted, self.canvas_size()
        self.fitted = size
        if not self.session or old in (None, size):
            return
        self.cancel()
        self.cache = self.cache_input = None
        middle = QRectF(self.rect()).center()
        shift = np.array([middle.x()+self.offset_x, -middle.y()-self.offset_y])/self.zoom-np.array([old[0], -old[1]])/2
        self.set_view(self.zoom, np.asarray(size)/2+shift, middle)
        self.request()

    def frame(self):
        return compute(*self.inputs())[1]

    def request(self):
        self.serial += 1
        self.update()
        if not self.session:
            return
        try:
            args = self.inputs()
        except Problem as exc:
            self.cache = None
            self.problem.emit(str(exc))
            return
        if (self.cache and self.cache_input and "ghosts" not in args[2] and self.cache_input[0] is args[0]
                and self.cache_input[1:] == args[1:]):
            self.cache = self.serial, self.cache[1], self.cache[2]
            return
        if self.job:
            return
        token = (self.serial, id(self.session), self.session.generation)
        self.job = token, _POOL.submit(compute, *args), args
        self.timer.start()

    def poll(self):
        token, future, args = self.job
        if not future.done():
            return
        self.timer.stop()
        self.job = None
        if not self.session:
            return
        behavior = self.session.mode == "Behavior"
        if (token != (self.serial, id(self.session), self.session.generation)
                and not ((self.session.moving or behavior)
                         and token[1:] == (id(self.session), self.session.generation)
                         and args[1] == self.canvas_size())):
            self.request()
            return
        try:
            self.cache = (self.serial, *future.result())
            self.cache_input = args
        except Exception as exc:
            self.cache = None
            self.problem.emit(str(exc))
        self.drawn.emit()
        if behavior and token[0] != self.serial and not self.session.moving:
            # ドラッグ中は途中の結果も表示し、最後の状態を必ず描き直す。
            self.request()
        self.update()

    def resizeEvent(self, event):
        if hasattr(self, "adjust_bars"):
            old = event.oldSize()
            center = (self.logical(QPointF(old.width()/2, old.height()/2)) if old.isValid()
                      else np.asarray(self.canvas_size())/2)
            self.adjust_bars()
            self.position_view(center, QRectF(self.rect()).center())
        self.request()

    def screen(self, point):
        return QPointF(float(point[0])*self.zoom-self.offset_x,
                       (self.canvas_size()[1]-float(point[1]))*self.zoom-self.offset_y)

    def logical(self, point):
        return np.array([(point.x()+self.offset_x)/self.zoom,
                         self.canvas_size()[1]-(point.y()+self.offset_y)/self.zoom])

    def canvas_rect(self):
        w, h = self.canvas_size()
        return QRectF(-self.offset_x, -self.offset_y, w*self.zoom, h*self.zoom)

    def paint_border(self, painter):
        painter.setPen(QPen(theme.color("screen_edge"), 0))
        painter.drawRect(self.canvas_rect().adjusted(0, 0, -1, -1))

    def paint_grid(self, painter):
        w, h = self.width(), self.height()
        center = np.asarray(self.canvas_size())/2
        origin = self.screen(snap(center) if self.options["pixel_snap"] else center)
        step = self.grid*self.zoom
        painter.save()
        painter.setClipRect(self.canvas_rect())
        painter.setPen(QPen(theme.color("grid"), 0))
        for index in range(math.ceil(-origin.x()/step), math.ceil((w-origin.x())/step)):
            x = origin.x()+index*step
            painter.drawLine(QPointF(x, 0), QPointF(x, h))
        for index in range(math.ceil(-origin.y()/step), math.ceil((h-origin.y())/step)):
            y = origin.y()+index*step
            painter.drawLine(QPointF(0, y), QPointF(w, y))
        painter.setPen(QPen(theme.color("axis"), 0))
        if 0 <= origin.x() < w:
            painter.drawLine(QPointF(origin.x(), 0), QPointF(origin.x(), h))
        if 0 <= origin.y() < h:
            painter.drawLine(QPointF(0, origin.y()), QPointF(w, origin.y()))
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            bare = self.bare
            grid = self.grid and not bare
            painter.fillRect(self.rect(), Qt.GlobalColor.black if bare else theme.color("canvas"))
            # 描き直しを待つ間は前の絵を残す。消すと、編集のたびにスプライトがちらつく
            if not self.cache:
                if grid:
                    self.paint_grid(painter)
                if not bare:
                    self.paint_border(painter)
                return
            _, scene, pixels = self.cache
            opaque_background = (self.cache_input[2]["background"] is not None
                                 or self.cache_input[2]["additive"])
            if grid and not opaque_background:
                self.paint_grid(painter)
            h, w = pixels.shape[:2]
            image = QImage(pixels.data, w, h, 4*w, QImage.Format.Format_RGBA8888)
            painter.translate(-self.offset_x, -self.offset_y)
            painter.scale(self.zoom, self.zoom)
            painter.drawImage(0, 0, image)
            if bare:
                return
            if self.safe_margin:
                dx, dy = round(w*self.safe_margin/100), round(h*self.safe_margin/100)
                painter.setPen(QPen(theme.color("safe"), 0, Qt.PenStyle.DashLine))
                painter.drawRect(dx, dy, w-2*dx-1, h-2*dy-1)
            painter.resetTransform()
            if grid and opaque_background:
                # 合成済みの背景でもグリッドを表示し、素材を完全には覆わない。
                painter.setOpacity(.45)
                self.paint_grid(painter)
                painter.setOpacity(1)
            self.paint_border(painter)
            if not self.guides:
                return
            painter.setClipRect(self.canvas_rect())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.session.mode == "Behavior":
                self.handles.paint(painter)
                return
            if isinstance(scene, ParticleScene):
                return
            key = self.session.selected
            for name, item in scene.doc.nodes.items():
                pose = scene.poses[name]
                if not pose.visible:
                    continue
                parent = scene.poses[item["parentId"]]
                center = self.screen(pose.matrix[:2, 2])
                painter.setPen(QPen(theme.color("bone"), 1))
                if self.bones and item["parentId"]:
                    painter.drawLine(self.screen(parent.matrix[:2, 2]), center)
                if self.bones and not item["image"]:
                    painter.drawEllipse(center, 4, 4)
                if key == name:
                    anchor = parent.matrix @ np.append(parent.anchor(item), 1.)
                    painter.setPen(QPen(theme.color("anchor"), 2))
                    if self.anchors:
                        painter.drawEllipse(self.screen(anchor), 6, 6)
                    painter.setPen(QPen(theme.color("pivot"), 2))
                    if self.pivots:
                        painter.drawEllipse(center, 3, 3)
            for item in scene.items:
                if item.key == key:
                    painter.setPen(QPen(theme.color("pivot"), 1))
                    painter.drawPolygon(QPolygonF([self.screen(p) for p in item.corners]))
        finally:
            painter.end()

    def zoom_to(self, target):
        if not self.session:
            return
        w, h = self.canvas_size()
        center = np.array([w/2, h/2])
        zoom = self.zoom if target == "center" else 1
        if target in ("selection", "image"):
            if self.session.mode == "Behavior":
                box = self.session.play.shot().scene(w, h, self.options["pixel_snap"]).geometry
                corners = [np.array(box, float).reshape(2, 2)] if box else []
            else:
                scene = Scene(self.session.shown(), w, h, pixel_snap=self.options["pixel_snap"])
                corners = [i.corners for i in scene.items if target == "image" or i.key == self.session.selected]
            if not corners:
                self.notice.emit("表示中の画像要素がありません")
                return
            points = np.concatenate(corners)
            lo, hi = points.min(axis=0), points.max(axis=0)
            center = (lo+hi)/2
            viewport = np.array([self.width(), self.height()])
            zoom = level(min((viewport-32)/np.maximum(1, hi-lo)), levels=PREVIEW_ZOOMS)
        self.set_view(zoom, center, QRectF(self.rect()).center())

    def zoom_at(self, zoom, point=None):
        if self.session:
            if point is None:
                point = QRectF(self.rect()).center()
            self.set_view(zoom, self.logical(point), point)

    def set_view(self, zoom, logical, point):
        self.menu_timer.stop()
        self.zoom = self.session.preview_zoom = zoom
        self.zoomed.emit(zoom)
        self.position_view(logical, point)
        self.update()

    def position_view(self, logical, point):
        self.bars[0].setValue(round(logical[0]*self.zoom-point.x()))
        self.bars[1].setValue(round((self.canvas_size()[1]-logical[1])*self.zoom-point.y()))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not self.press:
            self.space = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.space = False
            if not self.right_pan:
                self.unsetCursor()
        else:
            super().keyReleaseEvent(event)

    def end_right_pan(self):
        self.right_pan = None
        if self.space:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def focusOutEvent(self, event):
        self.menu_timer.stop()
        self.space = False
        self.pan = None
        self.end_right_pan()
        super().focusOutEvent(event)

    def wheelEvent(self, event):
        if self.right_pan:
            return
        if self.session and event.angleDelta().y():
            zoom = level(self.zoom, event.angleDelta().y(), levels=PREVIEW_ZOOMS)
            if zoom != self.zoom:
                self.zoom_at(zoom, event.position())

    def hits(self, point):
        if not self.session:
            return []
        x, y = self.logical(point)
        w, h = self.canvas_size()
        if not (0 <= x < w and 0 < y <= h):
            return []
        if self.session.mode == "Behavior":
            # 動いている粒子は、押した瞬間に見えていたコマで判定する。
            if not self.cache or not isinstance(self.cache[1], ParticleScene):
                return []
            return self.cache[1].hit(x, y, self.transparent)
        if self.cache and self.cache[0] == self.serial:
            scene = self.cache[1]
        else:
            scene = Scene(self.session.shown(), w, h, pixel_snap=self.options["pixel_snap"])
        return scene.hit(x, y, self.transparent)

    def click(self, point):
        try:
            hits = self.hits(point)
        except Problem as exc:
            self.problem.emit(str(exc))
            return
        target, selected = self.select, self.session.selected
        if self.session.mode == "Behavior":
            target, selected = self.emitter, self.session.play.emitter
        if not hits:
            target.emit("")
            return
        index = (hits.index(selected)+1) % len(hits) if selected in hits else 0
        target.emit(hits[index])

    def mousePressEvent(self, event):
        if not self.session or self.right_pan:
            return
        pos = event.position()
        if event.button() == Qt.MouseButton.RightButton:
            if not self.pan and not self.press:
                self.right_pan = RightPan(self, pos)
            return
        self.menu_timer.stop()
        if self.space and event.button() == Qt.MouseButton.LeftButton:
            self.pan = pos, self.offset_x, self.offset_y
            return
        if event.button() == Qt.MouseButton.LeftButton and self.handles.press(pos):
            return
        try:
            hits = self.hits(pos)
        except Problem as exc:
            self.problem.emit(str(exc))
            return
        if event.button() == Qt.MouseButton.LeftButton:
            key = self.session.selected if self.session.selected in hits else next(iter(hits), None)
            self.press = pos, key, False

    def scrollable(self):
        return any(not bar.isHidden() for bar in self.bars)

    def open_menu(self):
        if self.session and not (self.right_pan or self.pan or self.press):
            self.show_candidates(self.menu_point)

    def mouseDoubleClickEvent(self, event):
        # 待ち時間中なら、直前の右ボタンの操作はドラッグではなくクリック
        if (event.button() == Qt.MouseButton.RightButton and self.menu_timer.isActive() and self.session
                and self.scrollable() and not (self.pan or self.press or self.handles.active)):
            self.menu_timer.stop()
            self.end_right_pan()
            self.zoom_to("image")
            event.accept()
            return
        if (self.session and not (self.space or self.pan or self.right_pan or self.press)
                and event.button() == Qt.MouseButton.LeftButton):
            try:
                hits = self.hits(event.position())
            except Problem as exc:
                self.problem.emit(str(exc))
                return
            if not hits:
                self.zoom_to(1)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def show_candidates(self, pos):
        try:
            hits = self.hits(pos)
        except Problem as exc:
            self.problem.emit(str(exc))
            return
        if hits:
            menu = QMenu(self)
            target = self.emitter if self.session.mode == "Behavior" else self.select
            for key in hits:
                menu.addAction(key, lambda checked=False, k=key: target.emit(k))
            menu.exec(self.mapToGlobal(pos.toPoint()))
            menu.deleteLater()

    def drag(self, point):
        start, key, moving = self.press
        if not moving and math.dist(start.toTuple(), point.toTuple()) < 16:
            return
        self.press = start, key, True
        if not key or self.session.mode == "Behavior":
            return
        if self.session.mode == "Part" and self.tool == "移動":
            raise Problem("UNSUPPORTED_TARGET", "パーツに位置はありません。動かすにはアニメーションを選択してください")
        self.session.check_editable()
        self.session.begin_edit()
        doc = self.session.shown(False)
        e = doc.nodes[key]
        poses = Scene(doc, *self.canvas_size()).poses
        parent = poses[e["parentId"]].matrix
        inverse = np.linalg.inv(parent[:2, :2])
        offset = poses[key].matrix[:2, 2]
        a = inverse @ (self.logical(start)-offset)
        b = inverse @ (self.logical(point)-offset)
        if self.tool == "回転":
            delta = math.atan2(b[1], b[0])-math.atan2(a[1], a[0])
            values = dict(rotation=e["rotation"] + math.degrees(delta))
        elif self.tool == "拡縮":
            values = dict(scale=e["scale"] * float(np.linalg.norm(b)) / max(float(np.linalg.norm(a)), 1e-9))
        else:
            values = dict(position=pair(xy(e["position"]) + b - a))
        if self.integer_snap:
            values = {name: snap_transform(name, value) for name, value in values.items()}
        self.session.stage_pose(key, values)
        self.request()

    def mouseMoveEvent(self, event):
        if self.right_pan:
            self.right_pan.move(event.position())
            return
        if self.pan:
            origin, x, y = self.pan
            delta = event.position()-origin
            self.bars[0].setValue(round(x-delta.x()))
            self.bars[1].setValue(round(y-delta.y()))
            return
        if self.handles.active:
            self.handles.move(event.position())
            return
        if self.press:
            try:
                self.drag(event.position())
            except (Problem, ArithmeticError, np.linalg.LinAlgError) as exc:
                self.cancel()
                self.problem.emit(str(exc))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            if self.right_pan:
                self.mouseMoveEvent(event)
                gesture = self.right_pan
                self.end_right_pan()
                self.menu_timer.stop()
                if not gesture.dragged:
                    self.menu_point = gesture.origin
                    if self.scrollable():
                        self.menu_timer.start(QApplication.doubleClickInterval())
                    else:
                        self.open_menu()
            return
        if self.pan:
            self.mouseMoveEvent(event)
            self.pan = None
            return
        if self.handles.active and event.button() == Qt.MouseButton.LeftButton:
            self.handles.move(event.position())
            self.handles.release()
            return
        if self.press and event.button() == Qt.MouseButton.LeftButton:
            self.mouseMoveEvent(event)
            if not self.press:
                return
            _, key, moving = self.press
            self.press = None
            if moving and key and self.session.mode != "Behavior":
                if self.session.pending_extension:
                    answer = QMessageBox.question(self, "再生尺", f"{self.session.frame} フレームまで延長しますか？")
                    if answer != QMessageBox.StandardButton.Yes:
                        self.cancel()
                        self.request()
                        return
                    self.session.pending_extension = False
                try:
                    self.session.commit()
                except Problem as exc:
                    self.cancel()
                    self.problem.emit(str(exc))
                    self.request()
                    return
                self.select.emit(key)
            elif not moving:
                self.click(event.position())

    def cancel(self):
        self.menu_timer.stop()
        self.end_right_pan()
        self.pan = None
        self.press = None
        self.handles.active = None
        if self.session:
            self.session.cancel()
