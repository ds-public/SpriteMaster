"""GUI の出力確認と閲覧・新規展開。"""

from PySide6.QtWidgets import QMessageBox
import pytest

from sprite_master.gui.asking import InputDialog
from sprite_master.adapters.storage import Storage
from sprite_master.gui.output import Options, previous
from sprite_master.core.model import Problem
from test_p2 import work
from test_p3_gui import window


def test_gui_export(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        opts = Options(win, win.session.doc)
        opts.fmt.setCurrentText("atlas")
        assert "使用 8×8　出力 8×8　使用率 100.00%" in opts.summary.text()
        out = work/"Build/Mini"
        options = dict(opts.options(), output=str(out))
        monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Cancel)
        win.output.apply("Mini", options)
        assert not out.exists()
        monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Ok)
        win.output.apply("Mini", options)
        assert previous(win.management.preferences()["lastExports"]["Mini"]) == options
        path = str(out/"Mini.json")
        win.output.atlas(path, False)
        with pytest.raises(Problem):
            win.session.check_editable()
        monkeypatch.setattr(InputDialog, "getText", lambda *args: ("Copy", True))
        monkeypatch.setattr(win.management, "confirm", lambda *args: None)
        win.output.atlas(path, True)
        assert win.session.doc.target == "Copy" and not win.session.doc.readonly
