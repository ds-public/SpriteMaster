"""プロジェクトの選択・作成と、最近開いたプロジェクトの記録。起動時と「プロジェクトを開く」で使う。"""

from datetime import datetime
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QVBoxLayout, QWidget,
)

from ..adapters import workspace as ws
from ..adapters.storage import Storage
from ..application.editing import apply
from ..application.shared import record
from ..core.model import MEMO_LENGTH, NAME_LENGTH, Problem
from . import dialogs, theme
from .personal import settings
from .tips import KEY as TIPS_KEY, MORE, START, Tips, describe
from .tool_icons import tool_icon

LIMIT = 10
KEY = "roots/recent"
AUTO = "roots/autoOpen"
PATH, PARTS, FOUND = (Qt.ItemDataRole.UserRole+i for i in range(3))
MORE_WIDTH = 34
MEMO_LINES = 15
FILTER = f"SpriteMaster のプロジェクト (*{ws.SUFFIX} {ws.LEGACY})"


def recent_roots(store=None):
    """記録が壊れていても起動を妨げないよう、読めない値は無視する。"""
    try:
        names = json.loads((store or settings()).value(KEY, "[]", str))
    except ValueError:
        return []
    return [name for name in names if isinstance(name, str)][:LIMIT] if isinstance(names, list) else []


def remember_root(path, store=None):
    store = store or settings()
    name = str(Path(path).resolve())
    names = [name, *(item for item in recent_roots(store) if item.casefold() != name.casefold())]
    store.setValue(KEY, json.dumps(names[:LIMIT], ensure_ascii=False))


def forget_root(name, store=None):
    """記録から除く。フォルダとファイルには触れない。"""
    store = store or settings()
    kept = [item for item in recent_roots(store) if item.casefold() != str(name).casefold()]
    store.setValue(KEY, json.dumps(kept, ensure_ascii=False))


class Found(NamedTuple):
    """プロジェクトの管理ファイルから読んだ内容。problem は開けない理由、broken は一覧から除くべきか。"""

    name: str = ""
    memo: str = ""
    saved: datetime | None = None
    problem: str = ""
    broken: bool = False


def examine(path):
    root = Path(path)
    if not root.is_dir():
        # 外したドライブのように、置き場所ごと見えないものは、削除されたとみなさない
        return Found(problem="見つかりません", broken=Path(root.anchor).is_dir())
    try:
        files = ws.project_files(root)
        if not files and not (root/".SpriteMaster").is_dir():
            return Found(problem="プロジェクトの管理ファイルがありません", broken=True)
        project = ws.project_of(files)
        return Found(project.get("name", ""), project.get("memo", ""), ws.saved_at(root))
    except Problem as exc:
        return Found(problem=str(exc), broken=True)
    except (OSError, ValueError) as exc:
        return Found(problem=f"読み込めません　{exc}")


def existing_roots(store=None):
    """削除されたものと、管理ファイルを正しく読めないものを、記録から除いた一覧。"""
    store = store or settings()
    names = recent_roots(store)
    kept = [name for name in names if not examine(name).broken]
    if kept != names:
        store.setValue(KEY, json.dumps(kept, ensure_ascii=False))
    return kept


def last_root():
    """自動で開くプロジェクト。設定がオフか、開いたことがなければ None。"""
    return next(iter(recent_roots()), None) if settings().value(AUTO, False, bool) else None


def filer():
    """フォルダを表示する、OS のアプリの呼び名。"""
    return {"win32": "エクスプローラー", "darwin": "Finder"}.get(sys.platform, "ファイルマネージャー")


def values_problem(name, memo, title="プロジェクト名"):
    if not name.text().strip():
        return f"{title}を入力してください"
    if any(ord(c) < 32 for c in name.text()):
        return f"{title}に使えない文字（タブなど）があります"
    if len(memo.toPlainText()) > MEMO_LENGTH:
        return f"説明を {MEMO_LENGTH} 文字以内にしてください（現在 {len(memo.toPlainText())} 文字）"
    return ""


def name_and_memo(name="", memo="", hint="省略できます。プロジェクトのリストで、マウスを重ねると表示します"):
    field = QPlainTextEdit(memo, placeholderText=hint, tabChangesFocus=True)
    field.setFixedHeight(96)
    return QLineEdit(name, maxLength=NAME_LENGTH, placeholderText="日本語も使えます"), field


class DescribeDialog(QDialog):
    """プロジェクトの名前と説明を変える。"""

    def __init__(self, parent, name, memo):
        super().__init__(parent)
        self.setWindowTitle("プロジェクトの表示名を設定")
        self.resize(560, 0)
        layout = QFormLayout(self)
        self.name, self.memo = name_and_memo(name, memo)
        self.notice = QLabel(objectName="warning", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        layout.addRow("プロジェクト名", self.name)
        layout.addRow("説明", self.memo)
        layout.addRow(self.notice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.set_button = buttons.addButton("設定する", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self.name.textChanged.connect(self.check)
        self.memo.textChanged.connect(self.check)
        self.check()
        describe(self, START)

    def check(self):
        text = values_problem(self.name, self.memo)
        self.notice.setText(text)
        self.set_button.setEnabled(not text)

    def values(self):
        return dict(name=self.name.text().strip(), memo=self.memo.toPlainText().strip())


class NewProjectDialog(QDialog):
    """プロジェクト名とフォルダ名を決め、フォルダだけを作る。管理ファイルは、最初の保存まで作らない。"""

    def __init__(self, parent, place):
        super().__init__(parent)
        self.setWindowTitle("新規にプロジェクトを作成する")
        self.resize(560, 0)
        self.place, self.path = Path(place), None
        layout = QFormLayout(self)
        self.name, self.memo = name_and_memo()
        self.folder = QLineEdit(maxLength=NAME_LENGTH, placeholderText="半角英数字、ハイフン、アンダースコア")
        self.dest = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.notice = QLabel(objectName="warning", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        for label, widget in (("プロジェクト名", self.name), ("プロジェクトフォルダ名", self.folder), ("説明", self.memo),
                              ("作成先", self.dest)):
            layout.addRow(label, widget)
        layout.addRow(self.notice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.create_button = buttons.addButton("プロジェクト作成", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.create)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self.name.textChanged.connect(self.check)
        self.memo.textChanged.connect(self.check)
        self.folder.textChanged.connect(self.check)
        self.check()
        describe(self, START)

    def problem(self):
        folder = self.folder.text()
        if text := values_problem(self.name, self.memo):
            return text
        if not re.fullmatch("[A-Za-z0-9_-]+", folder):
            return "プロジェクトフォルダ名を、半角英数字、ハイフン、アンダースコアで入力してください"
        try:
            path = ws.safe(self.place, folder)
            if path.exists() and (not path.is_dir() or any(path.iterdir())):
                return "同じ名前のフォルダかファイルがあります。別の名前にしてください"
        except Problem:
            return "この名前は使えません。別の名前にしてください"
        except OSError as exc:
            return str(exc)
        return ""

    def check(self):
        text = self.problem()
        self.dest.setText(str(self.place/self.folder.text()))
        self.notice.setText(text)
        self.create_button.setEnabled(not text)

    def create(self):
        if self.problem():
            self.check()
            return
        path = self.place/self.folder.text()
        try:
            path.mkdir(exist_ok=True)
        except OSError as exc:
            self.notice.setText(f"フォルダを作れません　{exc}")
            return
        self.path = str(path)
        self.accept()

    def values(self):
        memo = self.memo.toPlainText().strip()
        return dict(name=self.name.text().strip()) | (dict(memo=memo) if memo else {})


class Row(QStyledItemDelegate):
    """名前と保存した日時を 1 行目、パスを 2 行目に描く。右端は、メニューのボタンのために空ける。"""

    def sizeHint(self, option, index):
        return QSize(0, option.fontMetrics.height()*2+18)

    def paint(self, painter, option, index):
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        title, date, path = index.data(PARTS)
        selected = option.state & QStyle.StateFlag.State_Selected
        enabled = option.state & QStyle.StateFlag.State_Enabled
        weak = QColor("white") if selected else theme.color("disabled")
        area = option.rect.adjusted(10, 7, -MORE_WIDTH-20, -7)
        metrics, line = option.fontMetrics, option.fontMetrics.height()+4
        painter.save()
        width = metrics.horizontalAdvance(date)
        painter.setPen(weak)
        painter.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, date)
        painter.drawText(area.adjusted(0, line, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         metrics.elidedText(path, Qt.TextElideMode.ElideMiddle, area.width()))
        painter.setPen(QColor("white") if selected else theme.color("text") if enabled else weak)
        painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, area.width()-width-16))
        painter.restore()


class RootDialog(QDialog):
    """最近開いたプロジェクトから選ぶか、作るか、一覧にないものを探す。

    結果は path と values。values は新しく作ったときの名前と説明で、それ以外は None。
    parent が主画面なら、開いているプロジェクトとして扱う。
    """

    def __init__(self, names, parent=None, *, notice=""):
        super().__init__(parent)
        if parent is None:
            theme.apply(settings().value(theme.KEY, "", str))
            self.setStyleSheet(theme.style())
        self.setWindowTitle("SpriteMaster　プロジェクトを開く")
        self.resize(720, 500)
        self.path = self.values = None
        self.owner = parent
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("プロジェクトを選んでください。プロジェクトは、制作データをまとめるフォルダです。", wordWrap=True))
        self.rows = QListWidget()
        self.rows.setItemDelegate(Row(self.rows))
        self.rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rows.setMouseTracking(True)
        layout.addWidget(self.rows, 1)
        self.notice = QLabel(objectName="warning", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        layout.addWidget(self.notice)
        for text, action in (("新規にプロジェクトを作成する", self.create), ("リストに無い既存のプロジェクトフォルダを選ぶ", self.browse)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            layout.addWidget(button)
        self.auto = QCheckBox("最後に開いたプロジェクトを自動で開く", checked=settings().value(AUTO, False, bool))
        self.auto.toggled.connect(self.set_auto)
        layout.addWidget(self.auto)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        self.open_button = buttons.button(QDialogButtonBox.StandardButton.Open)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        Tips.enabled = settings().value(TIPS_KEY, True, bool)
        self.fill(names)
        self.tips = self.findChild(Tips, options=Qt.FindChildOption.FindDirectChildrenOnly)
        self.rows.viewport().installEventFilter(self.tips)
        self.rows.itemEntered.connect(self.hover)
        self.rows.viewportEntered.connect(self.tips.hide)
        self.rows.itemActivated.connect(lambda _: self.path and self.accept())
        self.rows.currentItemChanged.connect(lambda *_: self.sync())
        self.rows.customContextMenuRequested.connect(self.context_menu)
        self.show_notice(notice)

    def is_open(self, name):
        return self.owner is not None and Path(name) == self.owner.storage.root

    def fill(self, names, selected=None):
        """一覧を作り直す。selected がなければ、開ける最初のものを選ぶ。"""
        self.rows.clear()
        for name in names:
            self.add_row(name)
        usable = [row for row in map(self.rows.item, range(self.rows.count())) if row.flags()]
        chosen = [row for row in usable if row.data(PATH) == selected] or usable
        if chosen:
            self.rows.setCurrentItem(chosen[0])
        describe(self, START)
        self.sync()

    def add_row(self, name):
        found = examine(name)
        if self.is_open(name):
            # 保存していない変更も示す
            project = self.owner.project.project
            found = found._replace(name=project.get("name", found.name), memo=project.get("memo", found.memo))
        title = found.name or Path(name).name or name
        mark = f"　（{found.problem}）" if found.problem else "　（開いています）" if self.is_open(name) else ""
        date = f"保存 {found.saved:%Y/%m/%d %H:%M}" if found.saved else ""
        row = QListWidgetItem("\n".join((title+mark, date, name)))
        for role, value in ((PATH, name), (PARTS, (title+mark, date, name)), (FOUND, found._replace(name=title))):
            row.setData(role, value)
        if found.problem:
            row.setFlags(Qt.ItemFlag.NoItemFlags)
        self.rows.addItem(row)
        box = QWidget(objectName="more")
        box.setStyleSheet("QWidget#more { background:transparent; }")
        side = QHBoxLayout(box)
        side.setContentsMargins(0, 0, 6, 0)
        side.addStretch()
        button = QPushButton(MORE)
        button.setAutoDefault(False)
        button.setFixedSize(MORE_WIDTH, 28)
        button.setStyleSheet("font-size:18px; font-weight:bold; padding:0;")
        button.clicked.connect(lambda: self.open_menu(row, button.mapToGlobal(button.rect().bottomLeft())))
        side.addWidget(button)
        self.rows.setItemWidget(row, box)

    def hover(self, row):
        """説明を TIPS で示す。長いものは途中までにする。"""
        lines = row.data(FOUND).memo.splitlines()
        text = "\n".join(lines[:MEMO_LINES]+["…"]*(len(lines) > MEMO_LINES))
        self.tips.show(self.rows.viewport(), text, self.rows.visualItemRect(row))

    def context_menu(self, point):
        row = self.rows.itemAt(point)
        if row:
            self.open_menu(row, self.rows.viewport().mapToGlobal(point))

    def open_menu(self, row, point):
        self.tips.hide()
        self.rows.setCurrentItem(row)
        self.menu(row).exec(point)

    def menu(self, row):
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        name, usable = row.data(PATH), bool(row.flags())
        for icon, text, action, enabled in (
                ("Folder", f"{filer()}で表示", self.reveal, usable), ("Stroke", "プロジェクトの表示名を設定", self.rename, usable),
                ("Trash", "リストからプロジェクトを削除", self.remove, True)):
            entry = menu.addAction(tool_icon(icon), text)
            entry.setEnabled(enabled)
            # メニューを閉じてから動かす。一覧を作り直すと、押したボタンも消えるため
            entry.triggered.connect(lambda _, run=action: QTimer.singleShot(0, self, lambda: run(name)))
        return menu

    def reveal(self, name):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(name)):
            self.show_notice(f"フォルダを表示できません\n{name}")

    def names(self):
        return [self.rows.item(i).data(PATH) for i in range(self.rows.count())]

    def found(self, name):
        return self.rows.item(self.names().index(name)).data(FOUND)

    def remove(self, name):
        forget_root(name)
        self.fill([item for item in self.names() if item != name])

    def rename(self, name):
        found = self.found(name)
        dialog = DescribeDialog(self, found.name, found.memo)
        if not dialog.exec():
            return
        values = {key: value for key, value in dialog.values().items() if value != getattr(found, key)}
        notice = ""
        if values:
            try:
                notice = self.store_values(name, values)
            except (OSError, ValueError, Problem) as exc:
                notice = f"名前と説明を設定できません\n{exc}"
        self.fill(self.names(), name)
        self.show_notice(notice)

    def store_values(self, name, values):
        """管理ファイルに書く。開いているプロジェクトに未保存の変更があれば、一緒に保存するまで保留する。"""
        if not self.is_open(name):
            apply(Storage(name), ".", record([dict(type="SetProject", values=values)]), {})
            return ""
        owner = self.owner
        waiting = owner.project.dirty
        owner.project.change_settings(values)
        owner.refresh()
        if waiting:
            return "名前と説明を変えました。ほかの未保存の変更と一緒に、「プロジェクトを保存」で保存してください"
        return "" if owner.save_project() else "名前と説明を変えましたが、まだ保存していません"

    def sync(self):
        """選んだ行に合わせる。"""
        row = self.rows.currentItem()
        self.path = row.data(PATH) if row and row.flags() else None
        self.show_notice("")
        self.open_button.setEnabled(self.path is not None)

    def show_notice(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    @staticmethod
    def set_auto(enabled):
        store = settings()
        store.setValue(AUTO, enabled)
        store.sync()

    def create(self):
        place = dialogs.open_folder(self, "プロジェクトフォルダを作る場所を選ぶ", self.place())
        if not place:
            return
        dialog = NewProjectDialog(self, place)
        if dialog.exec():
            self.path, self.values = dialog.path, dialog.values()
            self.done(QDialog.DialogCode.Accepted)

    def browse(self):
        picked = dialogs.open_file(self, "既存のプロジェクトを開く", FILTER, self.place())
        if not picked:
            return
        path = Path(picked)
        problem = examine(path.parent).problem
        if not problem and ws.project_file(path.parent).casefold() != path.name.casefold():
            problem = f"このフォルダでは {ws.project_file(path.parent)} を使います"
        if problem:
            self.show_notice(f"プロジェクトを開けません\n{path}\n{problem}")
            return
        self.path = str(path.parent)
        self.done(QDialog.DialogCode.Accepted)

    def place(self):
        """フォルダとファイルの選択を始める場所。並べて置くことが多いため、選択中のプロジェクトの隣とする。"""
        row = self.rows.currentItem() or self.rows.item(0)
        return str(Path(row.data(PATH)).parent) if row else ""


def choose_root(parent=None, notice=""):
    """選んだプロジェクトの (パス, 新しく作ったときの名前と説明)。やめたら None。"""
    dialog = RootDialog(existing_roots(), parent, notice=notice)
    chosen = (dialog.path, dialog.values) if dialog.exec() else None
    dialog.deleteLater()
    return chosen
