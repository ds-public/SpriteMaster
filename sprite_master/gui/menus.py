"""ツールバーとメニューの同一操作を共有する。"""

from PySide6.QtGui import QActionGroup

from . import theme
from .asking import InputDialog
from .tips import Tips


def choices(menu, title, combo):
    group = menu.addMenu(title)
    for i in range(combo.count()):
        action = group.addAction(combo.itemText(i))
        action.setCheckable(True)
        action.triggered.connect(lambda _, index=i: combo.setCurrentIndex(index))

    def sync():
        for index, item in enumerate(group.actions()):
            item.setChecked(index == combo.currentIndex())

    group.aboutToShow.connect(sync)


REASONS = {
    "イベント追加": "パーティクルのアニメーションにイベントはありません",
    "イベント編集": "パーティクルのアニメーションにイベントはありません",
    "イベントログ": "パーティクルのアニメーションにイベントはありません",
    "欠落参照修復": "パーティクルでは使用中のパーツを削除できないため、不要です",
    "孤立トラック整理": "パーティクルでは使用中のパーツを削除できないため、不要です",
}


def limit_menus(window):
    """種類に合わない操作を無効にし、理由をツールチップで示す。"""
    particle = bool(window.session and window.session.doc.particle)
    for entry in window.menuBar().actions():
        entry.menu().setToolTipsVisible(True)
        for action in entry.menu().actions():
            if action.text() in REASONS:
                action.setEnabled(not particle)
                action.setToolTip(REASONS[action.text()] if particle else "")


def install(window):
    w = window
    menus = {entry.text(): entry.menu() for entry in w.menuBar().actions()}
    edit, view, timeline = (menus[label] for label in ("編集", "表示", "アニメーション"))
    for action in menus["画像"].actions():
        if action.text() in ("コピー", "貼り付け", "全選択", "選択解除", "切り取り", "選択範囲を消去"):
            edit.addAction(action)
        if action.text() in ("等倍", "全体に合わせる", "選択範囲に合わせる"):
            view.addAction(action)
        if action.text() == "取り込み…":
            menus["ファイル"].addAction("PNG 取り込み…").triggered.connect(action.trigger)
    edit.addSeparator()
    edit.addAction(next(action for action in menus["ファイル"].actions() if action.text() == "名前と説明"))
    edit.addSeparator()
    settings = edit.addMenu("個人設定")
    settings.addAction("履歴上限…").triggered.connect(w.limits)
    settings.addAction("正式保存前のバックアップ…").triggered.connect(lambda: w.management.run("正式保存前のバックアップ"))
    for action in menus["ファイル"].actions():
        if action.text() in ("バックアップ作成", "復旧候補"):
            menus["ツール"].addAction(action)
    choices(view, "ピクセル編集グリッド", w.canvas.grid_picker)
    choices(view, "プレビューグリッド", w.preview.grid_picker)
    choices(view, "背景", w.bg)
    choices(view, "合成方式", w.mode)
    choices(timeline, "再生速度", w.timeline.speed)
    for parent, label, box in [(timeline, "ループ", w.timeline.loop), (view, "オニオンスキン", w.timeline.onion),
                               (view, "絵だけ再生", w.timeline.plain),
                               (view, "透明部分も選択", w.trans), (view, "ボーン・基準点", w.guide)]:
        action = parent.addAction(label)
        action.setCheckable(True)
        action.triggered.connect(box.click)
        parent.aboutToShow.connect(lambda a=action, b=box: a.setChecked(b.isChecked()))
        parent.aboutToShow.connect(lambda a=action, b=box: a.setEnabled(b.isEnabled()))
    for label, code in [("キー追加", "add"), ("キー削除", "remove"), ("イベント追加", "event"),
                        ("イベント編集", "event_edit"), ("イベントログ", "log")]:
        timeline.addAction(label).triggered.connect(lambda _, key=code: w.timeline.run(key))

    def reset():
        if w.ready():
            w.splits.clear()
            w.folded = False
            w.timeline.heights.clear()
            w.layout_mode(2)
            w.splits.clear()
            w.columns.setSizes([240, 752, 304, 304, 0, 0])
            w.navigation.setSizes([532, 260])
            w.states.side.setSizes([532, 260])
            w.states.middle.setSizes([600, 190])

    def safe_area():
        value, ok = InputDialog.getInt(w, "安全領域", "各辺の内側余白（%）　0 で非表示",
                                       w.preview.safe_margin, 0, 49)
        if ok:
            w.preview.safe_margin = value
            w.preview.update()

    view.addSeparator()
    themes = QActionGroup(view)
    for label, name in (("ライトモード", theme.LIGHT), ("ダークモード", theme.DARK)):
        action = themes.addAction(view.addAction(label))
        action.setCheckable(True)
        action.triggered.connect(lambda _, n=name: w.set_theme(n))
        view.aboutToShow.connect(lambda a=action, n=name: a.setChecked(theme.current == n))
    view.addSeparator()
    tips = view.addAction("TIPS を表示")
    tips.setCheckable(True)
    tips.triggered.connect(w.set_tips)
    view.aboutToShow.connect(lambda: tips.setChecked(Tips.enabled))
    view.addAction("安全領域…").triggered.connect(safe_area)
    view.addAction("配置初期化").triggered.connect(reset)
    # 書き出しや取り込みを加え終えてから、終了を最後へ移す
    files = menus["ファイル"]
    leave = next(action for action in files.actions() if action.text() == "終了")
    files.addSeparator()
    files.addAction(leave)
