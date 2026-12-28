"""アニメーションステート群の編集と再生。documents/15-AnimationStates.md の第 7 節に従う。

ウィンドウの列に、図（graph_pane）、設定とプレビュー（side）、パラメータ（parameters_box）を加え、F4 の間だけ示す。
"""

from copy import deepcopy
from time import monotonic

import numpy as np
from PySide6.QtCore import QMimeData, QRectF, Qt, QTimer
from PySide6.QtGui import QCursor, QImage, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QHBoxLayout, QLabel, QListWidget, QMenu, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QTabBar, QVBoxLayout, QWidget,
)

from ..core.model import NAME_LENGTH, Problem
from ..core.motion import evaluate, duration
from ..core.palettes import title, titles
from ..core.rendering import draw
from ..core.scene import Scene, union
from ..core.state_play import Machine, Trial
from ..core.states import ANY, marker_frame, states_of
from . import theme
from .asking import choose
from .behaviors import Choice, Number
from .naming import NameDialog, same_id
from .panels import low_list, section
from .state_form import COMPARE, Form, button, line
from .state_graph import MIME, STEP, Graph
from .state_time import LIMIT, TransitionTime
from .tips import STATES, describe, identity, rows

ROLE = Qt.ItemDataRole.UserRole
LAYERS = 16
BLEND = 10              # 図で加えた遷移を、はじめにつなぐ長さ
LOG = 200               # 下段に残す件数
SAMPLES = 5             # プレビューの表示範囲を決めるために、アニメーションごとに調べる時刻の数
KINDS = {"Bool": "オンかオフ", "Number": "数値", "Trigger": "1 回だけオン"}


class Motions(QListWidget):
    """アニメーションの一覧。ステート編集の間は、図へドラッグできる。"""

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDragEnabled(False)

    def mimeData(self, items):
        data = QMimeData()
        if items and items[0].data(ROLE):
            data.setData(MIME, items[0].data(ROLE).encode())
        return data

    def startDrag(self, actions):
        if self.currentItem() and self.currentItem().data(ROLE):
            super().startDrag(actions)


class Stage(QWidget):
    """すべてのレイヤーを重ねた結果。ステート群で使うアニメーションの全体が入る大きさで示す。"""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.doc = self.area = self.known = None
        self.setMinimumSize(120, 100)

    def show_pose(self, doc):
        self.doc = doc
        self.update()

    def measure(self, doc, names):
        """表示範囲。グループが使うアニメーションの、いくつかの時刻から求める。"""
        known = doc.animations, doc.definition, doc.images, names
        if self.known is None or any(a is not b for a, b in zip(self.known[:3], known[:3])) or self.known[3] != names:
            poses = [doc]
            for name in names:
                end = duration(doc.animations[name])
                poses += [evaluate(doc, name, end*i/(SAMPLES-1)) for i in range(SAMPLES if end else 1)]
            self.area = union([box for box in (self.scene(pose).geometry for pose in poses) if box])
            self.known = known

    def scene(self, doc):
        preview = self.page.window.preview
        return Scene(doc, *preview.canvas_size(), pixel_snap=preview.options["pixel_snap"])

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme.color("canvas"))
        try:
            if self.doc is not None and self.area:
                self.paint_pose(painter)
        except Problem as exc:
            painter.setPen(theme.color("message"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, str(exc))
        painter.end()

    def paint_pose(self, painter):
        scene = self.scene(self.doc)
        left, bottom, right, top = self.area
        scale = min(self.width()/max(1, right-left), self.height()/max(1, top-bottom))*.92
        scale = max(1, int(scale)) if scale >= 1 else scale         # ドットの大きさを揃える
        if not scene.geometry:
            return
        width, height = scene.screen[2:]
        x0, y0, x1, y1 = (max(0, scene.geometry[0]), max(0, scene.geometry[1]),
                          min(width, scene.geometry[2]), min(height, scene.geometry[3]))
        if x0 >= x1 or y0 >= y1:
            return
        additive = self.doc.definition.get("blendMode") == "Additive"
        pixels = np.ascontiguousarray(draw(scene, (x0, y0, x1, y1), linear=self.page.window.preview.options["linear"],
                                           additive=additive, background=(0, 0, 0, 255) if additive else None))
        image = QImage(pixels.data, x1-x0, y1-y0, 4*(x1-x0), QImage.Format.Format_RGBA8888)
        # 絵の座標は上向き、画面の座標は下向き
        painter.drawImage(QRectF(self.width()/2+(x0-(left+right)/2)*scale, self.height()/2-(y1-(bottom+top)/2)*scale,
                                 (x1-x0)*scale, (y1-y0)*scale), image)


class States:
    """今のタブのグループを示し、編集と再生を受け持つ。表示中のグループ、レイヤー、選択、図の位置はタブごとに覚える。"""

    def __init__(self, window):
        self.window = window
        self.machine, self.running, self.clock = None, False, 0.
        self.controls, self.trial, self.shown = {}, {}, None
        self.held = False                   # 設定欄を作り直さずに、値だけを変えている間
        self.copied = None
        self.spot = None                    # 設定欄で目立たせるトリガー操作。(ステート, イベント, パラメータ)
        # 遷移の前後の再生。draft は、タイムラインで動かしている間の値
        self.trying, self.check, self.draft = False, None, {}
        self.timer = QTimer(window, interval=16)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.build_graph()
        self.build_side()
        self.build_parameters()

    # --- 部品

    def build_graph(self):
        self.graph_pane = QWidget(objectName="panel")
        layout = QVBoxLayout(self.graph_pane)
        layout.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.tabs = QTabBar(drawBase=False)
        self.tabs.currentChanged.connect(self.choose_layer)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setExpanding(False)
        bar.addWidget(self.tabs, 1)
        self.add_layer_button = button("＋ レイヤー", self.add_layer)
        self.play_button = button("▶ 再生", self.toggle)
        self.play_button.setObjectName("save")
        # 文字が変わっても、右のボタンの位置を動かさない
        self.play_button.setMinimumWidth(110)
        self.stop_button = button("■ 停止", self.stop)
        self.arrange_button = button("整列", self.arrange)
        self.graph = Graph()
        for widget in (self.add_layer_button, self.play_button, self.stop_button, self.arrange_button,
                       button("全体を表示", self.graph.fit)):
            bar.addWidget(widget)
        self.graph.describe = self.describe
        self.graph.source_tip = self.source_tip
        self.graph.traced.connect(self.trace)
        self.graph.chosen.connect(self.chosen)
        self.graph.state_added.connect(self.add_state)
        self.graph.edge_added.connect(self.add_transition)
        self.graph.moved.connect(self.move_state)
        self.graph.command.connect(self.run)
        self.graph.pasted.connect(self.paste)
        self.graph.removed.connect(self.remove)
        self.middle = QSplitter(Qt.Orientation.Vertical)
        self.middle.setChildrenCollapsible(False)
        self.middle.addWidget(self.graph)
        self.build_time()
        self.middle.addWidget(self.time_box)
        self.middle.setStretchFactor(0, 1)
        self.middle.setSizes([600, 190])
        layout.addWidget(self.middle, 1)
        self.log = low_list()
        self.log.setFixedHeight(68)
        self.log.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.log.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        layout.addWidget(self.log)

    def build_time(self):
        """選んだ遷移のタイムライン。遷移を選んでいない間は隠し、図を下へ広げる。"""
        self.time_box = QWidget()
        layout = QVBoxLayout(self.time_box)
        layout.setContentsMargins(0, 4, 0, 0)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(QLabel("遷移の確認", objectName="title"))
        self.try_button = button("▶ 前後を再生", self.toggle_trial)
        self.try_button.setMinimumWidth(120)
        self.late = QCheckBox("遅らせてつなぐ")
        self.late.clicked.connect(lambda on: self.put_transition(blend=-self.transition()["blend"]))
        self.source_label = QLabel("試す元")
        self.source = Choice()
        self.source.setMinimumContentsLength(12)
        self.source.activated.connect(lambda index: self.choose_source(self.source.itemData(index)))
        for widget in (self.try_button, self.late, self.source_label, self.source):
            bar.addWidget(widget)
        bar.addStretch(1)
        self.time = TransitionTime()
        self.time.moved.connect(self.drag_time)
        self.time.released.connect(self.drop_time)
        self.time.headed.connect(self.seek)
        layout.addWidget(self.time, 1)
        self.time_box.hide()

    def build_side(self):
        self.side = QSplitter(Qt.Orientation.Vertical)
        self.side.setChildrenCollapsible(False)
        self.form, self.stage = Form(self), Stage(self)
        for name, widget in (("設定", self.form), ("プレビュー", self.stage)):
            box = QWidget(objectName="panel")
            layout = QVBoxLayout(box)
            layout.setContentsMargins(6, 6, 6, 6)
            layout.addWidget(QLabel(name, objectName="title"))
            layout.addWidget(widget, 1)
            self.side.addWidget(box)
        self.side.setMinimumWidth(242)
        self.side.setSizes([532, 260])
        self.side.setStretchFactor(0, 1)

    def build_parameters(self):
        self.parameters_box = QWidget()
        layout = QVBoxLayout(self.parameters_box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("トリガー", objectName="title"))
        self.parameters = QScrollArea(widgetResizable=True)
        self.parameters.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.parameters, 1)
        self.add_parameter_button = QPushButton("＋ トリガー")
        menu = QMenu(self.add_parameter_button)
        for kind, text in KINDS.items():
            menu.addAction(text+"…").triggered.connect(lambda _, k=kind: self.ask_parameter(k))
        self.add_parameter_button.setMenu(menu)
        layout.addWidget(self.add_parameter_button)

    def build_list(self, sidebar):
        """左の一覧の「アニメーションステート」。"""
        layout = section(sidebar, "アニメーションステート")
        self.box = layout.parentWidget().parentWidget()
        self.groups = low_list()
        rows(self.groups)
        self.groups.itemClicked.connect(lambda item: self.open(item.data(ROLE)))
        self.groups.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.groups.customContextMenuRequested.connect(self.group_menu)
        layout.addWidget(self.groups)
        self.create_button = button("グループを作成…", self.create_group)
        layout.addWidget(self.create_button)

    # --- 今の対象

    @property
    def active(self):
        return self.window.layout_id == 4

    @property
    def doc(self):
        """編集できる複合スプライト。パーティクルでは None。"""
        s = self.window.session
        return s.doc if s and not s.doc.particle else None

    @property
    def view(self):
        """タブごとに覚える、表示中のグループ、レイヤー、選択、図の位置。"""
        s = self.window.session
        if not hasattr(s, "state_view"):
            s.state_view = dict(group=None, layer=0, choice=None, places={})
        return s.state_view

    @property
    def group(self):
        doc = self.doc
        return next((g for g in doc.groups if g["id"] == self.view["group"]), None) if doc else None

    @property
    def row(self):
        """表示中のレイヤー。"""
        group = self.group
        return next((r for r in group["layers"] if r["layer"] == self.view["layer"]), None) if group else None

    def states(self):
        return {s["id"]: s for s in self.row["states"]} if self.row else {}

    def state(self):
        choice = self.view["choice"]
        return self.states().get(choice[1]) if choice and choice[0] == "state" else None

    def transition(self):
        choice = self.view["choice"]
        if choice and choice[0] == "edge":
            return self.row["transitions"][self.transition_index()]
        return None

    def transition_index(self):
        """選んだ遷移の番号。同じ内容の遷移が並ぶこともあるため、内容では探さない。"""
        _, key, order = self.view["choice"]
        return self.graph.edges()[key][order]

    def name_of(self, key):
        return title(key, self.states()[key])

    def markers(self, source):
        """タイミングとトリガー操作に使えるイベントの名前。重複を除き、時刻の順に並べる。"""
        found = {}
        for key, state in self.states().items():
            if source in (key, ANY):
                for event in self.doc.animations.get(state["animation"], {}).get("events", []):
                    found.setdefault(event["name"], event["frame"])
        return sorted(found, key=found.get)

    def describe(self, item):
        """矢印に添える、条件とタイミングの短い説明。"""
        parameters, parts = {p["id"]: p for p in self.group["parameters"]}, []
        for c in item.get("conditions", []):
            parameter = parameters[c["parameter"]]
            name = title(c["parameter"], parameter)
            parts.append(f"{name} {COMPARE[c['compare']]} {c['value']:g}" if parameter["type"] == "Number" else
                         name if parameter["type"] == "Trigger" or c["value"] else f"{name} がオフ")
        if item["when"] == "End":
            parts.append("終了時")
        elif item["when"] == "Marker":
            parts.append(f"「{item['marker']}」以降")
        return "、".join(parts) or "すぐ"

    def cues(self, edge):
        """矢印の条件に使うトリガーをオンにしている場所。[(レイヤー, ステート, イベント, パラメータ)]"""
        wanted = {c["parameter"] for n in self.graph.edges().get(edge, []) for c in self.row["transitions"][n].get("conditions", [])}
        return [(layer, state, s["marker"], s["parameter"]) for layer in self.group["layers"]
                for state in layer["states"] for s in state.get("signals", []) if s["parameter"] in wanted]

    def source_text(self, source):
        layer, state, marker, parameter = source
        parameters = {p["id"]: p for p in self.group["parameters"]}
        return (f"「{title(parameter, parameters[parameter])}」← {layer['layer']}: {layer.get('name') or 'レイヤー'} の"
                f"「{title(state['id'], state)}」（アニメーションイベント「{marker}」）")

    def source_tip(self, edge):
        found = self.cues(edge)
        return "\n".join([*map(self.source_text, found), "ダブルクリックで、トリガーをオンにしている場所を開きます"]) if found else ""

    def trace(self, edge):
        """矢印のトリガーをオンにしているステートを選び、設定欄でその操作を示す。複数あれば選んでもらう。"""
        found = self.cues(edge)
        if not found:
            named = any(self.row["transitions"][n].get("conditions") for n in self.graph.edges()[edge])
            self.window.statusBar().showMessage(
                "この条件に使うトリガーをオンにするステートはありません。ゲームが値を変えます" if named else "条件のない遷移です。タイミングが来ると、自動で移ります")
        elif len(found) == 1:
            self.show_source(found[0])
        else:
            menu = QMenu(self.graph)
            for source in found:
                menu.addAction(self.source_text(source)).triggered.connect(lambda _, s=source: self.show_source(s))
            menu.exec(QCursor.pos())

    def show_source(self, source):
        layer, state, marker, parameter = source
        self.graph.cancel()
        self.view["layer"] = layer["layer"]
        self.spot = state["id"], marker, parameter
        self.select(("state", state["id"]))
        self.spot = None
        self.graph.show_node(state["id"])

    def condition(self, key):
        """パラメータの種類に合う、はじめの条件。"""
        kind = next(p["type"] for p in self.group["parameters"] if p["id"] == key)
        return dict(parameter=key) | (dict(value=True) if kind == "Bool" else dict(compare="Greater", value=0) if kind == "Number" else {})

    # --- 表示

    def refresh(self):
        """制作データか表示の対象が変わったときに呼ぶ。"""
        doc = self.doc
        self.box.setVisible(doc is not None)
        self.create_button.setEnabled(doc is not None and not doc.readonly)
        self.groups.clear()
        if doc is None:
            self.stop()
            self.shown = None
            return
        self.settle()
        shown = titles({g["id"]: g for g in doc.groups})
        for group in doc.groups:
            self.groups.addItem(shown[group["id"]])
            item = self.groups.item(self.groups.count()-1)
            item.setData(ROLE, group["id"])
            item.setToolTip(identity(group["id"], group))
            if self.active and group["id"] == self.view["group"]:
                self.groups.setCurrentItem(item)
        if self.active:
            self.show_group()
        else:
            self.stop()

    def settle(self):
        """なくなったグループ、レイヤー、選択を、あるものへ直す。"""
        view, doc = self.view, self.doc
        if self.group is None:
            view.update(group=doc.groups[0]["id"] if doc.groups else None, choice=None)
        if self.group and self.row is None:
            view.update(layer=self.group["layers"][0]["layer"] if self.group["layers"] else 0, choice=None)
        choice = view["choice"]
        if choice and choice[0] == "state" and choice[1] not in self.states():
            view["choice"] = None
        elif choice and choice[0] == "edge":
            count = sum((t["from"], t["to"]) == choice[1] for t in self.row["transitions"]) if self.row else 0
            view["choice"] = ("edge", choice[1], min(choice[2], count-1)) if count else None

    def show_group(self):
        doc, group, row, view, graph = self.doc, self.group, self.row, self.view, self.graph
        place = id(self.window.session), view["group"], view["layer"]
        moved = self.shown != place
        if moved:
            self.keep_place()
            if self.shown is None or self.shown[:2] != place[:2]:
                self.stop()
                self.trial = {}
                self.log.clear()
            self.shown = place
            self.shown_view = view
            saved = view["places"].get(place[1:])
            graph.fitting = saved is None
            graph.scale, graph.origin, graph.any_wanted, graph.any_place = saved or (1., graph.origin, False, None)
            graph.mode = graph.held = graph.carried = graph.used = None
        if self.machine and not self.same(self.machine.doc, doc):
            self.stop()
        graph.row, graph.choice = row, view["choice"]
        graph.titles = {key: title(key, s) for key, s in self.states().items()}
        graph.animations = titles(doc.animations)
        graph.signals = {s["parameter"] for layer in (group["layers"] if group else ())
                         for state in layer["states"] for s in state.get("signals", [])}
        graph.notes = {key: self.caption(s, graph.animations) for key, s in self.states().items()}
        graph.can_paste = self.copied is not None
        graph.hint = ("右の「グループを作成…」から始めます" if not group else "右の「レイヤーを追加」から始めます" if not row else
                      "" if row["states"] else "左の一覧のアニメーションをここへドラッグするか、右クリックで、ステートを追加します")
        self.show_tabs()
        editable = not doc.readonly
        self.add_layer_button.setEnabled(editable and bool(group) and len(group["layers"]) < LAYERS)
        self.arrange_button.setEnabled(editable and bool(row and row["states"]))
        self.add_parameter_button.setEnabled(editable and bool(group))
        self.play_button.setEnabled(bool(group and states_of(group)))
        self.stop_button.setEnabled(self.machine is not None)
        if moved or not self.held:
            self.form.rebuild()
        self.show_parameters()
        used = tuple(sorted({s["animation"] for _, s in states_of(group).values()} & doc.animations.keys())) if group else ()
        try:
            self.stage.measure(doc, used)
        except Problem as exc:
            self.fail(exc)
        self.show_time()
        self.show_pose()
        graph.update()

    def keep_place(self):
        """図の位置を、離れるグループとレイヤーに覚えておく。"""
        graph = self.graph
        if self.shown:
            if graph.fitting:
                self.shown_view["places"].pop(self.shown[1:], None)
            else:
                self.shown_view["places"][self.shown[1:]] = graph.scale, graph.origin, graph.any_wanted, graph.any_place

    def caption(self, state, names):
        key = state["animation"]
        text = "再生しない" if key is None else names.get(key, f"⚠ {key} がありません")
        return text+("  ↻" if state.get("loop") else "")

    def show_tabs(self):
        tabs, group = self.tabs, self.group
        tabs.blockSignals(True)
        while tabs.count():
            tabs.removeTab(0)
        for row in group["layers"] if group else ():
            tabs.addTab(f"{row['layer']}: {row.get('name') or 'レイヤー'}")
            if row["layer"] == self.view["layer"]:
                tabs.setCurrentIndex(tabs.count()-1)
        tabs.blockSignals(False)

    def show_pose(self):
        """止まっているときは、選んだステートの始まりの姿を示す。"""
        doc, group, state = self.doc, self.group, self.state()
        if self.machine is not None:
            self.stage.show_pose(self.machine.pose())
        elif self.check is not None and self.check.at is not None:
            self.stage.show_pose(self.check.pose(self.time.head))
        elif group and states_of(group):
            self.stage.show_pose(Machine(doc, group["id"], state["id"] if state else None).pose())
        else:
            self.stage.show_pose(doc)

    @staticmethod
    def same(old, new):
        """図の位置と名前のほかが同じで、再生を続けられるか。"""
        def bare(doc):
            groups = deepcopy(doc.groups)
            for group in groups:
                for item in (group, *group["parameters"], *(s for _, s in states_of(group).values())):
                    for key in ("name", "memo", "x", "y"):
                        item.pop(key, None)
                for row in group["layers"]:
                    row.pop("name", None)
            return groups
        return old is new or (old.animations == new.animations and old.definition is new.definition
                              and old.images is new.images and bare(old) == bare(new))

    # --- 選ぶ

    def open(self, key):
        """左の一覧から開く。"""
        if self.window.ready():
            if key != self.view["group"]:
                self.view.update(group=key, layer=0, choice=None)
            if self.active:
                self.window.refresh()
            else:
                self.window.layout_mode(4)

    def choose_layer(self, index):
        if self.group and 0 <= index < len(self.group["layers"]):
            self.graph.cancel()
            self.view.update(layer=self.group["layers"][index]["layer"], choice=None)
            self.show_group()

    def chosen(self, choice):
        """図で選んだとき。"""
        if self.view["choice"] != choice:
            self.stop_trial()
            self.view["choice"] = choice
            self.form.rebuild()
            self.show_time()
            if self.machine is None:
                self.show_pose()

    def select(self, choice):
        """編集の後に、対象を選び直す。"""
        self.stop_trial()
        self.view["choice"] = choice
        self.show_group()

    def choose_transition(self, index):
        item = self.row["transitions"][index]
        key = item["from"], item["to"]
        self.select(("edge", key, self.graph.edges()[key].index(index)))

    # --- 編集

    def flush(self):
        """設定欄で入力の途中の値を確定する。"""
        field = QApplication.focusWidget()
        if self.active and not self.held and field and self.form.isAncestorOf(field):
            field.clearFocus()

    def fail(self, problem):
        self.window.statusBar().fail(problem)

    def put(self, op, again=False, confirm=False):
        """1 回の操作として変える。again は、設定欄の項目が変わるときに指定する。"""
        self.held = not again
        try:
            done = self.window.operate(op, confirm=confirm)
        finally:
            self.held = False
        if not done:
            self.form.rebuild()             # 受け付けなかった値を、元に戻して示す
        return done

    def edit(self, *operations, confirm=False):
        return self.put(list(operations), True, confirm)

    @staticmethod
    def unique(base, used):
        used, key, count = {k.lower() for k in used}, base, 1
        while key.lower() in used:
            count += 1
            key = f"{base}_{count}"
        return key

    def add_state(self, animation, x, y):
        key = self.unique(animation or "Empty", states_of(self.group))
        name = self.doc.animations[animation].get("name", "") if animation in self.doc.animations else "なし"
        if self.edit(dict(type="SetState", groupId=self.group["id"], layer=self.row["layer"],
                          state=dict(id=key, name=name, animation=animation, x=x, y=y))):
            self.select(("state", key))

    def add_transition(self, source, target):
        state = self.states().get(source)
        when = "End" if state and state["animation"] and not state.get("loop") else "Immediate"
        if self.edit(dict(type="AddTransition", groupId=self.group["id"],
                          transition={"from": source, "to": target, "when": when, "blend": BLEND})):
            self.choose_transition(len(self.row["transitions"])-1)

    def move_state(self, key, x, y):
        old = self.states()[key]
        if (old["x"], old["y"]) != (x, y):
            self.put(dict(type="SetState", groupId=self.group["id"], state=dict(id=key, x=x, y=y)))

    def move_transition(self, index, to):
        if self.edit(dict(type="MoveTransition", groupId=self.group["id"], layer=self.row["layer"], index=index, toIndex=to)):
            self.choose_transition(to)

    def run(self, code, key):
        """図の右クリックの操作。"""
        if code == "initial":
            self.edit(dict(type="SetStateLayer", groupId=self.group["id"], layer=self.row["layer"], initial=key))
        elif code == "play":
            self.play(key)
        elif code == "copy":
            self.copied = deepcopy(self.states()[key])
            self.graph.can_paste = True
            self.window.statusBar().showMessage("ステートをコピーしました。遷移は含みません")
        elif code == "duplicate":
            state = self.states()[key]
            self.insert(state, state["x"]+3*STEP, state["y"]+8*STEP)
        elif code == "delete":
            self.view["choice"] = "state", key
            self.remove()

    def paste(self, x=None, y=None):
        if self.copied is None or not self.row:
            return
        if x is None:
            x, y = self.graph.corner(self.graph.scene(self.graph.rect().center()))
        self.insert(self.copied, x, y)

    def insert(self, state, x, y):
        """ステートの写しを加える。このグループにないトリガーは除く。"""
        known = {p["id"] for p in self.group["parameters"] if p["type"] == "Trigger"}
        signals = [s for s in state.get("signals", []) if s["parameter"] in known]
        names = {s.get("name") for _, s in states_of(self.group).values()}
        copy = deepcopy(state) | dict(id=self.unique(state["id"], states_of(self.group)), signals=signals, x=x, y=y)
        if copy.get("name") in names-{None}:
            copy["name"] = copy["name"][:NAME_LENGTH-2]+" 2"
        if self.edit(dict(type="SetState", groupId=self.group["id"], layer=self.row["layer"], state=copy)):
            self.select(("state", copy["id"]))
            if len(signals) < len(state.get("signals", [])):
                self.window.statusBar().showMessage("このグループにないトリガーの操作は、除いて貼り付けました")

    def remove(self):
        """選んだステートか遷移を消す。ステートに付く遷移も合わせて消し、「元に戻す」で戻せる。"""
        state, item = self.state(), self.transition()
        if state:
            self.edit(dict(type="DeleteState", groupId=self.group["id"], stateId=state["id"]), confirm=True)
        elif item:
            self.edit(dict(type="DeleteTransition", groupId=self.group["id"], layer=self.row["layer"],
                           index=self.transition_index()))

    def command(self, code):
        """メニューの「編集」と、そのショートカット。文字を入力する欄では、欄の編集を優先する。"""
        if self.active and self.graph.hasFocus():
            if code == "Clear":
                self.remove()
            elif code in ("Copy", "Cut") and self.state():
                self.run("copy", self.state()["id"])
                if code == "Cut":
                    self.remove()
            elif code == "Paste":
                self.paste()
            elif code == "Deselect":
                self.graph.choose(None)

    def arrange(self):
        if self.edit(dict(type="ArrangeStates", groupId=self.group["id"], layer=self.row["layer"])):
            self.graph.any_place = None
            self.graph.fit()

    def edit_animation(self):
        """アニメ集中へ移る。F4 で、今の図に戻る。"""
        key = self.state()["animation"]
        s = self.window.session
        if self.window.layout_mode(3):
            s.show_animation(key)
            if not s.pinned:
                s.override = None
            self.window.refresh()

    # --- 遷移のタイムライン

    def place_of(self):
        """試す時刻と元のステートを覚えるときの、遷移の見分け方。保存しない。"""
        return self.view["group"], self.view["layer"], *self.view["choice"][1:]

    def sources(self, item):
        """「どのステートからでも」を試すときに選べる元。イベントを使うなら、それのあるものを先に並べる。"""
        found = [s for key, s in self.states().items() if key != item["to"]]

        def lacks(state):
            anim = self.doc.animations.get(state["animation"])
            return item["when"] == "Marker" and (anim is None or marker_frame(anim, item) is None)

        return [s["id"] for s in sorted(found, key=lambda s: (lacks(s), s["id"] != self.row["initial"]))]

    def show_time(self):
        """選んだ遷移を、動かしている間の値も含めて示す。"""
        item, self.check = self.transition(), None
        self.time_box.setVisible(item is not None)
        if item is None:
            self.stop_trial()
            self.draft, self.time.head = {}, None
            self.time.cancel()
            return
        item = item | self.draft
        every = item["from"] == ANY
        candidates = self.sources(item) if every else [item["from"]]
        chosen = self.view.setdefault("sources", {}).get(self.place_of())
        source = chosen if chosen in candidates else next(iter(candidates), None)
        for widget in (self.source, self.source_label):
            widget.setVisible(every)
        self.source.clear()
        for key in candidates:
            self.source.addItem(self.name_of(key), key)
        self.source.setCurrentIndex(self.source.findData(source))
        if source is None:
            message, names, events = "ほかのステートがないため、試せません", (("", ""),)*2, ((), ())
        else:
            self.check = Trial(self.doc, self.view["group"], self.view["layer"], item, source,
                               self.view.setdefault("moments", {}).get(self.place_of()))
            message = f"「{self.name_of(source)}」に、アニメーションイベント「{item.get('marker')}」がありません"
            motions = [self.states()[key]["animation"] for key in (source, item["to"])]
            names = tuple((self.name_of(key), self.graph.animations.get(motion, "再生しない"))
                          for key, motion in zip((source, item["to"]), motions))
            events = tuple([(e["frame"], e["name"]) for e in self.doc.animations.get(motion, {}).get("events", [])] for motion in motions)
        editable = not self.doc.readonly
        self.time.show_trial(self.check, item, names, events, editable, message)
        usable = self.check is not None and self.check.at is not None
        self.try_button.setEnabled(usable)
        self.late.setChecked(item["blend"] < 0)
        self.late.setEnabled(editable and item["blend"] != 0 and self.states()[item["to"]]["animation"] is not None)
        if not usable:
            self.stop_trial()
        elif not self.trying:
            # 位置を決めていなければ、つなぐ途中の姿を示す
            head = self.view.setdefault("heads", {}).get(self.place_of())
            middle = self.check.at+abs(self.check.blend)/2
            self.time.head = middle if head is None else max(self.check.begin, min(self.check.end, head))

    def put_transition(self, **values):
        return self.edit(dict(type="UpdateTransition", groupId=self.view["group"], layer=self.view["layer"],
                              index=self.transition_index(), values=values))

    def choose_source(self, key):
        self.view["sources"][self.place_of()] = key
        self.show_time()
        self.show_pose()

    def drag_time(self, part, value):
        """ドラッグの途中。制作データは変えず、図とプレビューだけに示す。"""
        self.end_play()
        if part == "blend":
            self.draft = dict(blend=value)
        elif self.transition()["when"] == "Immediate":
            self.view["moments"][self.place_of()] = value
        else:
            self.draft = dict(offset=max(-LIMIT, min(LIMIT, value-self.check.marker)))
        self.show_time()
        if not self.trying:
            self.show_pose()

    def drop_time(self):
        """ドラッグを終えたら、1 回の操作として変える。"""
        values, self.draft = self.draft, {}
        item = self.transition()
        if any(item.get(key, 0) != value for key, value in values.items()):
            self.put_transition(**values)
        elif values:
            self.show_time()
            self.show_pose()

    def seek(self, frame):
        self.end_play()
        self.stop_trial()
        self.view["heads"][self.place_of()] = self.time.head = frame
        self.time.update()
        self.show_pose()

    def end_play(self):
        """タイムラインを動かしたら、図の再生をやめて、遷移の前後を示す。"""
        if self.machine is not None:
            self.stop()

    def toggle_trial(self):
        if self.trying:
            self.stop_trial()
            self.show_time()
            self.show_pose()
            return
        self.stop()
        self.window.session.stop()
        self.trying, self.clock = True, monotonic()
        self.time.head = self.check.begin
        self.try_button.setText("■ 止める")
        self.timer.start()

    def stop_trial(self):
        if self.trying:
            self.trying = False
            self.timer.stop()
            self.try_button.setText("▶ 前後を再生")

    def advance_trial(self, frames):
        """遷移の前後を繰り返す。途中で値を変えたら、変えた値で続ける。"""
        check = self.check
        self.time.head = check.begin+(max(0, self.time.head-check.begin)+frames) % (check.end-check.begin)
        self.stage.show_pose(check.pose(self.time.head))
        self.time.update()

    def cancel(self):
        """ドラッグをやめて、始める前に戻す。"""
        self.graph.cancel()
        held, self.draft = self.time.held, {}
        if held in ("start", "blend"):
            if held == "start" and self.transition()["when"] == "Immediate":
                self.view["moments"][self.place_of()] = self.time.grabbed[1]
            self.time.cancel()
            self.show_time()
            self.show_pose()

    # --- 名前を決める画面

    def ask_names(self, what, known, key="", item=None, extra=()):
        item = item or {}
        dialog = NameDialog(self.window, what, same_id(known, what), key, item.get("name", ""), item.get("memo", ""),
                            key or None, extra=extra)
        return dialog.values() if dialog.exec() else None

    def rename(self, what, known, key, item, renaming, setting, follow):
        """ID、名前、説明を 1 回の操作で変える。

        renaming と setting は操作を作り、follow は変えた後の ID を選んでおく関数。
        """
        values = self.ask_names(what, known, key, item)
        if not values:
            return
        new, name, memo = values
        operations = [renaming(new)] if new != key else []
        if (name, memo) != (item.get("name", ""), item.get("memo", "")):
            operations.append(setting(new, dict(name=name, memo=memo)))
        if operations:
            follow(new)
            if not self.edit(*operations):
                follow(key)
                self.window.refresh()

    def rename_state(self):
        state, group = self.state(), self.group["id"]
        self.rename("ステート", states_of(self.group), state["id"], state,
                    lambda n: dict(type="RenameState", groupId=group, stateId=state["id"], newId=n),
                    lambda n, v: dict(type="SetState", groupId=group, state=dict(id=n, **v)),
                    lambda n: self.view.update(choice=("state", n)))

    def rename_group(self):
        group, view = self.group, self.view

        def follow(key):
            """図の位置も、変えた後の ID に付け替える。"""
            self.keep_place()
            old, view["group"] = view["group"], key
            view["places"] = {(key if g == old else g, n): place for (g, n), place in view["places"].items()}
            if self.shown:
                self.shown = self.shown[0], key, self.shown[2]

        self.rename("グループ", [g["id"] for g in self.doc.groups], group["id"], group,
                    lambda n: dict(type="RenameStateGroup", groupId=group["id"], newId=n),
                    lambda n, v: dict(type="SetStateGroupInfo", groupId=n, **v), follow)

    def create_group(self):
        if not self.window.ready() or self.doc is None:
            return
        values = self.ask_names("グループ", [g["id"] for g in self.doc.groups])
        if values:
            key, name, memo = values
            if self.edit(dict(type="CreateStateGroup", group=dict(id=key, name=name, memo=memo))):
                self.open(key)

    def copy_group(self):
        values = self.ask_names("グループ", [g["id"] for g in self.doc.groups])
        if values:
            key, name, memo = values
            if self.edit(dict(type="DuplicateStateGroup", groupId=self.group["id"], newId=key),
                         dict(type="SetStateGroupInfo", groupId=key, name=name, memo=memo)):
                self.open(key)

    def sure(self, text, more, name="削除"):
        return choose(self.window, "操作の確認", text, more, name) == 0

    def delete_group(self):
        group = self.group
        count = len(states_of(group))
        if self.sure(f"グループ「{title(group['id'], group)}」を削除しますか？", f"ステート {count} 件と、その遷移、トリガーを削除します。"):
            self.edit(dict(type="DeleteStateGroup", groupId=group["id"]), confirm=True)

    def group_menu(self, point):
        item = self.groups.itemAt(point)
        if not item or self.doc.readonly:
            return
        self.open(item.data(ROLE))
        menu = QMenu(self.window)
        for text, action in (("ID と説明…", self.rename_group), ("複製…", self.copy_group), ("削除", self.delete_group)):
            menu.addAction(text).triggered.connect(lambda _, a=action: a())
        menu.exec(self.groups.viewport().mapToGlobal(point))

    # --- レイヤー

    def add_layer(self):
        used = {row["layer"] for row in self.group["layers"]}
        free = next(n for n in range(LAYERS) if n not in used)
        if self.edit(dict(type="SetStateLayer", groupId=self.group["id"], layer=free)):
            self.view.update(layer=free, choice=None)
            self.show_group()

    def move_layer(self, to):
        old = self.view["layer"]
        # 表示し直す前に、変えた後の番号を示すようにしておく
        self.view["layer"] = to
        if not self.edit(dict(type="SetStateLayer", groupId=self.group["id"], layer=old, newLayer=to)):
            self.view["layer"] = old
            self.show_group()

    def delete_layer(self):
        row = self.row
        if not row["states"] or self.sure(f"レイヤー {row['layer']} を削除しますか？", f"ステート {len(row['states'])} 件と、その遷移を削除します。"):
            self.edit(dict(type="DeleteStateLayer", groupId=self.group["id"], layer=row["layer"]), confirm=True)

    # --- パラメータ

    def show_parameters(self):
        """パラメータの一覧。試している値は、制作データを変えても残す。"""
        group = self.group
        entries = group["parameters"] if group else []
        signature = (self.shown[:2], deepcopy(entries), self.doc.readonly)
        if getattr(self, "parameter_signature", None) == signature:
            return
        self.parameter_signature, self.controls = signature, {}
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(3)
        for item in entries:
            layout.addWidget(self.parameter_row(item))
        if not entries:
            layout.addWidget(QLabel("移る条件に使う値です。追加すると、ここで値を変えて試せます" if group else "", wordWrap=True))
        layout.addStretch(1)
        old = self.parameters.takeWidget()
        if old:
            old.hide()
            old.deleteLater()
        describe(body, STATES, combos=[(box, box.toolTip()) for box in body.findChildren(Number)])
        self.parameters.setWidget(body)
        body.show()

    def parameter_row(self, item):
        key, kind = item["id"], item["type"]
        name = button(title(key, item).replace("&", "&&"), lambda: self.ask_parameter(kind, key))
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        name.setStyleSheet("text-align:left;")
        name.setToolTip(identity(key, item)+"\n"+("" if kind == "Trigger" else f"{KINDS[kind]}。")+"押すと、名前や既定値を変えられます")
        name.setEnabled(not self.doc.readonly)
        saved = item.get("default", 0 if kind == "Number" else False)
        value = self.trial.get(key, saved)
        value = value if isinstance(value, bool) == (kind != "Number") else saved
        if kind == "Number":
            control = Number(-1e9, 1e9, 3)
            control.setMinimumWidth(70)
            control.setButtonSymbols(Number.ButtonSymbols.UpDownArrows)
            control.setValue(value)
            control.valueChanged.connect(lambda v: self.give(key, v))
            control.setToolTip("値を変えて試します。保存しません")
            fields = [control]
        elif kind == "Bool":
            control = QCheckBox()
            control.setChecked(value)
            control.setToolTip("値を変えて試します。保存しません")
            control.toggled.connect(lambda on: self.give(key, on))
            hold = QPushButton("押す間")
            hold.pressed.connect(lambda: control.setChecked(True))
            hold.released.connect(lambda: control.setChecked(False))
            fields = [hold, control]
        else:
            control = button("オンにする", lambda: self.give(key, True))
            fields = [control]
        self.controls[key] = control
        return line(name, *fields)

    def ask_parameter(self, kind, key=None):
        """パラメータの追加と、名前や既定値の変更。"""
        group = self.group
        old = next((p for p in group["parameters"] if p["id"] == key), {})
        if kind == "Trigger":
            field = Number(0, 1e6, 0, " f")
            field.setValue(old.get("holdFrames", 0))
            field.setSpecialValueText("使われるまで残す")
            field.setToolTip("トリガーが使われないとき、このフレーム数が過ぎたらオフに戻します")
            label = "残す長さ"
        elif kind == "Number":
            field, label = Number(-1e9, 1e9, 3), "既定値"
            field.setValue(old.get("default", 0))
            field.setToolTip("再生を始めたときの値です")
        else:
            field, label = QCheckBox("オン"), "既定値"
            field.setChecked(old.get("default", False))
            field.setToolTip("再生を始めたときの値です")
        extra = [("種類", QLabel(KINDS[kind])), (label, field)]
        if old:
            delete = QPushButton("このトリガーを削除")
            delete.setToolTip("使っている遷移とステートがなければ、削除します")
            extra.append(("", delete))
        dialog = NameDialog(self.window, "トリガー", same_id([p["id"] for p in group["parameters"]], "トリガー"), key or "",
                            old.get("name", ""), old.get("memo", ""), key, extra=extra)
        if old:
            delete.setAutoDefault(False)
            delete.clicked.connect(lambda: dialog.done(2))
        answer = dialog.exec()
        if answer == 2:
            if self.edit(dict(type="DeleteParameter", groupId=group["id"], parameterId=key)):
                self.trial.pop(key, None)
        elif answer:
            new, name, memo = dialog.values()
            value = dict(holdFrames=int(field.value()) or None) if kind == "Trigger" else dict(
                default=field.isChecked() if kind == "Bool" else field.value())
            operations = [dict(type="RenameParameter", groupId=group["id"], parameterId=key, newId=new)] if key and new != key else []
            spec = dict(id=new, name=name, memo=memo, **value) | ({} if key else dict(type=kind))
            if self.edit(*operations, dict(type="SetParameter", groupId=group["id"], parameter=spec)):
                self.trial.pop(key, None)
                self.parameter_signature = None
                self.show_parameters()

    # --- 再生

    def give(self, key, value):
        """試す値を渡す。止まっていれば、再生を始める。"""
        kind = next(p["type"] for p in self.group["parameters"] if p["id"] == key)
        if kind != "Trigger":
            self.trial[key] = value
        if self.machine is None:
            self.play()
        elif not self.running:
            self.toggle()
        if self.machine is not None:
            self.machine.set(key, value)

    def play(self, state=None):
        """最初のステートか、指定したステートから始める。試している値を使う。"""
        self.stop()
        if not states_of(self.group):
            return
        self.window.session.stop()
        self.machine = self.graph.machine = Machine(self.doc, self.group["id"], state)
        for key, value in self.trial.items():
            if key in self.machine.kinds:
                self.machine.set(key, value)
        self.log.clear()
        self.warned = False
        self.resume()

    def resume(self):
        self.running, self.clock = True, monotonic()
        self.play_button.setText("Ⅱ 一時停止")
        self.stop_button.setEnabled(True)
        self.timer.start()

    def toggle(self):
        if self.running:
            self.running = False
            self.timer.stop()
            self.play_button.setText("▶ 続ける")
        elif self.machine is not None:
            self.resume()
        else:
            self.play()

    def stop(self):
        self.stop_trial()
        was, self.running, self.machine = self.machine, False, None
        self.timer.stop()
        self.graph.machine = self.graph.used = None
        self.play_button.setText("▶ 再生")
        self.stop_button.setEnabled(False)
        if was is not None:
            self.graph.update()
            if self.doc and self.active:
                self.settle()
                self.show_pose()

    def tick(self):
        now = monotonic()
        # 画面が止まっていた間の分は進めない
        elapsed, self.clock = min(.1, now-self.clock)*60, now
        self.advance(elapsed)

    def advance(self, frames):
        if self.window.storage.suspended:
            self.stop()                     # AI の作業中は、裏で動かし続けない
            return
        if self.trying:
            self.advance_trial(frames)
            return
        machine = self.machine
        for entry in machine.update(frames):
            self.tell(entry)
        # 長く動かしても、記録が増え続けないようにする
        machine.log.clear()
        machine.told = 0
        if machine.stopped and not self.warned:
            self.warned = True
            self.fail(f"レイヤー {machine.stopped[0][1]} で、同じ時刻の遷移が多すぎるため打ち切りました。条件を見直してください")
        self.stage.show_pose(machine.pose())
        self.graph.update()

    def tell(self, entry):
        """遷移とイベントを、新しい順に示す。"""
        names = {key: title(key, s) for key, (_, s) in states_of(self.machine.group).items()}
        if entry["type"] == "Transition":
            text = f"{names[entry['from']]} → {names[entry['to']]}"
            if entry["layer"] == self.view["layer"]:
                self.graph.used = entry["index"], entry["frame"]
        else:
            text = f"イベント「{entry['name']}」"+(f"　値 {entry['value']}" if entry["value"] else "")
            parameters = {p["id"]: title(p["id"], p) for p in self.machine.group["parameters"]}
            if entry.get("signals"):
                text += "　トリガー "+"、".join(parameters[key] for key in entry["signals"])
        self.log.insertItem(0, f"{entry['frame']:.0f} f　レイヤー {entry['layer']}　{text}")
        while self.log.count() > LOG:
            self.log.takeItem(self.log.count()-1)
