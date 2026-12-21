"""AI の作業中に画面を暗くして操作を止め、終わったら変更を読み直す。"""

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..adapters import work
from ..application.editing import open_session
from ..application.shared import PROJECT
from ..core.model import Problem
from ..core.motion import duration

POLL_MS = 500
# この秒数 AI の操作がなければ、止まっている可能性を知らせる
QUIET = 120
E = QEvent.Type
BLOCKED = frozenset((
    E.MouseButtonPress, E.MouseButtonRelease, E.MouseButtonDblClick, E.MouseMove, E.Wheel, E.KeyPress, E.KeyRelease,
    E.InputMethod, E.ShortcutOverride, E.Shortcut, E.ContextMenu, E.DragEnter, E.DragMove, E.Drop,
    E.TouchBegin, E.TouchUpdate, E.TouchEnd, E.TabletPress, E.TabletMove, E.TabletRelease))


class Guard(QObject):
    """許した部品のほかへの入力を捨てる。"""

    def __init__(self, parent, allowed):
        super().__init__(parent)
        self.allowed = allowed

    def eventFilter(self, target, event):
        if event.type() not in BLOCKED or QApplication.activeModalWidget():
            return False
        # ショートカットは部品以外にも届く。それ以外は、部品に届いた時点で止める
        return event.type() == E.Shortcut or isinstance(target, QWidget) and target not in self.allowed


class Curtain(QWidget):
    """窓全体を覆う暗い幕。強制解除だけを受け付ける。"""

    def __init__(self, window, release):
        super().__init__(window)
        self.confirming, self.problem = False, ""
        self.work = work.Work()
        # 画面全体のスタイルで塗られる背景を消し、下の画面を透かす
        self.setObjectName("curtain")
        self.setStyleSheet("QLabel { background:transparent; }")
        layout = QVBoxLayout(self)
        layout.addStretch()
        self.title, self.text, self.detail = QLabel("AI が作業中です"), QLabel(), QLabel()
        for label, style in ((self.title, "font-size:38px; font-weight:bold; color:white;"),
                             (self.text, "font-size:18px; color:white;"), (self.detail, "")):
            # AI が渡した文字列を、書式として解釈させない
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setStyleSheet(style)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addSpacing(24)
        row = QHBoxLayout()
        layout.addLayout(row)
        layout.addStretch()
        row.addStretch()
        self.ask, self.accept, self.cancel = (QPushButton(text) for text in ("強制解除", "解除する", "やめる"))
        for button in (self.ask, self.accept, self.cancel):
            button.setMinimumSize(120, 34)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(button)
        row.addStretch()
        self.ask.clicked.connect(lambda: self.confirm(True))
        self.accept.clicked.connect(release)
        self.cancel.clicked.connect(lambda: self.confirm(False))
        self.guard = Guard(self, (self.ask, self.accept, self.cancel))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        window.installEventFilter(self)
        self.hide()

    def eventFilter(self, target, event):
        if event.type() == E.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    def start(self):
        self.confirming, self.problem = False, ""
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        # すべての部品の入力が通るため、必要な間だけ組み込む
        QApplication.instance().installEventFilter(self.guard)

    def stop(self):
        QApplication.instance().removeEventFilter(self.guard)
        self.hide()

    def confirm(self, on):
        self.confirming, self.problem = on, ""
        self.display(self.work)

    def display(self, current):
        self.work = current
        self.text.setText(current.text)
        quiet = current.quiet >= QUIET
        if self.problem:
            detail = self.problem
        elif self.confirming:
            detail = "解除すると、AI は作業を始め直すまで変更できません。\n途中まで進んだ作業が残る場合があります。解除しますか？"
        else:
            detail = f"経過 {int(current.elapsed)//60} 分 {int(current.elapsed)%60:02d} 秒"
            if quiet:
                detail += (f"\nAI の最後の操作から {int(current.quiet)//60} 分が過ぎました。"
                           f"{work.TIMEOUT//60} 分になると、自動で解除します。")
        self.detail.setText(detail)
        color = "#FFB454" if quiet or self.confirming or self.problem else "#CCCCCC"
        self.detail.setStyleSheet(f"font-size:14px; color:{color};")
        self.ask.setVisible(not self.confirming)
        self.accept.setVisible(self.confirming)
        self.cancel.setVisible(self.confirming)

    def paintEvent(self, event):
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 185))


class WorkLock:
    def __init__(self, window):
        self.win, self.store = window, window.storage
        self.curtain = Curtain(window, self.release)
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.check)
        self.timer.start(POLL_MS)
        if self.store.suspended:
            self.curtain.start()

    def stop(self):
        self.timer.stop()
        self.curtain.stop()

    def check(self):
        try:
            current = work.read(self.store.root)
            if self.store.suspended:
                if current.state == work.ACTIVE:
                    self.curtain.display(current)
                else:
                    self.finish(current)
            elif current.state in (work.REQUESTED, work.ACTIVE):
                self.hand_over(current)
            elif current.state == work.EXPIRED:
                work.answer(self.store.root, current, work.IDLE)
        except Problem as exc:
            # AI の書き込みが終わるまで待ち、次の確認でやり直す
            if exc.code != "SESSION_LOCKED":
                self.report(exc)
        except OSError as exc:
            self.report(exc)

    def report(self, exc):
        """同じ失敗が確認のたびに続く場合は、最初の 1 回だけ履歴に残す。"""
        text = str(exc)
        if self.curtain.problem != text:
            self.win.statusBar().fail(text)
        self.curtain.problem = text
        if self.store.suspended:
            self.curtain.display(self.curtain.work)

    def hand_over(self, current):
        """未保存の変更がないときだけ、編集権を渡す。"""
        w = self.win
        if QApplication.activeModalWidget() or QApplication.activePopupWidget() or (
                QApplication.mouseButtons() != Qt.MouseButton.NoButton):
            return
        # 入力途中の値を先に確定し、渡した後に編集が発生しないようにする
        focus = QApplication.focusWidget()
        if focus:
            focus.clearFocus()
        w.flush_palette()
        names = [tab.doc.target for tab in w.sessions if tab.dirty or tab.pending]
        names += [PROJECT]*w.project.dirty
        if names:
            reason = "画面に未保存の変更があります。保存してからやり直してください　" + "、".join(names)
            if work.answer(self.store.root, current, work.REFUSED, reason):
                w.statusBar().fail("AI が作業を始めようとしましたが、未保存の変更があるため断りました。保存してから、もう一度 AI に頼んでください")
            return
        if w.palette_window:
            w.palette_window.close()
            w.palette_window = None
        for tab in w.sessions:
            tab.stop()
        self.store.suspend()
        self.curtain.start()
        if not work.answer(self.store.root, current, work.ACTIVE):
            self.finish(work.read(self.store.root))
            return
        self.curtain.display(current)
        w.refresh()

    def release(self):
        try:
            current = work.read(self.store.root)
            self.finish(current, forced=True)
        except (Problem, OSError) as exc:
            self.curtain.confirming = False
            self.curtain.problem = ("AI がファイルを書き込んでいるため、まだ解除できません。少し待ってからやり直してください。"
                                    if getattr(exc, "code", "") == "SESSION_LOCKED" else str(exc))
            self.curtain.display(self.curtain.work)

    def finish(self, current, forced=False):
        """編集権を取り戻してから状態を変える。取り戻せなければ、操作を止めたままにする。"""
        self.store.resume()
        if forced and current.state == work.ACTIVE:
            work.answer(self.store.root, current, work.RELEASED)
        elif current.state == work.EXPIRED:
            work.answer(self.store.root, current, work.IDLE)
        self.curtain.stop()
        changed, failed = self.reload()
        self.win.management.flush()
        self.win.project_count.refresh()
        title = ("強制解除しました" if forced else "AI の操作が途絶えたため、操作できるように戻しました"
                 if current.state == work.EXPIRED else "AI の作業が終わりました")
        if changed:
            title += "　読み直し " + "、".join(changed)
        if failed:
            self.win.statusBar().fail(title+"　開けなくなった対象 "+"、".join(failed))
        else:
            self.win.statusBar().showMessage(title)

    def reload(self):
        """ファイルが変わったタブだけを読み直す。開けなくなったタブは、内容を確かめられるよう残す。"""
        w, changed, failed = self.win, [], []
        try:
            w.project.load()
        except (OSError, Problem):
            failed.append(PROJECT)
        for index, old in enumerate(w.sessions):
            target = old.base.target
            try:
                new = open_session(self.store, target)
                w.project.adopt(new)
            except (OSError, Problem):
                failed.append(target)
                continue
            if (new.base.revision, new.base.palettes) == (old.base.revision, old.base.palettes):
                continue
            self.keep_view(old, new)
            new.budget = w.budget
            w.budget.tabs.discard(old)
            w.budget.tabs.add(new)
            w.sessions[index] = new
            changed.append(target)
            if old is w.session:
                w.switch(index)
        w.refresh()
        return changed, failed

    def keep_view(self, old, new):
        if old is self.win.session:
            old.edit_zoom, old.preview_zoom = self.win.canvas.zoom, self.win.preview.zoom
        for name in ("edit_zoom", "preview_zoom"):
            if hasattr(old, name):
                setattr(new, name, getattr(old, name))
        if old.animation in new.doc.animations:
            new.show_animation(old.animation)
            new.frame = min(old.frame, duration(new.doc.animations[old.animation]))
        elif old.play and new.play:
            if old.play.behavior is None or any(b["id"] == old.play.behavior for b in new.doc.definition["behaviors"]):
                new.play.select(old.play.behavior, old.play.emitter)
                new.play.refresh()
        if old.play and new.play:
            new.play.origin, new.play.canvas = old.play.origin, old.play.canvas
        if old.selected in new.doc.nodes:
            new.selected = old.selected
