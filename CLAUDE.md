# SpriteMaster（Claude Code 用）

プロジェクトの規則は AGENTS.md を正本とする。共通の規則はこのファイルに重複して書かず、AGENTS.md を更新する。

@AGENTS.md

## パーティクル機能

- P8 として 2026-12-19 に完了。仕様は [パーティクル仕様書](documents/05-ParticleSpecification.md)、結果と未確認の条件は [P8 実施記録](documents/records/P8Results.md)。
- 再生ライブラリの正解は [照合データ](ai_temporary/tests/Reference/Particles/README.md)。値の変更には人間の承認を得る。

## 作業時の注意

- 全体像は [基本仕様書](documents/01-Specification.md) から読む。文書の一覧は [documents/README.md](documents/README.md)。`documents/records/` の P0～P8 の Plan と Results は当時の記録で、現在の対応範囲は `capabilities` コマンドを正とする。
- 仮想環境は `.venv/`（`setup.bat --dev` で準備する）。全試験は `.venv\Scripts\python.exe ai_temporary\tools\run_tests.py` で実行する（ファイルごとに同時に実行。約 40 秒）。1 ファイルだけなら環境変数 `QT_QPA_PLATFORM=offscreen` を設定して pytest を使う。実画面の Qt では、ウィンドウがフォーカスを得られないと一部の GUI 試験が失敗する。
- `documents/` 以下の `*.md` の `json` コードブロックは、既存試験が `type` に対応する正式 Schema と照合する。未登録の形式の例には `jsonc` を使う。
- `sprite_master/schema/` の Schema、コマンド、操作を増減するときは、`json_io.py` の SCHEMA_NAMES、文書の例、[試験対応表](documents/12-TestMatrix.md) も同時に揃える。
