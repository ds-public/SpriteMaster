# P3 実施記録　ピクセル編集・共通パレット・履歴

基点は 5bca14c。対象は本書と同じコミットの実装。[作業計画](P3Plan.md) 第 6 節の①～⑦を採用した。制作 JSON と操作・応答の公開 Schema は既存のまま使用する。Windows 11 x64、CPython 3.12.4、PySide6 6.12.1 で検証する。

## 操作例

PowerShell で一時制作ルートに Mini を複製する。原本のある tests/Reference を直接編集しない。

```powershell
$python = ".\.venv\Scripts\python.exe"
$root = Join-Path $env:TEMP ("SpriteMaster-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root
Copy-Item tests/Reference/Mini -Destination $root -Recurse
& $python spritemaster_gui.py --root $root Mini
```

「パレット」→「共通パレット編集」でセットを作る。色名を空欄にして追加すると Color000 から空いている番号を割り当てる。「関連付け」で使用するセットと制限を選択する。共通パレットは編集画面で確定するたびに保存し、画像や関連付けはタブの Ctrl＋S で保存する。

「画像」から PNG を作成・取り込みできる。要素に割り当てる前の PNG は左の画像一覧から選べる。ペン B、消しゴム E、スポイト I、塗りつぶし G、直線 L、矩形 U、楕円 O、選択 M。グラデーション D は先に現在色を「終点色」に登録し、開始色を選んで矩形の長辺方向に描く。貼り付け後の移動は矢印、Shift 併用で 8 px。Enter で確定、Esc で取消。

GUI を閉じて次を実行する。画像が未作成のルートでも共通パレットだけなら apply . が使える。

```powershell
& $python spritemaster.py palette --root $root --json
& $python spritemaster.py colors Mini --image Dot --root $root --json
$ops = '{"type":"Operations","formatVersion":2,"operations":[{"type":"Stroke","image":"Dot","points":[{"x":0,"y":0},{"x":7,"y":7}],"color":"#80FF0000","blend":true}]}'
$plan = $ops | & $python spritemaster.py apply Mini --root $root --input - --dry-run --json | ConvertFrom-Json
if ($plan.success -and !$plan.data.requiresConfirmation) {
    $ops | & $python spritemaster.py apply Mini --root $root --input - --json --expect-revision $plan.data.revision --expect-operation-hash $plan.data.operationHash
}
```

## 検証範囲

Windows 標準 Qt は 109 件合格（94.51 秒）、offscreen は 109 件合格（117.32 秒）。どちらも失敗・スキップなし。

| 工程 | 試験と結果の読み方 |
| --- | --- |
| P3a | H01、H02、E05。端からの履歴破棄、単独超過時の取消・失敗・確定、同じ画素へ戻す操作列。構造差分は JSON の UTF-8 換算量、画素は共有を除いたバッファ量で集計 |
| P3b | J04、E06、E09。寸法境界、9×8 の透明余白追加、16 ビットの丸め、改名と寸法差、同名再作成、ロック名追従 |
| P3c | E08、H03。重複とセット上限、事前保存、履歴だけの参照、改名取消、アニメーション付き対象の Editor だけを更新。不正な Editor で中止 |
| P3d | E01、E02、E04、E07、E10。重複と半透明、色制限、4 近傍、逆方向の直線。[承認済みの独立検算値](../11-TestPlan.md#8-追加の判定規則と描画基準の承認) で楕円、グラデーション、減色を比較 |
| P3e | E03。移動元と移動先の重複、左上基準の回転、消去の透明黒、タブ間のコピー。試験の青いコピー元は Other/Pair。白い Pair を開いていた初回の試験を修正 |
| P3f | G03。レイアウト往復、ズームとスクロール、仮貼り付け、無効な色での保存拒否、画像の新規割り当て。実画面の起動確認時は OS の作業領域により 1600×844 に調整された |
| P3g | GUI 保存 → CLI 色照合、照合値付き CLI 編集 → GUI 再読込。複数対象の改名で Prepared、Applying、Applied、Committed の障害を注入。既存の別プロセス停止、退避破損、復旧中の再停止も回帰対象 |

追加 3 コマンドと 44 操作で正常・拒否の 94 ID。累計 20 コマンド、62 操作。[試験対応表](../12-TestMatrix.md) の ID 数と pytest の件数は一致しない。操作の正常例は 44 種を含む一括要求で dry-run と照合付き本適用を比べ、拒否例は各操作に未定義のプロパティを加えて Schema で検出する。個別の意味検査は上表の重点ケースを使う。

- [画素と履歴](../../ai_temporary/tests/test_p3.py)・[一括操作と依存先](../../ai_temporary/tests/test_p3_batch.py)・[GUI](../../ai_temporary/tests/test_p3_gui.py)・[保存と復旧](../../ai_temporary/tests/test_p3_recovery.py)
- 全試験は Windows 標準 Qt と QT_QPA_PLATFORM=offscreen でそれぞれ `.venv\Scripts\python -m pytest tests -q` を実行する。

## 4096×4096 の負荷確認

一時ルート、透明黒 RGBA8、制限なし、共通予算の 2 セッション。単発実測であり性能保証値ではない。処理時間には GUI 再描画と正式保存を含めない。

| 操作 | 所要時間 | 履歴に追加した画素量 |
| --- | ---: | ---: |
| (0,0)～(7,0) の赤ペン 1 px | 0.111 秒 | 64 バイト |
| 別タブで全体を赤に塗りつぶす | 0.671 秒 | 128 MiB |
| 64 MiB の元ファイルを含む 3 変更の強制停止後に復旧し内容を照合 | 復旧 0.296 秒 | 対象外 |

## 制限と後続作業

- 小さなストロークでも作業中は画像全体の作業コピーとマスクを使用する。履歴予算はプロセス全体のメモリ上限ではない。Floyd–Steinberg や大画像での連続ドラッグの対話性能は未計測。
- P3 の CLI の ExportPalette は復旧対象に含められる制作ルート内の新規 JSON に限定した。外部フォルダへは GUI から新規ファイルとして書き出す。
- 画像一覧の使用色表示は出現数順の先頭 256 色まで。CLI の colors は全件を返す。GUI の取り込みは段階式のダイアログで指定する。参照画像の表示は一時的で、SetEditor と SetProject は P5 の対象。
- アニメーション付き対象の通常編集は P4、アトラス取り込みは P6。実機ランタイム、レイヤー、パーティクルの編集は今回の検証範囲外。
