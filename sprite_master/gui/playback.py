"""挙動の再生欄。制作データではなく、タブごとの再生状態を操作する。"""

import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from ..core.model import Problem
from ..core.particle_scene import ParticleScene
from . import theme

STEPS = 10000
NAME_WIDTH = 120


class Bars(QWidget):
    """エミッターごとの継続発生の期間と一斉発生の時刻。クリックで時刻を移す。"""
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.rows, self.span, self.head, self.current = [], 1., 0., None
        self.duration, self.shown = 1., frozenset()

    def show_rows(self, behavior, span, head, current, shown):
        self.rows = behavior["emitters"]
        self.duration, self.span, self.head = behavior["duration"], max(span, 1e-6), head
        self.current, self.shown = current, shown
        self.setMinimumHeight(max(1, len(self.rows))*20)
        self.update()

    def place(self, seconds):
        return NAME_WIDTH+seconds/self.span*max(1, self.width()-NAME_WIDTH-4)

    def paintEvent(self, event):
        painter = QPainter(self)
        for i, e in enumerate(self.rows):
            y = i*20
            active = e["id"] in self.shown
            painter.setPen(theme.color("accent" if e["id"] == self.current else "label" if active else "row_off"))
            painter.drawText(QRectF(2, y, NAME_WIDTH-6, 20), Qt.AlignmentFlag.AlignVCenter, e["id"])
            painter.fillRect(QRectF(NAME_WIDTH, y+2, self.width()-NAME_WIDTH-4, 16), theme.color("field"))
            emission = e["emission"]
            end = self.duration if emission["endTime"] is None else emission["endTime"]
            if emission["rate"] and end > emission["startTime"]:
                left = self.place(min(self.span, emission["startTime"]))
                painter.fillRect(QRectF(left, y+5, self.place(min(self.span, end))-left, 10),
                                 theme.color("bar" if active else "bar_off"))
            painter.setPen(QPen(theme.color("warning" if active else "row_off"), 3))
            for burst in emission["bursts"]:
                if burst["time"] <= self.span:
                    x = int(self.place(burst["time"]))+1
                    painter.drawLine(x, y+4, x, y+16)
        painter.setPen(QPen(theme.color("playhead"), 1))
        x = int(self.place(self.head))
        painter.drawLine(x, 0, x, self.height())
        painter.end()

    def mousePressEvent(self, event):
        x = event.position().x()
        if event.button() == Qt.MouseButton.LeftButton and x >= NAME_WIDTH:
            self.seek.emit((x-NAME_WIDTH)/max(1, self.width()-NAME_WIDTH-4)*self.span)


class PlaybackPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.s = None
        self.last = time.monotonic()
        self.timer = QTimer(self, interval=16)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.toggle_button = self.button(bar, "▶ 再生", self.toggle)
        self.button(bar, "■ 停止", self.stop, "先頭に戻して止めます")
        self.button(bar, "最初から", self.restart, "先頭から再生します。毎回変更の場合は乱数の値も変わります")
        self.button(bar, "◀", lambda: self.step(-1), "1/60 秒戻る")
        self.button(bar, "▶", lambda: self.step(1), "1/60 秒進む")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, STEPS)
        self.slider.valueChanged.connect(lambda v: self.seek(v/STEPS*self.s.play.span))
        bar.addWidget(self.slider, 1)
        self.clock = QLabel()
        self.clock.setMinimumWidth(110)
        bar.addWidget(self.clock)
        bar.addWidget(QLabel("速度"))
        self.speed = QComboBox()
        for value in (.1, .25, .5, 1., 2., 4.):
            self.speed.addItem(f"{value:g}", value)
        self.speed.activated.connect(lambda i: setattr(self.s.play, "speed", self.speed.itemData(i)))
        bar.addWidget(self.speed)
        self.loop = QCheckBox("ループ")
        self.loop.setToolTip("確認用の一時的な切り替えです。保存値は挙動の設定で変更します")
        self.loop.clicked.connect(self.change_loop)
        bar.addWidget(self.loop)
        self.fold_button = window.fold_button()
        bar.addWidget(self.fold_button)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.seed = QLabel()
        self.seed.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bar.addWidget(self.seed)
        self.fix = self.button(bar, "この値で固定", self.fix_seed, "今の散り方を保存し、常に同じ動きにします")
        self.vary = self.button(bar, "毎回変更に戻す", self.vary_seed)
        self.button(bar, "別の値で再生", self.another, "保存値を変えずに、別の散り方を試します")
        self.center = self.button(bar, "原点を中央へ", self.center_origin, "移動した発生原点を画面の中央に戻します")
        bar.addStretch()
        self.count = QLabel()
        bar.addWidget(self.count)
        self.bars = Bars()
        self.bars.seek.connect(self.seek)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.bars)
        layout.addWidget(self.scroll, 1)

    def button(self, layout, title, callback, tip=""):
        button = QPushButton(title)
        button.clicked.connect(lambda: self.guard(callback))
        button.setToolTip(tip)
        layout.addWidget(button)
        return button

    def guard(self, callback):
        if not self.s:
            return
        try:
            callback()
        except Problem as exc:
            self.window_.statusBar().fail(exc)

    def sync(self):
        s = self.window_.session
        if s is not self.s:
            if self.s and self.s.play:
                self.s.play.running = False
            self.timer.stop()
        self.s = s if s and s.play else None
        active = bool(self.s and self.s.mode == "Behavior")
        self.setVisible(active)
        if not active:
            self.timer.stop()
            return
        rows = len(self.s.play.definition()["emitters"])
        compact = self.window_.compact
        self.window_.show_fold(self.fold_button, True)
        self.scroll.setVisible(not compact)
        self.setFixedHeight(60 if compact else 68+min(5, max(1, rows))*20)
        if self.s.play.running and not self.timer.isActive():
            self.run()
        self.display()

    def display(self):
        play = self.s.play
        try:
            player, span = play.player(), play.span
        except Problem as exc:
            play.running = False
            self.window_.statusBar().fail(exc)
            return
        position = play.position
        self.slider.blockSignals(True)
        self.slider.setValue(round(position/span*STEPS) if span else 0)
        self.slider.blockSignals(False)
        self.clock.setText(f"{position:.2f} / {span:.2f} 秒")
        self.speed.setCurrentIndex(self.speed.findData(play.speed))
        self.loop.setChecked(player.loop)
        self.toggle_button.setText("Ⅱ 一時停止" if play.running else "▶ 再生")
        random = play.definition()["random"]
        fixed = random["mode"] == "Fixed"
        self.seed.setText(f"乱数　{'固定' if fixed else '毎回変更'}　今回の値 {play.seed}")
        editable = not self.s.doc.readonly
        self.fix.setEnabled(editable and not (fixed and play.seed == random["seed"]))
        self.vary.setEnabled(editable and fixed)
        self.center.setEnabled(play.origin is not None)
        self.show_count()
        self.bars.show_rows(play.definition(), span, position, play.emitter, play.shown)

    def frame_drawn(self):
        self.show_count()
        if self.timer.isActive():
            self.tick()

    def show_count(self):
        if not self.s or self.s.mode != "Behavior":
            return
        cache = self.window_.preview.cache
        if cache and isinstance(cache[1], ParticleScene):
            number = sum(len(c.age) for c in cache[1].clouds)
            self.count.setText(f"粒子 {number} ／ 見積もり {self.s.play.player().estimate}")

    def run(self):
        self.last = time.monotonic()
        self.timer.start()

    def toggle(self):
        play = self.s.play
        if play.running:
            play.running = False
        else:
            play.start()
        self.update_view()

    def stop(self):
        self.s.play.seek(0)
        self.update_view()

    def restart(self):
        self.s.play.restart()
        self.s.play.running = True
        self.update_view()

    def another(self):
        self.s.play.another()
        self.update_view()

    def center_origin(self):
        self.s.play.origin = None
        self.s.play.trail.clear()
        self.window_.management.keep_origin(self.s)
        self.update_view()

    def step(self, count):
        self.seek(self.s.play.position+count/60)

    def seek(self, seconds):
        self.s.play.seek(seconds)
        self.update_view()

    def change_loop(self, enabled):
        play = self.s.play
        position = play.position
        play.loop = enabled
        play.time = min(position, play.span)
        play.trail.clear()
        self.update_view()

    def update_view(self):
        if self.s.play.running:
            self.run()
        else:
            self.timer.stop()
        self.display()
        self.window_.preview.request()

    def fix_seed(self):
        play = self.s.play
        if self.window_.operate(dict(type="SetBehavior", behaviorId=play.behavior,
                                     values=dict(random=dict(mode="Fixed", seed=play.seed)))):
            play.override = None
            self.display()

    def vary_seed(self):
        play = self.s.play
        # 切り替えただけでは見た目を変えず、次に最初から再生するときに変える。
        play.drawn, play.override = play.seed, None
        if self.window_.operate(dict(type="SetBehavior", behaviorId=play.behavior,
                                     values=dict(random=dict(mode="Time")))):
            self.display()

    def tick(self):
        if not self.s or self.s.mode != "Behavior" or not self.s.play.running:
            self.timer.stop()
            if self.s and self.s.mode == "Behavior":
                self.display()
            return
        if self.window_.preview.job:
            # 計算中に画面を描き直すと計算が遅れるため、次のコマができるまで待つ。
            return
        now = time.monotonic()
        # 待った時間もまとめて進め、間のコマだけを省く。
        self.guard(lambda: self.s.play.advance(now-self.last))
        self.last = now
        self.display()
        self.window_.preview.request()
