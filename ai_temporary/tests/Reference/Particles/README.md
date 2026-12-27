# パーティクル再生ライブラリの照合データ

Unity、Unreal Engine、Godot、JavaScript、pygame-ce などの再生ライブラリが、SpriteMaster と同じ動きになることを確かめるためのデータ。計算規則は [パーティクル仕様書](../../../../documents/05-ParticleSpecification.md) 第 3 節、Ease は [Ease 計算仕様](../../../../documents/06-Easing.md) に従う。

| ファイル | 内容 |
| --- | --- |
| `Check/` | 入力となるパーティクル。SpriteMaster で開ける |
| `Expected.json` | 挙動・seed・時刻ごとの全粒子の期待値。描画順（奥から手前） |
| `reference.py` | 期待値を求めた計算。SpriteMaster 本体も外部ライブラリも使わず、移植の手本にできる |

## 照合の手順

1. `Check/Check.json` と `Check/Animations/` を読み込む。
2. `cases` の `behavior`、`seed`、`time` で状態を求める。`loop` があれば挙動の設定を上書きする。`warmupTime` は `time` に含まれないので、ライブラリ側で加える。
3. 粒子の数、順序、`emitterId`、`cycle`、`index`、`image`、`visible` の完全一致と、`tolerance` 以内の誤差を確かめる。

`color` は `#AARRGGBB` で、パーツの色を掛ける前の値を 8 ビットに丸めてある。計算途中では丸めない。単精度で計算すると、丸めの境目で 1 段ずれることがある。`animationFrame` も終端や画像の切り替え時刻の近くでは誤差の影響を受ける。

| 挙動 | 確かめる内容 |
| --- | --- |
| Shapes | 発生数、一斉発生、点・円・矩形の発生位置、方向と広がり、中心からの Outward |
| Forces | 重力、減衰、放射・接線の加速度、進行方向への回転、速度 0、刻みの間の補間 |
| Life | 寿命変化、最初のキーより前、Ease、初期色の幅、角速度 |
| Frames | Once・Loop・FitLifetime、再生速度、開始位置のばらつき、画像と表示の切り替え |
| Cycle | ループ、周期をまたぐ粒子、warmupTime、発生期間、ループの上書き |

パーツの位置・回転・サイズなど、画像と表示以外のアニメーションキーと、画素の合成は対象外。それらは複合スプライトと同じ規則なので、Ease 計算仕様の検算値と、SpriteMaster の描画画像で照合する。

## 更新

`python ai_temporary/tests/Reference/Particles/reference.py` で `Expected.json` を作り直せる。採用済みの値の変更には、[テスト計画](../../../../documents/11-TestPlan.md) 第 8 節の承認が必要。
