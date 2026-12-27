# P5 実施記録　制作データ管理と CLI 統合

[P5 作業計画](P5Plan.md) 第 4 節の①～④を採用。[Python 3.15 環境の準備](P4Results.md) は P4 と共通。

## 操作の入口

- GUI の「ファイル」から検索付きの一覧、新規作成、全タブ保存、別名保存、移動・改名、バックアップ作成、復旧候補を開く。「ツール」では制作ルートの選択・設定、検証、欠落参照の修復、整理、自動保存の間隔を扱う。
- 既定では変更のあるタブを 5 分ごとに自動保存し、対象ごとに最新の 3 世代を残す。0 分で停止する。未確定操作は次回に回す。正式保存と自動保存の世代は別に数える。GUI からの復旧後は保存するまで正式ファイルが変わらない。
- 全タブ保存は変更のあるタブを順に保存し、失敗したタブで停止する。成功済みのタブの保存は取り消さない。各タブ内の一括変更には復旧記録を使う。
- 制作ルート設定は JSON の部分更新。記入しない項目は保持する。レイアウト別の列幅、表示倍率、グリッド、最近開いた対象などは個人設定に分離した。

### CLI の例

制作ルートは --root で指定できる。以下はプロジェクトルートで実行する場合の例。実際の操作では対象名と世代 ID を置き換える。

```powershell
.\spritemaster.cmd list --root .\Data --folder Players --pattern "Blue*" --json
.\spritemaster.cmd validate --root .\Data --all --limit 20 --json
.\spritemaster.cmd info Players/Blue --root .\Data --full --json
.\spritemaster.cmd duplicate Players/Blue --root .\Data --to Players/Copy --dry-run --json
.\spritemaster.cmd rename Players/Blue --root .\Data --parent Characters --name Azure --dry-run --json
.\spritemaster.cmd backup Players/Blue --root .\Data --json
.\spritemaster.cmd backups Players/Blue --root .\Data --json
.\spritemaster.cmd restore Players/Blue --root .\Data --id ID --dry-run --json
.\spritemaster.cmd recover Players/Blue --root .\Data --id ID --dry-run --json
```

restore は Backup、recover は AutoSave の ID を指定する。本適用は --dry-run を外し、--confirm と事前確認で返された --expect-revision、--expect-operation-hash を指定する。保存内容の変更があれば現状を退避してから反映する。

## 検証範囲

CPython 3.15.3 で `python -m pytest tests -q --tb=short` を実行。Windows 標準 Qt は 185 件合格（78.15 秒）、QT_QPA_PLATFORM=offscreen は 185 件合格（121.39 秒）。pip check で依存関係の問題なし。capabilities が返す 29 コマンドと 99 操作を確認し、操作名の集合は Operations Schema と一致した。試験対応表の P5 割当は計 34 ID。

- tests/test_p5.py で複製、階層をまたぐ改名、旧名からの復元、正式世代と自動保存の区別、設定破損からの単独初期化、参照修復、未使用画像整理を検査。
- tests/test_p5_integration.py で公開操作数、追加 9 操作の入力拒否、全件検証と診断範囲、移動後の後続操作、GUI と CLI の排他、GUI 復旧後の正式保存、検索・レイアウト復元を確認。専用の移動記録を使い、準備・適用開始・個別反映・確定・復旧中に別プロセスを停止した。
- tests/test_p5_safety.py で C03 の削除確認とロック、C04 の改行・操作・外部入力変更、S02 の世代作成失敗、ExportManifest の制作元更新、事前確認の画像出力、画素取得形式を確認。コピー元変更と S01 の保存中の読取は既存試験を再実行。
- [試験対応表](../12-TestMatrix.md) に Generation と MoveTransaction の正常・拒否 4 ID を追加。CLI 6 種・一括操作 9 種の 30 ID とは別に計上する。

## 制約と次の工程

- P4 以前の差分退避は保持する。完全な世代の一覧には含めない。世代は非圧縮のファイル単位で複製するため、正式バックアップの保存量は対象規模と世代数に応じて増える。
- 管理対象外のファイルを含む制作フォルダの移動は安全のため拒否する。CLI の背景 PNG は出力と同寸法に限る。
- Windows 実画面の利用可能なクライアント領域は 1600×844。3 レイアウトの切り替えと分割への復帰を確認。各列の寸法には分割バーやコントロールの最小幅が影響する。全ダイアログの目視確認、99 操作の全組み合わせ試験は行っていない。
- 出力管理情報は既存記録を模したデータで検証した。実際のエクスポートとの連携、アトラス取り込み、出力側の異常終了は P6 で検証する。
