# P1 実施記録　単一画像の編集と保存

[作業計画](P1Plan.md) の P1a～P1e を実施した。基点は 50000d4。対象は本書と同じコミットの実装。Windows 11 x64、CPython 3.12.4、[P0 の依存構成](P0Results.md) を使用。

## 手元で試す

リポジトリ直下の PowerShell で実行する。毎回別の一時制作ルートを作り、Git 管理下の Mini を直接編集しない。

```powershell
$python = ".\.venv\Scripts\python.exe"
$root = Join-Path $env:TEMP ("SpriteMaster-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root
Copy-Item -LiteralPath tests/Reference/Mini -Destination $root -Recurse
& $python spritemaster_gui.py --root $root Mini
```

左の編集面で左上から 0 始まりの X=1、Y=2 をクリックする。既定のペンは不透明赤。Esc は押下中の仮表示を取り消し、Ctrl+Z、Ctrl+Y で元に戻す・やり直し、Ctrl+S で保存する。プレビューは左下に等倍表示するので、小さい場合はプレビュー上でホイールを回す。ウィンドウを閉じた後に同じ PowerShell で確認する。

```powershell
& $python spritemaster.py pixels Mini --root $root --image Dot --point 1,2 --json
& $python spritemaster.py capabilities --json
& $python spritemaster.py help apply
```

保存後は data.color が #FFFF0000 となる。AI 側からの変更を試すときは新しい一時コピーを使い、[操作例](P1Plan.md) の B をそのルートに置き換える。--input に - を指定すると標準入力で受け取る。

## 対応範囲

- P0 の version、help、schema に list、info、validate、pixels、render、apply、capabilities を追加。list は再帰列挙、info は概要、validate は P1 入力と構造のみの検査、pixels は 1 点または全 RGBA に対応する。render は新規 PNG のみで、等倍・最近傍・PixelSnap オン・透明背景。既存ファイルは上書きしない。
- 編集は Mini と同じ構造の左下配置、単一要素・1 枚の 8 bit 以下の静止 PNG。各辺は 8～4096 の 8 の倍数かつ制作設定内。アニメーションやパレット設定、16 bit PNG、アトラスなど未対応の入力は拒否する。破損した Editor.json は GUI で読み取り専用にし、AI の変更も拒否する。
- GUI は制作ルートを選んで 1 タブで使用する。編集面は中央、プレビューは左下を基準に拡大する。タイムライン、複数タブ、スクロールや連続ストローク、複数操作とブレンド編集は後続段階。P1 のペンは 1 回の押下位置に 1 画素を置く。大きな画像は編集面に収まる部分だけ操作できる。
- GUI は制作ルートを開いている間、編集権を保持する。AI は保存済みの内容を読み取れる。GUI 終了後に本適用する。通常の保存時に変更前のファイルを .SpriteMaster/Backups に保管する。CLI の --no-backup でも復旧用退避は行う。

## 検証結果

Windows 標準の Qt で 57 件合格（31.33 秒）、QT_QPA_PLATFORM=offscreen で同じ 57 件合格（36.61 秒）。実行は `.\.venv\Scripts\python.exe -m pytest tests -q`。所要時間は各工程を含む一括試験の実測値。個別工程の開発所要時間は未計測。

| 工程 | 試験と結果 |
| --- | --- |
| P1a | 階層別の同名対象、参照・寸法・JSON 破損、未対応回転、ロック、構造検査を確認 |
| P1b | 透明黒の画像、赤 1 点、画面の切り取り、透明 RGB の処理を確認。実画面の単一タブ配置も目視確認 |
| P1c | 仮表示、Esc、Undo・Redo、同色再適用、dry-run、範囲外、ミラー・ブレンドの拒否を確認 |
| P1d | 保存前後の別プロセス読取、書込競合、外部変更、ハッシュ不一致、復元・再停止と破損時の停止を確認 |
| P1e | GUI 保存から CLI 読取・PNG 描画、CLI 保存から GUI 再読込を確認。赤の添字 17 と透明黒 63 画素を誤差 0 で照合 |

初回は GUI の有効化前に Esc が送られ、取消試験が失敗した。有効化を待つようにし、試験失敗時の終了確認ダイアログによる停止も防いだ。

[試験対応表](../12-TestMatrix.md) の P1 対象 16 ID は上記の対応範囲で正常・拒否を確認。S01 と S04 は制作側の部分確認。保存層では更新・追加・削除の各反映直後と状態遷移時に別プロセスを強制終了した。4096×4096 RGBA 相当の 64 MiB と 216000 件相当の記録は模擬バイト列で確認した。実画像の大規模編集、長尺アニメーション、出力側の復旧は未実施。S01、S04 全体の判定は P5、P6 に残す。

## 次段階の見積もり

P1 では単一画素の検証に、モデル、ファイル保護、Qt 操作と別プロセス試験が必要だった。P2 は既存の保存・排他を再利用し、階層と順序、変換と描画、選択、複数タブ、CLI・回帰試験の 5 作業単位を見込む。P3 以降は操作種類数に加え、共有画像と履歴、時間編集、複数対象の復旧を独立に見積もる。日付と工数は未確定。
