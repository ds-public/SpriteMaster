"""プロジェクトフォルダ内の複数の編集セッションを表示する。"""

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QTabBar, QVBoxLayout, QWidget, QComboBox, QCheckBox,
    QMenu, QWidgetAction, QSplitter, QScrollArea, QDoubleSpinBox,
)

from ..application.editing import open_session, save_session
from ..core.colors import NOTATION, canonical, hex_color, rgba, valid
from ..core.model import Problem
from ..core.palettes import title
from . import theme
from . import dialogs
from .asking import InputDialog
from .panels import ColorButton, choices, color_icon, low_list, section, short_name
from .importing import dropped, receive
from .start import remember_root, settings as app_settings
from .status import Status
from .tools import Tools
from .timeline import Timeline
from .project_count import ProjectCount
from .playback import PlaybackPanel
from .project_settings import CanvasPicker
from .behaviors import BehaviorTree, Settings
from .states import Motions, States
from .menus import limit_menus
from .tips import KEY as TIPS_KEY, NAME_BUTTON, Tips, explain, rows, tab_button
from .management import Management
from ..application.shared import PROJECT, Shared, record
from ..core.time_edit import TIME_OPS
from ..core.checks import inspect
from .catalog import plain
from .canvas import Canvas
from .preview import PREVIEW_ZOOMS, Preview
from .inspector import Tree, Inspector
from ..core.scene import Scene

NAME_WIDTH = 260        # 名前を示す幅の上限


def pane(parent, title):
    widget = QWidget(parent, objectName="panel")
    layout = QVBoxLayout(widget)
    layout.addWidget(QLabel(title, objectName="title"))
    return layout


# レイアウトの番号。F2 から F4 と、保存する設定に使う。1 は、2 に統合した以前の「分割」
PIXELS = 2
LAYOUTS = {PIXELS: "ピクセル編集", 3: "アニメ集中", 4: "ステート編集"}


class Window(Tools, QMainWindow):
    def __init__(self, storage):
        super().__init__()
        self.storage = storage
        # 作ったばかりのプロジェクトは、保存してから「最近開いたプロジェクト」に加える
        self.unlisted = storage.fresh
        self.session = None
        self.resize(1600, 900)
        theme.apply(app_settings().value(theme.KEY, "", str))
        self.setStyleSheet(theme.style())
        self.menuBar().setFixedHeight(36)
        self.setStatusBar(Status())
        self.setAcceptDrops(True)
        self.statusBar().setFixedHeight(32)
        main = QWidget()
        self.setCentralWidget(main)
        layout = QVBoxLayout(main)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.tabs = QTabBar()
        self.sessions = []
        self.project = Shared(storage, self.sessions)
        self.update_title()
        self.tabs.setTabsClosable(True)
        self.tabs.currentChanged.connect(self.switch)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        bar.addWidget(self.tabs)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        bar.setStretch(0, 1)
        # 選択中のタブの名前。タブには保存場所を示すため、分けて置く。押すと名前と説明を変えられる
        self.sprite_name = QPushButton()
        self.sprite_name.setMinimumWidth(40)
        self.sprite_name.clicked.connect(lambda: self.management.run("名前と説明"))
        bar.addWidget(self.sprite_name)
        self.project_count = ProjectCount(storage.root)
        bar.addWidget(self.project_count)
        self.project_count.refresh()
        self.actions = {}
        self.buttons = {}
        for menu, entries in [
            ("ファイル", [("新規", "Ctrl+N", self.create), ("開く", "Ctrl+O", self.choose), ("保存", "Ctrl+S", self.save)]),
            ("編集", [("元に戻す", "Ctrl+Z", self.undo), ("やり直し", "Ctrl+Y", self.redo),
                    ("取消", "Esc", self.cancel)]),
        ]:
            group = self.menuBar().addMenu(menu)
            for text, shortcut, callback in entries:
                action = QAction(text, self)
                action.setShortcut(shortcut)
                action.triggered.connect(callback)
                group.addAction(action)
                self.actions[text] = action
                button = QPushButton(text)
                button.clicked.connect(callback)
                button.setToolTip(shortcut)
                self.buttons[text] = button
                bar.addWidget(button)
        self.buttons["保存"].setObjectName("save")
        self.buttons["取消"].setText("操作キャンセル")
        self.layout_buttons, self.layout_actions = {}, {}
        bar.addSpacing(12)
        self.layout_menu = self.menuBar().addMenu("表示")
        for i, name in LAYOUTS.items():
            action = self.layout_actions[i] = self.layout_menu.addAction(name)
            action.setShortcut(QKeySequence(f"F{i}"))
            action.triggered.connect(lambda _, n=i: self.layout_mode(n))
            control = QPushButton(f"F{i}  {name}", checkable=True, checked=i == PIXELS)
            control.clicked.connect(lambda _, a=action: a.trigger())
            self.layout_buttons[i] = control
            bar.addWidget(control)
        self.columns = columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setChildrenCollapsible(False)
        layout.addWidget(columns, 1)
        self.splits = {}
        left, edit, preview, right = [pane(main, s) for s in ("要素", "ピクセル編集", "プレビュー", "色・プロパティ")]
        for col in (left, edit, preview, right):
            columns.addWidget(col.parentWidget())
        left.takeAt(0).widget().deleteLater()
        self.sidebar = QSplitter(Qt.Orientation.Vertical)
        self.sidebar.setChildrenCollapsible(False)
        navigation = QScrollArea()
        navigation.setWidgetResizable(True)
        navigation.setWidget(self.sidebar)
        navigation.setMinimumWidth(180)
        self.states = States(self)
        self.navigation = QSplitter(Qt.Orientation.Vertical)
        self.navigation.setChildrenCollapsible(False)
        self.navigation.addWidget(navigation)
        self.navigation.addWidget(self.states.parameters_box)
        self.navigation.setStretchFactor(0, 1)
        self.navigation.setSizes([532, 260])
        left.addWidget(self.navigation)
        left = section(self.sidebar, "要素")
        self.parts_box = left.parentWidget().parentWidget()
        self.search = QLineEdit(placeholderText="要素 ID を検索")
        self.search.setClearButtonEnabled(True)
        left.addWidget(self.search)
        self.sorted_view = QComboBox()
        self.sorted_view.addItems(["階層", "描画順  /  手前から"])
        self.sorted_view.activated.connect(lambda: self.refresh())
        left.addWidget(self.sorted_view)
        self.tree = Tree()
        self.search.textChanged.connect(self.tree.filter_ids)
        left.addWidget(self.tree, 1)
        self.tree.currentItemChanged.connect(self.tree_select)
        self.tree.dropped.connect(self.drop)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.more = QPushButton("要素操作 …")
        self.more.clicked.connect(lambda: self.tree_menu(None))
        left.addWidget(self.more)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setObjectName("warning")
        self.details.setMaximumHeight(38)
        left.addWidget(self.details)
        behaviors = section(self.sidebar, "挙動")
        self.behaviors_box = behaviors.parentWidget().parentWidget()
        self.behaviors = BehaviorTree(self)
        self.behaviors.setMinimumHeight(170)
        behaviors.addWidget(self.behaviors, 1)
        self.behavior_more = QPushButton("挙動・エミッター操作 …")
        self.behavior_more.clicked.connect(lambda: self.behaviors.menu(None, self.behavior_more))
        behaviors.addWidget(self.behavior_more)
        left = section(self.sidebar, "画像")
        self.images_box = left.parentWidget().parentWidget()
        animations = section(self.sidebar, "アニメーション")
        self.animations = low_list(Motions)
        rows(self.animations)
        animations.addWidget(self.animations)
        self.create_animation = create = QPushButton("＋ 作成")
        create.clicked.connect(lambda: self.timeline.run("create") if self.session else None)
        animations.addWidget(create)
        self.states.build_list(self.sidebar)
        self.sidebar.setSizes([320, 260, 180, 142, 120])
        columns.addWidget(self.states.graph_pane)
        columns.addWidget(self.states.side)
        for widget in (self.states.graph_pane, self.states.side, self.states.parameters_box):
            widget.hide()
        columns.setSizes([240, 752, 304, 304, 0, 0])
        self.canvas = Canvas()
        self.preview = Preview()
        self.preview.project = lambda: self.project.project
        self.preview.select.connect(self.select)
        self.preview.emitter.connect(self.select_emitter)
        self.preview.handles.changed.connect(self.handle_moved)
        self.preview.handles.moved_origin.connect(lambda: self.management.keep_origin(self.session))
        self.preview.drawn.connect(lambda: self.playback.frame_drawn())
        self.preview.notice.connect(self.statusBar().showMessage)
        self.preview.problem.connect(self.statusBar().fail)
        tools = QHBoxLayout()
        preview.insertLayout(1, tools)
        settings = QWidget()
        popup = QVBoxLayout(settings)
        settings_button = QPushButton("表示設定")
        menu = QMenu(settings_button)
        action = QWidgetAction(menu)
        action.setDefaultWidget(settings)
        menu.addAction(action)
        settings_button.setMenu(menu)
        self.tool = QComboBox()
        self.tool.addItems(["移動", "回転", "拡縮"])
        self.tool.currentTextChanged.connect(lambda name: setattr(self.preview, "tool", name))
        choices(tools, self.tool)
        tools.addWidget(settings_button)
        self.method = QComboBox()
        self.method.addItems(["最近傍", "バイリニア"])
        popup.addWidget(self.method)
        self.mode = QComboBox()
        self.mode.addItems(["保存値", "通常", "加算"])
        popup.addWidget(self.mode)
        self.bg = QComboBox()
        self.bg.addItems(["自動背景", "黒", "白", "灰", "市松"])
        popup.addWidget(self.bg)
        for combo in (self.method, self.mode, self.bg):
            combo.currentIndexChanged.connect(self.settings)
        switches = QHBoxLayout()
        popup.addLayout(switches)
        self.snap = QCheckBox("PixelSnap")
        self.guide = QCheckBox("ガイド全体")
        self.trans = QCheckBox("透明部分も選択")
        for box in (self.snap, self.guide, self.trans):
            box.setChecked(True)
            box.clicked.connect(self.settings)
            switches.addWidget(box)
        effect = QHBoxLayout()
        markers = QHBoxLayout()
        popup.addLayout(markers)
        self.markers = []
        for title in ("ボーン", "アンカー", "ピボット"):
            check = QCheckBox(title, checked=True)
            check.clicked.connect(self.settings)
            self.markers.append(check)
            markers.addWidget(check)
        popup.addLayout(effect)
        self.opacity = QDoubleSpinBox()
        self.factor = QDoubleSpinBox()
        self.blend = QPushButton("ブレンド色")
        self.blend.clicked.connect(self.blend_color)
        for title, spin in (("不透明度", self.opacity), ("ブレンド係数", self.factor)):
            spin.setRange(0, 1)
            spin.setSingleStep(.05)
            spin.setValue(1 if spin == self.opacity else 0)
            spin.valueChanged.connect(self.settings)
            effect.addWidget(QLabel(title))
            effect.addWidget(spin)
        effect.addWidget(self.blend)
        for col, canvas in ((edit, self.canvas), (preview, self.preview)):
            canvas.footer = info = QHBoxLayout()
            if canvas is self.canvas:
                self.file_label = QLabel()
                # 画像や倍率を変えても、右のボタンの位置を動かさない
                self.file_label.setFixedWidth(150)
                info.addWidget(self.file_label)
                zoom = QLabel("100%")
                zoom.setFixedWidth(48)
                canvas.zoomed.connect(lambda n, label=zoom: label.setText(f"{n*100:g}%"))
            else:
                self.canvas_picker = CanvasPicker(self.change_canvas)
                info.addWidget(self.canvas_picker)
                zoom = self.preview_zoom_picker = QComboBox()
                zoom.setMinimumContentsLength(6)
                for value in PREVIEW_ZOOMS:
                    zoom.addItem(f"{value*100:g}%", value)
                zoom.setCurrentText("100%")
                zoom.activated.connect(lambda index: self.preview.zoom_at(self.preview_zoom_picker.itemData(index)))
                canvas.zoomed.connect(self.update_preview_zoom)
            info.addWidget(zoom)
            options = [("等倍", 1), ("全体", "image")]
            if canvas is self.preview:
                options.extend([("選択", "selection"), ("中央", "center")])
            for label, target in options:
                b = QPushButton(label)
                b.clicked.connect(lambda _, c=canvas, t=target: c.zoom_to(t))
                info.addWidget(b)
            info.addStretch()
            col.addWidget(canvas, 1)
        self.canvas.changed.connect(self.refresh)
        self.canvas.cursor_info.connect(self.statusBar().info)
        self.canvas.pointed.connect(self.show_pointed)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(242)
        right.addWidget(scroll, 1)
        content = QWidget(objectName="properties")
        scroll.setWidget(content)
        right = QVBoxLayout(content)
        right.setContentsMargins(3, 3, 3, 3)
        properties = right
        right = section(properties, "描画色・パレット")
        self.palette_panel = right.parentWidget().parentWidget()
        self.swatch = ColorButton("描画色。クリックで色を選択")
        self.swatch.clicked.connect(self.choose_color)
        color_row = QHBoxLayout()
        right.addLayout(color_row)
        color_row.addWidget(self.swatch)
        self.color = QLineEdit(self.canvas.pen)
        self.color.setMaxLength(9)
        self.color.editingFinished.connect(self.set_color)
        self.color.setToolTip("ARGB  #AARRGGBB（#RRGGBB も入力可）")
        color_row.addWidget(self.color)
        self.set_color()
        self.setup_tools(left, edit, right, preview)
        right = section(properties, "挙動・エミッター")
        self.behavior_box = right.parentWidget().parentWidget()
        self.behavior_settings = Settings(self)
        right.addWidget(self.behavior_settings)
        right = section(properties, "基本姿勢")
        self.pose_box = right.parentWidget().parentWidget()
        self.inspector = Inspector()
        self.inspector.change.connect(self.operate)
        self.inspector.lock.connect(self.operate)
        self.inspector.error.connect(self.statusBar().fail)
        self.preview.integer_snap = self.personal.value("preview/integerSnap", True, bool)
        self.inspector.integer_snap.setChecked(self.preview.integer_snap)
        self.inspector.integer_snap.toggled.connect(self.set_integer_snap)
        right.addWidget(self.inspector)
        right = section(properties, "複合スプライト設定", False)
        self.composite_box = right.parentWidget().parentWidget()
        self.saved_mode = QComboBox()
        self.saved_mode.addItems(["通常合成", "加算合成"])
        self.saved_mode.activated.connect(lambda i: self.operate(dict(type="SetBlendMode", blendMode=["Alpha", "Additive"][i])))
        right.addWidget(self.saved_mode)
        self.group = QCheckBox("グループ透過")
        self.group.clicked.connect(lambda v: self.operate(dict(type="SetGroupOpacity", enabled=v)))
        right.addWidget(self.group)
        properties.addStretch()
        self.layout_id = self.base_layout = PIXELS  # base_layout は、図の編集から戻るレイアウト
        self.folded = False                         # ピクセル編集で、下段を再生バーだけに畳んでいるか
        self.timeline = Timeline(self)
        self.animations.itemClicked.connect(self.animation_clicked)
        layout.addWidget(self.timeline.grip)
        layout.addWidget(self.timeline)
        self.playback = PlaybackPanel(self)
        layout.addWidget(self.playback)
        self.context_label = QLabel()
        self.context_label.setMaximumWidth(440)
        self.statusBar().addPermanentWidget(self.context_label)
        self.statusBar().addPermanentWidget(QLabel("60 fps"))
        self.tips_box = QCheckBox("TIPS")
        self.tips_box.clicked.connect(self.set_tips)
        self.statusBar().addPermanentWidget(self.tips_box)
        from .output import Outputs
        self.management = Management(self)
        self.output = Outputs(self)
        from .menus import install
        install(self)
        self.management.restore_view()
        self.refresh()
        from .work_lock import WorkLock
        self.work_lock = WorkLock(self)
        Tips.enabled = self.personal.value(TIPS_KEY, True, bool)
        self.tips_box.setChecked(Tips.enabled)
        explain(self)

    def update_preview_zoom(self, value):
        self.preview_zoom_picker.setCurrentText(f"{value*100:g}%")

    def fit_canvas(self):
        """プロジェクトの解像度を、表示中のプレビューと全タブの発生原点に反映する。"""
        size = self.preview.canvas_size()
        for tab in self.sessions:
            if tab.play:
                tab.play.fit_canvas(size)
        self.preview.fit_canvas()
        self.canvas_picker.show_size(size)

    def change_canvas(self, width, height):
        try:
            if self.project.change_settings(dict(preview=dict(width=width, height=height))):
                self.refresh()
                self.statusBar().showMessage("解像度を変更しました。「プロジェクトを保存」で保存します")
        except (Problem, OSError, ValueError) as exc:
            self.statusBar().fail(exc)

    def show_pointed(self, text):
        self.statusBar().point(text, self.session.doc.target if self.session else "")

    def set_tips(self, enabled):
        Tips.enabled = enabled
        self.tips_box.setChecked(enabled)     # メニューから切り替えたときも揃える
        self.personal.setValue(TIPS_KEY, enabled)
        self.personal.sync()

    def set_theme(self, name):
        """配色を切り替え、次に開いたときのために残す。"""
        self.personal.setValue(theme.KEY, name)
        self.personal.sync()
        theme.apply(name)
        self.setStyleSheet(theme.style())     # 開いている子の画面にも伝わる
        self.draw_tool_icons()
        self.statusBar().recolor()

    def set_integer_snap(self, enabled):
        self.preview.integer_snap = enabled
        self.personal.setValue("preview/integerSnap", enabled)
        self.personal.sync()

    def settings(self):
        p = self.preview
        p.options.update(linear=bool(self.method.currentIndex()), pixel_snap=self.snap.isChecked(),
                         opacity=self.opacity.value(), factor=self.factor.value())
        p.mode = self.mode.currentText()
        p.background = [None, (0, 0, 0, 255), (255, 255, 255, 255), (128, 128, 128, 255), "checker"][self.bg.currentIndex()]
        p.transparent = self.trans.isChecked()
        p.bones, p.anchors, p.pivots = [b.isChecked() for b in self.markers]
        p.guides = self.guide.isChecked()
        p.request()

    def blend_color(self):
        color = dialogs.choose_color(self, "ブレンド色", QColor(*self.preview.options["blend"]))
        if color:
            self.preview.options["blend"] = color.getRgb()[:3]
            self.blend.setIcon(color_icon(color))
            self.preview.request()

    def split_sizes(self):
        """今のレイアウトの列の幅。4 列で残し、図の編集では 左、図、設定、0 とする。"""
        sizes = self.columns.sizes()
        return [sizes[0], *sizes[4:], 0] if self.layout_id == 4 else sizes[:4]

    def leave_states(self):
        """図の編集から、元のレイアウトに戻る。"""
        if self.layout_id == 4:
            self.layout_mode(self.base_layout)

    @property
    def compact(self):
        """下段を再生バーだけにするか。"""
        return self.layout_id == PIXELS and self.folded

    def fold(self, folded):
        self.folded = folded
        self.timeline.sync()
        self.playback.sync()
        self.preview.request()

    def fold_button(self):
        """下段を畳むボタン。タイムラインと、挙動の再生欄に置く。"""
        button = QPushButton()
        button.clicked.connect(lambda: self.fold(not self.folded))
        return button

    def show_fold(self, button, active):
        button.setVisible(active and self.layout_id == PIXELS)
        button.setText("▲ 広げる" if self.folded else "▼ 畳む")

    def animation_clicked(self, item):
        index = self.animations.row(item)+bool(self.session and self.session.doc.particle)
        self.leave_states()
        self.timeline.select_animation(index)

    def layout_mode(self, mode):
        """表示する列を切り替え、切り替えられたかを返す。"""
        refused = not self.ready()
        if not refused and mode == 4 and self.states.doc is None:
            self.statusBar().fail("アニメーションステートは、複合スプライトを開くと使えます")
            refused = True
        if refused:
            for i, b in self.layout_buttons.items():
                b.setChecked(i == self.layout_id)
            return False
        widths = {2: (240, 752, 304, 304), 3: (240, 0, 1056, 304), 4: (240, 1056, 304, 0)}[mode]
        if self.isVisible():
            self.splits[str(self.layout_id)] = self.split_sizes()
        sizes = self.splits.get(str(mode), list(widths))
        if mode == 4:
            widths, sizes = (240, 0, 0, 0, 1056, 304), [sizes[0], 0, 0, 0, *sizes[1:3]]
            self.preview.cancel()
            if self.session.playing:
                self.session.stop()
        else:
            self.base_layout = mode
            widths, sizes = (*widths, 0, 0), [*sizes, 0, 0]
        for i, width in enumerate(widths):
            self.columns.widget(i).setVisible(bool(width))
        # 図では、アニメーションとグループの一覧に場所を譲る
        for box in (self.parts_box, self.images_box):
            box.setVisible(mode != 4)
        self.states.parameters_box.setVisible(mode == 4)
        self.animations.setDragEnabled(mode == 4)
        self.columns.setSizes(sizes)
        self.palette_panel.setVisible(mode != 3)
        self.layout_id = mode
        self.states.refresh()
        self.timeline.sync(force=True)
        self.playback.sync()
        for i, b in self.layout_buttons.items():
            b.setChecked(i == mode)
        self.preview.request()
        return True

    def set_color(self):
        if valid(self.color.text()):
            self.canvas.pen = canonical(self.color.text())
        else:
            self.statusBar().fail(NOTATION)
            return
        self.color.setText(self.canvas.pen)
        self.swatch.set_color(self.canvas.pen)

    def choose_color(self):
        color = dialogs.choose_color(self, "ペンの色", QColor(*rgba(self.canvas.pen).tolist()), alpha=True)
        if color:
            self.color.setText(hex_color(color.getRgb()))
            self.set_color()

    def choose(self):
        from .catalog import choose
        try:
            target = choose(self)
            if target:
                self.load(target)
        except (Problem, OSError, ValueError) as exc:
            self.statusBar().fail(exc)

    def create(self):
        from .catalog import create
        try:
            if create(self):
                particle = self.session.doc.particle
                key, ok = InputDialog.getText(self, "最初のパーツ" if particle else "最初の要素",
                                              "パーツ ID（同名の画像も作成）" if particle else "画像なしの要素 ID")
                if ok and particle:
                    self.first_part(key)
                elif ok and re.fullmatch("[A-Za-z0-9_-]+", key):
                    self.operate(dict(type="AddElement", element=dict(id=key)))
        except (Problem, OSError) as exc:
            self.statusBar().fail(exc)

    def first_part(self, key):
        if not re.fullmatch("[A-Za-z0-9_-]+", key):
            self.statusBar().fail("半角英数字、ハイフン、アンダースコアを使用してください")
            return
        defaults = self.session.doc.project.get("defaults", {})
        if self.operate([dict(type="CreateImage", image=key, width=defaults.get("imageWidth", 8),
                              height=defaults.get("imageHeight", 8)),
                         dict(type="AddElement", element=dict(id=key, image=key))]):
            self.session.show_part(key)
            self.refresh()

    def load(self, target):
        for i, session in enumerate(self.sessions):
            if session.base.target.casefold() == target.casefold():
                self.tabs.setCurrentIndex(i)
                return True
        try:
            session = open_session(self.storage, target)
            self.project.adopt(session)
        except (OSError, Problem) as exc:
            self.statusBar().fail(exc)
            return False
        session.budget = self.budget
        self.budget.tabs.add(session)
        if self.session and not self.ready():
            return False
        self.management.restore_zoom(session)
        if session.mode == "Behavior":
            session.play.start()
        self.sessions.append(session)
        self.management.opened(target)
        index = self.tabs.addTab(target)
        tab_button(self.tabs, index)
        self.tabs.setCurrentIndex(index)
        if self.storage.outdated(target):
            self.statusBar().showMessage("旧形式 #RRGGBBAA を変換して開きました。変更したファイルは次の保存で #AARRGGBB になります")
        return True

    def switch(self, index):
        if self.session and self.session in self.sessions and not self.ready():
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(self.sessions.index(self.session))
            self.tabs.blockSignals(False)
            return
        if self.session:
            self.session.cancel()
            if self.session in self.sessions:
                old = self.sessions.index(self.session)
                self.tabs.setTabText(old, self.session.doc.target + (" *" if self.session.dirty else ""))
            self.session.edit_zoom = self.canvas.zoom
            self.session.preview_zoom = self.preview.zoom
        self.session = self.sessions[index] if 0 <= index < len(self.sessions) else None
        self.preview.attach(self.session)
        self.project_count.refresh()
        self.refresh()

    def close_tab(self, index):
        self.tabs.setCurrentIndex(index)
        if self.tabs.currentIndex() == index and self.ready() and self.may_close():
            self.sessions.pop(index)
            self.tabs.removeTab(index)
            self.switch(self.tabs.currentIndex())

    def select(self, key):
        if self.session and self.ready():
            if not self.session.pinned:
                self.session.override = None
            self.session.cancel()
            if not self.session.play:
                self.session.selected = key or None
            elif key and key != self.session.selected:
                self.session.show_part(key)
            self.refresh()

    def select_emitter(self, key):
        s = self.session
        if s and s.mode == "Behavior" and self.ready():
            s.show_behavior(s.play.behavior, key or None)
            if not s.pinned:
                s.override = None
            self.refresh()

    def handle_moved(self):
        """ハンドル操作中は設定欄だけを更新し、確定後に一覧や履歴も更新する。"""
        if self.preview.handles.active is None:
            self.refresh()
            return
        self.behavior_settings.refresh()
        self.playback.display()

    def tree_select(self, item, prior):
        if self.session and item and self.ready():
            if not self.session.pinned:
                self.session.override = None
            key = item.data(0, Qt.ItemDataRole.UserRole)
            if self.session.play:
                self.session.show_part(key)
                self.refresh_modes()
            self.session.selected = key
            self.update_details()
            self.preview.update()

    def update_details(self):
        session = self.session
        doc = session.doc
        self.refresh_tools()
        self.canvas.attach(session)
        self.inspector.show_element(doc, session.selected)
        if session.mode == "Behavior":
            self.behavior_settings.show_session(session)
        if session.animation:
            self.inspector.enable_fields(False)
        self.timeline.sync()
        self.saved_mode.setCurrentIndex(int(doc.definition.get("blendMode") == "Additive"))
        self.group.setChecked(doc.definition.get("useGroupOpacity", False))
        shared = []
        text = "画像なし  /  画像一覧から割り当て"
        if session.image:
            h, w = session.pixels.shape[:2]
            shared = [e["id"] for e in doc.elements if e["image"] == session.image]
            count = len(shared)
            text = f"{session.image}.png    {w} × {h}"
            shown = doc.nodes.get(session.selected, {}).get("image")
            if shown != session.image:
                text = f"表示 {shown or 'なし'}  /  編集 "+text
            if count > 1:
                text += f"\n共有  {count} 要素"
            if session.image in doc.locks.get("images", ()):
                text += "\n画像ロック中"
        for _, warning in inspect(doc, unused=False)[:3]:
            text += "\n"+warning
        if doc.readonly:
            text += "\n読み取り専用  " + doc.readonly
        self.details.setText(text if "\n" in text or doc.readonly or text.startswith("表示 ") else "")
        self.details.setVisible(bool(self.details.text()))
        self.file_label.setText(f"{short_name(session.image)}  {w}×{h}" if session.image else "画像なし")
        self.file_label.setToolTip(text)
        self.details.setToolTip(text+"\n"+", ".join(shared))
        chain = []
        node = session.selected
        while node:
            chain.append(node)
            node = doc.nodes[node].get("parentId")
        if session.mode == "Behavior":
            chain = [k for k in (session.play.emitter, session.play.behavior) if k]
            chain[-1:] = [title(k, session.play.definition()) for k in chain[-1:]]
        path = " › ".join(reversed(chain)) or "選択なし"
        self.context_label.setText("   /   ".join(filter(None, (path, self.used.itemText(0)))))
        self.context_label.setToolTip(path)
        self.statusBar().info(doc.target)

    def refresh_modes(self):
        """種類と左側の選択に合わせ、一覧、設定欄、下部の表示を切り替える。"""
        s = self.session
        particle = bool(s and s.doc.particle)
        self.parts_box.rename("パーツ" if particle else "要素")
        self.search.setPlaceholderText("パーツ ID を検索" if particle else "要素 ID を検索")
        self.more.setText("パーツ操作 …" if particle else "要素操作 …")
        self.assign_button.setText("パーツへ割当" if particle else "要素へ割当")
        self.sorted_view.setVisible(not particle)
        self.behaviors_box.setVisible(particle)
        self.behavior_more.setEnabled(particle and not s.doc.readonly)
        behavior = particle and s.mode == "Behavior"
        self.behavior_box.setVisible(behavior)
        self.pose_box.setVisible(not behavior)
        self.composite_box.setVisible(not particle)
        if particle:
            self.behaviors.populate(s)
        else:
            self.behaviors.clear()
        self.timeline.sync()
        self.playback.sync()
        limit_menus(self)
        self.preview.request()

    def unsaved(self):
        """開いているタブかプロジェクト（共通パレットと設定）に、保存していない変更があるか。"""
        return self.project.dirty or any(tab.dirty or tab.pending is not None for tab in self.sessions)

    def update_title(self):
        """開いているプロジェクトと状態を示す。名前は、タスクバーでも読めるように先に置く。"""
        from .. import __version__
        if self.storage.suspended:
            state = "AI が作業中"
        elif self.unsaved():
            state = "作業中・未保存の変更あり"
        else:
            state = "作業中"
        root = self.storage.root
        self.setWindowTitle(f"{self.project.project.get('name') or root.name or root}（{state}）   /   SpriteMaster {__version__}")

    def show_name(self):
        """選択中のタブの名前。名前がなければフォルダ名を示す。長ければ末尾を省き、全体と説明は TIPS で示す。"""
        button = self.sprite_name
        button.setVisible(self.session is not None)
        if not self.session:
            button.setText("")
            button.setToolTip("")
            return
        definition = self.session.doc.definition
        name = definition.get("name") or self.session.base.target.split("/")[-1]
        text = button.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, NAME_WIDTH)
        button.setText(text.replace("&", "&&"))         # & をショートカットの印として扱わせない
        button.setToolTip("\n".join(filter(None, (name, definition.get("memo"), NAME_BUTTON))))

    def refresh(self):
        s = self.session
        composite = self.states.doc is not None
        if self.layout_id == 4 and not composite:
            self.leave_states()
        for control in (self.layout_buttons[4], self.layout_actions[4]):
            control.setEnabled(composite)
        self.fit_canvas()
        self.refresh_modes()
        self.show_name()
        if s:
            if s in self.sessions:
                index = self.sessions.index(s)
                self.tabs.setTabText(index, s.base.target + (" *" if s.dirty else ""))
                self.tabs.setTabToolTip(index, plain("\n".join(filter(None, map(s.doc.definition.get, ("name", "memo"))))))
            ids = None
            if self.sorted_view.currentIndex() and not s.doc.particle:
                try:
                    scene = Scene(s.pose(), *self.preview.canvas_size())
                    ids = [item.key for item in reversed(scene.items)]
                except Problem as exc:
                    self.statusBar().fail(exc)
            self.tree.populate(s.doc, ids, s.selected if s.mode != "Behavior" else None)
            self.tree.filter_ids(self.search.text())
            self.update_details()
        else:
            self.refresh_tools()
            self.tree.clear()
            self.canvas.session = None
            self.details.clear()
            self.details.hide()
            self.file_label.clear()
            self.context_label.clear()
            self.inspector.hide()
        for widget in (self.saved_mode, self.group, self.more):
            widget.setEnabled(bool(s and not s.doc.readonly and (not s.animation or s.doc.particle)))
        self.preview_zoom_picker.setEnabled(s is not None)
        for name, enabled in (("保存", s and (s.dirty or s.pending)), ("元に戻す", s and s.undo_stack),
                              ("やり直し", s and s.redo_stack), ("取消", s)):
            self.actions[name].setEnabled(bool(enabled))
            self.buttons[name].setEnabled(bool(enabled))
        self.management.save_everything.setEnabled(self.unsaved())
        self.update_title()
        if self.palette_window:
            self.palette_window.mark()
        self.states.refresh()
        self.canvas.update()
        self.preview.request()

    def operate(self, op, confirm=False):
        """1 回の操作として変える。confirm は、確認を済ませたか、確認しなくてよいときに指定する。"""
        s = self.session
        if not s or not self.ready():
            return False
        self.canvas.cancel()
        self.preview.handles.active = None
        operations = op if isinstance(op, list) else [op]
        op = operations[0]
        if s.animation and op["type"] in ("SetElement", "SetElementImage", "ReparentElement", "ReorderElement"):
            self.statusBar().fail("基本姿勢に切り替えてください")
            return False
        s.playing = False
        screen = self.preview.canvas_size()
        try:
            if op["type"] in TIME_OPS:
                self.storage.operation(s.doc.target, None, record(operations))
            try:
                s.change(operations, screen, confirm)
            except Problem as exc:
                if exc.code not in ("ZERO_PARENT_SCALE", "CONFIRMATION_REQUIRED"):
                    raise
                answer = QMessageBox.question(self, "操作の確認", str(exc))
                if answer != QMessageBox.StandardButton.Yes:
                    s.cancel()
                    self.refresh()
                    return
                if exc.code == "ZERO_PARENT_SCALE":
                    op["keepWorldTransform"] = False
                s.change(operations, screen, confirm=True)
            if op["type"] == "SetElementImage" and not s.pinned:
                s.override = None
            if op["type"] == "AddElement":
                if not s.pinned:
                    s.override = None
                self.show_element(op["element"]["id"])
            elif "newId" in op and op["type"] in ("RenameElement", "DuplicateElement"):
                self.show_element(op["newId"])
            self.refresh()
            if s.warnings:
                self.statusBar().showMessage(" / ".join(s.warnings))
            return True
        except (Problem, ValueError, ArithmeticError, OSError) as exc:
            self.refresh()
            self.statusBar().fail(exc)

    def show_element(self, key):
        if self.session.play:
            self.session.show_part(key)
        self.session.selected = key

    def drop(self, key, parent, slot):
        if slot < 0:
            self.operate(dict(type="ReparentElement", elementId=key, parentId=parent))
        else:
            self.operate(dict(type="ReorderElement", elementId=key, index=slot))

    def tree_menu(self, pos):
        s = self.session
        if not s or s.doc.readonly or (s.animation and not s.play):
            return
        doc = s.doc
        key = s.selected
        menu = QMenu(self)
        actions = {"追加": "AddElement"}
        if key:
            actions.update({"改名": "RenameElement", "複製": "DuplicateElement",
                            "連番複製": "DuplicateElements", "親を変更": "ReparentElement",
                            "削除": "RemoveElement"})
            if doc.particle:
                actions.update({"上へ": "Up", "下へ": "Down"})
                for label in ("親を変更", "連番複製"):
                    del actions[label]
            locked = key in doc.locks.get("elements", ())
            actions["要素ロック解除" if locked else "要素ロック"] = "UnlockElement" if locked else "LockElement"
            if s.image:
                actions["画像を独立化"] = "MakeImageUnique"
                locked = s.image in doc.locks.get("images", ())
                actions["画像ロック解除" if locked else "画像ロック"] = "UnlockImage" if locked else "LockImage"
        for label in actions:
            menu.addAction(label)
        point = self.tree.viewport().mapToGlobal(pos) if pos is not None else self.more.mapToGlobal(self.more.rect().bottomLeft())
        chosen = menu.exec(point)
        if not chosen:
            return
        kind = actions[chosen.text()]
        if kind in ("Up", "Down"):
            index = list(doc.nodes).index(key)+(1 if kind == "Down" else -1)
            if 0 <= index < len(doc.nodes):
                self.operate(dict(type="ReorderElement", elementId=key, index=index))
            return
        if kind == "AddElement" and doc.particle and not doc.images:
            self.statusBar().fail("先に画像を作成するか取り込んでください")
            return
        op = dict(type=kind, elementId=key)
        if kind in ("AddElement", "RenameElement", "DuplicateElement", "DuplicateElements", "MakeImageUnique"):
            label = {"MakeImageUnique": "画像名", "DuplicateElements": "ID 接頭辞"}.get(kind, "要素 ID")
            name, ok = InputDialog.getText(self, chosen.text(), label)
            if not ok:
                return
            if not re.fullmatch("[a-zA-Z0-9_-]+", name):
                self.statusBar().fail("半角英数字、ハイフン、アンダースコアを使用してください")
                return
            if kind == "AddElement":
                image, ok = InputDialog.getItem(self, "追加", "単体画像",
                                                [*([] if doc.particle else ["画像なし"]), *doc.images], 0, False)
                if not ok:
                    return
                op = dict(type=kind, element=dict(id=name, image=image) if doc.particle else
                          dict(id=name, parentId=key, image=None if image == "画像なし" else image))
            elif kind == "MakeImageUnique":
                op["newName"] = name
            elif kind == "DuplicateElements":
                count, ok = InputDialog.getInt(self, "連番複製", "個数", 2, 1, 4096)
                if not ok:
                    return
                op.update(idPrefix=name, count=count)
            else:
                op["newId"] = name
                if kind == "DuplicateElement" and not doc.particle:
                    op["includeChildren"] = QMessageBox.question(self, "複製", "子孫も複製しますか？") == QMessageBox.StandardButton.Yes
            if kind.startswith("Duplicate"):
                if doc.animations:
                    op["copyKeys"] = QMessageBox.question(self, "複製", "キーも複製しますか？") == QMessageBox.StandardButton.Yes
                op["copyImages"] = QMessageBox.question(self, "複製", "画像も独立させますか？") == QMessageBox.StandardButton.Yes
        elif kind == "ReparentElement":
            names = ["画面", *[k for k in doc.nodes if k != key]]
            parent, ok = InputDialog.getItem(self, "親変更", "新しい親", names, 0, False)
            if not ok:
                return
            op["parentId"] = None if parent == "画面" else parent
            op["keepWorldTransform"] = QMessageBox.question(self, "親変更", "画面上の姿勢を維持しますか？") == QMessageBox.StandardButton.Yes
        elif kind in ("LockImage", "UnlockImage"):
            op = dict(type=kind, image=s.image)
        self.operate(op)

    def undo(self):
        self.canvas.cancel()
        self.session.history()
        self.refresh()

    def redo(self):
        self.canvas.cancel()
        self.session.history(redo=True)
        self.refresh()

    def cancel(self):
        self.color.setText(self.canvas.pen)
        self.canvas.cancel()
        self.preview.cancel()
        self.states.cancel()
        self.refresh()

    def save(self):
        if not self.ready():
            return False
        self.preview.cancel()
        try:
            try:
                self.session.check_editable()
                together = self.storage.fresh or self.project.needs(self.session.doc.binding["name"])
                if together and not self.save_project():
                    return False
                save_session(self.storage, self.session, self.management.prefs.get("backup", True))
            except Problem as exc:
                if exc.status != 6:
                    raise
                return self.management.resolve_conflict()
        except (OSError, Problem) as exc:
            QMessageBox.warning(self, "保存できません", str(exc))
            return False
        self.project_count.refresh()
        self.refresh()
        self.statusBar().showMessage(f"保存しました　{PROJECT}も保存" if together else "保存しました")
        return True

    def save_project(self, complete=False):
        """共通パレットと設定を保存する。複合スプライトを開いていなくても使える。"""
        self.flush_palette()
        if not self.ready():
            return False
        try:
            self.project.save(self.management.prefs.get("backup", True), complete)
        except (OSError, Problem) as exc:
            if getattr(exc, "status", 0) == 6:
                self.management.resolve_project(exc)
            else:
                QMessageBox.warning(self, "プロジェクトを保存できません", str(exc))
            return False
        if self.unlisted:
            self.unlisted = False
            remember_root(self.storage.root)
            self.management.flush()
        self.refresh()
        self.statusBar().showMessage("プロジェクトを保存しました")
        return True

    def may_close_project(self):
        if not self.project.dirty:
            return True
        buttons = QMessageBox.StandardButton
        text = ("新しいプロジェクトを保存しますか？\n保存しなければ、プロジェクトのファイルは作られません。"
                if self.unlisted else f"{PROJECT}の変更を保存しますか？")
        answer = QMessageBox.question(self, "未保存の変更", text,
                                      buttons.Save | buttons.Discard | buttons.Cancel)
        if answer == buttons.Discard:
            self.storage.keep_draft(None)
            return True
        return answer == buttons.Save and self.save_project()

    def may_close(self):
        if not self.session or not self.session.dirty:
            return True
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(self, "未保存の変更", "変更を保存しますか？",
                                      buttons.Save | buttons.Discard | buttons.Cancel)
        return answer == buttons.Discard or (answer == buttons.Save and self.save())

    def changeEvent(self, event):
        # エクスプローラーなど、画面の外で増減したデータを、戻ってきたときに反映する
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, "project_count"):
            self.project_count.refresh()
        super().changeEvent(event)

    def dragEnterEvent(self, event):
        if dropped(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = dropped(event.mimeData())
        if paths:
            event.acceptProposedAction()
            # 確認画面を開いている間、ドラッグ元のアプリを待たせない
            QTimer.singleShot(0, lambda: receive(self, paths))

    def closeEvent(self, event):
        self.flush_palette()
        if self.session and not self.ready():
            event.ignore()
            return
        if self.session:
            for index, session in enumerate(self.sessions):
                if session.dirty:
                    self.tabs.setCurrentIndex(index)
                    if not self.may_close():
                        event.ignore()
                        return
        if not self.may_close_project():
            event.ignore()
            return
        if self.palette_window:
            self.palette_window.close()
        self.work_lock.stop()
        self.management.finish()
        self.timeline.timer.stop()
        self.playback.timer.stop()
        self.states.timer.stop()
        self.timeline.log.close()
        self.preview.timer.stop()
