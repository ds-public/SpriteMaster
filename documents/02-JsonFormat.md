# SpriteMaster JSON 形式

[基本仕様書](01-Specification.md) の保存形式と AI 一括入力を定義する。ランタイムに必要なのは複合スプライト、参照する PNG、アトラス方式なら領域表、再生対象のアニメーション。編集情報、パレット、制作設定がなくても表示できる。

## 1. 配置と識別

プロジェクトフォルダの下に任意の深さの分類フォルダを作れる。ルート直下への配置も有効。例では SpriteSets がプロジェクトフォルダで、Players と Enemies は自由に命名できる。

```text
SpriteSets/
├── SpriteSets.sm.json                   任意
├── Palettes/
│   └── Hero16.json
├── Players/
│   ├── Player00/
│   │   ├── Player00.json
│   │   ├── Editor.json                  任意
│   │   ├── Animation.json               任意
│   │   ├── Elements/
│   │   │   ├── Body.png
│   │   │   ├── Head.png
│   │   │   └── HeadSmile.png
│   │   └── Animations/
│   │       └── Walk.json
│   └── Player01/
│       └── Player01.json
└── Enemies/
    ├── Enemy00/
    │   └── Enemy00.json
    └── Enemy01/
        └── Enemy01.json
```

- GUI と AI はルートからの相対パスで対象を区別する。例えば `Players/Player00` と `Archive/Player00` は別の複合スプライト。パスは識別用で、JSON 内の ID や画像名には含めない。
- ルート以下でフォルダ名と同名の JSON を探し、種別を検証する。分類フォルダ自体に定義ファイルは不要。内部管理用の .SpriteMaster、共通の Palettes、各スプライトの Elements と Animations は分類フォルダとして探索しない。壊れた定義は検証結果に報告する。
- `Body` は対象の `Elements/Body.png`、`Walk` は同じ対象の `Animations/Walk.json`、`Hero16` はプロジェクトフォルダの `Palettes/Hero16.json` を指す。分類階層にかかわらずパレットはルート単位で共有する。
- ファイル名の本体と要素 ID は `[A-Za-z0-9_-]+` に完全一致させる。各名前空間内で大小文字だけ異なる重複は不可。元の綴りを保ち、参照先の正式表記を使う。ルートの Palettes や各スプライトの Editor.json、Animation.json と衝突する名前は不可。色名とイベント名には日本語を使える。改名でイベント名や値を置換しない。

### 1.1. 内部データと Git 管理

プロジェクトフォルダ直下の `.SpriteMaster/` に内部データを集約する。Transactions/ は保存中の退避、Backups/ は正式保存のバックアップ、AutoSave/ は未保存データの自動保存、Cache/ は再生成可能なキャッシュ、Logs/ はログ、Work.json は AI の作業状態、ProjectDraft.json は未保存の共通パレットと設定の自動保存（Operations 形式）、Settings.json は個人設定、Session.lock は OS による排他制御に使用する。内部データは通常の探索、revision、ランタイム出力から除外する。

プロジェクトフォルダの .gitignore には `.SpriteMaster/` を推奨する。*.sm.json、Palettes、各複合スプライトの定義、Editor.json、Animation.json、Elements、Animations は共有する。Settings.json はローカル設定で、以下の交換用 JSON の対象外とする。

すべてのプロジェクトに共通の個人設定は、ツールのフォルダ直下の `.system/Settings.ini` に保存する。対象は、最近開いたプロジェクト、自動で開く設定、配色、TIPS、整数スナップ、履歴の上限、ファイルを最後に選んだフォルダ、色の画面で作った色とする。出力先のロックも `.system/Locks/` に置く。PC の絶対パスを含むため、Git で管理せず、配布物にも含めない。0.8.1 まで使っていたレジストリ（`HKEY_CURRENT_USER\Software\SpriteMaster`）の設定は、最初の起動で移し、書けたことを確かめてからキーごと消す。新しい側にある値を優先し、書けなければ元を残して次の起動でやり直す。

ツールのフォルダを消せば、ツールに関わる情報がすべて消えるようにする（各プロジェクトフォルダと、利用者が書き出したファイルを除く）。Qt のファイル選択と色の選択は、閉じるときにレジストリの `HKEY_CURRENT_USER\Software\QtProject` へ記録するため、`gui/dialogs.py` だけから使い、直後に元の内容へ戻す。`setup.bat` は pip のキャッシュを残さない。Windows 自身が残す、最近使ったファイルなどの記録は対象外とする。

## 2. 共通規則

全ファイルの先頭に `type` と `formatVersion` が必須。バージョンは種別ごとに独立した整数。CompositeSprite、Particle、Animation、Palette、Operations、RenderReference は 2、他は 1。配置・種別の不一致、未対応版はエラーとし、上書きしない。版 1 の扱いは第 2.2 節に従う。ファイル自身の名前はファイル名から取得する。

| type / 構造検証用 JSON Schema | 保存先・用途 |
| --- | --- |
| [CompositeSprite](../sprite_master/schema/CompositeSprite.schema.json) | 各複合スプライトの同名 JSON |
| [Particle](../sprite_master/schema/Particle.schema.json) | 各パーティクルの同名 JSON |
| [Animation](../sprite_master/schema/Animation.schema.json) | Animations 内の各 JSON |
| [AnimationStates](../sprite_master/schema/AnimationStates.schema.json) | 各複合スプライトの Animation.json。例と規則は [アニメーションステート群仕様書](15-AnimationStates.md#3-保存形式) |
| [Palette](../sprite_master/schema/Palette.schema.json) | 共通の Palettes 内の各 JSON |
| [Editor](../sprite_master/schema/Editor.schema.json) | 各複合スプライトの Editor.json |
| [Project](../sprite_master/schema/Project.schema.json) | ルートの *.sm.json |
| [Operations](../sprite_master/schema/Operations.schema.json) | AI コマンドの入力。制作データへの保存は不要 |
| [SpriteSheet](../sprite_master/schema/SpriteSheet.schema.json) | export で出力するシート PNG と同名の JSON |
| [SpriteAtlas](../sprite_master/schema/SpriteAtlas.schema.json) | アトラス方式の出力直下の {複合スプライト名}_Atlas.json |
| [ExportManifest](../sprite_master/schema/ExportManifest.schema.json) | 出力管理用の .SpriteMaster/Exports/{出力先識別子}.json |
| [Generation](../sprite_master/schema/Generation.schema.json) | 正式バックアップ・自動保存の世代目録 |
| [MoveTransaction](../sprite_master/schema/MoveTransaction.schema.json) | 移動・改名時の制作ファイルと管理情報の復旧記録 |
| [Transaction](../sprite_master/schema/Transaction.schema.json) | 内部復旧用の .SpriteMaster/Transactions/{id}/Transaction.json |
| [ExportTransaction](../sprite_master/schema/ExportTransaction.schema.json) | 出力復旧用の .SpriteMaster/ExportTransactions/{id}/Transaction.json |
| [RenderReference](../sprite_master/schema/RenderReference.schema.json) | ai_temporary/tests/Reference 以下の描画検証条件と期待値 |

[CommandResult](../sprite_master/schema/CommandResult.schema.json) は標準出力の応答専用で、ファイルの種別・版を持たない。成功時は command ごとに data を検証する。診断の部分取得では page に全件数、返却件数、省略の有無を記録する。詳細は [AI コマンド仕様](03-AiCommands.md) を参照。

export の --verify 成功時は verificationPlan、verifyMode、verifiedImages、verifiedComparisons を一組で返す。終了 8 の export は IMAGE_DIFFERENCE の value.stage で Pixels と Render を区別する。終了 130 は export のキャンセル専用で data は null。

verificationPlan は全対象の予定数を示す。imageCount と animationCount は 0 以上の整数、plannedComparisons は 2 以上の偶数。highWorkload は plannedComparisons が 10,000 以上のときだけ true。成功時は imageCount と verifiedImages、plannedComparisons と verifiedComparisons がそれぞれ一致することを Schema 検証後に照合する。

SpriteAtlas は単体画像の領域表、SpriteSheet は描画済みフレームの領域表。両者は別の形式として検証する。

### 2.1. 読み書き

- UTF-8、BOM なし、LF、末尾改行、タブインデント。日本語は直接保存する。オブジェクトのキー名は原則 camelCase。第 3.1 節の atlas_image と atlas_rects は例外。コメント、末尾カンマ、重複プロパティ、NaN、Infinity、仕様外のプロパティを禁止する。重複は辞書に変換する前に検出する。
- 読み込みはプロパティ順に依存しない。正式保存は各 Schema の properties 記載順に固定する。座標など小さいオブジェクトは 1 行にまとめる。配列順の規則は各節に従う。
- 数値は有限。実数欄には整数も使える。内部計算は倍精度で行い、保存時に下表で丸め、末尾の不要な 0 は除く。中間値は 0 から遠い側へ丸める。変更・Undo・ループ境界の比較でも同じ精度で比較用の値を丸める。読み込みや内部計算の値は切り捨てない。
- 全形式の色は文字列 `#AARRGGBB`。AA はアルファで、00 が完全透明、FF が不透明。読み込み・操作入力・CLI の引数・GUI の入力では、大小どちらの 16 進数と、A を FF とみなす 6 桁の `#RRGGBB` も許可する。正式保存と CLI・GUI の出力は常に大文字 8 桁とし、読み込んだだけではファイルを書き換えない。色の補間には各成分を取り出して使う。画素配列、PNG、表に書く成分の順は RGBA のまま変えない。

| 対象 | 保存時の最大小数桁数 |
| --- | ---: |
| 位置、表示サイズ、回転角（度）、不透明度 | 4 |
| アンカー、ピボット、拡縮率 | 6 |

### 2.2. formatVersion 1 からの変換

formatVersion 1 の色は `#RRGGBBAA` だった。どちらも 8 桁で値からは区別できないため、必ず formatVersion で判定する。例として版 1 の `#FF000080` と版 2 の `#80FF0000` は同じ半透明の赤を表す。版 1 と 2 の違いは色の表記だけ。

| 対象 | 版 1 の扱い |
| --- | --- |
| CompositeSprite、Particle、Animation、Palette、RenderReference | 読み込み時にメモリ上で色を並べ替え、版 2 として扱う。読み込んだだけでは書き換えず、次に変更を正式保存したファイルから版 2 にする |
| Operations | UNSUPPORTED_FORMAT_VERSION（終了 3）で拒否する。版番号だけを古いまま書いた入力で色が入れ替わるのを防ぐ |
| バックアップ、自動保存 | 世代内のファイルは保存時の内容とハッシュを維持する。復元すると版 1 のファイルに戻り、読み込み時に変換する |
| 出力済みの Elements・Atlas | 開く・取り込むときに変換し、取り込み先には版 2 で保存する。出力先は自動更新せず、再出力時に置換として扱う |

- 版はファイルごとに判定するため、一つの複合スプライトに版 1 と 2 が混在してもよい。版 1 の色は 8 桁だけを許可し、6 桁はエラーとする。
- validate は版 1 のファイルを OUTDATED_FORMAT で警告する。`migrate` はプロジェクトフォルダ内の版 1 をまとめて版 2 に変換する。[AI コマンド仕様 第 2 節](03-AiCommands.md)を参照。
- 変更前の SpriteMaster は版 2 を Schema エラーとして拒否するため、新しいデータを旧表記と誤読しない。
- 色名、イベント名、イベントの値に色と同じ形の文字列があっても変換しない。Project、Editor、SpriteAtlas、SpriteSheet、管理・復旧記録は色を含まないため版 1 のままとする。

## 3. 複合スプライト

`Players/Player00/Player00.json` の例。新規作成時は同じヘッダー、name、blendMode が Alpha、useGroupOpacity が false、空の elements 配列で保存する。

ルート直下の `name` は画面に示す名前（1～100 文字、日本語可、制御文字は不可）、`memo` は説明（1000 文字以内、改行可）。パーティクルも同じ。フォルダ名とは独立し、移動・改名や複製では変えない。GUI の新規作成では name を必須とし、CLI で省くとフォルダ名を入れる。0.8.2 までのデータには name がないため、形式上は任意とし、省略時はフォルダ名を示す。memo は空なら項目ごと省く。エクスポートした定義にも残すが、再生には使わない。

ルート直下の `blendMode` は Alpha または Additive。省略時は Alpha。正式保存時は明記する。Additive は各要素の発光量を足す。GroupAdditive は将来候補。プレビューの一時指定は保存しない。

ルート直下の `useGroupOpacity` は複合スプライト全体のグループ透過を選ぶ真偽値。省略は false と解釈し、新規作成・正式な書き出しでは明記する。読み込んだだけでは書き換えない。true では全要素の合成後に実行時の不透明度を 1 回だけ適用する。数値の不透明度は保存しない。要素やアニメーションの項目には含めない。

```json
{
	"type": "CompositeSprite",
	"formatVersion": 2,
	"name": "主人公",
	"memo": "最初に操作するキャラクター",
	"blendMode": "Alpha",
	"useGroupOpacity": false,
	"elements": [
		{
			"id": "Root",
			"parentId": null,
			"image": null,
			"size": { "width": 0, "height": 0 },
			"anchor": { "x": 0.5, "y": 0.5 },
			"pivot": { "x": 0.5, "y": 0.5 },
			"position": { "x": 0, "y": 0 },
			"rotation": 0,
			"scale": 1,
			"color": "#FFFFFFFF",
			"visible": true,
			"flipX": false,
			"flipY": false,
			"priority": 0
		},
		{
			"id": "Body",
			"parentId": "Root",
			"image": "Body",
			"size": { "width": 24, "height": 32 },
			"anchor": { "x": 0.5, "y": 0.5 },
			"pivot": { "x": 0.5, "y": 0.5 },
			"position": { "x": 0, "y": 0 },
			"rotation": 0,
			"scale": 1,
			"color": "#FFFFFFFF",
			"visible": true,
			"flipX": false,
			"flipY": false,
			"priority": 0
		},
		{
			"id": "Head",
			"parentId": "Body",
			"image": "Head",
			"size": { "width": 24, "height": 24 },
			"anchor": { "x": 0.5, "y": 1 },
			"pivot": { "x": 0.5, "y": 0 },
			"position": { "x": 0, "y": -2 },
			"rotation": 0,
			"scale": 1,
			"color": "#FFFFFFFF",
			"visible": true,
			"flipX": false,
			"flipY": false,
			"priority": 1
		}
	]
}
```

要素の全項目が必須。新規作成時の既定値と読み込み時の欠落を区別する。

| 項目 | 意味・型 | 新規作成時 |
| --- | --- | --- |
| id | 複合スプライト内で一意の ID | 画像名などから採番 |
| parentId | 親 ID。null は画面を親とする | null |
| image | PNG 参照名または null | 画像なしは null |
| size | width、height は非負実数 | 画像の寸法、画像なしなら (0, 0) |
| anchor / pivot | x、y は実数。anchor だけ各軸 0～1 | 各 (0.5, 0.5) |
| position | 相対位置 x、y | (0, 0) |
| rotation / scale | 相対角度は実数の度、拡縮は非負実数 | 0 / 1 |
| color | 乗算色 | #FFFFFFFF |
| visible / flipX / flipY | 表示、左右・上下反転の真偽値 | true / false / false |
| priority | 同じ親の兄弟間で比較する符号付き整数 | 0 |

- 位置・回転・拡縮は要素の直下に置く。画像なし、または幅か高さが 0 なら自身の画像だけを描画しない。子の変換は継続する。visible が false なら子孫も非表示。PNG 自体の各辺は 8 以上の 8 の倍数。
- 全 ID を先に登録してから親を解決する。親より先に子があってもよい。親の欠落・自己参照・循環は禁止。親から子への深さ優先保存を推奨し、ルート同士も含めて兄弟間の相対順を必ず保つ。
- 同じ親では大きい priority が手前で、同値なら配列の後が手前。0 以上の子は親より手前、負の子は奥。各枝を一まとまりにし、全体でソートしない。
- 全体のブレンド色、係数、不透明度、PixelSnap、描画フィルタは実行時指定。基本姿勢には保存しない。

### 3.1. アトラス参照

出力された CompositeSprite のトップレベルに、次の 2 項目を必ず対で指定する。単体方式および制作元では両方とも省略し、従来の Elements/{image}.png を使う。別の方式フラグは設けない。片方だけ、null、空文字、パス、拡張子付きの値は不正。

| 項目 | 同階層の参照先 |
| --- | --- |
| atlas_image | 指定名に .png を付ける |
| atlas_rects | 指定名に .json を付ける |

例は Player00.json。画像名 Eye は以前と同じで、アニメーションの image キーで Body へ切り替えることもできる。

```json
{
	"type": "CompositeSprite",
	"formatVersion": 2,
	"blendMode": "Alpha",
	"useGroupOpacity": false,
	"atlas_image": "Player00_Atlas",
	"atlas_rects": "Player00_Atlas",
	"elements": [
		{
			"id": "Face", "parentId": null, "image": "Eye",
			"size": { "width": 8, "height": 8 },
			"anchor": { "x": 0.5, "y": 0.5 }, "pivot": { "x": 0.5, "y": 0.5 },
			"position": { "x": 0, "y": 0 }, "rotation": 0, "scale": 1,
			"color": "#FFFFFFFF", "visible": true, "flipX": false, "flipY": false, "priority": 0
		}
	]
}
```

Player00_Atlas.json の例。既定の上限 2048 で、外周込みの Body（130×66）を左上、Eye（10×10）をその右に置く。使用範囲は 140×66、Player00_Atlas.png は 144×72。PowerOfTwo 指定ならこの例の配置は同じで PNG は 256×128 になる。

```json
{
	"type": "SpriteAtlas",
	"formatVersion": 1,
	"sizeMode": "MultipleOf8",
	"mipmaps": false,
	"rects": [
		{ "image": "Body", "x": 1, "y": 1, "width": 128, "height": 64 },
		{ "image": "Eye", "x": 131, "y": 1, "width": 8, "height": 8 }
	]
}
```

- sizeMode は出力時に解決した方式（MultipleOf8 または PowerOfTwo）。mipmaps は false 固定。出力時は両方を明記し、旧形式で省略時は MultipleOf8、false と扱う。ランタイムの取り込み時にもミップマップを無効にする。
- rects は 1 件以上。[基本仕様書第 8 章](01-Specification.md) の配置順で記録する。外周付きの配置では各領域の x + width + 1 と y + height + 1 の最大値を方式ごとに切り上げ、PNG の実寸と上限を別途照合する。空の Elements は単体方式のみ出力できる。
- image は拡張子なしの元 PNG 名で一意。x、y は画像左上原点（右・下が正）の元画素領域の左上で各 1 以上。width、height は元 PNG の整数寸法で外周を除く。幅 W、高さ H のアトラスでは x + width + 1 ≤ W、y + height + 1 ≤ H とする。出力対象が 1 枚の場合は rects を 1 件とし、x = y = 0、width と height はアトラス PNG と同じ元寸法とする。外周もサイズ方式による切り上げも適用しない。従来の外周付き 1 枚の表も読み込める。
- Schema 検証後、名前の重複、外周込みでの範囲外・重なり、出力時の元 PNG との対応と外周画素、上限を検査する。定義と出力対象の全アニメーションの null 以外の画像名が必ず 1 件に解決できることを確認する。欠落時はエラー。Elements への暗黙の切り替えは行わない。
- ランタイムでは基本画像も切り替えキーの value も同じ image 索引で解決し、null は画像なしのまま扱う。左下原点の UV は U が x/W ～ (x+width)/W、V が 1−(y+height)/H ～ 1−y/H。Unity 等の左下原点のピクセル矩形なら (x, H−y−height, width, height)。外周を表示せず、表示サイズ・ピボットは各要素やキーの値を使う。

### 3.2. 出力管理記録

両方式とも成功時だけプロジェクトフォルダの `.SpriteMaster/Exports/{出力先識別子}.json` に保存する。出力先識別子は実体を解決した絶対パスを / 区切り、末尾区切りなしに統一し、Windows では小文字化した output の UTF-8 バイト列の SHA-256（小文字 64 桁）。制作データの revision と配布物には含めない。

```json
{
	"type": "ExportManifest",
	"formatVersion": 1,
	"source": "Players/Player00",
	"output": "d:/build/player00",
	"format": "Elements",
	"files": [
		{"path":"Player00.json","hash":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
		{"path":"Elements/Body.png","hash":"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
	]
}
```

hash は各成果物の保存バイト列の SHA-256（例は仮値）。source はプロジェクトフォルダ相対。files は出力先相対で実際に生成した全ファイルを 1 回ずつ列挙する。Schema に加え、出力先識別子・実際の出力先・制作元の一致、パスの一意性、定義名、方式別の構成を検査する。直下には定義 1 件、任意の Animation.json 1 件と、Atlas 時のみ同名に _Atlas を付けた PNG・JSON の対を許す。Elements 配下は Elements 方式専用。Animations は両方式で任意。絶対・親参照・リンク経由で管理範囲を逸脱するファイル操作を拒否する。

再構築では第 8.7 節の照合で一致したファイルだけを記録する。必須構成とパスの検査は通常時と共通。不一致のアニメーションや単体 PNG は記録に含めない。一括出力は出力先ごとに独立した記録を使う。 差分出力では変更なしのファイルも記録に残す。移動・改名時は基本仕様書第 8.9 節に従い source と lastExports のキーを移し、旧成果物の名前と hash は保持する。旧 output と新 source の末尾名が異なる履歴では出力先の再確認が必要。

### 3.3. 前回の出力設定

個人用 Settings.json の lastExports はプロジェクトフォルダ相対の複合スプライトパスをキーとする。各値は [LastExport](../sprite_master/schema/LastExport.schema.json) で検証する。これは内部設定の部分 Schema であり、独立した交換ファイルではない。例として Players/Player00 の値を示す。

```text
{
	"output": "d:/build/player00",
	"format": "Atlas",
	"usedOnly": true,
	"sizeMode": "MultipleOf8",
	"animations": "All"
}
```

animations は全選択時に "All"、個別選択時に拡張子なしの名前の配列、全解除時に []。初期状態は All。sizeMode は Elements では省略する。無効な履歴は使用せず設定画面に戻る。制作データ・管理記録・AI の既定値には影響しない。

## 4. アニメーション

`Players/Player00/Animations/Walk.json`。要素ごとに 1 トラック、項目ごとに独立したキー配列を持つ。初期状態はヘッダーと空の tracks。name、memo、events、durationFrames は任意。ファイル名の本体（この例では Walk）がアニメーションの ID で、参照と操作の指定に使う。`name` は GUI に示す名前（1～100 文字、日本語可、制御文字は不可。省略時は ID を示す）、`memo` は説明（1000 文字以内、改行可）で、再生には使わない。

```json
{
	"type": "Animation",
	"formatVersion": 2,
	"name": "歩く",
	"memo": "右向きの歩行。60 フレームで 1 周する",
	"durationFrames": 60,
	"tracks": [
		{
			"elementId": "Body",
			"position": [
				{ "frame": 0, "x": 0, "y": 0, "ease": "Linear" },
				{ "frame": 15, "x": 0, "y": 2, "ease": "OutQuad" },
				{ "frame": 30, "x": 0, "y": 0, "ease": "InQuad" }
			]
		},
		{
			"elementId": "Head",
			"rotation": [
				{ "frame": 0, "value": 0, "direction": 0, "ease": "Linear" },
				{ "frame": 15, "value": 10, "direction": 1, "ease": "InOutQuad" },
				{ "frame": 30, "value": -10, "direction": -1, "ease": "InOutQuad" },
				{ "frame": 60, "value": 0, "direction": 0, "ease": "InOutQuad" }
			],
			"scale": [{ "frame": 0, "value": 1, "ease": "Linear" }],
			"color": [{ "frame": 0, "value": "#FFFFFFFF", "ease": "Linear" }],
			"size": [{ "frame": 0, "width": 24, "height": 24, "ease": "Step" }],
			"image": [
				{ "frame": 10, "value": null },
				{ "frame": 20, "value": "HeadSmile" }
			],
			"visible": [{ "frame": 0, "value": true }],
			"flipX": [{ "frame": 0, "value": false }],
			"flipY": [{ "frame": 0, "value": false }],
			"priority": [{ "frame": 0, "value": 1 }]
		}
	],
	"events": [
		{ "frame": 15, "name": "Footstep", "value": "Left" },
		{ "frame": 15, "name": "Sound", "value": "001" },
		{ "frame": 45, "name": "Footstep", "value": "Right" },
		{ "frame": 60, "name": "着地", "value": "" }
	]
}
```

### 4.1. トラックの保存と補間

- tracks は必須。elementId は 1 トラックに必須で、同じ ID の複数トラックは禁止。各項目をフレーム昇順に保存し、同一項目内の同時刻重複を禁止する。空の項目配列を除き、キーが残らないトラックも省く。
- 全キーに非負整数の frame と次表の値が必須。ease と direction はAnimation 読み込み時に省略でき、正式保存で既定値を明記する。操作入力では既存キーの省略項目を維持し、新規キーには [AI コマンド仕様](03-AiCommands.md) の作成規則を適用する。GUI の「前の Ease を引き継ぐ」は新規編集時だけに適用する。
- 項目省略はキーなし。フレーム 0 の指定だけ基本姿勢を上書きする。最初のキーまでは初期値から、以降は同じ項目の前のキーから到着側の [Ease](06-Easing.md) で補間し、最終値を維持する。即時切り替え項目では到着時まで前の値を維持する。

| 項目 | frame 以外の必須値 | 省略時の補間指定 |
| --- | --- | --- |
| position | x、y は実数 | Linear |
| rotation | value は度単位の実数、周回も保持 | Linear、direction は 0（自動）。1 は左、−1 は右 |
| scale | value は非負実数 | Linear |
| color | value は乗算色を置き換える色文字列 | Linear |
| size | width、height は非負実数 | Step |
| image | value は画像名または null | 即時切り替え |
| visible / flipX / flipY | value は真偽値 | 即時切り替え |
| priority | value は符号付き整数 | 即時切り替え |

例の Head はフレーム 10 から 20 未満まで画像を描かず、子孫は表示できる。20 で HeadSmile を表示する。画像切り替えだけでは表示サイズを変更しない。要素を削除しても対象トラックは保持し、参照先がなければ警告して再生時にスキップする。

### 4.2. 再生尺とイベント

- durationFrames の省略は全キー（欠落参照も含む）とイベントの最大フレーム番号から自動算出する指定で、空なら 0。明示値は最大値以上の非負整数。明示した 0 は固定長 0 なので、フレーム 1 以降の追加には延長確認が必要。保存時に省略と明示値を相互変換しない。
- 60 fps 基準で再生位置は小数可。尺 0 は初期姿勢表示のみ。ループ指定は保存しない。ループ時には終端の姿勢を表示せず、終端イベントを通知してから次の 0 のイベントを通知する。
- events は空なら省略可。frame は非負整数、name は空でない文字列、value は空文字も許す文字列でいずれも必須。数字だけでも文字列のまま保持する。GUI で空名を確定すると削除、ファイル内の空名はエラー。
- フレーム昇順で安定ソートし、同時刻は登録順。イベント名の繰り返し、完全に同じレコードの複数登録も許可する。例の 15 では Footstep、Sound の順に通知する。

## 5. パレット

`Palettes/Hero16.json` の例。最大 16 色のうち 4 色だけを書いている。省略した残りは、無名の #00000000 とみなす。ツールは全 16 色を書き出す。

```json
{
	"type": "Palette",
	"formatVersion": 2,
	"name": "主人公 16 色",
	"memo": "主人公と味方に使う",
	"maxColors": 16,
	"colors": [
		{ "name": "透明", "color": "#00000000" },
		{ "name": "Outline", "color": "#FF182640" },
		{ "name": "Base", "color": "#FFE88868" },
		{ "name": "Highlight", "color": "#FFFFE0A0" }
	]
}
```

ファイル名の本体（この例では Hero16）がパレットの ID で、参照と操作の指定に使う。ルート直下の `name` は GUI に示すパレット名で、任意（1～100 文字、日本語可、制御文字は不可）。省略時は ID を示す。`memo` は GUI に示すパレット説明で、任意（1000 文字以内、改行可）。

maxColors は 4、16、64、256 のいずれか。colors は必須で空配列可。不足する色は、読み込み時に無名の #00000000 で埋める。先頭（0 番）は #00000000 に固定する。0 番が透明でない定義は、[基本仕様書 第 6.4 節](01-Specification.md#64-キャンバスとパレット) に従って直してから使う。全種類合計でプロジェクトフォルダごとに 256 セットまで。colors の name（色名）は必須で空文字も可。空でない色名の重複は禁止する。同じ RGBA と 0 番以外の透明色も保存できるが、使えない色として描画から除く。

## 6. 共有編集設定

`Players/Player00/Editor.json` は任意。ヘッダー以外は省略できる。GUI と AI は共有設定を使い、ランタイムは読み込まない。

```json
{
	"type": "Editor",
	"formatVersion": 1,
	"palette": {
		"name": "Hero16",
		"mode": "Warning",
		"dithering": "None"
	},
	"locks": {
		"elements": ["Head"],
		"images": ["HeadSmile"],
		"fields": { "Body": ["size", "anchor"] }
	},
	"referenceImage": null
}
```

| 項目 | 意味・省略時の扱い |
| --- | --- |
| palette.name | 共通パレットの ID。キー名は以前のデータと合わせて name のままとし、パレット名（表示用）は入れない。null または未関連付けならパレットなし |
| palette.mode | None（制限なし、既定）、Warning、Nearest |
| palette.dithering | None（既定）、Bayer2x2、Bayer4x4、Bayer8x8、FloydSteinberg |
| locks.elements / locks.images | 要素 ID と PNG 参照名の独立した配列。省略時は空。画像ロックは共有元すべてに適用 |
| locks.fields | 要素 ID ごとに、画面の基本値の欄で入力を止める項目の配列。項目は position、size、anchor、pivot、rotation、scale、priority。記録のない要素は size、anchor、pivot、priority をロックする。空の配列は全項目のロックなし。画面での誤操作だけを防ぎ、AI のコマンドは制限しない |
| referenceImage | 参照画像のパス文字列または null。省略時はなし |

- **ファイルなし**の場合は既定設定。ファイルが存在するのに破損・不正・未対応版の場合は警告して読み取り専用で開き、AI も通常の書き込みは禁止する。ロックなしと解釈しない。明示的な復旧操作で初期化できる。
- 個人用設定の .SpriteMaster/Settings.json には最後の選択要素、選択アニメーション、フレーム、展開状態、一時非表示、ソロ、ボーン・ピボット・アンカー表示、オニオンスキンなどを保存する。これらの変更では共有ファイルを更新しない。

## 7. プロジェクト設定

ルート直下の `{プロジェクトフォルダ名}.sm.json` は任意。ヘッダー以外は省略可。

- フォルダと同名のファイルを使う。なければ、フォルダの改名やコピーに備え、1 つだけある `*.sm.json` をその名前のまま使う。同名がなく 2 つ以上あればエラーとする。
- どちらもなければ、0.8.1 までの名前 `SpriteMaster.json` を読む。設定を保存するときに `{プロジェクトフォルダ名}.sm.json` へ替え、以前のファイルを除く。
- name は画面に示すプロジェクト名（1～100 文字、日本語可）。省略時はフォルダ名を示す。
- memo はプロジェクトの説明（1000 文字以内、改行可、任意）。
- savedAt は、プロジェクトを最後に保存した日時（UTC、秒まで）。GUI と AI のどちらでも、制作データ、共通パレット、設定を正式保存するたびに、同じ保存の中で自動で書く。SetProject では変えられない。管理ファイルがないか以前の名前なら書かない。保存のたびに変わるため、設定としては扱わず、revision にも含めない。記録がなければ、画面では管理ファイルの更新日時を示す。

プレビュー設定の優先順はコマンド引数、ファイル、組み込み既定値。以下の preview は組み込み既定値と同じ。defaults は新規作成用の設定例。

```json
{
	"type": "Project",
	"formatVersion": 1,
	"name": "スライムの冒険",
	"memo": "横スクロールのアクションゲーム用。",
	"savedAt": "2026-12-27T01:23:45Z",
	"preview": {
		"width": 384,
		"height": 216,
		"scale": 1,
		"pixelSnap": true,
		"filter": "Nearest"
	},
	"atlasSizeMode": "MultipleOf8",
	"limits": {
		"maxImageWidth": 2048,
		"maxImageHeight": 2048,
		"maxElements": 4096,
		"maxParticles": 10000,
		"maxDurationFrames": 216000,
		"maxAtlasDimension": 2048,
		"maxAtlasReadDimension": 16384,
		"maxSheetDimension": 16384,
		"maxPreviewDimension": 16384
	},
	"defaults": {
		"palette": "Hero16",
		"paletteMode": "Warning",
		"imageWidth": 16,
		"imageHeight": 16,
		"elementPriority": 0,
		"animationEase": "Linear"
	}
}
```

- preview の幅・高さは GUI のプレビューの解像度にも使う（未設定のとき GUI は 1920×1080）。幅・高さは正の整数、倍率は正の実数。filter は Nearest または Bilinear。論理画面で配置し倍率は描画時に適用する。
- atlasSizeMode はアトラス出力時の既定方式。MultipleOf8（既定）は各辺を 8 の倍数に、PowerOfTwo は各辺を 2 の累乗に切り上げる。今回の出力で上書きできる。既存の成果物は変更しない。
- limits は任意で項目ごとに上例を既定値とする。maxImageWidth と maxImageHeight は単体 PNG 各辺の上限で 8 以上の 8 の倍数。maxElements は 1 複合スプライトの全要素数または 1 パーティクルの全パーツ数、maxParticles は 1 挙動で同時に存在し得る粒子数、maxDurationFrames は明示・自動の両方で終端番号 F の上限。maxAtlasDimension は切り上げ後のアトラスの各辺（16 以上の整数、既定 2048）。10～15 は設定エラーとする。maxSheetDimension はシート全体、maxPreviewDimension はプレビュー出力の各辺の上限。いずれも上限値と等しければ許可する。
- maxAtlasReadDimension は外部アトラス読み込み時の各辺上限（16 以上の整数、既定 16384）。出力上限以上を必須とし同値を許可する。標準 Schema では任意の項目間比較を行えないため、Project 読み込み時と SetProject の更新後に既定値を含めた実効値同士を検査する。
- Schema は設定値を検査する。実データや操作結果が解決済み上限内かは GUI と CLI で別途検査する。寸法・個数の積と必要メモリも確保前に検査する。出力専用の透明 1×1 セルは許可する。
- defaults は新規作成時だけ使用し、読み込み時の省略値や既存データを変更しない。画像寸法は各辺 8 以上の 8 の倍数。palette は名前または null、paletteMode は第 6 章と共通。elementPriority は符号付き整数。animationEase は新規補間キー用で、サイズの既定 Step は維持する。

## 8. AI 一括入力

`operations.json` の例。対象はコマンド引数で指定する。例では `Players/Player00` の Body に対し、左上の連結領域を透明にして、(2, 2) から 12×12 の赤い矩形を塗る。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "Fill", "x": 0, "y": 0, "color": "#00000000" },
		{ "type": "Rectangle", "x": 2, "y": 2, "width": 12, "height": 12, "color": "#FFFF0000", "filled": true }
	]
}
```

配列は 1 件以上。[AI コマンド仕様](03-AiCommands.md) 第 5 節の 133 種を受け付ける。この例では `apply Players/Player00 --image Body --input operations.json` の画像指定を使う。配列順で直前の結果を使い、失敗時は全体を取り消す。事前確認と終了コードは [基本仕様書の第 7.3 節](01-Specification.md) に従う。

操作ごとに参照、ロック、画像指定の解決、バッファの存在、色マップの行幅と文字定義、キー時刻の重複、イベントの添字と expectedName を検査する。DrawIndexedMap は行幅を揃え、各整数が指定パレットの使える色を指すことを確認する。null は元の画素を維持する。変更後のデータにも第 9 節を適用する。

### 8.1. SpriteSheet

書き出したフレームの配置を表す。パーツ単位の SpriteAtlas とは別種別。image は同じフォルダの PNG ファイル名。frames は採取順で、frame は元のフレーム番号。パーティクルの挙動では採取順の番号とし、time に秒数を加える。各矩形は左上原点の出力ピクセル単位。全コマが共通寸法に一致し、列数に従い左上から行優先で並び、PNG 内に収まることを別途検査する。

```json
{
	"type": "SpriteSheet",
	"formatVersion": 1,
	"image": "Walk.png",
	"frameWidth": 64,
	"frameHeight": 64,
	"columns": 2,
	"frames": [
		{ "frame": 0, "x": 0, "y": 0, "width": 64, "height": 64 },
		{ "frame": 5, "x": 64, "y": 0, "width": 64, "height": 64 }
	]
}
```

### 8.2. 保存中の復旧記録

プロジェクトフォルダ内の `.SpriteMaster/Transactions/{id}/` に置く。id は処理ごとに一意。Original と Modified の下にルート相対の構造で退避ファイルと変更後ファイルを置く。入力例はファイル追加を示す。ハッシュ値は書式例。

```json
{
	"type": "Transaction",
	"formatVersion": 1,
	"id": "Save001",
	"state": "Prepared",
	"files": [
		{
			"path": "Players/Player00/Elements/Heart.png",
			"originalHash": null,
			"modifiedHash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
		}
	]
}
```

各ハッシュは当該ファイルの生バイト列の SHA-256。null は不存在を示し、削除時は modifiedHash が null。改名は旧パスの削除と新パスの追加で記録する。ルート外、内部管理領域、重複パス、id とフォルダの不一致を拒否する。復旧時は記録の構造・パス・退避内容の一致を検査してから基本仕様書の保存手順に従う。通常の制作データ探索、revision、ランタイム出力には含めない。

#### 8.2.1. エクスポートの復旧記録

基本仕様書第 8.10 節に従い、プロジェクトフォルダ内の `.SpriteMaster/ExportTransactions/{id}/` に置く。id は処理ごとに一意。出力先ごとに第 3.2 節の output とその識別子 outputId、変更対象 files を保持する。対象は変更がある出力先だけとする。例は管理記録のみの新規作成を示し、識別子とハッシュは書式例。

```json
{
	"type": "ExportTransaction",
	"formatVersion": 1,
	"id": "Export01",
	"state": "Applying",
	"outputs": [
		{
			"output": "d:/build/player00",
			"outputId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			"files": [
				{"path":"@manifest","originalHash":null,"modifiedHash":"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
			]
		}
	]
}
```

path は成果物の出力先相対パス。予約値 @manifest だけはプロジェクトフォルダ内の .SpriteMaster/Exports/{outputId}.json を指す。退避先は Original/{outputId}/{path} と Modified/{outputId}/{path}。ハッシュは各時点の保存バイト列の SHA-256、null は不在で退避不要。両方 null、同一ハッシュ、重複パス、重複出力先を禁止する。復旧前に id とフォルダ名、正規化した出力先と識別子、前後の管理記録と各成果物の対応・退避のハッシュを照合し、リンクや範囲外の参照を拒否する。

### 8.3. 描画検証

プロジェクトの `ai_temporary/tests/Reference/{分類}/{ケース名}/` に Reference.json、入力スプライト一式、必要なアニメーション、確認済みの正解 PNG を置く。これは将来作成する検証データの仕様。分類は Transform、AnchorPivot、Rotation、Flip、Priority、Animation、AlphaBlend、PixelSnap とする。

例は親の位置 (100,100)、回転 90 度、拡縮 2、子の相対位置 (10,0)、回転 30 度、拡縮 0.5、親ピボットと子アンカーが中心の場合。反転はなく、子のピボット位置は (100,120) となる。

```json
{
	"type": "RenderReference",
	"formatVersion": 2,
	"sprite": "Character",
	"animation": null,
	"frame": 0,
	"loop": false,
	"screen": { "width": 384, "height": 216 },
	"scale": 1,
	"filter": "Nearest",
	"pixelSnap": false,
	"opacity": 1,
	"blendFactor": 0,
	"blendColor": "#FFFFFFFF",
	"expectedGroupOpacity": false,
	"expectedImage": "Expected.png",
	"expectedElements": [
		{ "elementId": "Arm", "pivot": { "x": 100, "y": 120 }, "rotation": 120, "scale": 1, "visible": true }
	],
	"tolerance": { "position": 0.0001, "rotation": 0.0001, "scale": 0.000001, "channel": 0 }
}
```

- sprite はケース内の相対フォルダ、expectedImage は同じケース直下の PNG。参照先の存在とケース外への脱出がないことを検査する。animation が null の場合は基本姿勢、frame は 0、loop は false。指定時は 60 fps 基準の評価時刻を使う。
- expectedElements の ID は存在し、重複しないこと。pivot は画面左下原点の論理座標で、倍率・PixelSnap 適用前の累積変換後の位置。回転は度、scale は累積値、visible は親を含む実効値。座標の各軸・角度・拡縮は丸め前の絶対差が各許容値以下、表示状態は完全一致とする。
- 通常は画面全体を透明背景、補助表示なしで出力する。正解 PNG と同寸法を要求し、全画素の各 RGBA 成分差が channel 以下なら合格。例の許容値は当該ケース用で、共通の固定値ではない。
- opacity、blendFactor、blendColor は検証実行時の指定で、省略時は順に 1、0、#FFFFFFFF。expectedGroupOpacity は任意で、入力定義から読み取った useGroupOpacity の実効値を照合する。描画方式を上書きしない。
- AlphaBlend の検証では不透明な 2 枚を透明背景上で重ね、opacity を 0.5 にする。単独画素の A は両方式とも 128、重複画素は false で 191、true で 128。補間の検証には不透明赤と透明黒の中点を含める。PixelSnap の検証では丸め前の論理位置と描画後の PNG を分けて検査する。
- expectedBlendMode は入力定義の実効値（Alpha または Additive）を照合する。任意の guiPreview はプレビュー用の検証条件で、blendMode は一時指定、省略時は保存値に従う。background は不透明 RGBA、Black、White、Gray、Checker、またはケース内の相対パスを持つ `{"image":"Stage.png"}`。背景合成後の正解 PNG と比較する。外部背景を制作データには含めない。
- 任意の expectedBounds は AI の bounds 応答の data と同形。mode は geometry または visible。bounds は整数の x、y、width、height、または対象なしの null。背景を含めない。hitTests は任意の非空配列で、論理座標 x、y、includeTransparent と手前順の elementIds を検査する。候補なしは空配列。

以下は GUI の加算を確認する条件例。左下 (−8,0) にある 16×16 の画像の透明余白を含める。ファイル名は将来用意する検証データの例。

```json
{
	"type": "RenderReference",
	"formatVersion": 2,
	"sprite": "Spark",
	"animation": null,
	"frame": 0,
	"loop": false,
	"screen": { "width": 384, "height": 216 },
	"scale": 1,
	"filter": "Nearest",
	"pixelSnap": true,
	"opacity": 0.5,
	"guiPreview": { "blendMode": "Additive", "background": "#FF000000" },
	"expectedImage": "SparkOnBlack.png",
	"expectedElements": [
		{ "elementId": "Light", "pivot": { "x": 0, "y": 8 }, "rotation": 0, "scale": 1, "visible": true }
	],
	"expectedBounds": { "mode": "geometry", "bounds": { "x": -8, "y": 0, "width": 16, "height": 16 } },
	"hitTests": [
		{ "x": 7.5, "y": 0.5, "includeTransparent": false, "elementIds": [] },
		{ "x": 7.5, "y": 0.5, "includeTransparent": true, "elementIds": ["Light"] }
	],
	"tolerance": { "position": 0, "rotation": 0, "scale": 0, "channel": 0 }
}
```

## 9. 検証と診断

Schema は JSON Schema Draft 2020-12。ファイルごとに種別と版を確認し、該当 Schema で構造を検証する。これだけでは複数項目・ファイルにまたがる制約を保証できない。GUI と AI は次の検査も行う。診断にはファイル、対象項目、理由を含める。

| 判定 | 検出する内容 | 動作 |
| --- | --- | --- |
| Error | 構文不正、重複キー、必須値欠落、型・範囲・種別・版の不正、未知の項目・Ease、空イベント名 | 不正な状態での通常保存を禁止。可能な範囲で読み取り専用表示 |
| Error | ID 重複、親の欠落・循環、参照 PNG の欠落・寸法違反、重複トラック、同一項目の同時刻重複、明示尺超過、パレットの上限・色名の重複違反 | 参照解決や内容検証で報告し、通常保存を禁止 |
| Warning | 規則に合わせて上限か色を変えて読み込んだパレット、削除された要素を指すトラック、欠落パレット、未使用 PNG、ループ時に表示されない終端 Step | 読み込み・保存を許可し、警告一覧へ。終端の診断はループ指定時に行う |
| Info | 未使用パレット | 操作を制限しない |

例として `positon` は未知のキーで Error。同じフレームの位置と回転は共存できるが、位置キーが 2 件あれば Error。同一イベント 2 件は有効で、登録順に両方通知する。

### [Particle](../sprite_master/schema/Particle.schema.json)

項目の意味、参照と範囲の検査、再生の計算規則は [パーティクル仕様書](05-ParticleSpecification.md) に従う。制作対象の種類は同名 JSON の type で判別する。

```json
{
	"type": "Particle",
	"formatVersion": 2,
	"elements": [
		{
			"id": "Spark", "image": "Spark",
			"size": { "width": 8, "height": 8 }, "pivot": { "x": 0.5, "y": 0.5 },
			"rotation": 0, "scale": 1, "color": "#FFFFFFFF", "flipX": false, "flipY": false
		}
	],
	"behaviors": [
		{
			"id": "Pop", "duration": 0.5, "loop": false, "warmupTime": 0, "simulationSpace": "Local",
			"random": { "mode": "Fixed", "seed": 12345 },
			"emitters": [
				{
					"id": "Spark", "elementId": "Spark", "blendMode": "Additive",
					"emission": { "startTime": 0, "endTime": 0, "rate": 0, "bursts": [{ "time": 0, "count": 32 }] },
					"offset": { "x": 0, "y": 0 },
					"shape": { "type": "Point" },
					"initial": {
						"lifetime": { "min": 0.4, "max": 0.8 },
						"directionMode": "Outward", "direction": 0, "spread": 0,
						"speed": { "min": 60, "max": 140 },
						"rotation": { "min": 0, "max": 0 },
						"angularVelocity": { "min": 0, "max": 0 },
						"scale": { "min": 1, "max": 1 },
						"color": { "min": "#FFFFFFFF", "max": "#FFFFFFFF" }
					},
					"forces": {
						"gravity": { "x": 0, "y": -200 },
						"drag": { "min": 1, "max": 1 },
						"radialAcceleration": { "min": 0, "max": 0 },
						"tangentialAcceleration": { "min": 0, "max": 0 }
					},
					"orientation": "Velocity",
					"scaleOverLife": [],
					"colorOverLife": [{ "time": 1, "value": "#00FFFFFF", "ease": "InQuad" }],
					"animation": null
				}
			]
		}
	]
}
```

### [Generation](../sprite_master/schema/Generation.schema.json)

```json
{
	"type": "Generation",
	"formatVersion": 1,
	"id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
	"kind": "Backup",
	"createdAt": "2026-12-18T00:00:00Z",
	"target": "Blue",
	"originalTarget": "Blue",
	"files": {
		"Blue.json": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
	},
	"dependencies": {}
}
```

### [MoveTransaction](../sprite_master/schema/MoveTransaction.schema.json)

```json
{
	"type": "MoveTransaction",
	"formatVersion": 1,
	"id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
	"state": "Prepared",
	"source": "Blue",
	"destination": "Azure",
	"files": [
		{
			"path": "Blue/Blue.json",
			"originalHash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
			"modifiedHash": null
		},
		{
			"path": "Azure/Azure.json",
			"originalHash": null,
			"modifiedHash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
		}
	]
}
```

Generation は .SpriteMaster/Generations/{id}/Generation.json。Data/ 以下に originalTarget 時点の対象相対ファイルを保持し、files と dependencies は生バイトの SHA-256。改名後は target のみ追従する。MoveTransaction は制作側の Transaction.json と同じ状態遷移を使い、管理情報のパスは @settings、@export/{64桁の出力ID}、@generation/{32桁の世代ID} だけを内部解決する。通常の Transaction からの管理領域書き込みは禁止。

### [ImageTransaction](../sprite_master/schema/ImageTransaction.schema.json)

描画済み画像の新規出力専用。ExportTransaction と同じ状態遷移で復旧し、変更前は必ず不存在。作成後の内容が異なる場合は削除せず停止する。

```json
{
	"type": "ImageTransaction",
	"formatVersion": 1,
	"id": "example",
	"state": "Prepared",
	"outputs": [
		{
			"output": "d:/build",
			"outputId": "24b75b0dc7c08189ebc9f8bbd678241c23cfdc37b442a9b727600a98f4e17f75",
			"files": [
				{
					"path": "Walk_000005.png",
					"originalHash": null,
					"modifiedHash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
				}
			]
		}
	]
}
```
