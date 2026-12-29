"""ボタンやチェックボックスの説明を、マウスを重ねた瞬間に示す。

Qt 標準のツールチップは表示が遅れ、消えるまでの間に下の部品への操作も受け止める。
そのため、マウスを妨げない専用の表示を使う。説明文はすべてこのファイルに置く。
"""

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QWidget

KEY = "tips/enabled"
SHOW_MS = 12000
MAX_WIDTH = 560         # これより長い行は折り返す
MORE = "⋯"
MEMO_LINES = 15         # 説明のうち、TIPS に示す行数
ROLE = Qt.ItemDataRole.ToolTipRole
HIDING = {QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel}

NO_CHANGE = "未保存の変更がありません"
NO_MOTION = "アニメーションを選ぶと使えます"
POSE_ONLY = "基本姿勢に切り替えると使えます。読み取り専用のデータでは使えません"

FOLD = "下の段を再生バーだけに畳み、ピクセル編集とプレビューを高くします\nもう一度押すと、元の高さに戻します"

# 値は説明文、または（説明文、押せないときの理由）
COMMON = {
    "OK": "この画面を閉じます",
    "決定": ("この内容で決定します", "入力した内容を確認してください"),
    "Open": ("選んだ項目を開きます", "開く項目を選んでください"),
    "Cancel": "何も変えずに閉じます（Esc）",
    "Close": "この画面を閉じます（Esc）",
}
TOP = {
    "新規": "複合スプライトかパーティクルを新しく作ります（Ctrl+N）",
    "開く": "プロジェクトフォルダ内の制作データを開きます（Ctrl+O）",
    "保存": ("開いている制作データを保存します（Ctrl+S）", NO_CHANGE),
    "元に戻す": ("直前の操作を取り消します（Ctrl+Z）", "取り消せる操作がありません"),
    "やり直し": ("取り消した操作をもう一度行います（Ctrl+Y）", "やり直せる操作がありません"),
    "操作キャンセル": ("貼り付けや移動など、確定前の操作をやめます（Esc）\n確定した操作は「元に戻す」で取り消します", "制作データを開くと使えます"),
    "TIPS": "この説明の表示を切り替えます",
    "F2  ピクセル編集": "ピクセル編集とプレビューを並べます（F2）",
    "F3  アニメ集中": "プレビューとタイムラインを広く表示します（F3）",
    "F4  ステート編集": ("アニメーションの切り替え方を、図で編集して試します（F4）", "複合スプライトを開くと使えます"),
}
LEFT = {
    "要素操作 …": ("追加、複製、改名、削除などの操作を選びます", POSE_ONLY),
    "挙動・エミッター操作 …": ("挙動とエミッターの追加、複製、削除などを選びます", "編集できるパーティクルを開くと使えます"),
    "編集画像を固定": ("別の要素を選んでも、編集する画像を変えません", "編集する画像がありません"),
    "新規 PNG": "空の画像を新しく作ります",
    "要素へ割当": "選んだ画像を、左の一覧で選択中のものに割り当てます",
    "＋ 作成": "新しいアニメーションを作ります",
}
LOCKED_DATA = "読み取り専用のデータでは使えません"
STATES = {
    "＋ レイヤー": ("体と腕のように、別々に動かす部分を分けます\n同じ項目を動かすときは、番号の大きいレイヤーを優先します", "グループを作ると使えます。レイヤーは 16 個までです"),
    "▶ 再生": ("最初のステートから、条件に従って動かします", "ステートを追加すると使えます"),
    "■ 停止": ("再生をやめ、始めの姿に戻します", "再生中に使えます"),
    "▶ 前後を再生": ("選んだ遷移の 30 フレーム前から、つなぎ終えて 30 フレーム後までを繰り返します\n条件は満たしたものとします", "遷移に使うアニメーションイベントのあるステートを選ぶと使えます"),
    "遅らせてつなぐ": ("先の動きの始まりを遅らせ、その間に姿勢をつなぎます（ブレンドが負の値になります）", "ブレンドを 1 以上にすると使えます。「なし」へ移る遷移では使えません"),
    "整列": ("最初のステートから、遷移をたどる順に並べ直します", "ステートを追加すると使えます"),
    "全体を表示": "すべてのステートが見える大きさにします",
    "変数を追加": ("移る条件に使う値を追加します", "グループを作ると使えます"),
    "グループを作成…": ("ステート、遷移、変数の 1 組を新しく作ります", "編集できる複合スプライトを開くと使えます"),
    "グループを複製…": ("このグループの写しを作ります", LOCKED_DATA),
    "グループを削除": ("このグループを、ステートと遷移ごと削除します", LOCKED_DATA),
    "ID と説明…": ("ID、名前、説明を変えます。ID を変えると、使っている場所も合わせて変わります", LOCKED_DATA),
    "レイヤーを追加": ("ステートを置く図を追加します", LOCKED_DATA),
    "レイヤーを削除": ("表示中のレイヤーを、ステートと遷移ごと削除します", LOCKED_DATA),
    "ループ": ("終わりまで再生したら、始めから繰り返します", "「アニメ」を選ぶと使えます"),
    "最初のステートにする": ("このレイヤーを、このステートから始めます", "このステートから始まります"),
    "ここから再生": ("このステートから動かします", LOCKED_DATA),
    "アニメーションを編集": ("アニメ集中（F3）で、このアニメーションを開きます。F4 で図に戻ります", "「アニメ」を選ぶと使えます"),
    "ステートを削除": ("このステートと、付いている遷移を削除します（Del）", LOCKED_DATA),
    "遷移を削除": ("この遷移を削除します（Del）", LOCKED_DATA),
    "オンにする変数を追加": "アニメーションイベントを通るときに、変数をオンにする操作を追加します",
    "判定する変数を追加": "判定する変数を追加します。すべての条件を満たすと遷移します",
    "×": "この行を削除します",
    "▲": ("先に調べるようにします", "これより前に調べる遷移はありません"),
    "▼": ("後に調べるようにします", "これより後に調べる遷移はありません"),
    "オンにする": "変数をオンにします。遷移で使うと、オフに戻ります",
    "押す間": "押している間だけオンにします",
}
# ボタンには絵だけを出すため、名前から書く
DRAWING = [
    "ペン（B）\n描画色で描きます",
    "消しゴム（E）\n透明にします",
    "スポイト（I）\nクリックした場所の色を描画色にします\nほかの道具でも、範囲を選んでいなければ右クリックで色を拾えます",
    "塗りつぶし（G）\nつながった同じ色の範囲を塗ります",
    "直線（L）\n直線を引きます\nShift を押すと、水平・垂直・斜め 45 度に揃います",
    "矩形（U）\n四角形を描きます\nShift で正方形、Alt で中心から描きます",
    "楕円（O）\n楕円を描きます\nShift で正円、Alt で中心から描きます",
    "矩形選択（M）\n範囲を選びます\n選んだ範囲はドラッグや矢印キーで動かせます\n右クリックで選択を解除します",
    "グラデーション（D）\n始点色から終点色へ変わる四角形を描きます",
]
PIXEL = {
    "塗り": "枠線だけでなく、内側も塗ります",
    "ブレンド": "オン: 半透明の色を下の色に重ねます\nオフ: 不透明度も含めて、色を置き換えます",
    "左右ミラー": "左右対称の位置にも同時に描きます",
    "上下ミラー": "上下対称の位置にも同時に描きます",
    "始点色": "グラデーションの始点色（現在の描画色）を選びます",
    "描画色を終点に": "今の描画色を終点色にします\n終点の色を先に記録してから、始点色を選んでください",
    "コピー": "選んだ範囲をコピーします（Ctrl+C）",
    "貼付": "コピーした画像を貼り付けます（Ctrl+V）\nEnter で確定、Esc で取り消します",
    "左右": "選んだ範囲を左右反転します。範囲がなければ画像全体が対象です",
    "上下": "選んだ範囲を上下反転します。範囲がなければ画像全体が対象です",
    "左90°": "選んだ範囲を左へ 90 度回します。範囲がなければ画像全体が対象です",
    "右90°": "選んだ範囲を右へ 90 度回します。範囲がなければ画像全体が対象です",
    "等倍": "画像を 100% で表示します",
    "全体": "画像全体が収まる倍率にします",
}
PREVIEW = {
    "移動": "ドラッグで、選択中の要素を動かします",
    "回転": "ドラッグで、選択中の要素を回します",
    "拡縮": "ドラッグで、選択中の要素の大きさを変えます",
    "表示設定": "補間、合成、背景、目印など、プレビューの見え方を変えます",
    "等倍": "プレビューを 100% に戻します",
    "全体": "すべての要素が収まるように表示します\nプレビューがはみ出しているときは、右ダブルクリックでも同じです",
    "選択": "選択中の要素が収まるように表示します",
    "中央": "倍率を変えずに、画面の中央へ戻します\nSpace を押しながらドラッグすると、表示を動かせます",
    "PixelSnap": "表示する位置を整数のピクセルに揃え、にじみやずれを防ぎます",
    "ガイド全体": "ボーン、アンカー、ピボットなどの目印をまとめて切り替えます",
    "透明部分も選択": "画像の透明な部分をクリックしても、要素を選べるようにします",
    "ボーン": "親子をつなぐ線を表示します",
    "アンカー": "親の上にある基準点を表示します",
    "ピボット": "回転と拡縮の中心を表示します",
    "ブレンド色": "全体に重ねる色を選びます。強さは「ブレンド係数」で決めます\nプレビューだけに効き、保存しません",
}
RIGHT = {
    "共通パレット編集": "プロジェクトで共有するパレットを編集します",
    "表示": "要素を表示します。オフにすると、子の要素も隠れます",
    "左右": "要素を左右反転します。子の要素も反転します",
    "上下": "要素を上下反転します。子の要素も反転します",
    "整数にスナップ": "位置・サイズ・角度の編集値を、最も近い整数に丸めます",
    "グループ透過": ("全体を 1 枚に合成してから、不透明度をかけます\nオフでは要素ごとにかけるため、重なりが透けて見えます", POSE_ONLY),
}
BEHAVIOR = {
    "ループ": "1 周期が終わったら、最初から繰り返します",
    "最後まで": "1 周期の最後まで発生を続けます",
    "固定値": "最小と最大を同じ値に揃えます",
    "＋ 追加": "表に行を加えます",
    "－ 削除": "選んだ行を消します",
    "開始位置をばらす": ("粒子ごとに、アニメーションの開始位置を変えます", "再生を「ループ」にすると使えます"),
}
TIMELINE = {
    "＋ アニメーション作成": ("新しいアニメーションを作ります", "制作データを開くと使えます"),
    "▶": ("再生・停止を切り替えます", "再生する長さのあるアニメーションを選ぶと使えます"),
    "ループ": ("終わりまで再生したら、最初に戻って繰り返します", NO_MOTION),
    "自動キー": ("要素を動かすと、今のフレームにキーを自動で登録します", NO_MOTION),
    "残像": ("前後のフレームの姿を薄く重ねて表示します", NO_MOTION),
    "絵だけ再生": ("再生中は、プレビューにスプライトの絵だけを表示します\nグリッド、親子の線、選択の枠などを隠し、背景を黒にします。止めると元に戻ります", NO_MOTION),
    "＋キー追加": ("今のフレームの値を、キーとして登録します。項目は次の画面で選びます", NO_MOTION),
    "イベント": ("今のフレームにアニメーションイベントを加えます。ゲーム側へ通知し、ステートの切り替えにも使えます", NO_MOTION),
    "ログ": ("再生中に通知したイベントの記録を開きます", NO_MOTION),
    "キーを追加": ("上の欄の値で、今のフレームにキーを加えます", "今のフレームにはキーがあります。値を変えると、すぐに反映します"),
    "キーを削除": ("選んだキーを消します", "キーのあるマスを選ぶと使えます"),
}
PLAYBACK = {
    "▶ 再生": "再生・一時停止を切り替えます",
    "■ 停止": "先頭に戻して止めます",
    "最初から": "先頭から再生します。毎回変更の場合は、乱数の値も変わります",
    "◀": "1/60 秒戻します",
    "▶": "1/60 秒進めます",
    "ループ": "確認用の一時的な切り替えです。保存する値は、挙動の設定で変えます",
    "この値で固定": ("今の散り方を保存し、常に同じ動きにします", "すでにこの値で固定しているか、編集できないデータです"),
    "毎回変更に戻す": ("再生するたびに散り方が変わる設定に戻します", "すでに毎回変更か、編集できないデータです"),
    "別の値で再生": "保存する値を変えずに、別の散り方を試します",
    "原点を中央へ": ("移動した発生原点を、画面の中央に戻します", "発生原点は動かしていません"),
}
LOCK = {
    "強制解除": "AI の作業を待たずに、画面の操作を取り戻します。押すと確認します",
    "解除する": "操作を取り戻します。AI は書き込めなくなります",
    "やめる": "解除せずに、AI の作業を待ちます",
}
PALETTE = {
    "新規": "すべての色が未使用のパレットを作ります",
    "複製": "選んだパレットを、別の ID で複製します",
    "改名": "選んだパレットの ID、パレット名、パレット説明を変えます。ID を変えると、使っている側の参照も直して保存します",
    "削除": "選んだパレットを消します。使用中のものは消せません",
    "読み込み": "パレットの JSON を取り込みます",
    "書き出し": "選んだパレットを JSON に書き出します",
    "使用色を抽出": "編集中の画像で使っている色から、パレットを作ります",
    "プロジェクトの保存": ("共通パレットとプロジェクト設定を保存します（Ctrl+S）", NO_CHANGE),
    "色を削除": ("選んだ色を #00000000（未使用）に戻し、名前も消します（Del）", "変えられる色を選んでください"),
    "元に戻す": ("パレットの直前の操作を取り消します（Ctrl+Z）", "取り消す操作がありません"),
    "やり直し": ("取り消したパレットの操作をもう一度行います（Ctrl+Y）", "やり直す操作がありません"),
}
INFO = {
    "決定": ("この内容で決めます", "赤い文字の理由を直してください"),
    "キャンセル": "何も変えずに閉じます",
}
CHANNEL = dict(
    R="赤（Red）の強さです。0～255 で、大きいほど赤が強くなります",
    G="緑（Green）の強さです。0～255 で、大きいほど緑が強くなります",
    B="青（Blue）の強さです。0～255 で、大きいほど青が強くなります",
    A="不透明度（Alpha）です。0 で完全に透明、255 で不透明になります",
    H="色相（Hue）です。色味を 0～359 の角度で表します\n0 が赤、120 が緑、240 が青です",
    S="彩度（Saturation）です。0～255 で、大きいほど鮮やかに、0 で灰色になります",
    V="明度（Value）です。0～255 で、大きいほど明るく、0 で黒になります",
)
OUTPUT = {
    "ループ": "ループ再生したときの姿で書き出します",
    "終端を含める": ("最後のフレームも書き出します", "静止画では使いません"),
    "未使用画像を含める": "どこからも使っていない画像も書き出します",
    "階層を省略": ("分類フォルダを作らず、出力先の直下に並べます", "同じ名前の対象があるため使えません"),
    "プロジェクト設定を開く…": "この画面を閉じて、アトラスの上限などの設定を開きます",
}
CATALOG = {
    "アトラス定義を開く（読み取り専用）…": "書き出したアトラスを開いて確認します。編集はできません",
    "フォルダを指定…": "一覧から選ばずに、制作データのフォルダを直接選びます",
    "グループ透過": RIGHT["グループ透過"][0],
    "決定": ("この内容で作って開きます", "左の赤い文字の理由を直してください"),
    "作成後に最初のパーツを追加": "作成に続けて、最初のパーツを加えます",
    "作成後に最初の要素を追加": "作成に続けて、最初の要素かパーツを加えます",
}
MOTIONS = "編集するアニメーションを選びます。「基本姿勢」は動かさない状態の設定です"
MOTION = "パーツに使うアニメーションを選びます"
OUTPUT_MOTION = "書き出す動きを選びます"
NAME_BUTTON = "押すと、名前と説明を変えられます"
DESCRIBE = {"決定": ("名前と説明を変えます。「保存」でファイルに反映します", "名前を正しく入力してください")}
CANVAS = "プレビューの画面の解像度を選びます。要素の配置データは変わりません\nプロジェクト全体で共有し、「プロジェクトを保存」で保存します"
SETTINGS = {
    "決定": ("この内容を反映します。「プロジェクトを保存」で保存します", "下に示した問題を直してください"),
    "AI の描画で PixelSnap を使う": "AI がコマンドで描くとき、位置を整数のピクセルに揃えます",
}
KEYS = {"全選択": "すべての項目にキーを追加します", "全解除": "すべてのチェックを外します"}
START = {
    MORE: "このプロジェクトのメニューを開きます。右クリックでも開けます",
    "設定する": ("名前と説明を保存します", "名前を正しく入力してください"),
    "新規にプロジェクトを作成する": "フォルダを作る場所を選び、プロジェクトの名前を決めます",
    "リストに無い既存のプロジェクトフォルダを選ぶ": "プロジェクトフォルダの中の *.sm.json を選びます。開いたものは、次からリストに出ます",
    "最後に開いたプロジェクトを自動で開く": "次の起動から、この画面を出さずに開きます\nこの画面は「ファイル」の「プロジェクトを開く」でも出せます",
    "プロジェクト作成": ("フォルダを作って開きます。プロジェクトのファイルは、最初に保存したときに作ります", "名前を正しく入力してください"),
}
HELP = {"ライセンス全文": "MIT ライセンスの全文を表示します"}


class Tips(QObject):
    """1 つの画面の説明表示。画面と一緒に破棄されるよう、画面の子として持つ。"""

    enabled = True

    def __init__(self, root):
        super().__init__(root)
        self.target = None
        self.label = QLabel(root, Qt.WindowType.ToolTip | Qt.WindowType.WindowTransparentForInput
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setObjectName("tip")
        self.timer = QTimer(self, singleShot=True, interval=SHOW_MS)
        self.timer.timeout.connect(self.hide)
        QGuiApplication.instance().applicationStateChanged.connect(self.follow_application)

    def follow_application(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self.hide()

    def eventFilter(self, target, event):
        kind = event.type()
        if kind == QEvent.Type.Enter:
            self.show(target)
        elif kind == QEvent.Type.ToolTip:
            return True                      # 遅れて出る標準の表示と重ねない
        elif kind in HIDING and target is self.target:
            self.hide()
        return False

    def show(self, target, text=None, rect=None):
        """target の説明を示す。一覧の行のように部品の一部を指す場合は、text と rect で渡す。"""
        text = message(target) if text is None else text
        rect = rect or target.rect()
        # 他のアプリを使っている間に、ダイアログの説明の窓を出すと、Windows が主画面をダイアログの手前へ
        # 移してしまう。ダイアログが隠れたり、出入りの通知が繰り返されて点滅したりするため、出さない
        if not Tips.enabled or not text or not active():
            self.hide()
            return
        self.target = target
        self.label.setText(text)
        self.label.setWordWrap(False)
        self.label.setMinimumWidth(0)
        self.label.setMaximumWidth(MAX_WIDTH)
        if self.label.sizeHint().width() > MAX_WIDTH:
            self.label.setWordWrap(True)
            self.label.setFixedWidth(MAX_WIDTH)
        self.label.adjustSize()
        area = target.screen().availableGeometry()
        size = self.label.size()
        point = target.mapToGlobal(QPoint(rect.left(), rect.bottom()+4))
        if point.y()+size.height() > area.bottom():
            point = target.mapToGlobal(QPoint(rect.left(), rect.top()-size.height()-3))
        self.label.move(max(area.left(), min(point.x(), area.right()-size.width())), max(area.top(), point.y()))
        self.label.show()
        self.label.raise_()
        self.timer.start()

    def hide(self):
        self.target = None
        self.timer.stop()
        self.label.hide()


def active():
    return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive


def message(widget):
    """説明に、押せないときだけ理由を添える。"""
    text, reason = widget.toolTip(), widget.property("offReason")
    return f"{text}\n今は使えません: {reason}" if text and reason and not widget.isEnabled() else text


def put(widget, entry):
    text, reason = entry if isinstance(entry, tuple) else (entry, "")
    widget.setToolTip(text)
    widget.setProperty("offReason", reason)


def shorten(memo):
    """長い説明は途中までにする。"""
    lines = memo.splitlines()
    return "\n".join(lines[:MEMO_LINES]+["…"]*(len(lines) > MEMO_LINES))


def identity(key, definition):
    """名前で示した一覧の行に添える、ID と説明。"""
    return "\n".join(filter(None, (f"ID: {key}", shorten((definition or {}).get("memo", "")))))


def finder(widget):
    """widget のある画面の Tips。なければ作る。"""
    window = QWidget.window(widget)          # window という名前の属性を持つ部品があるため
    return window.findChild(Tips, options=Qt.FindChildOption.FindDirectChildrenOnly) or Tips(window)


def rows(view):
    """一覧の行の説明（ToolTipRole）を、ほかの部品と同じ TIPS で示す。選択欄には view() を渡す。"""
    port, holder = view.viewport(), []

    def enter(index):
        if not holder:                       # 画面に置かれてから、その画面の Tips を使う
            holder.append(finder(view))
            port.installEventFilter(holder[0])
        holder[0].show(port, index.data(ROLE) or "", view.visualRect(index))

    view.setMouseTracking(True)
    view.entered.connect(enter)
    view.viewportEntered.connect(lambda: holder and holder[0].hide())


def current(combo, text):
    """選択欄そのものの説明。選択中の項目に説明があれば、それを示す。"""
    combo.setToolTip(combo.currentData(ROLE) or text)


def describe(root, table=None, *, combos=()):
    """root の中の部品に、表示中の文字と一致する説明を付ける。何度呼んでもよい。"""
    table = COMMON | (table or {})
    tips = finder(root)
    for widget, entry in combos:
        put(widget, entry)
        widget.installEventFilter(tips)
    for kind in (QAbstractButton, QComboBox, QLineEdit):
        for widget in root.findChildren(kind):
            if kind is QAbstractButton:
                name = widget.text().replace("&", "")
                if widget.objectName() == "section":
                    put(widget, "この欄を開く・閉じる")
                elif name in table:
                    put(widget, table[name])
            if widget.toolTip():
                widget.installEventFilter(tips)


def explain(w):
    """主画面のすべての部品に説明を付ける。同じ名前でも場所で意味が違うため、領域ごとに分ける。"""
    describe(w, TOP, combos=[(w.sprite_name, w.sprite_name.toolTip()), (w.project_count, "開いているプロジェクトにある、複合スプライトとパーティクルの数です\n形式が正しく、開けるものだけを数えます")])
    left, pixel, preview, right = (w.columns.widget(i) for i in range(4))
    describe(w.states.graph_pane, STATES, combos=[(w.states.source, "どのステートから移るときを試すかを選びます。保存しません")])
    describe(w.states.parameters_box, STATES)
    describe(w.states.box, STATES)
    describe(left, LEFT, combos=[(w.sorted_view, "要素の並べ方を、親子の階層か、描画する順番かで切り替えます")])
    describe(pixel, PIXEL, combos=[
        *((w.tools.buttons.button(i), text) for i, text in enumerate(DRAWING)),
        (w.file_label, w.file_label.toolTip()),        # 省略した名前と共有数。内容は選択のたびに変わる
        (w.brush, "ペンや線の太さを選びます"),
        (w.gradient_axis, "色が変わる向きを選びます。「自動」は、ドラッグした長い方に合わせます"),
        (w.canvas.grid_picker, "ピクセル編集のグリッドの間隔を選びます")])
    describe(preview, PREVIEW, combos=[
        (w.canvas_picker, CANVAS),
        (w.preview_zoom_picker, "プレビューの表示倍率を選びます"),
        (w.method, "拡大・回転したときの補間です\n最近傍はドットをくっきり、バイリニアは滑らかに表示します"),
        (w.mode, "合成方式を一時的に切り替えます。「保存値」は制作データの設定に従います"),
        (w.bg, "プレビューの背景を選びます。書き出しには影響しません"),
        (w.preview.grid_picker, "プレビューのグリッドの間隔を選びます")])
    describe(right, RIGHT, combos=[
        (w.binding, "使うパレットを選びます。下の色見本が、そのパレットの色に変わります\nパレットにない色の扱いは、メニュー「パレット」の「関連付け」で変えられます"),
        (w.used, "編集中の画像で使っている色から選びます"),
        (w.inspector.image, "選択中の要素に表示する画像を選びます"),
        (w.saved_mode, ("制作データに保存する合成方式を選びます", POSE_ONLY))])
    settings = w.behavior_settings
    describe(settings, BEHAVIOR, combos=[
        (settings.part, "このエミッターが出すパーツを選びます"),
        (settings.motion, MOTION),
        (settings.motion_mode, ("粒子の寿命の間に、アニメーションをどう再生するかを選びます", "先に「動き」を選んでください")),
        *((settings.findChild(QComboBox, name), text) for name, text in {
            "simulationSpace": "発生原点を動かしたとき、出た粒子も一緒に動かすかどうかを選びます",
            "random.mode": "散り方を毎回変えるか、いつも同じにするかを選びます",
            "blendMode": "粒子の重ね方です。加算は光や炎に向きます",
            "orientation": "粒子の向きを、画像のままか、進む方向に合わせるかを選びます",
            "shape.type": "粒子が出る範囲の形を選びます",
            "initial.directionMode": "飛び出す方向を、指定した角度か、中心から外向きかで選びます",
        }.items())])
    describe(w.timeline, TIMELINE, combos=[
        (w.timeline.names, MOTIONS),
        (w.timeline.fold_button, FOLD),
        (w.timeline.speed, ("確認用の再生速度です。保存しません", NO_MOTION)),
        (w.timeline.filter, ("タイムラインに並べる行を絞り込みます", NO_MOTION)),
        (w.timeline.editor.ease, ("前のキーから、このキーまでの変化のしかたを選びます", NO_MOTION)),
        (w.timeline.editor.direction, ("前のキーから回る向きを選びます。「自動」は近い方へ回ります", NO_MOTION))])
    describe(w.work_lock.curtain, LOCK)
    describe(w.playback, PLAYBACK, combos=[(w.playback.speed, "確認用の再生速度です。保存しません"), (w.playback.fold_button, FOLD)])


def tab_button(tabs, index):
    """タブを閉じるボタンは Qt が作るため、タブを加えるたびに説明を付ける。"""
    for side in (tabs.ButtonPosition.LeftSide, tabs.ButtonPosition.RightSide):
        button = tabs.tabButton(index, side)
        if button:
            button.setToolTip("このタブを閉じます（Ctrl+W）")
    describe(tabs)
