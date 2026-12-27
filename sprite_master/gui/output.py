"""配布・画像出力とアトラス閲覧。確認した計画だけを共通処理で反映する。"""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap, QPen, QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QGraphicsScene, QGraphicsView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QTreeWidget, QTreeWidgetItem, QMessageBox, QProgressDialog, QPushButton,
)

from ..adapters import atlas_io, workspace
from ..adapters.generations import encode
from ..application.exporting import export, SIZES
from ..application.sessions import Session
from ..application.verification import MODES
from ..core.atlas import pack
from ..core.model import Problem
from ..core.motion import used
from ..core.palettes import titles
from . import theme
from . import dialogs
from .asking import InputDialog, decision_buttons, rename_ok
from .tips import OUTPUT, OUTPUT_MOTION, current, describe, identity, rows, tab_button


class AtlasView(QGraphicsView):
    def __init__(self, parent, details):
        super().__init__(parent)
        self.details = details
        self.setScene(QGraphicsScene(self))
        self.setDragMode(self.DragMode.ScrollHandDrag)
        self.setMinimumSize(340, 166)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, theme.color("atlas"))

    def wheelEvent(self, event):
        step = 1.25 if event.angleDelta().y() > 0 else .8
        if .005 <= self.transform().m11()*step <= 64:
            self.scale(step, step)
        event.accept()

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and item.toolTip():
            self.details.setText(item.toolTip())
        super().mousePressEvent(event)

    def show_pack(self, pixels, table):
        h, w = pixels.shape[:2]
        scene = self.scene()
        scene.clear()
        scene.setSceneRect(0, 0, w, h)
        scene.addPixmap(QPixmap.fromImage(QImage(pixels.data, w, h, QImage.Format.Format_RGBA8888)))
        right = bottom = area = 0
        for r in table["rects"]:
            x, y, a, b = (r[k] for k in ("x", "y", "width", "height"))
            padding = 0 if (x, y) == (0, 0) else 1
            right, bottom = max(right, x+a+padding), max(bottom, y+b+padding)
            area += (a+2*padding)*(b+2*padding)
            item = scene.addRect(x-padding+.5, y-padding+.5, a+2*padding-1, b+2*padding-1,
                                 QPen(QColor("#ffbf47"), 1))
            item.setBrush(QColor(0, 0, 0, 1))
            item.setToolTip(f'{r["image"]}  ({x}, {y})  {a}×{b}')
        self.fitInView(scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        return f"使用 {right}×{bottom}　出力 {w}×{h}　使用率 {100*area/(w*h):.2f}%"


def combo(items):
    box = QComboBox()
    box.addItems(list(items))
    return box


class Options(QDialog):
    def __init__(self, window, doc, image=False, targets=None, rebuild=False):
        super().__init__(window)
        self.doc = doc
        self.batch = targets is not None
        self.image = image
        self.rebuild = rebuild
        self.setWindowTitle("出力条件")
        form = QFormLayout(self)
        self.fmt = combo(["png", "sequence", "sheet"] if image else ["elements", "atlas"])
        form.addRow("形式", self.fmt)
        if image:
            self.anim = QComboBox()
            if doc.particle:
                known = {b["id"]: b for b in doc.definition["behaviors"]}
                names = titles(known)
                for key, b in known.items():
                    self.offer("挙動　"+names[key], ("behavior", key), b)
            else:
                self.anim.addItem("基本姿勢", None)
            for name, text in titles(doc.animations).items():
                self.offer(text, ("animation", name), doc.animations[name])
            rows(self.anim.view())
            if not self.anim.count():
                raise ValueError("先に挙動またはアニメーションを追加してください")
            self.session = window.session
            self.chosen = None
            self.area = combo(["screen", "bounds", "custom"])
            self.loop = QCheckBox("ループ")
            self.end = QCheckBox("終端を含める")
            self.method = combo(["nearest", "bilinear"])
            self.bg = combo(["透明", "black", "white", "gray"])
            self.rect = QLineEdit("0,0,384,216")
            width, height = window.preview.canvas_size()
            self.screen = QLineEdit(f"{width}x{height}")
            self.step, self.columns, self.frame = QLineEdit("1"), QLineEdit("4"), QLineEdit("0")
            for title, field in [("動作", self.anim), ("時刻（秒）" if doc.particle else "時刻", self.frame),
                                 ("間隔", self.step),
                                 ("列数", self.columns), ("画面", self.screen), ("範囲", self.area),
                                 ("矩形 x,y,w,h", self.rect), ("補間", self.method), ("背景", self.bg)]:
                form.addRow(title, field)
            form.addRow(self.loop, self.end)
            self.area.currentIndexChanged.connect(self.update_plan)
            self.anim.currentIndexChanged.connect(self.update_plan)
        else:
            self.size_mode = combo(SIZES.values())
            self.size_mode.setCurrentText(doc.project.get("atlasSizeMode", "MultipleOf8"))
            self.unused = QCheckBox("未使用画像を含める")
            self.verify = combo(["検証なし", *MODES])
            self.verify.setToolTip("書き出した結果の見た目が、元と同じかを確かめます\n詳細はキー区間の中点を追加。全フレームは小数の中点と全整数時刻を比較します。")
            self.flat = QCheckBox("階層を省略")
            if self.batch:
                self.targets = sorted(targets)
                folders = {p.as_posix() for key in targets for p in Path(key).parents}
                self.folder = combo([".", *sorted(folders-{"."})])
                form.addRow("対象フォルダ", self.folder)
                self.choices = QTreeWidget()
                self.choices.setHeaderHidden(True)
                self.fill_tree()
                self.folder.currentIndexChanged.connect(self.change_folder)
            else:
                self.choices = QListWidget()
                rows(self.choices)
                for key, text in titles(doc.animations).items():
                    row = QListWidgetItem(text, self.choices)
                    row.setData(Qt.ItemDataRole.UserRole, key)
                    row.setToolTip(identity(key, doc.animations[key]))
                    row.setCheckState(Qt.CheckState.Checked)
            form.addRow("寸法", self.size_mode)
            form.addRow("対象" if self.batch else "動作", self.choices)
            form.addRow(self.unused)
            if self.batch:
                form.addRow(self.flat)
            if not rebuild:
                form.addRow("一致検証", self.verify)
            self.details = QLabel()
            self.view = AtlasView(self, self.details)
            self.summary = QLabel()
            form.addRow(self.summary)
            form.addRow(self.view)
            form.addRow(self.details)
            self.configure = QPushButton("プロジェクト設定を開く…")
            self.configure.clicked.connect(self.configure_project)
            form.addRow(self.configure)
            self.size_mode.currentIndexChanged.connect(self.update_plan)
            self.choices.itemChanged.connect(self.update_plan)
            self.unused.toggled.connect(self.update_plan)
        self.buttons = decision_buttons()
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.fmt.currentIndexChanged.connect(self.update_plan)
        self.update_plan()
        self.explain()

    def explain(self):
        rows = [(self.fmt, "静止画 1 枚、連番画像、1 枚に並べたシートから選びます" if self.image else
                 "elements は画像を分けたまま、atlas は 1 枚にまとめて書き出します")]
        if self.image:
            rows += [(self.anim, OUTPUT_MOTION),
                     (self.area, "書き出す範囲です\nscreen は画面全体、bounds は絵の収まる範囲、custom は数値で指定した矩形"),
                     (self.method, "拡大・回転したときの補間です\nnearest はくっきり、bilinear は滑らかに描きます"),
                     (self.bg, "書き出す画像の背景色を選びます")]
        else:
            rows.append((self.size_mode, ("アトラスの幅と高さの揃え方を選びます", "形式を atlas にすると使えます")))
            if not self.rebuild:
                rows.append((self.verify, self.verify.toolTip()))
            if self.batch:
                rows.append((self.folder, "選んだフォルダの中だけを対象にします"))
        describe(self, OUTPUT, combos=rows)
        if self.image:
            current(self.anim, OUTPUT_MOTION)
            self.anim.currentIndexChanged.connect(lambda: current(self.anim, OUTPUT_MOTION))

    def configure_project(self):
        self.reject()
        self.parent().management.run("プロジェクト設定")

    def fill_tree(self):
        base = Path(self.folder.currentText())
        self.choices.clear()
        self.leaves = {}
        branches = {Path("."): self.choices.invisibleRootItem()}
        for key in self.targets:
            if not Path(key).is_relative_to(base) or Path(key) == base:
                continue
            path = Path(key).relative_to(base)
            for folder in reversed(path.parents):
                if folder not in branches:
                    node = QTreeWidgetItem(branches[folder.parent], [folder.name])
                    node.setFlags(node.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                    branches[folder] = node
            leaf = QTreeWidgetItem(branches[path.parent], [path.name])
            leaf.setCheckState(0, Qt.CheckState.Checked)
            self.leaves[path.as_posix()] = leaf
        self.choices.expandAll()

    def change_folder(self):
        self.choices.blockSignals(True)
        try:
            self.fill_tree()
        finally:
            self.choices.blockSignals(False)
        self.update_plan()

    def selection(self):
        if self.batch:
            return [key for key, node in self.leaves.items() if node.checkState(0) == Qt.CheckState.Checked]
        return [self.choices.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.choices.count())
                if self.choices.item(i).checkState() == Qt.CheckState.Checked]

    def offer(self, text, choice, definition):
        self.anim.addItem(text, choice)
        self.anim.setItemData(self.anim.count()-1, identity(choice[1], definition), Qt.ItemDataRole.ToolTipRole)

    def update_plan(self, *_):
        fmt = self.fmt.currentText()
        if self.image:
            choice = self.anim.currentData()
            self.frame.setEnabled(fmt == "png" and choice is not None)
            if choice != self.chosen and choice and choice[0] == "behavior":
                # 再生中の指定、または保存値を初期値とする。
                play = self.session.play
                saved = next(b["loop"] for b in self.doc.definition["behaviors"] if b["id"] == choice[1])
                self.loop.setChecked(play.player().loop if play.behavior == choice[1] else saved)
            self.chosen = choice
            if choice:
                self.layout().labelForField(self.frame).setText("時刻（秒）" if choice[0] == "behavior" else "時刻（フレーム）")
            self.columns.setEnabled(fmt == "sheet")
            self.end.setEnabled(fmt != "png")
            self.step.setEnabled(fmt != "png")
            self.rect.setEnabled(self.area.currentText() == "custom")
            return
        atlas = fmt == "atlas"
        self.size_mode.setEnabled(atlas)
        self.view.setVisible(atlas and not self.batch)
        self.details.clear()
        keys = self.selection()
        valid = True
        if self.batch:
            valid = bool(keys)
            self.flat.setEnabled(len({Path(k).name.lower() for k in keys}) == len(keys))
            summary = f"{len(keys)} 件　全動作"
        else:
            doc = replace(self.doc, animations={k: self.doc.animations[k] for k in keys})
            refs = used(doc)
            images = {k: v for k, v in doc.images.items() if self.unused.isChecked() or k in refs}
            summary = f"{len(images)} 枚　動作 {len(keys)} 件"
            if atlas:
                self.view.scene().clear()
                try:
                    warnings = []
                    summary = self.view.show_pack(*pack(doc.target, images, doc.project, self.size_mode.currentText(), warnings))
                except Problem as exc:
                    summary = f"{exc}　Elements 方式も選択できます"
                    if warnings and "value" in warnings[0]:
                        detail = warnings[0]["value"]
                        largest = "、".join(f"{r['image']} {r['paddedWidth']}×{r['paddedHeight']}" for r in detail["largest"])
                        summary += f"\n占有面積 {detail['occupiedArea']} / {detail['capacity']}　{largest}"
                    valid = False
        self.configure.setVisible(not valid and atlas and not self.batch)
        self.summary.setWordWrap(True)
        self.summary.setText(summary)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)

    def options(self):
        fmt = self.fmt.currentText()
        opt = dict(format=fmt)
        if self.image:
            opt.update(screen=self.screen.text(), area=self.area.currentText(), filter=self.method.currentText())
            kind, name = self.anim.currentData() or (None, None)
            if kind:
                opt[kind] = name
                if fmt == "png":
                    opt["time" if kind == "behavior" else "frame"] = self.frame.text()
            if kind == "behavior" and self.session.play.behavior == name:
                # 画面で確認している散り方をそのまま書き出す。
                opt["seed"] = self.session.play.seed
            if opt["area"] == "custom":
                opt["rect"] = self.rect.text()
            if self.bg.currentIndex():
                opt["background"] = self.bg.currentText()
            if fmt != "png":
                opt["step"] = self.step.text()
                opt["include-end-frame"] = self.end.isChecked()
            if fmt == "sheet":
                opt["columns"] = self.columns.text()
            opt["loop"] = self.loop.isChecked()
            return opt
        if fmt == "atlas":
            opt["atlas-size-mode"] = list(SIZES)[self.size_mode.currentIndex()]
        if self.unused.isChecked():
            opt["include-unused"] = True
        if self.verify.currentIndex() and not self.rebuild:
            opt.update(verify=True)
            opt["verify-mode"] = self.verify.currentText()
        keys = self.selection()
        if self.batch:
            opt.update(batch=True, select=keys, flat=self.flat.isEnabled() and self.flat.isChecked())
        elif not keys and self.choices.count():
            opt["no-animations"] = True
        elif len(keys) != self.choices.count():
            opt["animations"] = ",".join(keys)
        if self.rebuild:
            opt["rebuild-manifest"] = True
        return opt


def settings(opt):
    animations = opt["animations"].split(",") if "animations" in opt else [] if opt.get("no-animations") else "All"
    data = dict(output=opt["output"], format=opt["format"].capitalize(),
                usedOnly=not opt.get("include-unused"), animations=animations)
    if data["format"] == "Atlas":
        data["sizeMode"] = SIZES[opt["atlas-size-mode"]]
    return workspace.checked(encode(data), "LastExport")


def previous(data):
    data = workspace.checked(encode(data), "LastExport")
    opt = dict(output=data["output"], format=data["format"].lower())
    if not data["usedOnly"]:
        opt["include-unused"] = True
    if "sizeMode" in data:
        opt["atlas-size-mode"] = next(k for k, v in SIZES.items() if v == data["sizeMode"])
    if data["animations"] != "All":
        if data["animations"]:
            opt["animations"] = ",".join(data["animations"])
        else:
            opt["no-animations"] = True
    return opt


class Outputs:
    def __init__(self, window):
        self.win = window
        self.store = window.storage
        menu = window.menuBar().actions()[0].menu()
        menu.addSeparator()
        for mode, title in [("image", "画像の書き出し"), ("pack", "エクスポート"),
                            ("repeat", "前回の設定で再エクスポート"), ("batch", "一括エクスポート"),
                            ("rebuild", "出力管理情報の再構築"), ("open", "アトラスを開く"),
                            ("import", "アトラスをインポート")]:
            action = menu.addAction(title)
            action.triggered.connect(lambda checked=False, m=mode: self.run(m))
            if mode == "repeat":
                action.setShortcut("Ctrl+Shift+E")

    def run(self, mode):
        w = self.win
        try:
            if w.session:
                w.session.stop()
                if not w.ready():
                    return
            if mode in ("open", "import"):
                path = dialogs.open_file(w, "アトラスの定義", "*.json")
                if path:
                    self.atlas(path, mode == "import")
                return
            batch = mode == "batch"
            if not batch and (not w.session or w.session.doc.readonly):
                raise ValueError("編集可能な制作データを選択してください")
            target = "." if batch else w.session.doc.target
            if mode == "repeat":
                data = w.management.preferences().get("lastExports", {}).get(target)
                if not data or (isinstance(data, dict) and isinstance(data.get("animations"), list)
                                and any(k not in w.session.doc.animations for k in data["animations"])):
                    return self.run("pack")
                opt = previous(data)
                choice, ok = InputDialog.getItem(w, "再出力", "描画一致検証", ["検証なし", *MODES], 0, False)
                if not ok:
                    return
                if choice in MODES:
                    opt["verify"] = True
                    opt["verify-mode"] = choice
                if Path(opt["output"]).name != Path(target).name:
                    opt["output"] = str(Path(opt["output"]).with_name(Path(target).name))
                    w.management.confirm("改名後の出力先を確認してください\n"+opt["output"])
            else:
                targets = [r["path"] for r in self.store.list()] if batch else None
                if batch and not targets:
                    raise ValueError("制作対象がありません")
                doc = self.store.read(targets[0]) if batch else w.session.doc
                dialog = Options(w, doc, mode == "image", targets, mode == "rebuild")
                if not dialog.exec():
                    return
                opt = dialog.options()
                if batch:
                    target = dialog.folder.currentText()
                if opt["format"] in ("sheet", "png"):
                    path = dialogs.save_file(w, "新規 PNG", "PNG (*.png)")
                else:
                    path = dialogs.open_folder(w, "出力先の親フォルダ" if not batch and mode != "image" else "出力先")
                    if path and not batch and mode != "image":
                        path = str(Path(path)/Path(target).name)
                if not path:
                    return
                opt["output"] = path
            selected = [(Path(target)/key).as_posix() for key in opt["select"]] if batch else [target]
            dirty = [i for i, s in enumerate(w.sessions) if s.doc.target in selected and s.dirty]
            if dirty:
                w.management.confirm("出力前に対象の変更を正式保存しますか？")
                index = w.tabs.currentIndex()
                for i in dirty:
                    w.tabs.setCurrentIndex(i)
                    if w.tabs.currentIndex() != i or not w.save():
                        return
                w.tabs.setCurrentIndex(index)
            if w.project.settings_dirty:
                w.management.confirm("出力前にプロジェクトの変更を正式保存しますか？")
                if not w.save_project():
                    return
            self.apply(target, opt)
        except InterruptedError:
            w.statusBar().showMessage("中止しました")
        except (Problem, OSError, ValueError) as exc:
            QMessageBox.warning(w, "出力・取り込み", str(exc))

    def atlas(self, path, importing):
        w = self.win
        warnings = []
        doc, _ = atlas_io.load(path, self.store.root, warnings, importing)
        if importing:
            target, ok = InputDialog.getText(w, "新規取り込み", f"{path}\n画像 {len(doc.images)}　動作 {len(doc.animations)}"
                                              f"\n出力対象外の素材・編集設定は復元できません。\n{self.store.root} 内の新規フォルダ")
            if ok and target:
                if self.store.fresh and not w.save_project():
                    return
                opts = dict(atlas=path)
                plan = atlas_io.import_atlas(self.store, target, {**opts, "dry-run": True}, [], True)
                w.management.confirm(f"{path}\n→ {self.store.root/target} に展開しますか？")
                atlas_io.import_atlas(self.store, target, {**opts, "expect-revision": plan["revision"],
                                      "expect-operation-hash": plan["operationHash"]}, [], True)
                w.load(target)
        else:
            label = str(Path(path).absolute())
            for i, tab in enumerate(w.sessions):
                if tab.doc.target == label:
                    w.tabs.setCurrentIndex(i)
                    return
            session = Session(replace(doc, target=label), w.budget)
            w.budget.tabs.add(session)
            w.sessions.append(session)
            index = w.tabs.addTab(label+"（読み取り専用）")
            tab_button(w.tabs, index)
            w.tabs.setCurrentIndex(index)
            w.statusBar().showMessage("読み取り専用　"+"　".join(r["message"] for r in warnings))

    def apply(self, target, opt):
        w = self.win
        progress = QProgressDialog("出力を準備中", "中止", 0, 0, w)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        approved = False
        warnings = []

        def tick(phase, detail):
            nonlocal approved
            if phase == "Applying":
                progress.setCancelButton(None)
            labels = {"Inspect": "事前検査", "Pack": "配置", "Bounds": "描画範囲", "Render": "描画",
                      "Pixels": "画素比較", "Verify": "描画比較", "Backup": "退避", "Prepared": "準備済み",
                      "Ready": "最終確認", "Applying": "反映中", "Applied": "反映済み", "Committed": "確定"}
            progress.setLabelText(f"{labels.get(phase, phase)}　{detail}")
            if phase in ("Applying", "Applied", "Committed"):
                progress.repaint()
                return
            QApplication.processEvents()
            if progress.wasCanceled():
                raise InterruptedError
            if phase == "Large" and not approved:
                w.management.confirm(f"描画比較 {detail} 回を実行しますか？")
                approved = True

        w.management.timer.stop()
        try:
            progress.show()
            plan = export(self.store, target, {**opt, "dry-run": True}, warnings, [], tick, True)
            progress.hide()
            lines = [opt["output"], *[row["message"] for row in warnings]]
            for field, label in [("createdFiles", "新規"), ("replacedFiles", "置換"), ("removedFiles", "削除"),
                                 ("unchangedFiles", "一致"), ("missingFiles", "欠落"), ("mismatchedFiles", "不一致"),
                                 ("unmanagedFiles", "管理外"), ("files", "出力対象")]:
                if field in plan:
                    lines.append(f"{label} {len(plan[field])} 件")
            if "verifiedComparisons" in plan:
                lines.append(f"画像 {plan['verifiedImages']} 枚　描画比較 {plan['verifiedComparisons']} 回")
            box = QMessageBox(QMessageBox.Icon.Question, "出力予定", "\n".join(lines),
                              QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, w)
            rename_ok(box)
            box.setDetailedText("\n".join(f"{k}　{v}" for k, rows in plan.items() if isinstance(rows, list) for v in rows))
            if box.exec() != QMessageBox.StandardButton.Ok:
                return
            progress.show()
            export(self.store, target, {**opt, "confirm": True, "expect-revision": plan["revision"],
                   "expect-operation-hash": plan["operationHash"]}, [], [], tick, True)
        finally:
            progress.close()
            w.management.schedule()
        if opt["format"] in ("elements", "atlas") and not opt.get("rebuild-manifest") and not opt.get("batch"):
            entries = w.management.preferences().get("lastExports", {})
            entries[target] = settings(opt)
            w.management.remember(lastExports=entries)
        counts = "　".join(lines[1+len(warnings):])
        w.statusBar().showMessage(f"完了　{len(plan.get('targets', [target]))} 対象　{counts}　{opt['output']}")
