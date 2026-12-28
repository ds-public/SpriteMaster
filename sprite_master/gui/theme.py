"""明るい配色と暗い配色。画面の色はすべてここに置き、使う側は用途の名前で指定する。

絵の一部として扱う色（市松模様、選択範囲の枠、使えない色の印など）は、配色で変えないため対象にしない。
"""

from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

KEY = "theme"
LIGHT, DARK = "light", "dark"
SCHEMES = {LIGHT: Qt.ColorScheme.Light, DARK: Qt.ColorScheme.Dark}

# 用途: (暗い配色, 明るい配色)
COLORS = dict(
    # 部品
    window=("#141922", "#E9EDF2"), panel=("#1E2733", "#F6F8FA"), field=("#101722", "#FFFFFF"),
    text=("#E4EAF2", "#1E2733"), label=("#D4DEEB", "#2A3542"), disabled=("#A4B2C5", "#66727F"),
    button=("#283548", "#DDE4EC"), button_text=("#EEF5FA", "#1B2430"), button_edge=("#425268", "#A9B6C5"),
    button_off=("#8997A9", "#7A8694"), hover=("#355263", "#BFDCE0"), hover_text=("#FFFFFF", "#10201F"),
    selected=("#176A66", "#1B7F78"), checked=("#145B59", "#BFE6E0"), checked_edge=("#56CBBC", "#0E8377"),
    accent=("#48D9BE", "#0A7F74"), title=("#66DFCC", "#0B6E66"),
    splitter=("#3B485B", "#BCC7D3"), track=("#101722", "#DCE3EA"), handle=("#52657D", "#9AA9BA"),
    check_edge=("#F2F7FC", "#5D6B7A"), dialog=("#192431", "#F1F4F7"),
    warning=("#FFB454", "#A85400"), error=("#FF9C8A", "#B3261E"), hint=("#8FD8FF", "#005F96"),
    refusal=("#FF6464", "#C00000"),
    tip=("#283548", "#FFFFFF"), tip_text=("#F2F7FC", "#1B2430"), tooltip_text=("#FFCE65", "#6B4A00"),
    icon_off=("#7F93A8", "#6B7A8A"), swatch_edge=("#9FB0C4", "#5D6B7A"), empty=("#101722", "#DCE3EA"),
    red=("#FF0000", "#C00000"), green=("#00FF00", "#007A00"), blue=("#0000FF", "#0000D0"),
    atlas=("#303746", "#C3CBD5"),
    # ピクセル編集とプレビュー。目印は、画像や背景の上に重なるため、中間の明るさにする
    canvas=("#13181F", "#D6DCE4"), message=("#A8B6C5", "#3D4A58"), notice=("#FFD166", "#7A4B00"),
    image_edge=("#8596AA", "#5D6B7A"), screen_edge=("#FFFFFF", "#2A3542"),
    grid=("#23414B", "#AEBECB"), axis=("#5298A8", "#3F8496"), safe=("#FFD073", "#A86400"),
    bone=("#85BAC7", "#2F7182"), anchor=("#FFC061", "#B85F00"), pivot=("#5FFFE0", "#007A70"),
    # タイムラインと再生
    cells=("#161E29", "#FFFFFF"), cell=("#1D2834", "#FAFBFD"), cell_five=("#273442", "#E6ECF2"),
    cell_past=("#121820", "#D3D9E0"), cell_head=("#305675", "#9CC9EC"), cell_line=("#344555", "#C3CDD8"),
    header=("#24303D", "#E1E7EE"), header_text=("#DDEEFF", "#243140"),
    event=("#FFC561", "#8A6500"), key=("#68E6CF", "#0A7F74"),
    key_active=("#FFA030", "#D45500"), key_selected=("#FFA030", "#FFD28A"),
    bar=("#2B8F84", "#4DB8AB"), bar_off=("#34424F", "#C5CED8"), row_off=("#66758A", "#7A8694"),
    playhead=("#FFFFFF", "#1B2430"),
    # ステート編集の図。終わりまで再生するものと自動の遷移は青、ループと指示を待つ遷移は緑、
    # アニメーションがオンにする変数で移る遷移は紫、再生しないものは灰
    once=("#5FA2FF", "#1F62C4"), once_fill=("#1D3A66", "#CFE0F8"),
    loop=("#5FCF6E", "#1C7A30"), loop_fill=("#1C4A2B", "#CBEBD1"),
    signal=("#C794FF", "#7B35C2"),
    still=("#8C99A9", "#62707E"), still_fill=("#20262F", "#E2E6EB"),
    first=("#6E2A1C", "#8A3826"), first_text=("#FFFFFF", "#FFFFFF"),
)

IMAGES = "up", "down", "close"           # 部品に出す絵。{名前}_{配色}.png を使う

STYLE = Template("""
QWidget { font-size:13px; color:$text; background:$window; selection-background-color:$selected; selection-color:white; }
QSplitter::handle, QWidget#grip { background:$splitter; }
QWidget#grip:hover { background:$accent; }
QScrollBar { background:$track; }
QScrollBar:vertical { width:12px; }
QScrollBar:horizontal { height:12px; }
QScrollBar::handle { background:$handle; border-radius:4px; min-height:18px; min-width:18px; }
QScrollBar::handle:hover { background:$accent; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QListWidget, QTableView, QPlainTextEdit, QSpinBox { background:$field; }
QListWidget::item { padding:3px; }
QListWidget::item:selected { background:$selected; color:white; }
QWidget:disabled { color:$disabled; }
QHeaderView::section { background:$button; padding:3px; }
QMainWindow, QMenuBar, QMenu, QStatusBar { background:$window; color:$text; }
QWidget#panel, QWidget#properties { background:$panel; border-radius:6px; }
QLabel { color:$label; padding:2px; }
QWidget#spot { border:2px solid $key_active; }
QLabel#title { color:$title; font-weight:600; }
QPushButton, QLineEdit, QTabBar::tab { background:$button; color:$button_text;
    border:1px solid $button_edge; border-radius:4px; padding:4px 6px; }
QPushButton:hover, QMenu::item:selected, QMenuBar::item:selected { background:$hover; }
QPushButton:disabled { color:$button_off; }
QPushButton#save, QTabBar::tab:selected { background:$checked; border-color:$checked_edge; }
QTreeWidget, QComboBox, QDoubleSpinBox, QScrollArea { background:$field; color:$text; border:0; padding:4px; }
QComboBox::drop-down, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { border:0; background:transparent; }
QComboBox::down-arrow, QDoubleSpinBox::down-arrow { image:url("$down"); width:12px; height:12px; }
QDoubleSpinBox::up-arrow { image:url("$up"); width:12px; height:12px; }
QTabBar::close-button { image:url("$close"); }
QTreeWidget::item { padding:2px; }
QTreeWidget::item:selected { background:$selected; color:white; }
QCheckBox { color:$text; }
QCheckBox::indicator, QTreeWidget::indicator, QListWidget::indicator {
    width:13px; height:13px; border:1px solid $check_edge; border-radius:2px; background:$field; }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color:$accent; }
QCheckBox::indicator:checked, QTreeWidget::indicator:checked, QListWidget::indicator:checked { background:$selected; image:url("$check"); }
QTreeWidget::indicator:indeterminate { background:$accent; }
QCheckBox::indicator:disabled { border-color:$button_off; }
QMenuBar::item:selected, QMenu::item:selected { color:$hover_text; }
QMenu::item:disabled { color:$button_off; background:transparent; }
QPushButton#section { text-align:left; color:$accent; }
QPushButton:checked { background:$checked; border-color:$accent; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus { border:1px solid $accent; }
QPushButton#lock { background:transparent; border:0; padding:0; }
QPushButton#lock:hover, QPushButton#lock:focus { background:$button; }
QLabel#warning, QLabel#problem { color:$warning; }
QLabel#problem[hint="true"] { color:$hint; }
QLabel#refusal { color:$refusal; }
QLabel#channelR { color:$red; }
QLabel#channelG { color:$green; }
QLabel#channelB { color:$blue; }
QLabel#tip { background:$tip; color:$tip_text; border:1px solid $accent; padding:5px 8px; }
QToolTip { background:$tip; color:$tooltip_text; }
QDialog#palettes { background:$dialog; }
QComboBox#motions { color:$accent; }
QComboBox#motions[active="true"] { color:$warning; }
QTableView#timeline { gridline-color:$cell_line; background:$cells; color:$text; selection-color:$key_selected; }
QTableView#timeline QHeaderView::section { background:$header; color:$header_text; padding:3px; }
""")

current = DARK


def code(name):
    """用途の名前から、今の配色の色を #RRGGBB で返す。"""
    return COLORS[name][current == LIGHT]


def color(name):
    return QColor(code(name))


def style():
    """主画面と、主画面を持たないダイアログに設定するスタイル。"""
    folder = Path(__file__).parent
    images = {name: (folder/f"{name}_{current}.png").as_posix() for name in IMAGES}
    return STYLE.substitute({name: code(name) for name in COLORS}, check=(folder/"check.png").as_posix(), **images)


def apply(name):
    """以後に描く色を切り替える。選んだことがなければ暗い配色にする。

    窓の枠や、スタイルを指定していない部品は Qt の配色に従うため、そちらも揃える。
    """
    global current
    current = name if name in SCHEMES else DARK
    QApplication.styleHints().setColorScheme(SCHEMES[current])
