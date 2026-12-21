"""選択要素の基本姿勢入力と、ツリーからの操作要求。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,
    QLabel, QVBoxLayout, QHBoxLayout, QLineEdit, QSizePolicy, QTreeWidget, QTreeWidgetItem, QWidget,
)


from ..core.colors import NOTATION, canonical, valid
from ..core.field_locks import TITLES, locked, request
from ..core.motion import base
from ..core.scene import snap
from .panels import LockButton, section


def snap_transform(name, value):
    if name == "rotation":
        return float(snap(value))
    if name in ("position", "size"):
        return {axis: float(snap(number)) for axis, number in value.items()}
    return value


class CompactNumber(QDoubleSpinBox):
    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):
        # 設定欄をスクロールしただけで値が変わらないようにする
        event.ignore()

    def validate(self, text, position):
        # 負の値を使えない項目では、符号を打てないようにする
        if self.minimum() >= 0 and "-" in text:
            return QValidator.State.Invalid, text, position
        return super().validate(text, position)

    def textFromValue(self, value):
        text = super().textFromValue(value)
        point = self.locale().decimalPoint()
        if point in text:
            text = text.rstrip("0").removesuffix(point)
            if self.property("ratio") and point not in text:
                text += point+"0"
        return text


class StillChoice(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class Tree(QTreeWidget):
    dropped = Signal(str, object, int)

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def populate(self, doc, ids, selected):
        self.blockSignals(True)
        self.clear()
        nodes = {}
        for k in (doc.nodes if ids is None else ids):
            prefix = "◇ " if not doc.nodes[k]["image"] else ""
            item = QTreeWidgetItem([prefix + k + ("" if doc.particle else f"   {doc.nodes[k]['priority']:+d}") + ("  [固定]" if k in doc.locks.get("elements", ()) else "")])
            item.setData(0, Qt.ItemDataRole.UserRole, k)
            nodes[k] = item
        for k, node in nodes.items():
            parent = doc.nodes[k].get("parentId")
            if parent and ids is None:
                nodes[parent].addChild(node)
            else:
                self.addTopLevelItem(node)
        self.expandAll()
        self.setCurrentItem(nodes.get(selected))
        self.setDragEnabled(ids is None)
        self.blockSignals(False)

    def filter_ids(self, query):
        query = query.strip().casefold()
        pending = [self.invisibleRootItem()]
        for node in pending:
            pending.extend(node.child(i) for i in range(node.childCount()))
        for node in reversed(pending[1:]):
            match = query in node.data(0, Qt.ItemDataRole.UserRole).casefold()
            node.setHidden(not match and all(node.child(i).isHidden() for i in range(node.childCount())))
            if query:
                node.setExpanded(True)

    def dropEvent(self, event):
        event.ignore()
        node = self.currentItem()
        dest = self.itemAt(event.position().toPoint())
        if not node or node == dest:
            return
        role = Qt.ItemDataRole.UserRole
        key = node.data(0, role)
        indicator = self.dropIndicatorPosition()
        options = QAbstractItemView.DropIndicatorPosition
        if not dest or indicator == options.OnItem:
            self.dropped.emit(key, dest.data(0, role) if dest else None, -1)
        elif node.parent() == dest.parent():
            parent = node.parent() or self.invisibleRootItem()
            slot = parent.indexOfChild(dest) + int(indicator == options.BelowItem)
            self.dropped.emit(key, None, slot-int(parent.indexOfChild(node) < slot))


class Inspector(QWidget):
    change = Signal(dict)
    lock = Signal(dict)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.fields = {}
        self.locks = {}
        self.composite_rows = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.identity = QLabel(wordWrap=True)
        outer.addWidget(self.identity)
        layout = QFormLayout()
        section(outer, "画像・トランスフォーム").addLayout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        self.image = StillChoice()
        png = QLabel("PNG")
        png.setContentsMargins(24, 0, 0, 0)         # 鍵のある行と、名称の左端を揃える
        layout.addRow(png, self.image)
        self.image.activated.connect(self.assign_image)
        self.integer_snap = QCheckBox("整数にスナップ", checked=True)
        self.integer_snap.setToolTip("位置・サイズ・角度の編集値を最も近い整数に丸めます")
        for name, title in (("position", "位置"), ("size", "サイズ"), ("anchor", "アンカー"),
                            ("pivot", "ピボット"), ("rotation", "角度"), ("scale", "倍率"),
                            ("priority", "優先度")):
            if name == "priority":
                layout = QFormLayout()
                section(outer, "表示").addLayout(layout)
            line = QHBoxLayout()
            line.setSpacing(2)
            axes = {"position": "xy", "size": ("width", "height"), "anchor": "xy", "pivot": "xy"}
            for axis in axes.get(name, (None,)):
                if axis:
                    line.addWidget(QLabel(axis[0].upper()))
                spin = CompactNumber()
                spin.setProperty("ratio", name == "scale")
                if name == "rotation":
                    spin.setSuffix("°")
                spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
                spin.setDecimals(0 if name == "priority" else 6 if name in ("anchor", "pivot", "scale") else 4)
                spin.setRange(0 if name in ("anchor", "scale", "size") else -1e10,
                              1 if name == "anchor" else 1e10)
                spin.setMinimumSize(44, 24)
                spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                spin.setToolTip(title + " " + (axis or ""))
                spin.editingFinished.connect(self.commit)
                self.fields[name, axis] = spin
                line.addWidget(spin)
            if name == "scale":
                line.addWidget(self.integer_snap)
            layout.addRow(self.locked_title(name, title) if name in TITLES else title, line)
            if name in ("position", "anchor", "priority"):
                self.composite_rows.append((layout, line))
        self.color = QLineEdit()
        self.color.editingFinished.connect(self.commit)
        color = QLabel("乗算色")
        color.setContentsMargins(24, 0, 0, 0)
        layout.addRow(color, self.color)
        toggles = QHBoxLayout()
        self.checks = {}
        for name, title in (("visible", "表示"), ("flipX", "左右"), ("flipY", "上下")):
            check = QCheckBox(title)
            toggles.addWidget(check)
            check.clicked.connect(self.commit)
            self.checks[name] = check
        layout.addRow(toggles)
        self.key = None

    def locked_title(self, name, title):
        """名称の左に鍵を置く。"""
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.locks[name] = button = LockButton(title)
        button.clicked.connect(self.change_locks)
        row.addWidget(button)
        row.addWidget(QLabel(title))
        row.addStretch()
        return box

    def change_locks(self):
        self.lock.emit(request(self.key, [name for name, button in self.locks.items() if button.isChecked()]))

    def show_element(self, doc, key):
        self.key = key
        self.setVisible(bool(key))
        if not key:
            return
        e = doc.nodes[key]
        # 位置・重なり・表示を持たないパーツでは、入力欄そのものを隠す。
        for layout, line in self.composite_rows:
            layout.setRowVisible(line, not doc.particle)
        self.checks["visible"].setVisible(not doc.particle)
        self.identity.setText(f"ID  {key}" if doc.particle else f"ID  {key}   /   親  {e['parentId'] or 'Screen'}")
        for name, button in self.locks.items():
            button.setChecked(name in locked(doc, key))
        self.enable_fields(not doc.readonly and key not in doc.locks.get("elements", ()))
        self.image.clear()
        if not doc.particle:
            self.image.addItem("画像なし", None)
        for name in sorted(doc.images):
            self.image.addItem(name, name)
        self.image.setCurrentText(e["image"] or "画像なし")
        for (name, axis), field in self.fields.items():
            value = dict(x=.5, y=.5) if name == "anchor" and doc.particle else base(e, name)
            field.setValue(value[axis] if axis else value)
        for name, check in self.checks.items():
            check.setChecked(base(e, name))
        self.color.setText(e["color"])
        self.initial = self.values()

    def enable_fields(self, enabled):
        for field in (self.image, self.color, *self.fields.values(), *self.checks.values()):
            field.setEnabled(enabled)
        for name, button in self.locks.items():
            button.setEnabled(enabled)
            if button.isChecked():
                for (field, _), widget in self.fields.items():
                    if field == name:
                        widget.setEnabled(False)

    def assign_image(self, index):
        self.change.emit(dict(type="SetElementImage", elementId=self.key,
                              image=self.image.itemData(index)))

    def values(self):
        result = {name: check.isChecked() for name, check in self.checks.items()}
        for (name, axis), spin in self.fields.items():
            if axis:
                result.setdefault(name, {})[axis] = spin.value()
            else:
                result[name] = int(spin.value()) if name == "priority" else spin.value()
        color = self.color.text()
        result["color"] = canonical(color) if valid(color) else color
        return result

    def commit(self):
        if not self.key:
            return
        values = self.values()
        if not valid(values["color"]):
            self.error.emit("乗算"+NOTATION)
            return
        patch = {k: v for k, v in values.items() if v != self.initial[k]}
        if self.integer_snap.isChecked():
            for name in ("position", "size", "rotation"):
                if name not in patch:
                    continue
                rounded = snap_transform(name, patch[name])
                if isinstance(rounded, dict):
                    for axis in rounded:
                        if patch[name][axis] == self.initial[name][axis]:
                            rounded[axis] = self.initial[name][axis]
                        self.fields[name, axis].setValue(rounded[axis])
                else:
                    self.fields[name, None].setValue(rounded)
                if rounded == self.initial[name]:
                    del patch[name]
                else:
                    patch[name] = rounded
        if patch:
            self.change.emit(dict(type="SetElement", elementId=self.key, values=patch))
