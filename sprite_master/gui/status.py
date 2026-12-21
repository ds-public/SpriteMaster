"""ステータスバー。エラーは、カーソル座標などの頻繁な表示で消えないよう一定時間残す。"""

from collections import deque
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QStatusBar

HOLD_MS = 8000


class Status(QStatusBar):
    def __init__(self):
        super().__init__()
        self.errors = deque(maxlen=100)
        self.pointed = ""
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.release)

    def fail(self, reason):
        """操作できなかった理由を目立つ色で示し、後から見返せるよう記録する。"""
        text = str(reason)
        self.errors.append((datetime.now().strftime("%H:%M:%S"), text))
        self.setStyleSheet("QStatusBar { color:#FF9C8A; font-weight:600; }")
        super().showMessage(text)
        self.timer.start(HOLD_MS)

    def showMessage(self, text, timeout=0):
        self.release()
        super().showMessage(text, timeout)

    def info(self, text):
        """選択対象やカーソル位置の表示。エラーを示している間は上書きしない。"""
        if not self.timer.isActive():
            super().showMessage(text)

    def point(self, text, idle):
        """カーソル位置の表示。空なら、位置を表示しているときだけ idle に戻す。"""
        if text:
            self.info(text)
            self.pointed = text
        elif self.pointed and self.currentMessage() == self.pointed:
            self.info(idle)

    def release(self):
        self.timer.stop()
        self.setStyleSheet("")
