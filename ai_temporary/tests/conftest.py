"""全試験に共通の準備。"""

import pytest


@pytest.fixture(autouse=True)
def personal(request, monkeypatch, tmp_path_factory):
    """画面の個人設定を試験ごとに分け、利用者の設定を読み書きしない。"""
    if "qtbot" not in request.fixturenames:
        return
    from PySide6.QtCore import QSettings
    path = str(tmp_path_factory.mktemp("personal")/"settings.ini")
    for module in ("start", "tools"):
        monkeypatch.setattr(f"sprite_master.gui.{module}.QSettings", lambda *_: QSettings(path, QSettings.Format.IniFormat))
