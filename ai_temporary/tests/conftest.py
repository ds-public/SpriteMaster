"""全試験に共通の準備。"""

import os
from pathlib import Path

import pytest

# 別プロセスの `-m sprite_master` が、どの作業フォルダからでもこのツールを見つけられるようにする
os.environ["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])


@pytest.fixture(autouse=True)
def working_projects(monkeypatch, tmp_path_factory):
    """試験のプロジェクトを、AI が作業中のプロジェクトの控えに加えない。"""
    monkeypatch.setenv("SPRITEMASTER_WORKING", str(tmp_path_factory.mktemp("system")/"working"))


@pytest.fixture(autouse=True)
def personal(request, monkeypatch, tmp_path_factory):
    """画面の個人設定を試験ごとに分け、利用者の設定を読み書きしない。"""
    if "qtbot" not in request.fixturenames:
        return
    from PySide6.QtCore import QSettings
    from sprite_master.gui import personal
    folder = tmp_path_factory.mktemp("personal")
    monkeypatch.setattr(personal, "FOLDER", folder/".system")
    # 以前の保存先も、利用者のレジストリから切り離す
    monkeypatch.setattr(personal, "former", lambda: QSettings(str(folder/"former.ini"), QSettings.Format.IniFormat))
