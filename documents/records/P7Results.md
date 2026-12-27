# P7 配布判定記録

**判定保留。** [作業計画](P7Plan.md) の①～⑤を採用。開発基点は 7e0b86c。対象はこの記録を含む Git コミットから tools/package.py で作る確認用 ZIP。外部公開は行っていない。

## 候補と再現手順

- SpriteMaster-candidate.zip は 88 ファイル（SHA256SUMS.txt 込み）。SHA-256 は `4dff658925d744ae2cd1fef8784a0cf66674de06bdecd3ee7a0b967955c5b533`。配布対象を明示し、仮想環境、キャッシュ、制作ルート、試験コード、開発用記録を含めない。生成物と生の試験ログは Git 管理外の .p7 に置く。
- Windows x64（build 26300）、CPython 3.15.3。新規の CLI・GUI・開発環境でそれぞれ requirements.txt、requirements-gui.txt、requirements-dev.txt を導入。全環境で pip check 成功。CLI で PySide6 不在を確認後、共通試験用に requirements-dev.txt の pytest と依存のみを追加した。
- [利用ガイド](../14-UserGuide.md) 参照。各環境を PATH の先頭に置く。開発環境で python tools/package.py、GUI 環境で python tools/check_package.py --gui、CLI 環境で python tools/check_package.py を実行。一時ディレクトリ「配布 確認 …」に展開し、全ハッシュ、同梱 Tree の GUI 起動と描画、cmd 経由の一覧・検証・静止画・検証付きアトラス・新規展開・バックアップ・復元を確認。子プロセスで PATH から Python を外した場合の候補パス警告も確認。
- 変更なしの restore で affectedElements が残る不整合と、空の OSError が空の診断文を返す不整合を修正。ウィンドウとヘルプの版表示を統一。一括出力の対象フォルダ・階層選択、メニューの操作経路、配置初期化、画像に焼き込まない安全領域を追加した。

## 回帰試験の証跡

| 環境 | 成功件数 | 所要時間 |
| --- | ---: | ---: |
| Windows 標準 Qt | 352 | 149.69 秒 |
| offscreen | 352 | 214.12 秒 |
| PySide6 なし | 333 | 148.06 秒 |

各環境の失敗は 0 件。並行実行を含むため所要時間は参考値。Qt なしの実施後に変更した GUI 部分は両 GUI 環境で再試験した。

開発環境で python -m pytest tests -q --junitxml=.p7/win.xml を実施。offscreen は QT_QPA_PLATFORM=offscreen とし、出力を .p7/off.xml に変更する。Qt なしでは --ignore-glob="*gui.py" -k "not test_interchange and not test_session and not test_catalog" を追加し .p7/cli.xml に出力。除外した GUI は両 GUI 環境で検証する。

[個別 ID の証跡](P7Evidence.csv) は python tools/evidence.py で上記 3 環境の JUnit XML と [試験対応表](../12-TestMatrix.md) を照合する。324 ID は JSON 34、CLI 60、操作 198、Ease 32。実行済は対応する試験の成功を意味する。JSON は test_j01 の種別別例、CLI は各コマンドの正常実行と未知引数、操作の拒否は未知項目と制作データ不変を検査。境界や業務上の全エラー条件の網羅性は別途判定する。

## 重点 50 件の照合先

ファイルは tests 配下。複数条件を含む項目は関連試験に加え、下表の個別記録と残項目を参照する。

| ID | 主な試験・追加確認 |
| --- | --- |
| J01～J04 | test_contract、test_p2 の deep、test_p4 の orphan、test_p5 の settings、test_p3_recovery の dimensions、test_p3 の cli。欠落親と大小文字違い ID で PARENT_NOT_FOUND、DUPLICATE_ID を確認 |
| E01～E04 | test_p3 の stroke、blend、region、test_p3_batch の all。半透明、反復、矩形、ミラーを確認 |
| E05～E07 | test_p3 の files、region。追加で Pair の Glove を白→青→白と白→青→赤に変更。0 画素・未保存・日時不変と 1 画素・保存を確認。Other/Pair は変更前と全画素一致 |
| E08～E10 | test_p3 の limits、files、stroke。Stroke でも (2,1)、(1,2)、(0,0) の往復を個別検算 |
| H01～H03 | test_p3 の history、refs、test_p7 の limits、large。99・100・101 操作、128 MiB 刻みで 512 MiB まで保持し、8 バイト追加時に最古を破棄 |
| G01～G04 | test_p2_gui の cycle、drag、test_p3_gui の g03、test_p4_gui の g04。実機での全画面確認は下記の制約あり |
| A01～A06 | test_p4 の easing、arcs、orphan、duration_and_duplicates、events、delete、auto、extend_drag |
| R01～R07 | test_p2 の anchor、branches、snap、color、overlap、bands、limits。test_p2_gui の stale、test_p4_gui の g04 で更新後の表示を検査 |
| C01～C05 | test_p7_contract、test_p1、test_p4 の c02、test_p5_safety の c03・c04、test_p5_integration の contract、test_p6 の difference。異常系は終了 1、2、4、8、130 の診断と副作用を照合 |
| X01～X03 | test_p6 の pack、limits、test_p6_safety の bone_only、selection、keys_only。試験用原画と正解の全成分を照合 |
| X04～X07 | test_p6_safety の count、batch、test_p6 の difference、repeat、test_p7_gui の batch_folders。差分、管理記録、同名階層の保護 |
| S01～S04 | test_p1 の locked、read_waits_for_save、test_p5_safety の s02、test_p6_safety の batch、apply_conflict、restart、batch_restart、recovery_conflict、test_p7 の full_disk。制作側は test_recovery、test_p3_recovery、test_p4_recovery、test_p5_integration の move_restart |

## 実測と判定

- 4096×4096 の実画像で 2 タブの履歴、編集、Undo・Redo、保存・再読込まで 2.323 秒。深さ 32／128 の 384×216 描画は 10 回平均 20.30／39.68 ms。216,000 フレームの全整数時刻を列挙し、8×8、60 フレーム間隔の 3,601 コマを 61 列でシート出力。終端を含み 0.73 秒。
- 2048×2048、グループ透過・バイリニアの同時 2 要求で tracemalloc ピーク 72,811,569 バイト、出力本体 33,554,432 バイト、差は 39,257,137 バイト。描画作業上限 128 MiB 以内の観測例。入力は計測前に作成。プロセス全体やすべてのネイティブ確保の上限を示すものではない。
- Windows 標準 Qt、Tree、クライアント 1600×900、プレビュー 515×514。システム倍率 125% に対し QT_SCALE_FACTOR=0.8／1.2 で実効倍率を変更。SPRITEMASTER_RELEASE_TIMING=1 で test_p7_gui の preview_latency を実行。不透明度変更から最新描画の反映と repaint の復帰までを測定。画面の物理発光までの時間は含めない。

| 実効倍率 | 初回 ms | 反復 100 回の中央値 ms | 95% 値 ms | 最大 ms |
| --- | ---: | ---: | ---: | ---: |
| 承認済み上限 | 100 | 50 | 75 | 150 |
| 100% | 37.41 | 37.35 | 38.22 | 40.08 |
| 150% | 38.38 | 37.01 | 38.29 | 39.93 |

## 再判定に必要な確認

- 物理 1920×1080 の実機は実効 150% で論理 1280×720。ウィンドウを 1600×900 に設定して測定できたが全体表示はできない。十分な作業領域を持つ Windows 11 実機で、画面図集と各設定画面、フォーカス・ショートカット・表示の欠けを確認する。
- 出力取消は例外注入に加え、python tools/check_interrupt.py で単独の Windows コンソールに CTRL_C_EVENT を送信。Ready は終了 130 で出力なし、Applying は終了 0 で反映済み。実キーボードからの入力は未確認。容量不足は書き込み例外の模擬。物理電源断と複数端末共有は保証対象外。
- 回帰試験成功だけで配布可としない。実機での未確認条件と差異を解消し、最終候補で証跡を更新して再判定する。
