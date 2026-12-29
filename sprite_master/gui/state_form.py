"""選んだステートか遷移、選んでいなければグループとレイヤーの設定欄。

値は常に今の制作データから読み、変更は States の put で操作として渡す。
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QWidget,
)

from ..core.model import NAME_LENGTH
from ..core.motion import duration
from ..core.palettes import title, titles
from ..core.states import ANY, layer_of
from .behaviors import Choice, Number
from .tips import STATES, describe

WHEN = {"Immediate": "すぐ", "Marker": "アニメーションイベント", "End": "アニメーション終了時"}
COMPARE = {"Equal": "＝", "NotEqual": "≠", "Greater": "＞", "GreaterOrEqual": "≧", "Less": "＜", "LessOrEqual": "≦"}
FRAMES = 600            # ずらしとブレンドの範囲
NUMBER_WIDTH = 56, 84   # 名前や選択欄の右に置く、数値の欄の幅の範囲


def button(text, action):
    result = QPushButton(text)
    result.clicked.connect(lambda: action())
    return result


def line(*widgets):
    """横に並べる。最初の部品を広げる。"""
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(3)
    for i, widget in enumerate(widgets):
        if i and isinstance(widget, Number):
            # Number は横幅の希望を持たないため、持たせないと、最初の部品に押されて隠れる
            widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            widget.setMinimumWidth(NUMBER_WIDTH[0])
            widget.setMaximumWidth(NUMBER_WIDTH[1])
        layout.addWidget(widget, int(not i))
    return box


def choice(items, current, action, tip):
    """items は {値: 表示する名前}。今の値が一覧になければ、そのまま示す。"""
    box = Choice()
    box.setMinimumContentsLength(4)
    box.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    if current not in items:
        items = items | {current: f"{current}（ありません）" if current else "選んでください"}
    for key, text in items.items():
        box.addItem(text, key)
    # findData は None と文字列を区別しないため、番号で選ぶ
    box.setCurrentIndex(list(items).index(current))
    box.activated.connect(lambda index: action(list(items)[index]))
    box.setToolTip(tip)
    return box


def number(value, low, high, action, tip, decimals=0, suffix=""):
    box = Number(low, high, decimals, suffix)
    box.setMinimumWidth(56)
    box.setButtonSymbols(Number.ButtonSymbols.UpDownArrows)
    box.setValue(value)
    box.valueChanged.connect(lambda new: action(new if decimals else int(new)))
    box.setToolTip(tip)
    return box


def text_line(value, action, tip):
    box = QLineEdit(value, maxLength=NAME_LENGTH)

    def finish():
        if box.text().strip() != box.property("saved"):
            box.setProperty("saved", box.text().strip())
            action(box.text().strip())

    box.setProperty("saved", value)
    box.editingFinished.connect(finish)
    box.setToolTip(tip)
    return box


def heading(text):
    label = QLabel(text, objectName="title", wordWrap=True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def note(text, name=""):
    label = QLabel(text, objectName=name, wordWrap=True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def seconds(frames):
    return f"{abs(frames)/60:.2f} 秒" + ("　遅らせてつなぐ" if frames < 0 else "")


class Form(QScrollArea):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def rebuild(self):
        old = self.takeWidget()
        if old:
            old.hide()
            old.deleteLater()           # 押したボタン自身の処理の途中でも消せるようにする
        body = QWidget(objectName="properties")
        self.form = QFormLayout(body)
        self.form.setContentsMargins(4, 4, 4, 4)
        self.form.setVerticalSpacing(5)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        page = self.page
        if page.doc and page.group:
            state, item = page.state(), page.transition()
            if state:
                self.show_state(state)
            elif item:
                self.show_transition(item)
            else:
                self.show_group(page.group)
            body.setEnabled(not page.doc.readonly)
        elif page.doc:
            self.form.addRow(note("まだグループがありません。グループは、ステート、遷移、変数の 1 組です"))
            create = button("グループを作成…", page.create_group)
            create.setEnabled(not page.doc.readonly)
            self.form.addRow(create)
        for field in body.findChildren(QPushButton):
            field.setSizePolicy(QSizePolicy.Policy.Minimum if len(field.text()) < 3 else QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Fixed)
        describe(body, STATES, combos=[(box, box.toolTip()) for kind in (Number, QLabel)
                                       for box in body.findChildren(kind) if box.toolTip()])
        self.setWidget(body)
        body.show()

    # --- 何も選んでいないとき

    def show_group(self, group):
        page, add, row = self.page, self.form.addRow, self.page.row
        key = group["id"]
        add(heading("グループ"))
        add("名前", text_line(group.get("name", ""), lambda v: page.put(dict(type="SetStateGroupInfo", groupId=key, name=v)),
                            f"一覧に示す名前です。空のときは ID（{key}）を示します"))
        if group.get("memo"):
            add("説明", note(group["memo"]))
        add(button("ID と説明…", page.rename_group))
        add(line(button("グループを複製…", page.copy_group), button("グループを削除", page.delete_group)))
        if not row:
            add(button("レイヤーを追加", page.add_layer))
            return
        number_ = row["layer"]
        add(heading("レイヤー"))
        add("名前", text_line(row.get("name", ""), lambda v: page.put(
            dict(type="SetStateLayer", groupId=key, layer=number_, name=v)), "図の上のタブに示す名前です"))
        used = {r["layer"] for r in group["layers"]}-{number_}
        add("番号", choice({n: str(n) for n in range(16) if n not in used}, number_, page.move_layer,
                         "重ねる順です。同じ項目を動かすときは、番号の大きいレイヤーを優先します"))
        add(button("レイヤーを削除", page.delete_layer))
        add(note("図のステートか矢印を選ぶと、ここで設定できます"))

    # --- ステート

    def show_state(self, state):
        page, add, group, key = self.page, self.form.addRow, self.page.group, state["id"]
        animation = state["animation"]

        def put(again=False, **values):
            page.put(dict(type="SetState", groupId=group["id"], state=dict(id=key, **values)), again)

        def named(text, tip, field):
            """項目名にも説明を付ける。ステートとアニメーションを見分けやすくする。"""
            label = QLabel(text)
            label.setToolTip(tip)
            add(label, field)

        add(heading("ステート"))
        named("名前", "任意のステート名です", text_line(
            state.get("name", ""), lambda v: put(name=v), f"図に示す名前です。空のときは ID（{key}）を示します"))
        if state.get("memo"):
            add("説明", note(state["memo"]))
        add(button("ID と説明…", page.rename_state))
        named("アニメ", "再生するアニメーションです", choice(
            {None: "なし（再生しない）"} | titles(page.doc.animations), animation,
            lambda v: put(True, animation=v), "このステートで再生するアニメーションを選びます\n「なし」では、下のレイヤーの姿のままにします"))
        if animation in page.doc.animations:
            frames = duration(page.doc.animations[animation])
            named("時間", "アニメーションの再生時間です", note(f"{frames} f　{frames/60:.2f} 秒"))
        loop = QCheckBox("ループ")
        loop.setChecked(bool(state.get("loop")))
        loop.setEnabled(animation is not None)
        loop.clicked.connect(lambda on: put(loop=on))
        add(loop)
        first = button("最初のステートにする", lambda: page.run("initial", key))
        first.setEnabled(page.row["initial"] != key)
        add(first)
        add(button("ここから再生", lambda: page.play(key)))
        edit = button("アニメーションを編集", page.edit_animation)
        edit.setEnabled(animation in page.doc.animations)
        add(edit)
        self.show_signals(state, put)
        if len(self.page.group["layers"]) > 1:
            add(note("同じアニメーションは、1 つのレイヤーだけで使えます"))
        add(button("ステートを削除", page.remove))

    def show_signals(self, state, put):
        add, page = self.form.addRow, self.page
        add(heading("アニメーションイベントで変数をオンにする"))
        markers = {name: name for name in page.markers(state["id"])}
        triggers = {p["id"]: title(p["id"], p) for p in page.group["parameters"] if p["type"] == "Trigger"}

        def change(index, **values):
            items = [dict(s) for s in page.state().get("signals", [])]
            items[index] |= values
            put(signals=items)

        def drop(index):
            put(True, signals=[s for i, s in enumerate(page.state()["signals"]) if i != index])

        for index, signal in enumerate(state.get("signals", [])):
            box = line(choice(markers, signal["marker"], lambda v, i=index: change(i, marker=v), "アニメーションイベントを選びます"),
                     choice(triggers, signal["parameter"], lambda v, i=index: change(i, parameter=v), "対象の変数を選びます"),
                     button("×", lambda i=index: drop(i)))
            if page.spot == (state["id"], signal["marker"], signal["parameter"]):
                box.setObjectName("spot")       # 矢印から開いた、変数をオンにする操作を、枠で示す
                box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
                box.layout().setContentsMargins(4, 4, 4, 4)
                QTimer.singleShot(0, box, lambda b=box: self.ensureWidgetVisible(b))
            add(box)
        if markers and triggers:
            add(button("オンにする変数を追加", lambda: put(True, signals=[*page.state().get("signals", []), dict(
                marker=next(iter(markers)), parameter=next(iter(triggers)))])))
        else:
            add(note("アニメーションイベントのあるアニメーションと、種類が「1 回だけオン」の変数があれば追加できます"))

    # --- 遷移

    def show_transition(self, item):
        page, add, group, row = self.page, self.form.addRow, self.page.group, self.page.row
        index = page.transition_index()
        source = "どのステートからでも" if item["from"] == ANY else page.name_of(item["from"])

        def put(again=False, **values):
            page.put(dict(type="UpdateTransition", groupId=group["id"], layer=row["layer"], index=index, values=values), again)

        def conditions():
            """今の条件の写し。"""
            now = layer_of(page.group, row["layer"])["transitions"][index]
            return [dict(c) for c in now.get("conditions", [])]

        def change(i, again=False, **values):
            items = conditions()
            items[i] |= values
            put(again, conditions=items)

        def replace(i, new):
            items = conditions()
            items[i:i+1] = [page.condition(new)] if new else []
            put(True, conditions=items)

        add(heading(f"遷移: {source} → {page.name_of(item['to'])}"))
        items = page.graph.edges()[item["from"], item["to"]]
        if len(items) > 1:
            add("遷移", choice({n: f"{k}: {page.describe(row['transitions'][n])}" for k, n in enumerate(items, 1)}, index,
                             page.choose_transition, "同じ向きの遷移が複数あります。設定するものを選びます"))
        same = [i for i, t in enumerate(row["transitions"]) if t["from"] == item["from"]]
        place = same.index(index)
        up, down = (button(text, lambda n=place+step: page.move_transition(index, same[n])) for text, step in (("▲", -1), ("▼", 1)))
        up.setEnabled(place > 0)
        down.setEnabled(place < len(same)-1)
        add("優先順", line(note(f"{place+1} / {len(same)}"), up, down))

        add(heading("変数の条件（すべて満たすと遷移）"))
        kinds = {p["id"]: p["type"] for p in group["parameters"]}
        names = {p["id"]: title(p["id"], p) for p in group["parameters"]}
        for i, condition in enumerate(item.get("conditions", [])):
            fields = [choice(names, condition["parameter"], lambda v, n=i: replace(n, v), "判定する変数を選びます")]
            if kinds[condition["parameter"]] == "Bool":
                fields.append(choice({True: "オン", False: "オフ"}, condition["value"], lambda v, n=i: change(n, value=v), "満たすときの値を選びます"))
            elif kinds[condition["parameter"]] == "Number":
                fields.append(choice(COMPARE, condition["compare"], lambda v, n=i: change(n, compare=v), "比べ方を選びます"))
                fields.append(number(condition["value"], -1e9, 1e9, lambda v, n=i: change(n, value=v), "比べる数値です", 3))
            add(line(*fields, button("×", lambda n=i: replace(n, None))))
        if not item.get("conditions"):
            add(note("条件なし：タイミングが来ると自動で遷移します"))
        if names:
            add(button("判定する変数を追加", lambda: put(True, conditions=[*conditions(), page.condition(next(iter(names)))])))
        else:
            add(note("判定に使う変数は、左下の一覧で追加します"))

        add(heading("遷移のタイミングとブレンド"))
        markers = {name: name for name in page.markers(item["from"])}

        def set_when(value):
            if value == "Marker" and not markers:
                page.fail("元のステートのアニメーションに、アニメーションイベントがありません。アニメ集中（F3）で追加してください")
                self.rebuild()
                return
            put(True, when=value, **(dict(marker=next(iter(markers))) if value == "Marker" else {}))

        add("タイミング", choice(WHEN, item["when"], set_when, "遷移するタイミングを選びます\nこの時点から、条件を満たすと遷移します"))
        if item["when"] == "Marker":
            add("イベント", choice(markers, item["marker"], lambda v: put(marker=v), "このアニメーションイベントのフレームから、移れるようになります"))
            add("ずらし", self.frames(item.get("offset", 0), -FRAMES, lambda v: put(offset=v), "イベントから前後にずらすフレーム数です", False))
        silent = page.states()[item["to"]]["animation"] is None
        add("ブレンド", self.frames(item["blend"], 0 if silent else -FRAMES, lambda v: put(blend=v),
                                "姿勢をなめらかにつなぐ長さです。0 で、すぐに切り替えます\n負の値では、先の動きの始まりを遅らせ、その間につなぎます"))
        add(button("遷移を削除", page.remove))

    @staticmethod
    def frames(value, low, action, tip, late=True):
        """フレーム数の欄。秒数を添える。"""
        label = note("")

        def show(new):
            label.setText(seconds(new) if late else f"{new/60:+.2f} 秒")

        def commit(new):
            show(new)
            action(new)

        show(value)
        box = number(value, low, FRAMES, commit, tip, suffix=" f")
        return line(box, label)
