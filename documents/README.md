# SpriteMaster 仕様書

利用者向けの説明書は [Manual](../Manual/index.html)、更新履歴は [ReleaseNote](../ReleaseNote/index.html) にある。全体像は 01 から読む。

| 文書 | 内容 |
| --- | --- |
| [01 基本仕様書](01-Specification.md) | 目的、データ、描画、アニメーション、画面、コマンド、出力の全体の仕様 |
| [02 JSON 形式](02-JsonFormat.md) | 制作データと管理ファイルのキー、型、書式、検証規則 |
| [03 AI コマンド仕様](03-AiCommands.md) | `sm.bat` のコマンド、編集操作、応答 |
| [04 GUI 詳細仕様](04-GuiDesign.md) | メニュー、ダイアログ、入力と選択の動作。画面の図は [画面図集](GuiLayout.pdf) |
| [05 パーティクル仕様書](05-ParticleSpecification.md) | パーティクルのデータ、計算、編集、出力 |
| [06 Ease 計算仕様](06-Easing.md) | 補間の式、定数、端点、検算値 |
| [07 描画エンジン内部設計](07-Rendering.md) | 描画の段階と計算規則 |
| [08 アーキテクチャ設計](08-Architecture.md) | プログラムの構成、依存の向き、仮想環境と依存の管理 |
| [09 内部データモデル設計](09-DataModel.md) | 内部のデータと履歴の整合性 |
| [10 共通編集処理の内部設計](10-Editing.md) | 画面とコマンドで共通の編集規則 |
| [11 テスト計画](11-TestPlan.md) | 試験の範囲、合否の基準、正解の承認手順 |
| [12 試験対応表](12-TestMatrix.md) | Schema、コマンド、操作、Ease ごとの試験 ID |
| [13 開発計画](13-DevelopmentPlan.md) | P0～P8 の実装順と完了条件 |
| [14 利用ガイド](14-UserGuide.md) | 配布物の導入、練習、復旧の手順 |
| [15 アニメーションステート群仕様書](15-AnimationStates.md) | ステートと遷移の図、つなぎ方、編集画面、`Animation.json` の形式 |

JSON Schema は、実行時に読み込むため、本体の [sprite_master/schema](../sprite_master/schema/) に置く。

## 開発の記録

`records/` には、P0～P8 の作業計画（`P{番号}Plan.md`）、実施記録（`P{番号}Results.md`）、試作と確認画像（`Drafts/`）を残す。当時の記録のため、コマンドやフォルダの名前は現在と異なる場合がある。リンク以外は書き換えない。
