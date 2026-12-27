# SpriteMaster パーティクル仕様書

**状態：仕様は 2026-12-19 に承認済み。** [P8 作業計画](records/P8Plan.md) に沿って実装した。承認時に確定した事項は第 12 節にまとめる。

本書は [基本仕様書](01-Specification.md) に追加する機能だけを定める。記載のない規則（PNG、パレット、色空間、補間、履歴、保存、排他、復旧）は複合スプライトと同じとする。

## 1. 用語と位置付け

| 用語 | 意味 |
| --- | --- |
| プロジェクトフォルダ | 全制作対象を管理する最上位フォルダ。基本仕様書と同じもの。例は Samples/Standard。パレットなどを共有する |
| 制作対象のフォルダ | 複合スプライトフォルダまたはパーティクルフォルダ。1 件分のデータを持ち、種類はどちらか一方になる |
| 分類フォルダ | 制作対象をまとめる任意の親フォルダ |
| パーツ | パーティクルが使う単体スプライトの定義。JSON では `elements`。親子関係を持たない |
| 粒子 | 再生中に発生する 1 個の実体。保存しない |
| エミッター | 1 種類のパーツを、1 組のパラメータで発生させる単位 |
| 挙動 | 識別名を持つエミッターの組。再生時に識別名で切り替える |

複合スプライトとの違いは次のとおり。

| 項目 | 複合スプライト | パーティクル |
| --- | --- | --- |
| 定義ファイルの `type` | CompositeSprite | Particle |
| フォルダ構成 | 定義 JSON、Editor.json、Elements、Animations | 同じ |
| 要素の親子関係 | あり | なし。互いに独立して動く |
| アニメーションの対象 | 全要素 | パーツ 1 件。なしも可 |
| 全体の動き | アニメーションのキー | 挙動のパラメータによる物理計算 |

種類は新規作成時に制作対象ごとに選ぶ。作成後の変更と、1 つの制作対象での併用はできない。同じプロジェクトフォルダには両方を混在できる。

## 2. データ構造

```text
Standard/                    プロジェクトフォルダ
├── .SpriteMaster/           内部の管理情報
├── Standard.sm.json        任意。共通設定
├── Palettes/                共有パレット
├── Character/               直接配置：複合スプライト
├── Spark/                   直接配置：パーティクル
├── Characters/              階層配置：任意の分類フォルダ
│   ├── Character_00/        複合スプライト
│   └── Character_01/        複合スプライト
└── Effects/                 階層配置：任意の分類フォルダ
    └── Campfire/            パーティクル
        ├── Campfire.json    パーツと全挙動
        ├── Editor.json      任意。パレットの関連付けとロック
        ├── Elements/        Flame1.png、Flame2.png、Spark.png
        └── Animations/      Flicker.json
```

### 2.0. 配置と種類の判別

- パーティクルフォルダは複合スプライトフォルダと同じ場所に置ける。直接配置と階層配置のどちらでもよく、同じ分類フォルダの中に両方を混在できる。
- フォルダと同名の JSON があるフォルダを制作対象とする。種類は、その JSON の先頭階層にある必須項目 `type` だけで判別する。フォルダ名、配置場所、内容からは推測しない。

| 同名 JSON の `type` | 扱い |
| --- | --- |
| `"CompositeSprite"` | 複合スプライト |
| `"Particle"` | パーティクル |
| 欠落、その他の値、JSON の破損 | 種類不明として一覧に理由を表示する。開く・書き込む操作は拒否する |

- `type` は既存の複合スプライトにも必須の項目なので、既存データの変更は不要。ゲーム側の再生ライブラリも同じ項目で判別する。
- 分類フォルダに同名 JSON は置かない。制作対象の内側に別の制作対象は置けない。

```text
Campfire.json
├─ elements[]        パーツ（画像、サイズ、ピボット、基本色など）
└─ behaviors[]       挙動。識別名で切り替え
   ├─ Burn           duration、loop、random、…
   │  └─ emitters[]  Flame（発生、初期値、力、寿命変化、アニメーション）
   └─ Pop
      └─ emitters[]  Spark
```

炎と煙のように素材や動きが異なるものは、1 つの挙動に複数のエミッターを置いて表す。各ゲームエンジンも「1 素材と 1 組のパラメータ」を単位とするため、エミッター単位でそのまま対応付けられる。

全挙動を 1 ファイルにまとめるため、ゲームへの導入時に読む定義は 1 個で済む。形式は [Particle Schema](../sprite_master/schema/Particle.schema.json)、記入例は [Campfire.json](records/Drafts/Campfire.json)（挙動 2 種）を参照する。挙動 1 件の例を示す。

```jsonc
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
```

### 2.1. 共通規則

- `type` と `formatVersion` は必須。書式は [JSON 形式](02-JsonFormat.md) 第 2 節に従う。移植側の分岐を減らすため、寿命変化の ease と出力時だけ付けるアトラス参照を除き、全項目を必須とする。AI の操作入力では省略でき、既定値を補って保存する。
- 色は `#AARRGGBB`。読み込み側は A を FF とみなす `#RRGGBB` も受け付ける。補間と乗算は RGBA の各成分で行う。formatVersion は 2 で、版 1 の `#RRGGBBAA` とは [JSON 形式 第 2.2 節](02-JsonFormat.md#22-formatversion-1-からの変換) の規則で区別する。
- 時間の単位は秒、速度は単位／秒、加速度は単位／秒²、角度は度。1 単位は複合スプライトの位置と同じ。アニメーションのキーは従来どおり 60 fps のフレーム番号とする。
- 座標は発生原点を (0, 0) とし、右が X 正、上が Y 正、左回転が正。方向 0 度は右、90 度は上。
- 乱数で幅を持たせる項目は `{ "min", "max" }` とする。固定値は両方に同じ値を書く。min > max はエラー。
- 保存時の最大小数桁数は、時間・拡縮・減衰・ピボットが 6、位置・寸法・速度・加速度・角度・角速度が 4。
- 挙動 ID は定義内、エミッター ID は挙動内で一意。使用文字と大小文字の重複規則は要素 ID と同じ。

### 2.2. パーツ

| 項目 | 内容 |
| --- | --- |
| id、image | 識別名と PNG 名。画像なしは不可 |
| size、pivot | 表示サイズと回転・拡縮の中心 |
| rotation、scale、color | 基本の角度、拡縮率、乗算色 |
| flipX、flipY | 左右・上下の反転 |

親、アンカー、相対位置、優先度、表示状態は持たない。配列順は一覧の表示順で、描画順には影響しない。

### 2.3. 挙動

| 項目 | 内容 | 新規作成時 |
| --- | --- | --- |
| id | 再生時に指定する識別名。未指定で再生した場合は配列の先頭を使う | 必須入力 |
| name | 画面に示す名前。任意（1～100 文字、日本語可）。省略時は id を示す | なし |
| memo | 説明。任意（1000 文字以内、改行可）。再生には使わない | なし |
| duration | 1 周期の秒数。0 より大きく 600 以下 | 1 |
| loop | 発生を周期ごとに繰り返すか。再生時に上書きできる | false |
| warmupTime | 再生開始時に経過済みとみなす秒数。最初から燃えている炎などに使う | 0 |
| simulationSpace | Local は発生原点の移動に粒子が追従する。World は発生後の粒子を画面に残す | Local |
| random | 乱数の方式と値。第 3.1 節 | Time、0 |
| emitters | エミッターの配列。後ろほど手前に描く | 空 |

### 2.4. エミッター

| 分類 | 項目 | 内容 | 新規作成時 |
| --- | --- | --- | --- |
| 対象 | elementId | 発生させるパーツ | 必須入力 |
| 描画 | blendMode | Alpha または Additive | Alpha |
| 密度 | emission.rate | 1 秒あたりの発生数 | 10 |
| | emission.bursts | 指定時刻の一斉発生。time、count | 空 |
| | emission.startTime、endTime | 継続発生の期間。endTime の null は duration まで | 0、null |
| 発生位置 | offset | 発生原点からのずれ | (0, 0) |
| | shape | Point、Circle（radius、innerRadius）、Rectangle（width、height） | Point |
| 初期値 | lifetime | 生存時間。0 より大きく 60 以下 | 1～1 |
| | directionMode | Fixed は指定方向、Outward は発生形状の中心から外向き | Fixed |
| | direction、spread | 中心方向と、左右それぞれへの広がり（0～180 度） | 90、0 |
| | speed | 初速 | 50～50 |
| | rotation、angularVelocity | 初期角度、毎秒の回転 | 0 |
| | scale、color | パーツの値に乗算する拡縮率と色 | 1、白 |
| 力 | gravity | 一定の加速度。風もここで表す | (0, 0) |
| | drag | 速度に比例する減衰。大きいほど早く止まる | 0 |
| | radialAcceleration | エミッター中心から外向きの加速度。負は吸い寄せ | 0 |
| | tangentialAcceleration | エミッター中心を左回りに回す加速度。負は右回り | 0 |
| 向き | orientation | Free、または進行方向に画像の右を向ける Velocity | Free |
| 寿命変化 | scaleOverLife、colorOverLife | 寿命の割合 0～1 に対する乗数のキー | 空 |
| 動画 | animation | null、または第 2.5 節の指定 | null |

同じパーツを複数のエミッターで使える。異なる絵を混ぜる場合は、絵ごとにエミッターを作って発生数を分ける。

寿命変化のキーは時刻の昇順とし、重複を禁止する。最初のキーより前は、時刻 0 に 1（色は白）のキーがあるものとして補間する。最後のキー以降は値を維持する。Ease は到着側のキーを使い、省略時は Linear。計算は [Ease 計算仕様](06-Easing.md) に従い、拡縮は 0 以上、色は各成分 0～255 に制限する。

### 2.5. アニメーション

`Animations/` の形式は既存の Animation をそのまま使う。1 ファイルのトラックは最大 1 件とし、その `elementId` が対象パーツになる。エミッターの elementId と異なる場合はエラーとする。

使用できる項目は position、rotation、scale、color、size、image、visible、flipX、flipY。position は粒子の位置からのずれとして扱う。priority とイベントは v1 では使用できない。

| 指定 | 内容 |
| --- | --- |
| mode: Once | 発生時から 1 回再生し、終端の姿勢を寿命まで保つ |
| mode: Loop | 寿命まで繰り返す |
| mode: FitLifetime | 全体の長さを各粒子の寿命に合わせて 1 回再生する。speed は 1 に固定 |
| speed | 再生速度の倍率。0 より大きい値 |
| randomStart | 開始位置を粒子ごとにずらす。Loop のみ true にできる |

寿命がアニメーションより短ければ途中で消える。尺 0 は先頭の姿勢を表示する。

## 3. 再生の計算規則

粒子同士は影響し合わない。したがって各粒子の状態は「乱数の値、エミッター、周期、番号、経過時間」だけで決まる。任意の時刻を直接表示でき、表示の更新頻度によって結果が変わらない。

### 3.1. 乱数

| mode | 動作 |
| --- | --- |
| Fixed | 保存した seed を使う。毎回同じ動きになる |
| Time | 再生開始時の時刻から seed を決める。毎回異なる。保存した seed は使わない |

seed は 0～2147483647 の整数で、主要エンジンの整数型に収まる範囲とする。プレビューと CLI は実際に使った seed を必ず表示する。気に入った結果は、その値を Fixed に設定して再現できる。

粒子ごとの乱数は次の式で求める。すべて符号なし 32 ビット演算とし、あふれた桁は捨てる。呼び出し順に依存しないため、Python、JavaScript、C#、C++ で同じ値になる。

```text
fmix(h):  h ^= h >> 16;  h *= 0x85EBCA6B;  h ^= h >> 13;  h *= 0xC2B2AE35;  h ^= h >> 16
mix(h,w): fmix((h XOR w) + 0x9E3779B9)
h = mix(seed, FNV1a32(エミッター ID の UTF-8))
h = mix(h, 周期番号);  h = mix(h, 粒子番号);  h = mix(h, 用途番号)
u = h ÷ 2^32          0 以上 1 未満
値 = min + (max − min) × u
```

| 用途番号 | 0 | 1、2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 対象 | lifetime | 発生位置 | 方向 | speed | rotation | angularVelocity | scale | color | drag | radial | tangential | randomStart |

エミッターの並べ替えや他項目の変更では、残りの乱数は変わらない。エミッターを改名すると動きの割り当てが変わるため、GUI で注意を表示する。

| 検算（ID は Spark） | h |
| --- | --- |
| FNV1a32("Spark") | CB9DDE0A |
| seed 12345、周期 0、番号 0、用途 0 | 9575ACE3 |
| seed 12345、周期 0、番号 0、用途 1 | 09369342 |
| seed 12345、周期 0、番号 1、用途 0 | 557E8462 |
| seed 12345、周期 1、番号 0、用途 0 | C0799AF2 |
| seed 0、周期 0、番号 0、用途 0 | DCF52322 |

### 3.2. 発生

1. 継続発生の個数 N は `ceil((終了 − startTime) × rate − 1e-9)` とし、負なら 0。k 番目（0 始まり）は `startTime + k ÷ rate` に発生する。
2. 粒子番号は継続発生を 0～N−1 とし、その後に bursts の配列順で続ける。
3. ループ時は周期 c の発生時刻に `c × duration` を加える。前の周期の粒子は寿命まで残る。周期番号を乱数に使うため、周期ごとに散り方が変わる。
4. 粒子は経過時間が 0 以上、寿命未満の間だけ存在する。非ループでは最後の粒子が消えた時点で再生を終える。

startTime、endTime、burst の time は 0 以上 duration 以下で、startTime ≦ endTime とする。burst の time は duration 未満とする。

発生位置は offset を中心とする。u1、u2 は用途 1、2 の乱数。

| 形状 | 位置 |
| --- | --- |
| Point | (0, 0) |
| Circle | 半径 √(innerRadius² + u1 × (radius² − innerRadius²))、角度 360 × u2。面積に対して均等 |
| Rectangle | ((u1 − 0.5) × width, (u2 − 0.5) × height) |

進行方向は、Fixed なら `direction + spread × (2u − 1)`。Outward なら中心から発生位置への角度に `spread × (2u − 1)` を加える。位置が中心と一致する場合は `360 × u` とし、全方向に広げる。u は用途 3 の乱数。

### 3.3. 運動

発生からの経過時間を 1/60 秒刻みで計算する。表示時刻が刻みの間にあれば、前後の位置・速度を線形補間する。粒子ごとに発生時刻を起点とするため、60 fps 以外の環境でも軌道は同じになる。dt = 1/60、r はエミッター中心からの位置ベクトルとする。

```text
a      = gravity + radial × r/|r| + tangential × (−r.y, r.x)/|r|
v'     = (v + a × dt) × exp(−drag × dt)
p'     = p + (v + v') × dt / 2
```

|r| が 0.000001 未満なら放射・接線の加速度を 0 とする。World でも中心は発生時のエミッター位置に固定する。

| 検算（原点から発生） | 経過 | 位置 |
| --- | --- | --- |
| 速度 (0, 100)、gravity (0, −100) | 60 刻み | (0, 50) |
| 同上 | 30.5 刻み | (0, 37.909722) |
| 速度 (100, 0)、drag 2 | 60 刻み | (43.237239, 0) |
| 速度 (60, 80)、gravity (0, −120)、drag 1 | 30 刻み | (23.608707, 18.801915) |
| 位置 (10, 0)、速度 0、tangential 20 | 60 刻み | (8.491556, 9.722979) |

### 3.4. 角度・拡縮・色・描画順

```text
粒子の角度  = 初期角度 + angularVelocity × 経過秒数（Velocity では進行方向の角度も加算）
粒子の拡縮  = 初期拡縮 × scaleOverLife
画素の変換  = 発生原点 × 移動(粒子の位置) × 回転(粒子の角度) × 拡縮(粒子の拡縮) × パーツの変換
乗算色      = パーツまたはアニメーションの色 × 初期色 × colorOverLife
```

- パーツの変換は、基本値にアニメーションを適用した位置・回転・拡縮・反転・サイズ・ピボットを使う。計算順序は基本仕様書第 3 章と同じ。速度が 0 の場合の進行方向は発生時の方向とする。
- 色の乗算は途中で 8 ビットに丸めない。初期色は RGBA の全成分に同じ乱数を使い、二色の間に収める。
- 描画は後のエミッターほど手前とする。同じエミッター内では発生の遅い粒子ほど手前、同時なら番号の大きいほうを手前とする。
- 加算の粒子は背景のアルファを増やさず、RGB に実効アルファを掛けた値を足す。通常の粒子は Source Over とする。1 つの挙動で両方を混在できる。
- RGB の上限への切り詰めは、粒子ごとではなく、全粒子を合成した後に 1 回だけ行う。
- 実行時のブレンド色・係数・不透明度、PixelSnap、補間方式は複合スプライトと同じ。グループ透過は使用しない。

アルファと加算を混在させた結果は、不透明な背景の上でだけ正しく再現できる。透明背景の PNG 出力は従来どおり全粒子を通常合成とする。

## 4. 検証と上限

| 判定 | 内容 |
| --- | --- |
| Error | ID 重複、参照先のパーツ・画像・アニメーションの欠落、アニメーションの対象不一致・トラック 2 件以上・イベントや priority の使用、範囲の逆転、時刻の範囲外、innerRadius > radius、寿命変化の時刻重複 |
| Error | 同時に存在し得る粒子数が `limits.maxParticles`（既定 10,000）を超える |
| Warning | 挙動なし、エミッターなし、発生数 0、未使用のパーツ・画像・アニメーション、空のアニメーションの参照 |

粒子数は、寿命をすべて最大値とした場合の最大同時数で見積もる。1 周期の発生数の合計が 100 万を超える場合は、実際より多めの概算で判定する。見積もり値は `info` と GUI に表示し、エンジン側で確保する個数にも使う。

参照中のパーツとアニメーションは削除できない。参照しているエミッターを一覧で示す。改名時は参照を自動更新する。これは、キーを残して続行できる複合スプライトの要素削除とは異なる。

## 5. GUI

### 5.1. 作成と一覧

- 新規作成画面の最初に「複合スプライト／パーティクル」の選択を置く。名前（`name`）と説明（`memo`）は複合スプライトと同じ規則とする。パーティクルでは合成方式とグループ透過の欄を隠す。
- 開く画面と最近使ったファイルに種類を表示し、種類で絞り込めるようにする。
- タブ、3 レイアウト、ピクセル編集、パレット、保存、復旧は共通の部品を使う。対象にない操作はメニューで無効にし、理由を示す。

### 5.2. 画面構成

```text
┌ パーツ ───────┬ ピクセル編集 ──────┬ プレビュー ─────────┬ エミッター設定 ──────┐
│ Flame   16×16 │                    │ [再生][停止][最初から]│ Flame   パーツ Flame   │
│ Spark    8×8  │                    │                       │ ▼ 密度                 │
├ 挙動 ─────────┤   選択したパーツの │        ・ ＊ ・       │   毎秒 [24]  一斉 [＋] │
│ ▼ Burn  2.0 s │   PNG を編集       │      ・ ＊＊ ・       │ ▼ 生存時間・初速       │
│    Flame      │                    │         ＋            │   寿命 [0.6]～[1.0] 秒 │
│ ▶ Pop   0.5 s │                    │      発生原点         │ ▼ 向き・力             │
├ アニメーション┤                    │                       │ ▼ 寿命変化             │
│ Flicker  20 f │                    │                       │ ▼ アニメーション       │
├───────────────┴────────────────────┴───────────────────────┴────────────────────────┤
│ 時刻 0.84 s ━━━━●━━━━━━━━  速度 [1.0]  ☑ループ  粒子 21／見積 24                  │
│ 乱数 ○固定 ●毎回変更   今回の値 918273645 [この値で固定] [別の値で再生]             │
│ Flame │████████████████████████████████│  継続発生の期間と一斉発生の時刻          │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

| 左の選択 | プレビュー | 右側 | 下部 |
| --- | --- | --- | --- |
| パーツ | 1 枚を静止表示 | 基本値 | 縮小表示 |
| 挙動、エミッター | 物理計算による動作 | 挙動またはエミッターの設定 | 上図の再生欄 |
| アニメーション | パーツ 1 件の動き | 基本値（参照専用） | 既存のタイムライン |

### 5.3. 動作確認と編集

- 再生、一時停止、最初から、時刻の移動、コマ送り、速度変更、ループの一時切り替えに対応する。
- 再生中も設定を変更でき、同じ時刻・同じ seed のまま結果に反映する。設定の比較が容易になる。
- エミッターはソロと一時非表示を選べる。保存データは変更しない。
- 発生原点は初期状態でプレビュー中央に置く。ドラッグで移動でき、World の残り方を確認できる。位置は個人用設定で保存する。
- 発生形状、方向、広がりをプレビュー上に補助線で示し、ハンドルで変更できる。粒子をクリックすると発生元のエミッターを選ぶ。
- 最小値と最大値は並べて入力し、「固定値」で両方を揃える。寿命変化はキーの一覧とグラフで編集する。
- 通常合成と加算の一時切り替え、背景、倍率、補間、PixelSnap は既存のプレビュー設定を使う。加算のエミッターがあれば既定の背景を黒とする。
- 設定のドラッグやスライダー操作は解放までを 1 回の取り消し単位とする。挙動とエミッターの追加・削除・複製も取り消せる。
- 描画が間に合わない場合は表示コマを省き、再生時刻は遅らせない。

## 6. AI 向けコマンド

GUI でできる制作・編集・確認・出力は、すべて CLI から実行できるようにする。応答、事前確認、確認要求、revision、終了コードは [AI コマンド仕様](03-AiCommands.md) と同じ。

### 6.1. コマンド

| 呼び出し | 追加・変更 |
| --- | --- |
| `create T --type composite\|particle` | 種類を指定する。省略時は composite |
| `list [--type composite\|particle]` | 各項目に type を追加し、種類で絞り込む |
| `info T [--full]` | type、挙動数、エミッター数、粒子数の見積もりを返す。--full は定義全体を含む |
| `get T --behavior B [--emitter E]` | 挙動またはエミッターを返す |
| `simulate T` | **新設。** 指定時刻の全粒子の状態を返す。画像は描画しない |
| `render T --behavior B --time S --output FILE` | 指定時刻の静止画。--sheet で一覧画像 |
| `export T --format png\|sequence\|sheet` | 挙動を描画済み画像として出力する |
| `export T --format elements\|atlas` | ゲーム用の定義と素材を出力する |
| `tree`、`get --element`、`pixels`、`colors`、`palette`、`unused`、`validate`、`bounds`、`apply`、`import`、`duplicate`、`rename`、`backup`、`backups`、`restore`、`recover` | パーティクルにも対応する |
| `order`、`hit`、`pose`、`events` | 複合スプライト専用。パーティクルでは終了 3 |

挙動を扱うコマンドの共通指定は次のとおり。

| 指定 | 内容 |
| --- | --- |
| `--behavior B` | 省略時は先頭の挙動 |
| `--time S` | 経過秒数。warmupTime は別に加算する。既定 0 |
| `--from S --to S --step N` | シートと連番の採取範囲。N は 1/60 秒単位の間隔。--to の省略時は、ループなら 1 周期、非ループなら終了まで。--to の時刻は含まず、--include-end-frame で加える |
| `--seed N` | 今回だけの値。保存値と乱数の方式より優先する |
| `--loop on\|off`、`--emitter E`、`--origin X,Y` | ループの上書き、エミッターの限定、論理画面上の発生原点（既定は中央） |

Time 方式で --seed を省略すると毎回異なる値になる。応答の `data.seed` に実際の値を返すため、同じ値を指定して再現できる。

`--animation` は従来どおりパーツ 1 件のアニメーションを対象とし、--frame を使う。--behavior との併用は終了 2。

```text
sm.bat create Effects/Campfire --type particle
sm.bat apply Effects/Campfire --input burn.json --dry-run --json
sm.bat simulate Effects/Campfire --behavior Pop --time 0.2 --json
sm.bat render Effects/Campfire --behavior Burn --sheet --from 0 --to 2 --step 6 --columns 5 --seed 7 --output Burn.png
```

`simulate` は粒子ごとに emitterId、cycle、index、age、lifetime、position、velocity、rotation、scale、color、image、animationFrame を描画順に返す。AI が数値で動きを確かめられ、各エンジン用ライブラリの検算にも使える。

### 6.2. 一括操作（12 種を追加）

| type | 引数 | 動作 |
| --- | --- | --- |
| `AddBehavior` | behavior | id は必須。他は省略時に既定値を補う |
| `SetBehavior` | behaviorId values | 指定項目だけを更新する。name と memo の空文字は項目を除く |
| `RenameBehavior` | behaviorId newId | 識別名を変更する |
| `DuplicateBehavior` | behaviorId newId | エミッターと説明を含めて複製する。複製先は名前なしにする |
| `RemoveBehavior` | behaviorId | 削除する。確認が必要 |
| `ReorderBehavior` | behaviorId index | 並べ替える。先頭が既定の挙動になる |
| `AddEmitter` | behaviorId emitter | id と elementId は必須。他は省略時に既定値を補う |
| `SetEmitter` | behaviorId emitterId values | 指定項目だけを更新する |
| `RenameEmitter` | behaviorId emitterId newId | 識別名を変更する |
| `DuplicateEmitter` | behaviorId emitterId newId targetBehaviorId? | 同じ挙動または別の挙動に複製する |
| `RemoveEmitter` | behaviorId emitterId | 削除する。確認が必要 |
| `ReorderEmitter` | behaviorId emitterId index | 描画順を変更する |

values の入れ子は指定した末端の項目だけを更新する。例えば `{"initial":{"speed":{"max":80}}}` は最大初速だけを変える。配列、shape、animation は全体を置き換える。

- 既存の CreateSprite に任意の `kind`（CompositeSprite、Particle）を追加する。省略時は従来どおり。
- 画像、描画、パレット、アニメーション、キーの操作は共用する。AddElement と SetElement はパーツにある項目だけを受け付ける。
- ReparentElement、SetGroupOpacity、SetBlendMode、イベント操作はパーティクルでは使用できない。挙動とエミッターの操作は複合スプライトでは使用できない。対象外の操作は UNSUPPORTED_TARGET（終了 3）とし、操作列全体を取り消す。

```jsonc
{
	"type": "Operations", "formatVersion": 2,
	"operations": [
		{ "type": "AddElement", "element": { "id": "Spark", "image": "Spark" } },
		{ "type": "AddBehavior", "behavior": { "id": "Pop", "duration": 0.5 } },
		{
			"type": "AddEmitter", "behaviorId": "Pop",
			"emitter": {
				"id": "Spark", "elementId": "Spark", "blendMode": "Additive",
				"emission": { "endTime": 0, "rate": 0, "bursts": [{ "time": 0, "count": 32 }] },
				"initial": { "lifetime": { "min": 0.4, "max": 0.8 }, "directionMode": "Outward" }
			}
		}
	]
}
```

## 7. 出力

- Elements と Atlas の両方式に対応する。管理記録、差分、排他、復旧、アトラスの配置と再取り込みは [基本仕様書第 8 章](01-Specification.md#8-複合スプライトのエクスポート) と同じ規則を使う。アトラス参照の項目も同じとする。
- 定義は全パーツと全挙動を含める。使用画像は、全パーツの基本画像と選択アニメーションの画像キーから求める。エミッターが参照するアニメーションを除外した指定はエラーとする。
- 描画一致検証では、パーツとアニメーションに加えて各挙動を比較する。比較時刻は 0 から終了（ループは 1 周期）までの 4 等分点 5 点を標準とし、Detailed は 0.1 秒間隔、AllFrames は 1/60 秒間隔を加える。Time 方式は seed 0 で比較する。
- 等間隔の格子が必要なエンジン向けには、`export --format sheet --animation NAME` でパーツのアニメーションを同寸法のコマに並べる。
- どのエンジン機能でも再現できない場合は、`export --format sheet --behavior NAME` で挙動全体を連続画像にできる。SpriteSheet の frame は採取順の番号とし、time に秒数を加える。連番画像の名前も採取順とする。

## 8. ゲームエンジンへの対応

SpriteMaster の JSON を正本とし、エンジンごとの設定ファイルは出力しない。変換と再生ライブラリは別プロジェクトで開発する。本仕様は、エミッター 1 件を次の単位へ変換しやすい形とする。

| SpriteMaster | Unity Particle System | Godot CPU／GPUParticles2D | Unreal Niagara |
| --- | --- | --- | --- |
| 挙動 ／ エミッター | 親 ／ 子の Particle System | 親 ／ 子ノード | System ／ Emitter |
| rate | ○ rateOverTime | △ amount を寿命と rate から算出 | ○ Spawn Rate |
| bursts | ○ Bursts | △ one_shot と explosiveness。複数回は分割 | ○ Spawn Burst Instantaneous |
| 点・円・矩形の発生 | ○ Shape | ○ emission_shape | ○ Shape Location |
| 方向、広がり、初速 | ○ | ○ direction、spread、initial_velocity | ○ |
| gravity | ○ 一定の力として設定 | ○ gravity | ○ Acceleration Force |
| drag（速度比例） | △ 減衰の式を確認 | △ GPU の damping as friction。CPU は不可 | △ Drag。式を確認 |
| 放射・接線の加速度 | × 近似のみ | ○ radial_accel、tangential_accel | △ 力のモジュールを組み合わせる |
| 寿命による色・拡縮 | ○ | ○ | ○ |
| 画像の切り替え | ○ 画像の一覧、または格子 | △ 等間隔の格子 | △ 等間隔の格子 |
| 回転・位置・色などのキー | × 画像に焼き込む | × 画像に焼き込む | × 画像に焼き込む |
| 寿命に合わせた再生 ／ ループ | ○ | ○ | ○ |
| 固定 ／ 毎回異なる乱数 | ○ | ○ | ○ Determinism |
| Local ／ World | ○ | ○ local_coords | ○ Local Space |

○は標準機能に対応する項目がある、△は変換または条件付き、×は独自再生が必要。**この表は公式文書と一般的な機能に基づく設計時の見込みで、実機では未確認。** Unity の画像一覧方式は全画像が同じテクスチャにある必要があるため、Atlas 出力を使う。変換側の開発時に各版で検証する。

標準機能に載せた場合、乱数の生成方法と時間刻みがエンジンごとに違うため、個々の粒子の位置は一致しない。密度、広がり、寿命などの見た目が近いことを目標とする。粒子単位の一致が必要な場合は、第 3 節を実装した再生ライブラリ（Unity、Unreal、Godot、JavaScript、pygame-ce）を使う。

再生ライブラリの検証には、`simulate` の応答を期待値とする検算データを提供する。[照合データ](../ai_temporary/tests/Reference/Particles/README.md) の許容差は位置・速度・角度が 0.001、拡縮が 0.00001 とし、粒子数、順序、画像名は完全一致とする。

軽量に動かしたい場合の制作指針は次のとおり。

- 放射・接線の加速度を使わない。drag を 0 にするとさらに移植しやすい。
- アニメーションは画像キーだけで作り、等間隔に切り替え、全コマの寸法を揃える。
- 寿命変化は Linear で作る。他の Ease は変換時に折れ線で近似する。

参考：[Unity TextureSheetAnimationModule](https://docs.unity3d.com/ScriptReference/ParticleSystem.TextureSheetAnimationModule.html)、[Unity Burst](https://docs.unity3d.com/ScriptReference/ParticleSystem.Burst.html)、[Godot CPUParticles2D](https://docs.godotengine.org/en/stable/classes/class_cpuparticles2d.html)、[Godot ParticleProcessMaterial](https://docs.godotengine.org/en/stable/classes/class_particleprocessmaterial.html)、[Godot CanvasItemMaterial](https://docs.godotengine.org/en/stable/classes/class_canvasitemmaterial.html)、[Niagara Emitter Settings](https://dev.epicgames.com/documentation/en-us/unreal-engine/emitter-settings-reference-for-niagara-effects-in-unreal-engine)、[Niagara Particle Update](https://dev.epicgames.com/documentation/en-us/unreal-engine/particle-update-group-reference-for-niagara-effects-in-unreal-engine)

## 9. 既存データへの影響

- 既存の複合スプライト、アニメーション、出力結果は変更しない。CLI の省略時の動作も維持する。
- 既存 Schema への追加は、Project の `limits.maxParticles`、Operations の 12 操作と CreateSprite の kind、CommandResult の応答項目に限る。新規の Schema は Particle の 1 種。
- 旧版の SpriteMaster は Particle を未対応の種別として拒否し、上書きしない。

## 10. 負荷の見込み

現行の描画処理を、16×16 の粒子を画面全体に散らした条件で 1 回ずつ測定した参考値を示す。

| 粒子数 | 384×216 | 1920×1080（GUI の論理キャンバス） |
| ---: | ---: | ---: |
| 100 | 17 ms | 202 ms |
| 500 | 51 ms | 237 ms |
| 1,000 | 95 ms | 296 ms |
| 2,000 | 186 ms | 394 ms |

30 fps の表示には 1 コマ 33 ms 以内が必要で、現行のままでは足りない。粒子のある部分だけを処理し、同じ画像をまとめて描く経路を共通描画に追加する。目標は「1920×1080、500 粒子で 30 fps」とし、実測で判断する。最終画素は既存の描画と一致させ、GUI だけの別描画は作らない。

## 11. v1 の対象外

粒子同士・地形との衝突、乱流、粒子からの二次発生、軌跡の帯、移動距離に応じた発生、粒子ごとのイベント通知、複合スプライトの要素への組み込み、複合スプライトとの相互変換、エンジン固有ファイルの出力。

## 12. 承認時に確定した事項

| 番号 | 内容 | 確定内容と理由 |
| --- | --- | --- |
| Q1 | 「プロジェクトフォルダ」の範囲 | 全制作対象の管理フォルダを指す。種類は配下の制作対象ごとに決まり、直接配置・階層配置とも混在できる。判別は同名 JSON の `type` で行う |
| Q2 | 挙動に含める範囲 | 物理パラメータに加え、密度、乱数、寿命、アニメーションも挙動ごとに持つ。名前を切り替えるだけで全条件が変わる |
| Q3 | 1 挙動に複数のエミッターを許すか | 許す。炎と煙、閃光と火花を 1 回の再生で扱え、エンジンの構造にも合う |
| Q4 | 時間の単位 | 挙動は秒、アニメーションは従来のフレーム。エンジンの設定値をそのまま使える |
| Q5 | 合成方式の指定単位 | エミッターごと。加算の炎と通常合成の煙を混在できる |
| Q6 | 寿命に合わせる再生（FitLifetime） | 要望の 1 回再生・ループに追加する。エンジンで一般的な方式のため |
| Q7 | 参照中のパーツ・アニメーションの削除 | 禁止する。挙動が気付かないうちに壊れるのを防ぐ |
