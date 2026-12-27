# P2 実施記録　複合スプライトの階層と描画

基点 0a33aad。[P2 作業計画](P2Plan.md) の①～⑤を採用。検証対象は本書と同じコミットの実装。環境は [P0](P0Results.md) と同じ Windows 11 x64、CPython 3.12.4、PySide6 6.12.1。制作 JSON と公開 Schema の変更はない。

## 動作確認

リポジトリ直下で PowerShell を使う。テスト原本を編集しないよう、毎回別の一時制作ルートを作る。

```powershell
$python = ".\.venv\Scripts\python.exe"
$root = Join-Path $env:TEMP ("SpriteMaster-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root
Copy-Item -Path tests/Reference/Tree,tests/Reference/Pair,tests/Reference/Other -Destination $root -Recurse
& $python spritemaster_gui.py --root $root Tree
```

Tree は 32×32 の画像が左下に重なる。ホイールで拡大し、同じ点を左クリックして Head、RHand、RArm の順に選択する。RHand の優先度を −1 に変更し Ctrl+S で保存する。「開く」から Pair と Other/Pair を開き、タブ別の表示と共有枚数を確認できる。要素の操作はツリー右クリックまたは「要素操作」から行う。GUI を閉じて同じ PowerShell で次を実行する。

```powershell
& $python spritemaster.py order Tree --root $root --json
& $python spritemaster.py hit Tree --root $root --point 2,2 --json
& $python spritemaster.py bounds Tree --root $root --mode visible --json
& $python spritemaster.py render Tree --root $root --area bounds --output "$root/TreeView.png" --json
& $python spritemaster.py compare "$root/TreeView.png" "$root/Tree/Elements/Head.png" --json
```

優先度だけを変えた場合、order と hit は Head → RArm → RHand → LHand → LArm → Body。全画像が重なり Head が不透明なので、compare は差分 0。render の出力先は新規ファイルを指定する。

## 実装範囲と確認結果

実行は `.\.venv\Scripts\python.exe -m pytest tests -q`。Windows 標準 Qt は 86 件合格（74.74 秒）、QT_QPA_PLATFORM=offscreen では同じ 86 件合格（94.97 秒）。別途、一時コピーで 6 要素の配置をずらし、実画面で複数タブ、親子表示、選択枠、プロパティ欄を確認した。実行環境の画面に収まるよう、1600×900 の初期指定は表示時に 1600×844 に調整された。

| 工程 | 確認内容 |
| --- | --- |
| P2a | 子を先に並べた 1500 階層を反復走査。欠落親・循環・大小文字違いの ID 重複を拒否。J03 でタブと Editor の扱いを確認 |
| P2b | R01～R03・R07。左上アンカーの切り取り、枝の分離、反転・非表示・画像なし、負数の丸め、拡縮 0 と数値限界を区別 |
| P2c | R04～R05 と R06a。バイリニア中点 #80FF0000、通常個別 112、グループ 64、加算 128。帯高 1、128、全高で両補間方式を照合 |
| P2d | 追加・親変更・改名・並べ替え・独立化・複製・削除とロック操作。独立 PNG の書込失敗で定義と Editor を復元し、未保存の変更を保持 |
| P2e | G01・G02。16 px 以内の巡回と押下中 16 px からのドラッグを区別。1 倍と 2 倍、タブ切替、3 配置、古い描画完了の破棄を確認 |
| P2f | GUI 保存後の CLI の手前順と候補、CLI の照合値付き画像独立化後の GUI 編集、別タブの独立性、P0・P1 回帰試験 |

重点 9 件と R06a を検証。R06b のキー変更は P4 に残し、R06 全体は部分実施とする。[試験対応表](../12-TestMatrix.md) の P2 対象は 7 コマンドと 17 操作の正常・拒否で 48 ID。ID の数と pytest の件数は一致しない。操作列内での検査も含む。P2 までの累計は 17 コマンドと 18 操作。追加・更新した検証は [階層と描画](../../ai_temporary/tests/test_p2.py)、[境界条件と保存障害](../../ai_temporary/tests/test_p2_edges.py)、[GUI](../../ai_temporary/tests/test_p2_gui.py)、[構造編集](../../ai_temporary/tests/test_structure.py) にある。

## 制限と後続作業

- create は空の定義と Elements、Animations フォルダを作る。既存対象の apply は複数操作をまとめて処理し、CreateSprite は単独で使う。サンプル画像の自動生成は行わない。画像の新規作成・取り込みは P3。
- SetPixel は 1 画素上書き。GUI は基本姿勢の単一要素を操作する。選択範囲編集・連続描画・大画像のスクロール・履歴容量の全タブ管理は後続段階。F3 はプレビュー中心の配置で、タイムライン部分に P4 対応予定を表示する。
- アニメーション・パレット設定付き対象は基本姿勢の読み取り専用。アニメーション未検査の全体検証は成功扱いにしない。16 bit PNG、アトラス、外部背景画像やシート出力などは未対応。CLI の対応オプションは help で確認する。
- 作業用バッファは 128 MiB を基準に 1 画素 768 バイトの見積もりで帯高を制限し、同時に 1 帯ずつ計算する。プロセスの総メモリ上限ではない。最大寸法でのピーク使用量・操作遅延の実測は残る。
- 検証中に新規 JSON のインデントを修正した。非同期試験では画像左上から行 2 の画素をプレビュー下端から 6 行目で照合するよう、試験側の参照位置を修正した。
