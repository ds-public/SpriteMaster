# SpriteMaster 利用ガイド

Windows 11 x64 と CPython 3.15 用。ZIP を書き込み可能なローカルフォルダに展開する。以下は展開した SpriteMaster フォルダを開いたコマンドプロンプトで実行する。制作データはツールの外に置く。

## 1. 初回導入

```bat
setup.bat
spritemaster.cmd version
```

PATH の Python 3.15 以上で、このフォルダの `.venv` に依存を導入する。CLI だけ使う場合は `setup.bat --cli` とする。依存の取得にはネット接続が必要。Python の更新後とフォルダの移動後は、もう一度実行する。

画面の操作は [マニュアル](../Manual/index.html) に図で示す。

## 2. 初めての編集

空の作業先を使う。既に同名フォルダがあるときは別の名前を選ぶ。

```bat
xcopy Samples\Standard ..\SpriteWork\ /E /I
spritemaster_gui.cmd Tree --root ..\SpriteWork
```

操作練習には `spritemaster_gui.cmd Character --root ..\SpriteWork` を使う。Body の子から Head を選び、プレビューの「選択」で拡大する。「全体」で戻し、下段から Idle（まばたき）、Walk、Jump、Attack を選んで再生する。F1／F2／F3 で分割・ピクセル集中・アニメ集中を切り替える。プレビューにフォーカスを置き Space を押しながらドラッグすると表示だけ移動する。

ウィンドウ位置に問題がある場合は起動引数に `--reset-window` を加える。タイトルバーが見えない場合も Windows では対象を選んで Alt＋F4 で終了できる。

Tree の要素ツリーで Head を選び、ペンで 1 画素描く。プレビューで重なった位置をクリックすると手前から選択が切り替わる。空白で解除できる。取り消しとやり直しを確認して「ファイル」から保存し、閉じて再度開く。Pair は左右が同じ画像を共有する。片側だけ描く場合は先に画像を独立させる。

## 3. パーティクル

炎、火花、煙のように、多数の絵が寿命を持って動く効果は「パーティクル」で作る。複合スプライトと同じプロジェクトフォルダに置け、新規作成の最初にどちらかを選ぶ。あとから種類は変えられない。

| 用語 | 意味 |
| --- | --- |
| パーツ | 粒子として飛ばす絵。親子関係を持たない |
| 挙動 | 再生時に名前で切り替える動き。複数作れる |
| エミッター | 挙動の中の発生源。どのパーツを、どれだけ、どの向きに、どのくらいの寿命で出すかを決める |

```bat
spritemaster_gui.cmd Effects/Campfire --root ..\SpriteWork
```

1. 左の「挙動」で Burn（燃える）、Smolder（くすぶる）、Pop（はぜる）を切り替える。Effects/Sparks には Burst（飛び散る）と Grind（研削）がある。
2. 挙動の下のエミッターを選び、右側の数値を変える。再生は止まらない。1 回の変更は「元に戻す」1 回で戻る。
3. プレビューの「全体」で拡大し、水色の点で向き、広がり、発生範囲、位置を変える。オレンジの四角は発生原点の仮の移動で、制作データには保存されない。
4. 乱数を毎回変える挙動では、「別の値で再生」で散り方を選び、「この値で固定」で保存する。
5. 左の「パーツ」で絵を描き、「アニメーション」でパーツ 1 枚の動きを作る。エミッターでは、1 回だけ、繰り返し、寿命に合わせる、から再生方法を選ぶ。

CLI でも同じ編集ができる。simulate は粒子の位置などを数値で返し、render の --sheet は動きを一覧画像にする。どちらも使った seed を返すので、同じ値を指定すれば再現できる。

```bat
spritemaster.cmd create Effects/Smoke --type particle --root ..\SpriteWork --json
spritemaster.cmd info Effects/Campfire --full --root ..\SpriteWork --json
spritemaster.cmd simulate Effects/Sparks --behavior Burst --time 0.2 --root ..\SpriteWork --json
spritemaster.cmd render Effects/Campfire --behavior Burn --sheet --from 0 --to 2 --step 12 --columns 5 --screen 96x96 --origin 48,20 --background #FF141824 --root ..\SpriteWork --output ..\Burn.png
```

加算で重ねる粒子は不透明な背景の上でだけ正しく見える。透明な PNG に書き出すと、加算も通常の重ね方になる。1 つの挙動の同時粒子数は既定で 10,000 まで。プレビューは粒子が多いか大きいと表示コマが減るが、時刻は遅れない。

詳細は [パーティクル仕様書](ParticleSpecification.md) を参照する。

## 4. CLI と配布データ

GUI を閉じてから変更系コマンドを実行する。開いたまま変更する場合は、作業を `work begin "内容"` と `work end` で囲む。GUI 起動中の読取対象は正式保存済みのデータ。出力先は現在の作業ディレクトリ基準。

```bat
spritemaster.cmd list --root ..\SpriteWork --json
spritemaster.cmd validate Tree --root ..\SpriteWork --json
spritemaster.cmd render Tree --root ..\SpriteWork --screen 64x64 --output ..\TreeView.png
spritemaster.cmd export Tree --root ..\SpriteWork --format atlas --output ..\Build\Tree --verify --dry-run --json
spritemaster.cmd export Tree --root ..\SpriteWork --format atlas --output ..\Build\Tree --verify --json
spritemaster.cmd import Copy --root ..\SpriteWork --atlas ..\Build\Tree\Tree.json --json
```

初回の出力例。Tree.json、Tree_Atlas.png、Tree_Atlas.json が揃い、Copy に元寸法の PNG ができる。画像ファイルは新規作成専用。配布データの再出力は dry-run の一覧を確認し、revision と operationHash を --expect-revision と --expect-operation-hash に渡す。置換・削除を了承した場合のみ --confirm を付ける。管理外ファイルの衝突は別の出力先で解消する。

色の表記を変える前の制作データ（`#RRGGBBAA`、formatVersion 1）は、そのまま開いて編集できる。まとめて `#AARRGGBB` に変換するときは、先に --dry-run で対象を確認する。変更前の内容はバックアップに残る。以前に作った操作 JSON は、色を並べ替えて formatVersion を 2 にしてから使う。

```bat
spritemaster.cmd migrate --root ..\SpriteWork --dry-run --json
spritemaster.cmd migrate --root ..\SpriteWork --json
```

## 5. バックアップと復旧

```bat
spritemaster.cmd backup Tree --root ..\SpriteWork --json
spritemaster.cmd backups Tree --root ..\SpriteWork --json
spritemaster.cmd restore Tree --root ..\SpriteWork --id ID --dry-run --json
```

ID は一覧から選んだ Backup の識別子に置き換える。AutoSave の場合は restore を recover に変更する。変更予定と対象を確認し、復元する場合に限り --dry-run を --confirm に変更する。GUI の復旧内容は確認して正式保存する。

異常終了後は出力先を接続したまま同じプロジェクトフォルダで GUI を再起動する。処理確定前は元に戻り、確定後は反映内容が維持される。復旧が停止した場合は他の編集を止め、プロジェクトフォルダの .SpriteMaster を含む全体と出力先のコピーを保全する。診断にある外部変更や不足を調べる。復旧記録を手で削除したり、不明なファイルを上書きしたりしない。

## 6. 制限

ローカルディスク上での利用を前提とする。物理電源断と複数端末による共有ディスク操作は保証外。アトラスは読み取り専用。配布時に除外した素材や編集設定は復元できない。ゲームエンジン用の再生ライブラリは含まず、配布データの JSON と画像を読み込む処理は別途必要となる。初期寸法が収まらない画面では最大化する。大きなシートや長い連番、一括出力ではメモリと空き容量を確認する。
