"""PNG 取り込みの設定と、ウィンドウへのドロップの振り分け。"""

from pathlib import Path
import re

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QSpinBox,
)

from ..core.model import Problem
from .palette import DITHER
from .tips import describe

MODES = [("余白を足す（絵を変えない）", "Pad"), ("はみ出しを切り取る", "Crop"), ("拡大・縮小する", "Resize")]
ALIGNS = [("中央", "Center"), ("左上", "TopLeft"), ("上", "TopCenter"), ("右上", "TopRight"), ("左", "CenterLeft"),
          ("右", "CenterRight"), ("左下", "BottomLeft"), ("下", "BottomCenter"), ("右下", "BottomRight")]
FILTERS = [("最近傍法（くっきり）", "Nearest"), ("バイリニア（なめらか）", "Bilinear")]


def fit(size, mode):
    """切り取りは内側、それ以外は外側の 8 の倍数に合わせる。"""
    return max(8, size//8*8 if mode == "Crop" else (size+7)//8*8)


def free_name(stem, taken):
    """使えない文字を置き換え、大文字と小文字だけが異なる重複も避ける。"""
    base = re.sub("[^A-Za-z0-9_-]+", "_", stem).strip("_") or "Image"
    used = {name.casefold() for name in taken}
    name, number = base, 2
    while name.casefold() in used:
        name, number = f"{base}_{number}", number+1
    return name


def pick(rows):
    box = QComboBox()
    for title, value in rows:
        box.addItem(title, value)
    return box


class ImportDialog(QDialog):
    def __init__(self, parent, path, size, taken, rest=0):
        super().__init__(parent)
        self.path, self.size, self.taken = path, size, {name.casefold() for name in taken}
        self.setWindowTitle("PNG 取り込み")
        form = QFormLayout(self)
        form.addRow("ファイル", QLabel(f"{Path(path).name}　{size[0]} × {size[1]}"))
        self.name = QLineEdit(free_name(Path(path).stem, taken))
        form.addRow("画像名", self.name)
        self.mode = pick(MODES)
        form.addRow("寸法の合わせ方", self.mode)
        self.width_, self.height_ = QSpinBox(), QSpinBox()
        for title, box in (("幅", self.width_), ("高さ", self.height_)):
            box.setRange(8, 16384)
            box.setSingleStep(8)
            box.setSuffix(" px")
            form.addRow(title, box)
            box.valueChanged.connect(self.check)
        self.align, self.filter = pick(ALIGNS), pick(FILTERS)
        form.addRow("基準位置", self.align)
        form.addRow("補間", self.filter)
        self.dither = pick([(name, code) for code, name in DITHER.items()])
        form.addRow("ディザリング", self.dither)
        self.same = QCheckBox(f"残りの {rest} 枚にも同じ設定を使う")
        form.addRow(self.same)
        self.same.setVisible(rest > 0)
        self.reason = QLabel(objectName="warning", wordWrap=True)
        form.addRow(self.reason)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("取り込む")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.form = form
        self.name.textChanged.connect(self.check)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.change_mode()
        describe(self, {"取り込む": ("この設定で画像を取り込みます", "上に示した問題を直してください"),
                        self.same.text(): "残りの画像は、この画面を出さずに取り込みます"}, combos=[
            (self.mode, "寸法が合わないときに、余白を足すか、拡大・縮小するか、切り取るかを選びます"),
            (self.align, "余白を足す、または切り取るときに、元の絵を寄せる位置です"),
            (self.filter, "拡大・縮小するときの補間です"),
            (self.dither, "パレットに合わせて減色するときの、中間色の表し方です")])

    def change_mode(self):
        mode = self.mode.currentData()
        self.form.setRowVisible(self.align, mode != "Resize")
        self.form.setRowVisible(self.filter, mode == "Resize")
        self.width_.setValue(fit(self.size[0], mode))
        self.height_.setValue(fit(self.size[1], mode))
        self.check()

    def check(self):
        reason = ""
        if not re.fullmatch("[A-Za-z0-9_-]+", self.name.text()):
            reason = "画像名には半角英数字、ハイフン、アンダースコアを使ってください"
        elif self.name.text().casefold() in self.taken:
            reason = "同じ名前の画像があります"
        elif self.width_.value() % 8 or self.height_.value() % 8:
            reason = "幅と高さは 8 の倍数にしてください"
        self.reason.setText(reason)
        self.ok.setEnabled(not reason)

    def operation(self, path=None, size=None, name=None):
        """別のファイルを渡すと、同じ設定で寸法だけをそのファイルに合わせる。"""
        mode = self.mode.currentData()
        op = dict(type="ImportImage", image=name or self.name.text(), source=str(path or self.path), mode=mode,
                  width=fit(size[0], mode) if size else self.width_.value(),
                  height=fit(size[1], mode) if size else self.height_.value(), dithering=self.dither.currentData())
        if mode == "Resize":
            op["filter"] = self.filter.currentData()
        else:
            op["align"] = self.align.currentData()
        return op


def import_files(window, paths):
    """選んだ PNG をまとめて 1 回の操作として取り込む。途中で取り消したときは何も変えない。"""
    s = window.session
    if not s or not window.ready():
        return False
    s.check_editable()
    sources = []
    for path in paths:
        pixels, _ = window.storage.import_image(path)
        sources.append((path, (pixels.shape[1], pixels.shape[0])))
    taken, operations, dialog = set(s.doc.images), [], None
    for index, (path, size) in enumerate(sources):
        if dialog and dialog.same.isChecked():
            op = dialog.operation(path, size, free_name(Path(path).stem, taken))
        else:
            dialog = ImportDialog(window, path, size, taken, len(sources)-index-1)
            if not dialog.exec():
                return False
            op = dialog.operation()
        operations.append(op)
        taken.add(op["image"])
    if not window.operate(operations):
        return False
    s.override = operations[-1]["image"]
    window.update_details()
    return True


def dropped(mime):
    """PNG だけの組か、フォルダまたは JSON 1 件だけを受け付ける。"""
    paths = [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
    if not paths or len(paths) != len(mime.urls()):
        return []
    if all(path.suffix.lower() == ".png" for path in paths):
        return paths
    return paths if len(paths) == 1 and (paths[0].is_dir() or paths[0].suffix.lower() == ".json") else []


def receive(window, paths):
    try:
        if paths[0].suffix.lower() == ".png" and not paths[0].is_dir():
            if not window.session:
                raise ValueError("PNG を取り込む制作データを先に開いてください")
            import_files(window, paths)
            return
        folder = paths[0].resolve() if paths[0].is_dir() else paths[0].resolve().parent
        root = window.storage.root.resolve()
        if folder == root or not folder.is_relative_to(root):
            raise ValueError(f"プロジェクトフォルダ {root} の中にある制作フォルダをドロップしてください")
        window.load(folder.relative_to(root).as_posix())
    except (Problem, OSError, ValueError) as exc:
        window.statusBar().fail(exc)
