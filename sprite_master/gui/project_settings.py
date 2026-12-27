"""プロジェクト設定の入力画面と、プレビューの解像度の選択。

設定の誤りで制作データを壊さないよう、JSON の文字列は編集させず、項目ごとに範囲を限った入力欄を使う。
"""

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
    QLabel, QLineEdit, QSpinBox, QVBoxLayout,
)

from ..core.model import NAME_LENGTH
from ..core.palettes import titles
from .preview import PREVIEW_SIZE
from .timeline import EASES
from .tips import CANVAS, SETTINGS, describe

SIDE = 64, 2560                 # 画面から指定できる解像度の範囲
PRESETS = [(2560, 1440)]+[(PREVIEW_SIZE[0]//n, PREVIEW_SIZE[1]//n) for n in (1, 2, 3, 4, 5, 6, 8, 10)]
CUSTOM = "カスタム…"
MAX = 2147483647


def size_text(size):
    return "{}×{}".format(*size)


def number(value, low, high, step=1):
    spin = QSpinBox()
    # 手で書かれた設定が範囲の外でも、開いただけで値を変えない
    spin.setRange(min(low, value), max(high, value))
    spin.setSingleStep(step)
    spin.setValue(value)
    return spin


def dialog_buttons(dialog):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


class CanvasPicker(QComboBox):
    """プレビューの解像度。選ばれた寸法を choose に渡し、反映は呼び出し側に任せる。"""

    def __init__(self, choose):
        super().__init__()
        self.choose, self.size_ = choose, None
        self.activated.connect(self.pick)
        self.setMinimumContentsLength(len("2560×1440"))         # 列が狭くても寸法を欠かさない

    def show_size(self, size):
        if size == self.size_:
            return
        self.size_ = size
        self.clear()
        sizes = PRESETS if size in PRESETS else [size, *PRESETS]
        for item in sizes:
            self.addItem(size_text(item), item)
        self.addItem(CUSTOM)
        self.setCurrentIndex(sizes.index(size))

    def pick(self, index):
        size = self.itemData(index) or custom_size(self, self.size_)
        if size and tuple(size) != self.size_:
            self.choose(*size)
        self.setCurrentText(size_text(self.size_))       # 取りやめや失敗のときは元の表示に戻す


def custom_size(parent, size):
    dialog = QDialog(parent.window())
    dialog.setWindowTitle("プレビューの解像度")
    form = QFormLayout(dialog)
    fields = [QSpinBox(), QSpinBox()]
    for field, value, label in zip(fields, size, ("X（幅）", "Y（高さ）")):
        field.setRange(*SIDE)
        field.setValue(value)
        field.setSuffix(" px")
        form.addRow(label, field)
    form.addRow(QLabel("{}～{}。縦横比は自由です".format(*SIDE)))
    form.addRow(dialog_buttons(dialog))
    describe(dialog)
    return tuple(field.value() for field in fields) if dialog.exec() else None


class SettingsDialog(QDialog):
    def __init__(self, window, initial):
        super().__init__(window)
        self.setWindowTitle("プロジェクト設定")
        self.initial, self.fields, self.defaults = initial, {}, {}
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.add(form, "プロジェクト名", ("name",), window.storage.root.name,
                 QLineEdit(self.value(("name",), window.storage.root.name), maxLength=NAME_LENGTH))
        grid = QGridLayout()
        layout.addLayout(grid)

        form = self.group(grid, 0, 0, "プレビュー")
        self.number(form, "幅", ("preview", "width"), PREVIEW_SIZE[0], *SIDE)
        self.number(form, "高さ", ("preview", "height"), PREVIEW_SIZE[1], *SIDE)
        scale = QDoubleSpinBox()
        scale.setDecimals(3)
        value = self.value(("preview", "scale"), 1)
        scale.setRange(min(.001, value), max(64, value))
        scale.setValue(value)
        self.add(form, "AI の描画倍率", ("preview", "scale"), 1, scale)
        self.check(form, "AI の描画で PixelSnap を使う", ("preview", "pixelSnap"), True)
        self.choice(form, "AI の描画の補間", ("preview", "filter"), [("最近傍", "Nearest"), ("バイリニア", "Bilinear")])

        form = self.group(grid, 1, 0, "アトラス")
        self.choice(form, "幅と高さの揃え方", ("atlasSizeMode",), [("8 の倍数", "MultipleOf8"), ("2 の累乗", "PowerOfTwo")])
        self.number(form, "出力上限", ("limits", "maxAtlasDimension"), 2048, 16, MAX)
        self.number(form, "読み込み上限", ("limits", "maxAtlasReadDimension"), 16384, 16, MAX)

        form = self.group(grid, 0, 1, "新規作成の初期値")
        names = titles(window.project.current)
        saved = self.value(("defaults", "palette"), None)
        if saved and saved not in names:
            names[saved] = saved
        self.choice(form, "パレット", ("defaults", "palette"), [("なし", None), *((shown, key) for key, shown in names.items())])
        self.choice(form, "パレット外の色", ("defaults", "paletteMode"),
                    [("制限なし", "None"), ("警告", "Warning"), ("近似色", "Nearest")])
        for label, key in (("画像の幅", "imageWidth"), ("画像の高さ", "imageHeight")):
            self.number(form, label, ("defaults", key), 8, 8, 16384, 8)
        self.number(form, "優先度", ("defaults", "elementPriority"), 0, -MAX, MAX)
        self.choice(form, "Ease", ("defaults", "animationEase"), [(name, name) for name in EASES])

        form = self.group(grid, 1, 1, "上限")
        for label, key, default, low, step in (
                ("画像の幅", "maxImageWidth", 2048, 8, 8), ("画像の高さ", "maxImageHeight", 2048, 8, 8),
                ("要素・パーツの数", "maxElements", 4096, 1, 1), ("粒子の数", "maxParticles", 10000, 1, 1),
                ("再生の長さ（フレーム）", "maxDurationFrames", 216000, 1, 1),
                ("シートの一辺", "maxSheetDimension", 16384, 1, 1),
                ("プレビュー出力の一辺", "maxPreviewDimension", 16384, 1, 1)):
            self.number(form, label, ("limits", key), default, low, MAX//step*step, step)

        self.notice = QLabel(objectName="warning")
        layout.addWidget(self.notice)
        self.buttons = dialog_buttons(self)
        layout.addWidget(self.buttons)
        self.fields["name",].textChanged.connect(self.check_values)
        for field in self.fields.values():
            if isinstance(field, QSpinBox):
                field.valueChanged.connect(self.check_values)
        self.check_values()
        describe(self, SETTINGS, combos=[(self.fields[path], text) for path, text in {
            ("preview", "filter"): "AI がコマンドで描くとき、拡大・回転した絵をくっきり描くか、滑らかに描くかを選びます",
            ("atlasSizeMode",): "アトラスの幅と高さを切り上げる単位の初期値です",
            ("defaults", "palette"): "新しく作る制作データに関連付けるパレットです",
            ("defaults", "paletteMode"): "パレットにない色の扱いの初期値です",
            ("defaults", "animationEase"): "新しいキーの変化のしかたの初期値です",
        }.items()])

    def group(self, grid, row, column, title):
        box = QGroupBox(title)
        grid.addWidget(box, row, column)
        return QFormLayout(box)

    def value(self, path, default):
        found = self.initial
        for key in path:
            if key not in found:
                return default
            found = found[key]
        return found

    def add(self, form, label, path, default, field):
        self.fields[path], self.defaults[path] = field, default
        form.addRow(*([label] if label else []), field)

    def number(self, form, label, path, default, low, high, step=1):
        self.add(form, label, path, default, number(self.value(path, default), low, high, step))

    def check(self, form, label, path, default):
        self.add(form, "", path, default, QCheckBox(label, checked=self.value(path, default)))

    def choice(self, form, label, path, rows):
        field = QComboBox()
        for text, value in rows:
            field.addItem(text, value)
        default = rows[0][1]
        field.setCurrentIndex([value for _, value in rows].index(self.value(path, default)))
        self.add(form, label, path, default, field)

    def check_values(self):
        def value(*path):
            return self.fields[path].value()

        problems = []
        if not self.fields["name",].text().strip():
            problems.append("プロジェクト名を入力してください")
        if value("limits", "maxAtlasDimension") > value("limits", "maxAtlasReadDimension"):
            problems.append("アトラスの読み込み上限を、出力上限以上にしてください")
        if any(value(*path) % 8 for path in self.fields if path[-1] in
               ("imageWidth", "imageHeight", "maxImageWidth", "maxImageHeight")):
            problems.append("画像の幅と高さは、8 の倍数にしてください")
        self.notice.setText("\n".join(problems))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not problems)

    def values(self):
        """変更した項目と、もともと書かれていた項目だけを返す。省略されていた既定値は書き足さない。"""
        result = {}
        for path, field in self.fields.items():
            value = (field.isChecked() if isinstance(field, QCheckBox) else
                     field.currentData() if isinstance(field, QComboBox) else
                     field.text().strip() if isinstance(field, QLineEdit) else field.value())
            before = self.value(path, ...)
            if value == (self.defaults[path] if before is ... else before):
                if before is ...:
                    continue
                value = before
            target = result
            for key in path[:-1]:
                target = target.setdefault(key, {})
            target[path[-1]] = value
        # 片方だけでは、もう片方の既定値が GUI と AI の描画で異なる
        size = result.get("preview", {})
        if "width" in size or "height" in size:
            size.update({key: self.fields["preview", key].value() for key in ("width", "height")})
        return result


def project_settings(window, initial):
    dialog = SettingsDialog(window, initial)
    return dialog.values() if dialog.exec() else None
