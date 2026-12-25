"""データを開く前の操作の表示と、開く対象の絞り込みを確認する。"""

from PySide6.QtWidgets import QDialog, QTreeWidget

from sprite_master.adapters.storage import Storage
from sprite_master.gui import catalog
from test_p2 import work
from test_p3_gui import window


def related(root):
    """関係のないフォルダと、壊れた制作データを加える。"""
    for name, text in (("Notes", '{"title": "memo"}'), ("List", "[]"), ("Colors", '{"type": "Palette"}'),
                       ("Broken", "{"), ("Plain", None)):
        (root/name).mkdir()
        if text is not None:
            (root/name/(name+".json")).write_text(text, encoding="utf-8")


def test_left_actions_need_a_document(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        parts = win.pin, win.new_image, win.assign_button, win.create_animation
        assert all(w.isVisible() for w in parts)
        win.close_tab(0)
        assert win.session is None and not any(w.isVisible() for w in parts)
        win.load("Mini")
        assert all(w.isVisible() for w in parts)


def test_unrelated_folders_are_left_out(work, qtbot, monkeypatch):
    related(work)
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        seen = []

        def run(dialog):
            tree = dialog.findChild(QTreeWidget)
            seen.extend(tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount()))
            return 0
        monkeypatch.setattr(QDialog, "exec", run)
        catalog.choose(win)
        assert "Mini" in seen and "Broken" in seen and not {"Notes", "List", "Colors", "Plain"} & set(seen)
        # AI 向けの一覧は、理由を調べられるように従来どおり返す
        assert {"Notes", "List", "Colors"} <= {item["path"] for item in store.list()}


def test_folder_picker(work, qtbot):
    related(work)
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        with store.access(write=True, owned=True):
            store.create(store.blank("Effects/Rain", "Particle"))
        dialog = catalog.FolderDialog(win, store.root)
        qtbot.addWidget(dialog)
        top = {dialog.tree.topLevelItem(i).text(0): dialog.tree.topLevelItem(i) for i in range(dialog.tree.topLevelItemCount())}
        assert {"Mini", "Broken", "Effects"} <= top.keys() and not {"Notes", "List", "Colors", "Plain", "Palettes"} & top.keys()
        assert not dialog.open_button.isEnabled() and dialog.target() is None
        dialog.tree.setCurrentItem(top["Effects"])
        assert not dialog.open_button.isEnabled()               # 分類用のフォルダは開けない
        dialog.tree.setCurrentItem(top["Effects"].child(0))
        assert dialog.open_button.isEnabled() and dialog.target() == "Effects/Rain"


def test_project_count(work, qtbot):
    related(work)
    (work/"Wrong").mkdir()
    (work/"Wrong/Wrong.json").write_text('{"type": "Particle"}', encoding="utf-8")       # 種類は読めるが形式が違う
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        label = win.project_count
        assert win.width() >= 1280 and label.isVisible() and label.x() < win.buttons["新規"].x()
        before = store.list(related=True)
        count = sum(item["type"] == "CompositeSprite" for item in before)
        assert label.text() == f"複合スプライト {count}　パーティクル 0"
        with store.access(write=True, owned=True):
            store.create(store.blank("Effects/Rain", "Particle"))
        win.load("Effects/Rain")
        assert label.text() == f"複合スプライト {count}　パーティクル 1"
        # 画面の外で壊れたデータは、次に数えるときに除く
        (work/"Effects/Rain/Rain.json").write_text("{", encoding="utf-8")
        label.refresh()
        assert label.text().endswith("パーティクル 0")


def test_title_shows_project_and_state(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        state = lambda: win.windowTitle().split("   /   ")[0]
        assert state() == f"{work.name}（作業中）" and "SpriteMaster" in win.windowTitle()
        win.operate(dict(type="AddElement", element=dict(id="Extra")))
        assert state() == f"{work.name}（作業中・未保存の変更あり）"
        assert win.save() and state() == f"{work.name}（作業中）"
        # 共通データだけの変更も示す
        win.show_palettes()
        win.palette_window.shared.execute([dict(type="CreatePalette", palette="Fresh", maxColors=4, colors=[])], lambda _: True)
        win.refresh()
        assert "未保存" in state()
        assert win.save_project() and "未保存" not in state()
        win.palette_window.hide()
        win.close_tab(0)
        assert state() == f"{work.name}（作業中）"


def test_title_while_ai_works(work, qtbot):
    from sprite_master.adapters import work as ai
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        store.suspend()
        win.refresh()
        assert "（AI が作業中）" in win.windowTitle()
        win.work_lock.finish(ai.read(store.root))
        assert "（作業中）" in win.windowTitle()
