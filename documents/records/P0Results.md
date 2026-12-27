# P0 実施記録と再構築手順

2026-12-17。基点は ab6666a。検証対象はこの文書と同じコミットの P0 一式。[作業計画](P0Plan.md) と [試験対応表](../12-TestMatrix.md) に対応する。

## 再構築

Windows 11 x64（確認ビルド 26300）、CPython 3.12.4 x64 を使用した。システム側の pip は 26.1、venv 付属の pip は 24.0。Python の実行元は C:\Program Files\Python312\python.exe。製品の開発中の版は 0.1.0.dev0、形式の版は 1。パッケージの全固定版はルートの requirements 3 ファイルを参照する。

リポジトリのルートで PowerShell を使う。以下は空の環境を作る場合の手順。既存の .venv があれば別の空の作業場所で行う。

```powershell
py -3.12 -VV
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe spritemaster.py version --json
.\.venv\Scripts\python.exe spritemaster.py help schema --json
.\.venv\Scripts\python.exe spritemaster.py schema CommandResult --json
.\.venv\Scripts\python.exe -m pytest tests -q
```

CLI 専用と GUI 用はそれぞれ別の空の仮想環境で requirements.txt、requirements-gui.txt を使い、pytest 以外の確認を繰り返す。再構築先でネットワークを使わない場合は、同じ OS・Python で事前に `python -m pip download --only-binary=:all: -r requirements-dev.txt -d wheels` を行い、各 install に `--no-index --find-links wheels` を加える。正式な制作データは不要。

## 実施内容

- P0a～b　共通の NumPy 2.4.4、Pillow 12.2.0、jsonschema 4.26.0 と GUI の PySide6 6.12.1、開発用の pytest 9.2.0、pytest-qt 4.5.0 を確認。3 構成で pip check に合格。CLI 専用には PySide6 が存在せず、GUI・開発環境でも CLI 起動時に読み込まない。
- P0c　ツール直下と日本語・空白を含む別の作業場所で同梱の 14 定義と照合。未知の引数は終了 2、同梱定義の破損・欠落は終了 4。作業場所の偽定義は使わない。
- P0d　J01 は文書例 22 件と個人設定 LastExport の単独例、改変例、不正な生 JSON で検証。試験対応表は 175 名称、正常・拒否と Ease の境界を合わせて 318 ID。後続段階の個別機能は未実施。
- P0e　[Mini](../../ai_temporary/tests/Reference/Mini/Mini.json) と透明黒の Dot.png を入力として登録。承認された初回基準は作業計画第 5 節に記載。実際の画素編集と描画は P1 で照合する。
- P0f　一時ディレクトリ SpriteP0_m1tdixmh に cli、gui、dev を新規作成し、取得済み wheel のみで再構築。別の「再構築 テスト」フォルダで実行。Windows の実画面で「日本語表示の確認」の字形と閉じる動作を確認。

**最終判定**　P0 合格。Windows 標準の Qt で 38 件合格（14.50 秒）、開発環境の offscreen で 38 件合格（15.85 秒）。同一の試験群を 2 環境で実施した。インストール済み依存は pip 本体を除き CLI 8 件、GUI 14 件、開発 21 件。

## 検証時の問題と対処

- 制限環境の初回 pip は getaddrinfo failed。許可されたネットワークアクセスで取得し、再構築にはローカルの wheel を使用した。
- Qt offscreen の初回は 36 合格、1 失敗。Cannot find font directory で日本語字形が取得できなかった。画面なしの試験だけ Windows の Fonts/meiryo.ttc をアプリ内に読み込む。Windows 実画面の試験はシステムフォントを使用する。
