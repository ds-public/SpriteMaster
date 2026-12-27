# SpriteMaster

2D ゲームのスプライト画像を、人と AI が共同で作るツールです。小さな絵を描き、親子でつないで動かし、ゲームで読み込める画像と JSON に書き出します。炎や煙などのパーティクルも作れます。

![主画面](Manual/images/window.png)

図のある[マニュアル](https://ds-public.github.io/SpriteMaster/Manual/)と[更新履歴](https://ds-public.github.io/SpriteMaster/ReleaseNote/)は、ブラウザで読めます。導入した後は、画面の「ヘルプ」からも開けます。手元のファイルは `Manual/index.html` と `ReleaseNote/index.html` です。

## 導入

必要なものは、Windows 11、Python 3.15 以上、インターネット接続です。

1. [Python](https://www.python.org/) を導入し、PATH に登録します。
2. このフォルダの `setup.bat` をダブルクリックします。このフォルダの中だけに、必要なライブラリを導入します。

Python を更新した場合と、フォルダを移した場合は、`setup.bat` をもう一度実行してください。

## 試す

1. `Samples` の中の `Standard` フォルダを、別の場所へコピーします。
2. `spritemaster_gui.bat` をダブルクリックし、「リストに無い既存のプロジェクトフォルダを選ぶ」で、コピーの中の `Standard.sm.json` を選びます。
3. 「開く」から Character（キャラクター）か Effects/Campfire（たき火）を選びます。

## AI に作ってもらう

コマンドを実行できる AI に、次のように頼みます。画面を開いている場合は、編集中のデータを先に保存してください。AI の作業中は、画面の操作が止まります。

> 「（このフォルダの場所）\spritemaster.cmd」を使って、プロジェクトフォルダ「（プロジェクトフォルダの場所）」に、16×16 の宝箱のスプライトを作ってください。最初に `help` と `capabilities` を実行して、使い方を調べてください。変更する作業は `work begin` と `work end` で囲んでください。

## 開発する人へ

要件は [AGENTS.md](AGENTS.md)、仕様は [documents/Specification.md](documents/Specification.md) にあります。

```powershell
.\setup.bat --dev
```

```powershell
.\.venv\Scripts\python.exe ai_temporary\tools\run_tests.py
```

コマンドだけを使う場合は `.\setup.bat --cli` で、画面用のライブラリを省けます。

## ライセンス

このソフトウェアは [MIT ライセンス](LICENSE.txt)（[日本語の参考訳](LICENSE.ja.txt)）で公開しています。

Copyright (c) 2026 DS-Works
