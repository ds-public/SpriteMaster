"""プロジェクトと世代の操作。正式反映前に対象を再照合する。"""

from dataclasses import replace
import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMessageBox

from ..adapters import generations as gen, workspace as ws
from ..adapters.transactions import replace as write_file
from ..application.editing import apply, open_session
from ..application.shared import PROJECT
from ..core.colors import VERSION
from ..core.model import Problem
from ..core.checks import inspect
from ..core.motion import used, validate
from .asking import choose
from .help import PAGES, About, open_page, show_errors
from .preview import PREVIEW_SIZE
from .start import choose_root, existing_roots
from .tools import ask, input_text


# 復旧用の自動保存の間隔（分）の選択肢と、既定。0 は自動保存しない
INTERVALS, INTERVAL = (0, 5, 10, 30, 60), 10


class Management:
    def __init__(self, window):
        self.win = window
        window.next_root = window.next_values = None
        self.store = window.storage
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.tick)
        self.prefs = {}
        self.restoring = False
        # この画面で自動保存したか、読み込んだ対象
        self.kept = set()
        # AI の作業中と、新しいプロジェクトを保存する前は、個人設定の変更を後で保存する
        self.deferred = {}
        try:
            self.prefs = self.preferences()
        except (OSError, ValueError, Problem) as exc:
            window.statusBar().fail(exc)
        self.schedule()
        files = window.menuBar().actions()[0].menu()
        tools = window.menuBar().addMenu("ツール")
        help_menu = window.menuBar().addMenu("ヘルプ")
        files.addSeparator()
        files.addAction("プロジェクトを開く…").triggered.connect(lambda: self.run("プロジェクトを開く"))
        self.roots = files.addMenu("最近開いたプロジェクト")
        self.roots.aboutToShow.connect(self.fill_roots)
        files.addSeparator()
        for menu, labels in [
            (files, ["最近開いた項目", "プロジェクトを保存", "別名保存", "名前と説明", "移動・改名", "バックアップ作成", "復旧候補", "タブを閉じる", "終了"]),
            (help_menu, ["このソフトウェアについて", None, "マニュアル", "リリースノート", None,
                         "操作一覧", "ショートカット一覧", "診断の見方", "エラーの履歴", "仕様書"]),
            (tools, ["現在の検証", "全件検証", "欠落参照修復", "孤立トラック整理", "未使用 PNG 整理",
                     "共有設定の初期化", "参照画像", "プロジェクト設定", "正式保存前のバックアップ", "再読み込み"])]:
            for label in labels:
                if label is None:
                    menu.addSeparator()
                    continue
                action = menu.addAction(label)
                action.triggered.connect(lambda _, code=label: self.run(code))
                if label in ("プロジェクトを保存", "タブを閉じる"):
                    action.setShortcut("Ctrl+Shift+S" if label == "プロジェクトを保存" else "Ctrl+W")
                if label == "プロジェクトを保存":
                    self.save_everything = action
                if label == "バックアップ作成":
                    self.add_intervals(files, action)

    def add_intervals(self, files, before):
        """復旧用の自動保存の間隔を選ぶメニュー。"""
        menu = files.addMenu("バックアップ間隔")
        menu.setToolTipsVisible(True)
        files.insertMenu(before, menu)
        self.intervals, group = {}, QActionGroup(menu)
        for minutes in INTERVALS:
            action = self.intervals[minutes] = group.addAction(menu.addAction(f"{minutes} 分" if minutes else "無し"))
            action.setCheckable(True)
            action.setToolTip(f"保存していない変更があれば、{minutes} 分ごとに残します" if minutes else
                              "バックアップを残しません。プロジェクトを開いた直後に、読み込むかも尋ねません")
            action.triggered.connect(lambda _, n=minutes: self.set_interval(n))
        self.intervals[self.interval()].setChecked(True)

    def interval(self):
        """復旧用の自動保存の間隔（分）。選択肢にない値は、既定とみなす。"""
        minutes = self.prefs.get("autoMinutes")
        return minutes if type(minutes) is int and minutes in INTERVALS else INTERVAL

    def set_interval(self, minutes):
        try:
            self.remember(autoMinutes=minutes)
        except (OSError, ValueError, Problem) as exc:
            self.win.statusBar().fail(exc)
        self.intervals[self.interval()].setChecked(True)
        self.schedule()

    def save_all(self):
        """変更のあるすべてのタブと、プロジェクト（共通パレットと設定）を保存する。

        保存できないものがあれば、そのタブを表示したまま止める。先に保存した分は戻さない。
        """
        w = self.win
        w.flush_palette()
        if not w.ready():               # 入力途中の値を確定してから、変更の有無を調べる
            return False
        # タブが使うパレットが先に保存されているように、プロジェクトから始める
        project = w.project.dirty or w.unsaved() and not self.store.filed()
        if project and not w.save_project(complete=True):
            return False
        start, count = w.tabs.currentIndex(), 0
        for index, tab in enumerate(list(w.sessions)):
            if tab.dirty:
                w.tabs.setCurrentIndex(index)
                if w.session is not tab or not w.save():
                    return False
                count += 1
        w.tabs.setCurrentIndex(start)
        done = [f"タブ {count} 件"]*bool(count)+[PROJECT]*project
        w.statusBar().showMessage("プロジェクトを保存しました　"+"、".join(done) if done else "未保存の変更はありません")
        return True

    def resolve_conflict(self):
        tab = self.win.session
        current = open_session(self.store, tab.base.target)
        current.check_editable()
        if current.base.project != tab.base.project or current.base.editor != tab.base.editor:
            options = ["取消", "再読み込み"]
        else:
            options = ["取消", "再読み込み", "上書き"]
        current.doc = tab.doc
        changes = self.store.plan(current)[0]
        from datetime import datetime
        paths = []
        for name in changes:
            path = ws.safe(self.store.root, name)
            stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S") if path.exists() else "なし"
            paths.append(f"{name}　{stamp}")
        try:
            action = ask("外部変更　"+"\n".join(paths), self.win, options)
        except InterruptedError:
            return False
        if action == "再読み込み":
            self.reload(tab.base.target)
        elif action == "上書き":
            with self.store.access(write=True, owned=True):
                self.store.persist(current, backup=True)
            self.reload(tab.base.target)
            return True
        return False

    def resolve_project(self, exc):
        try:
            if ask(f"{exc}\n再読み込みすると、未保存の{PROJECT}の変更は失われます", self.win, ["取消", "再読み込み"]) == "再読み込み":
                self.win.project.reload()
                if self.win.palette_window:
                    self.win.palette_window.reload(self.win.palette_window.selected)
                self.win.refresh()
        except InterruptedError:
            return
        except (OSError, Problem) as error:
            self.win.statusBar().fail(error)

    def recover_project(self):
        """最後に保存した後のバックアップがあれば、未保存の変更として読み込むか尋ねる。間隔が「無し」なら尋ねない。"""
        w = self.win
        if self.store.suspended or self.store.fresh or not self.interval():
            return
        try:
            raw, dates = self.store.draft(), None
            if raw is not None:
                kept, saved = self.store.draft_dates()
                if saved < kept:
                    dates = kept, saved
            found = gen.newer(self.store)
        except (OSError, ValueError, Problem) as exc:
            w.statusBar().fail(exc)
            return
        rows = ([(PROJECT, *dates)] if dates else [])+[(target, *found[target][:2]) for target in sorted(found)]
        if not rows:
            return
        more = [f"{name}　バックアップ {kept:%Y/%m/%d %H:%M}　最後の保存 "+(f"{saved:%Y/%m/%d %H:%M}" if saved.year > 1980 else "なし")
                for name, kept, saved in rows]
        more = more[:10]+[f"ほか {len(more)-10} 件"]*(len(more) > 10)
        answer = choose(w, "バックアップ", "保存していない変更のバックアップがあります。読み込みますか？",
                        "\n".join(more)+"\n\n読み込んでも、保存するまで制作データは変わりません。\n"
                        "「バックアップの削除」は元に戻せません。制作データは変わりません。",
                        "読み込む", "バックアップの削除", cancel="読み込まない")
        if answer == 1:
            self.discard(sorted(found), bool(dates))
        if answer != 0:
            return
        failed, start = [], w.session.base.target if w.session else None
        if dates:
            try:
                w.project.restore(raw)
            except (OSError, ValueError, Problem) as exc:
                failed.append(f"{PROJECT}　{exc}")
        for target in sorted(found):
            try:
                self.load_generation(target, found[target][2])
            except (OSError, ValueError, Problem) as exc:
                failed.append(f"{target}　{exc}")
        if start:
            w.load(start)
        w.refresh()
        if failed:
            w.statusBar().fail("バックアップを読み込めませんでした　"+"、".join(failed))
        else:
            w.statusBar().showMessage("バックアップを読み込みました。残すときは保存してください")

    def discard(self, targets, project):
        """尋ねた対象の自動保存を、以前の世代も含めて消す。正式保存前のバックアップは残す。"""
        failed = []
        for name, remove in [(PROJECT, lambda: self.store.keep_draft(None))]*project + [
                (target, lambda t=target: gen.drop(self.store, t)) for target in targets]:
            try:
                remove()
            except (OSError, Problem) as exc:
                failed.append(f"{name}　{exc}")
        if failed:
            self.win.statusBar().fail("バックアップを削除できませんでした　"+"、".join(failed))
        else:
            self.win.statusBar().showMessage("バックアップを削除しました")

    def load_generation(self, target, token):
        """自動保存を、未保存の変更としてタブに読み込む。"""
        w = self.win
        if not w.load(target):
            raise ValueError("開けません")
        s = w.session
        s.check_editable()
        with self.store.access():
            doc = gen.candidate(self.store, target, token, "AutoSave", w.project.current)[0]
        s.pending = replace(doc, palettes=s.doc.palettes, project=s.doc.project)
        s.commit()
        self.kept.add(target)

    def forget(self, targets):
        """保存か破棄で要らなくなった自動保存を消す。残っても、保存した日時のほうが新しければ使わない。"""
        for target in sorted(self.kept & set(targets)):
            try:
                gen.drop(self.store, target)
                self.kept.discard(target)
            except (OSError, Problem) as exc:
                self.win.statusBar().fail(exc)

    def restore_view(self):
        p, w = self.prefs, self.win
        if isinstance(p.get("splits"), dict):
            w.splits = {k: v for k, v in p["splits"].items() if isinstance(v, list) and len(v) == 4
                        and all(type(n) is int and 0 <= n <= 65536 for n in v)}
        if type(p.get("historyCount")) is int and 1 <= p["historyCount"] <= 10000:
            w.budget.limit = p["historyCount"]
        if type(p.get("historyMiB")) is int and 1 <= p["historyMiB"] <= 65536:
            w.budget.capacity = p["historyMiB"] << 20
        w.splits.pop("1", None)
        # 以前の「分割」（1）は、統合先のピクセル編集で開く
        layout = p.get("layout")
        w.folded = p.get("folded") is True
        heights = p.get("timelineHeights")
        if isinstance(heights, dict):
            w.timeline.heights = {n: heights[str(n)] for n in (2, 3)
                                  if type(heights.get(str(n))) is int and 0 < heights[str(n)] <= 16384}
        layout = 2 if layout == 1 else layout
        if type(layout) is int and layout in (2, 3):
            w.layout_mode(layout)
        size = p.get("size")
        if isinstance(size, list) and len(size) == 2 and all(type(n) is int and 200 <= n <= 16384 for n in size):
            w.resize(*size)
        for field, canvas in (("grid", w.canvas), ("previewGrid", w.preview)):
            choices = [0, 8, 16, 32, 64]
            if p.get(field) in choices:
                canvas.grid_picker.setCurrentIndex(choices.index(p[field]))

    def restore_tabs(self):
        """前回閉じたときに開いていたタブと、表示していたタブを戻す。開けないものは飛ばして知らせる。"""
        w = self.win
        try:
            w.project.load()            # 名前と解像度を、タブがなくても画面に示す
            w.refresh()
        except (Problem, OSError) as exc:
            w.statusBar().fail(exc)
        names, active = self.prefs.get("openTabs"), self.prefs.get("activeTab")
        names = [name for name in names if isinstance(name, str)] if isinstance(names, list) else []
        self.restoring = True
        try:
            missing = [name for name in names if not w.load(name)]
        finally:
            self.restoring = False
        for index, tab in enumerate(w.sessions):
            if tab.base.target == active:
                w.tabs.setCurrentIndex(index)
        if missing:
            w.statusBar().fail("前回のタブを開けませんでした　"+"、".join(missing))

    def show_window(self, reset=False):
        """保存位置はタイトルバーを含む外枠全体で判定する。"""
        from PySide6.QtCore import QPoint, QRect, QSize
        from PySide6.QtGui import QGuiApplication

        w = self.win
        p = {} if reset else self.prefs
        if reset:
            w.resize(1600, 900)
        w.ensurePolished()
        w.layout().activate()
        w.winId()
        handle = w.windowHandle()
        margins = handle.frameMargins()
        size = w.size().expandedTo(w.minimumSizeHint()) + QSize(
            margins.left()+margins.right(), margins.top()+margins.bottom())
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        rect = QRect(QPoint(), size)
        rect.moveCenter(area.center())
        point = p.get("position")
        if isinstance(point, list) and len(point) == 2 and all(type(v) is int and abs(v) < 65536 for v in point):
            saved = QRect(QPoint(*point), size)
            for candidate in QGuiApplication.screens():
                if candidate.availableGeometry().contains(saved):
                    screen, rect = candidate, saved
                    area = screen.availableGeometry()
                    break
        handle.setScreen(screen)
        if not area.contains(rect) or p.get("maximized") is True:
            if not area.contains(rect):
                w.resize(min(w.width(), area.width()-64), min(w.height(), area.height()-80))
            w.move(rect.topLeft() if area.contains(rect) else area.topLeft()+QPoint(24, 24))
            w.showMaximized()
        else:
            w.move(rect.topLeft())
            w.show()
            if not area.contains(w.frameGeometry()):
                w.showMaximized()

    def restore_zoom(self, tab):
        views = self.prefs.get("views", {})
        values = views.get(tab.doc.target) if isinstance(views, dict) else None
        if isinstance(values, list) and len(values) == 2 and all(type(n) in (float, int) and 0 < n <= 512 for n in values):
            tab.edit_zoom, tab.preview_zoom = values[0], values[1]
        origins = self.prefs.get("origins", {})
        point = origins.get(tab.doc.target) if isinstance(origins, dict) else None
        if tab.play and isinstance(point, list) and len(point) in (2, 4) and all(
                type(n) in (float, int) and abs(n) < 65536 for n in point) and min(point[2:], default=1) > 0:
            tab.play.origin = tuple(map(float, point[:2]))
            # 解像度の記録がない以前の設定は、当時の固定値を基準とする
            tab.play.canvas = tuple(point[2:]) or PREVIEW_SIZE

    def keep_origin(self, tab):
        """発生原点は画面確認用のため、制作データではなく個人用設定に残す。"""
        try:
            origins = self.preferences().get("origins", {})
            origins = origins if isinstance(origins, dict) else {}
            origins.pop(tab.doc.target, None)
            if tab.play.origin:
                origins[tab.doc.target] = [*tab.play.origin, *(tab.play.canvas or self.win.preview.canvas_size())]
            self.remember(origins=origins)
        except (OSError, ValueError, Problem) as exc:
            self.win.statusBar().fail(exc)

    def finish(self):
        self.timer.stop()
        w = self.win
        # ここまでに、すべての変更を保存したか破棄している
        self.forget(set(self.kept))
        try:
            w.splits[str(w.layout_id)] = w.split_sizes()
            views = self.preferences().get("views", {})
            if not isinstance(views, dict):
                views = {}
            for tab in w.sessions:
                if hasattr(tab, "edit_zoom"):
                    views[tab.doc.target] = [tab.edit_zoom, getattr(tab, "preview_zoom", 1)]
            if w.session:
                views[w.session.doc.target] = [w.canvas.zoom, w.preview.zoom]
            # 読み取り専用で開いたアトラスは絶対パスで、制作データではないため残さない
            tabs = [tab.base.target for tab in w.sessions if not Path(tab.base.target).is_absolute()]
            active = w.session.base.target if w.session else None
            normal = w.normalGeometry() if w.isMaximized() else w.geometry()
            margins = w.windowHandle().frameMargins() if w.windowHandle() else None
            pos = normal.marginsAdded(margins).topLeft() if margins else w.pos()
            self.remember(layout=w.base_layout, folded=w.folded,
                          timelineHeights={str(n): v for n, v in w.timeline.heights.items()}, maximized=w.isMaximized(), size=[normal.width(), normal.height()], grid=w.canvas.grid,
                          openTabs=tabs, activeTab=active if active in tabs else None,
                          views=views, previewGrid=w.preview.grid, splits=w.splits, position=[pos.x(), pos.y()],
                          historyCount=w.budget.limit, historyMiB=w.budget.capacity >> 20)
        except (Problem, OSError, ValueError) as exc:
            w.statusBar().fail(exc)

    def preferences(self):
        path = ws.safe(self.store.root, ".SpriteMaster/Settings.json")
        obj = json.loads(path.read_bytes()) if path.exists() else {}
        if not isinstance(obj, dict) or not isinstance(obj.get("recent", []), list):
            raise ValueError("個人設定を確認してください")
        return obj | self.deferred

    def remember(self, **values):
        if self.store.suspended or self.store.fresh:
            self.deferred.update(values)
            self.prefs = self.prefs | values
            return
        with self.store.access(write=True, owned=True):
            prefs = self.preferences() | values
            write_file(ws.safe(self.store.root, ".SpriteMaster/Settings.json"), gen.encode(prefs))
            self.prefs = prefs
            self.deferred = {}

    def flush(self):
        """AI の作業中か、新しいプロジェクトを保存する前に変わった個人設定を保存する。"""
        try:
            if self.deferred:
                self.remember()
        except (OSError, ValueError, Problem) as exc:
            self.win.statusBar().fail(exc)

    def opened(self, target):
        if self.restoring:      # 「最近開いた項目」の並びを変えない
            return
        try:
            items = self.preferences().get("recent", [])
            self.remember(recent=[target]+[k for k in items if k != target][:14])
        except (OSError, ValueError, Problem) as exc:
            self.win.statusBar().fail(exc)

    def schedule(self):
        self.timer.stop()
        if self.interval():
            self.timer.start(self.interval()*60000)

    def tick(self):
        if self.store.suspended or self.store.fresh:
            return
        for tab in self.win.sessions:
            try:
                if tab.dirty and tab.pending is None:
                    gen.autosave(self.store, tab)
                    self.kept.add(tab.base.target)
                elif not tab.dirty:
                    self.forget([tab.base.target])
            except (OSError, Problem) as exc:
                self.win.statusBar().fail(f"{tab.base.target} 自動保存失敗　{exc}")
        try:
            self.win.project.autosave()
        except (OSError, Problem) as exc:
            self.win.statusBar().fail(f"{PROJECT} 自動保存失敗　{exc}")

    def reload(self, target):
        w = self.win
        new = open_session(self.store, target)
        w.project.adopt(new)
        new.budget = w.budget
        w.budget.tabs.add(new)
        self.restore_zoom(new)
        i = w.tabs.currentIndex()
        w.sessions[i] = new
        w.switch(i)
        w.tabs.setTabText(i, target)
        self.opened(target)

    def confirm(self, text):
        if QMessageBox.question(self.win, "確認", text) != QMessageBox.StandardButton.Yes:
            raise InterruptedError

    def run(self, label):
        try:
            self.execute(label)
        except InterruptedError:
            return
        except (Problem, OSError, ValueError) as exc:
            self.win.statusBar().fail(exc)

    def change_root(self, path, values=None):
        """プロジェクトを切り替える。values は、新しく作ったプロジェクトの名前と説明。"""
        w = self.win
        if path and Path(path).resolve() != self.store.root.resolve():
            w.next_root, w.next_values = path, values
            if not w.close():
                w.next_root = w.next_values = None

    def fill_roots(self):
        self.roots.clear()
        current = str(self.store.root.resolve()).casefold()
        for name in existing_roots():
            if name.casefold() != current:
                action = self.roots.addAction(name)
                action.setEnabled(Path(name).is_dir())
                action.triggered.connect(lambda _, path=name: self.win.ready() and self.change_root(path))
        if self.roots.isEmpty():
            self.roots.addAction("ほかに開いたプロジェクトはありません").setEnabled(False)

    def execute(self, label):
        w = self.win
        if not w.ready():
            return
        s = w.session
        store = self.store
        if label == "プロジェクトを開く":
            chosen = choose_root(w)
            if chosen:
                self.change_root(*chosen)
            return
        if label in PAGES:
            open_page(label)
            return
        if label == "このソフトウェアについて":
            About(w).exec()
            return
        if label == "エラーの履歴":
            show_errors(w)
            return
        if label in ("操作一覧", "ショートカット一覧"):
            from PySide6.QtWidgets import QPlainTextEdit, QDialog, QVBoxLayout
            dialog = QDialog(w)
            dialog.setWindowTitle(label)
            dialog.resize(540, 520)
            text = QPlainTextEdit(dialog)
            text.setReadOnly(True)
            QVBoxLayout(dialog).addWidget(text)
            for menu in w.menuBar().actions():
                for action in menu.menu().actions():
                    shortcut = action.shortcut().toString()
                    if action.text() and (label == "操作一覧" or shortcut):
                        text.appendPlainText(f"{menu.text()}　{action.text()}　{shortcut}")
            dialog.exec()
            return
        if label == "終了":
            w.close()
            return
        if label == "最近開いた項目":
            items = self.preferences().get("recent", [])
            if items:
                kinds = {r["path"]: r["type"] for r in store.list()}
                names = dict(CompositeSprite="複合スプライト", Particle="パーティクル")
                rows = {f"{k}　［{names.get(kinds.get(k), '確認できません')}］": k for k in items}
                w.load(rows[ask(label, w, list(rows))])
            return
        if label == "正式保存前のバックアップ":
            self.remember(backup=ask(label, w, ["有効", "無効"]) == "有効")
            return
        if label == "プロジェクトを保存":
            self.save_all()
            return
        if label in ("全件検証", "現在の検証"):
            rows = []
            with store.access():
                targets = store.list() if label == "全件検証" else ([dict(path=s.doc.target)] if s else [])
                for entry in targets:
                    path = entry["path"]
                    try:
                        doc = store.read(path)
                        rows.append(path+"　"+("、".join(m for _, m in inspect(doc, unused=False)) or doc.readonly or "OK"))
                    except (Problem, OSError) as exc:
                        rows.append(f"{path}　{exc}")
            QMessageBox.information(w, label, "\n".join(rows) or "対象なし")
            return
        if label == "プロジェクト設定":
            w.project.load()
            initial = {k: v for k, v in w.project.project.items() if k not in ("type", "formatVersion")}
            from . import project_settings
            values = project_settings.project_settings(w, initial)
            if values is not None and w.project.change_settings(values):
                w.refresh()
                w.statusBar().showMessage("設定を変更しました。「プロジェクトを保存」で保存します")
            return
        if not s:
            return
        target = s.base.target
        if label == "名前と説明":
            from .catalog import edit_description
            edit_description(w)
        elif label == "タブを閉じる":
            w.close_tab(w.tabs.currentIndex())
        elif label == "再読み込み":
            if not s.dirty or w.may_close():
                self.reload(target)
        elif label == "復旧候補":
            items = gen.command(store, target, "backups", {})["items"]
            choices = {f"{r['createdAt']}　{r['kind']}　{r['id']}": r for r in items}
            if not choices:
                raise ValueError("復旧候補はありません")
            row = choices[ask(label, w, list(choices))]
            with store.access():
                store.check(target, s.base.revision)
                doc, changes, _ = gen.candidate(store, target, row["id"], row["kind"])
            self.confirm("現在の編集内容を置き換え、未保存で開きますか？\n"+"\n".join(changes))
            s.check_editable()
            s.pending = replace(doc, palettes=s.doc.palettes, project=s.doc.project)
            s.commit()
            w.refresh()
        elif label == "欠落参照修復":
            missing = sorted({r["elementId"] for a in s.doc.animations.values() for r in a["tracks"]}-s.doc.nodes.keys())
            if not missing or not s.doc.nodes:
                raise ValueError("修復可能な参照はありません")
            w.operate(dict(type="ReplaceElementReferences", sourceElementId=ask(label, w, missing),
                           targetElementId=ask("新しい参照先", w, list(s.doc.nodes))))
        elif label == "孤立トラック整理":
            self.confirm("以下の参照を削除しますか？\n"+"\n".join(validate(s.doc)))
            w.operate(dict(type="RemoveOrphanTracks"))
        elif label == "未使用 PNG 整理":
            names = sorted(s.doc.images.keys()-used(s.doc))
            if names:
                self.confirm("削除候補\n"+"\n".join(names))
                w.operate(dict(type="DeleteUnusedImages"))
            else:
                w.statusBar().showMessage("未使用 PNG はありません")
        elif label == "参照画像":
            w.operate(dict(type="SetEditor", values=dict(referenceImage=input_text("参照画像（空欄で解除）", w) or None)))
        else:
            if s.dirty and not w.save():
                return
            if label == "バックアップ作成":
                result = gen.command(store, target, "backup", {}, True)
                w.statusBar().showMessage("バックアップ　"+result["id"])
            elif label == "共有設定の初期化":
                self.batch(target, dict(type="ResetEditor"))
                self.reload(target)
            elif label == "別名保存":
                dest = input_text("複製先（ルート相対）", w)
                self.batch(target, dict(type="DuplicateSprite", destination=dest))
                w.load(dest)
            elif label == "移動・改名":
                dest = input_text("移動先（ルート相対）", w, target)
                parent, _, name = dest.rpartition("/")
                self.batch(target, dict(type="RenameSprite", newName=name, parentFolder=parent or "."))
                self.reload(dest)

    def batch(self, target, op):
        raw = gen.encode(dict(type="Operations", formatVersion=VERSION, operations=[op]))
        plan = apply(self.store, target, raw, {"dry-run": True}, owned=True)
        self.confirm("変更しますか？\n"+"\n".join(plan["createdFiles"]+plan["modifiedFiles"]+plan["deletedFiles"]))
        apply(self.store, target, raw, {"confirm": True, "expect-revision": plan["revision"],
                                      "expect-operation-hash": plan["operationHash"]}, owned=True)
