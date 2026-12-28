# AI コマンド仕様 v1

[基本仕様書](01-Specification.md) 第 7 章の詳細。以下は実装時の契約と使用例。制作データは [JSON 形式](02-JsonFormat.md)、描画・編集は GUI と同じ規則を使う。個人設定や GUI の起動を必要としない。

P5 では 29 コマンド・99 操作を公開する。対象範囲と制約は [P5 の実施記録](records/P5Results.md) を参照。

[P3 の実施記録](records/P3Results.md) と [対応一覧](records/P3Plan.md#3-cli-の割り当て) を参照する。以下は v1 全体の仕様。P3 は 20 コマンド・62 操作に対応し、SetPixel でも blend と mirrorX・mirrorY が使える。CreateSprite は単独で空の定義と固定フォルダを作成し、プロジェクトの既定パレットがあれば Editor.json に設定する。P4 から検証済みのアニメーション付き対象も編集できる。[P4 の実施記録](records/P4Results.md)を参照。SetKeys の入力内で同一時刻が重複すれば終了 3 で操作列を拒否する。個別の SetKey は順次更新する。SetTrackTarget、DeleteFrames、CopyEvents、MirrorKeys は [P4 第 5 節](records/P4Plan.md#5-採用した追加規則) に従う。

`apply . --input FILE` はプロジェクトフォルダを対象とし、複合スプライトなしで共通パレットの 14 操作を実行できる。抽出・減色・関連付けには T が必要。改名に限りアニメーション付き対象の有効な Editor.json のパレット名も一括更新する。パレット管理時は一覧とファイル本体、改名・削除時は全参照先、別対象からのコピーはコピー元も revision に加える。通常の画像編集では関連するパレットだけを含める。P3 の ExportPalette は一括復旧できるプロジェクトフォルダ配下の新規 JSON を対象とする。GUI では外部へも新規書き出しできる。

## 1. 呼び出し

`sm.bat <command> [target] [options]`。表の T はプロジェクトフォルダ相対の複合スプライトフォルダ（例 `Players/Player00`）。階層数は固定しない。ルートは `--root`、環境変数 SPRITEMASTER_ROOT、現在地から上に探索した最寄りの *.sm.json（または以前の SpriteMaster.json）の親、現在地の順。明示した無効なルートで別の場所へフォールバックしない。

- T、複製先、コピー元は解決後もルート内に限定する。絶対パス、親参照、リンクによる脱出は禁止。明示した外部入力・出力は例外。ファイル引数の相対パスは作業ディレクトリ基準。出力で制作ファイルを直接上書きしない。
- `--json` は成功・失敗とも標準出力に UTF-8 の JSON オブジェクト 1 個と LF。通常は 1 行、`--pretty` で整形する。通常表示は人向け。ログと `--verbose` の詳細は標準エラー。`--help` は対象コマンドの説明。
- `--input FILE` は操作 JSON、ハイフン 1 文字なら標準入力。`--output PATH` は成果物の保存先。JSON 応答と画像バイナリを混在させない。
- 変更時の `--dry-run`、`--confirm`、`--expect-revision HASH`、`--expect-operation-hash HASH`、排他的な `--backup` と `--no-backup` は第 4 節に従う。`--strict` は警告をエラーに昇格する。不明な引数、対象外のオプション、排他違反は終了 2。

## 2. コマンド一覧（34 種）

角括弧は省略可。右列は応答の data に格納する項目。コマンド名は小文字、JSON の種別・識別名は保存時の表記を使う。

| 呼び出し | 結果 |
| --- | --- |
| `version` | version、読み込みに対応する formatVersions。保存に使う版は種別ごとに [JSON 形式 第 2 節](02-JsonFormat.md#2-共通規則) に従う |
| `capabilities` | version、formatVersions、利用可能な commands と operations の全名称、features の機能別真偽値 |
| `help [command]` | usage、options、examples |
| `schema TYPE` | schema に指定した種別の Schema 本体。CommandResult も取得可 |
| `list [--folder PATH] [--pattern GLOB] [--type composite/particle]` | 指定階層以下を再帰検索。名前と種類で絞り count、items（path、name、type、あれば displayName）をパス順に返す。name はフォルダ名、displayName は定義の name。種類を判別できない対象は type を null とし reason を付ける |
| `info T [--full]` | name、path、type、formatVersion、revision、elementCount、imageCount、animationCount、palette、paletteMode と、あれば displayName（定義の name）、memo を概要として返す。--full で elements、images、animations（name、durationFrames、animation）、composite、editor も含む。パーティクルの behaviors には、あれば挙動の displayName と memo も入る。アニメーションステート群があれば、stateGroups にグループの id、stateCount と、あれば displayName、memo を返す |
| `tree T [--element ID]` | roots と再帰的な children、要素 ID、画像、ロック状態 |
| `order T` | 指定姿勢の elementIds を手前順に返す。兄弟単位で比較し部分木を分離しない |
| `get T --element ID` | element に基本値 |
| `get T --animation NAME [--element ID [--property KEY]]` | animation 全体または指定トラック・項目 |
| `get T --behavior NAME [--emitter ID]` | パーティクルの behavior または emitter |
| `get T --group ID` | アニメーションステート群の stateGroup |
| `states-run T --group ID --to F [--set F:PARAMETER=VALUE,...]` | アニメーションステート群の遷移とイベントを時刻付きで返す。[第 5 節](#アニメーションステート群) |
| `simulate T [--behavior NAME] [--time S]` | 指定時刻の全粒子の状態。パーティクル専用。[第 6 節](#6-パーティクル) |
| `pixels T --image NAME` | 指定点の color または矩形の画素データ。形式は下記 |
| `colors T [--image NAME]` | colors に RGBA と画素数。省略時は共有 PNG を 1 回だけ集計 |
| `palette [NAME]` | NAME は ID。未指定は palettes（ID の一覧）と names（ID とパレット名の対応。名前のないものは除く）、指定時は palette の全色と設定、paletteHash、usableColors（使える色の番号・名前・値。無名の色の名前は #AARRGGBB） |
| `bounds T [--mode geometry/visible]` | mode と描画先左下基準の整数矩形 bounds（x、y、width、height）。対象なしは null |
| `hit T --point X,Y [--include-transparent]` | includeTransparent と論理画面左下基準の選択候補 elementIds を GUI と同じ手前順で返す |
| `pose T --animation NAME --frame F [--element ID]` | elements に local、world、反転、実効表示状態、画像、色、優先度 |
| `events T --animation NAME --from A --to B [--loop]` | (A,B] の通過イベントを発火順に events へ。同時刻は登録順、周回境界は終端の後に 0 |
| `validate T` または `validate --all` | 検査件数と診断。既定は全検査。構造のみは --schema-only。--references、--images、--animations、--palettes は構造検査に指定分を追加 |
| `render T --output FILE` | プレビュー画像の path、width、height |
| `compare BEFORE.png AFTER.png [--size-mode MODE] [--align ALIGN] [--diff-mode MODE]` | width、height、identical、changedPixels、changedBounds、maxChannelDifference |
| `export T --format png/sequence/sheet --output PATH` | files に成果物一覧。sequence は出力ディレクトリ、他は PNG ファイル |
| `export T --format elements/atlas --output DIR` | 複合スプライト一式を出力し、files に全成果物のパスを返す |
| `unused T` | images に基本姿勢・全アニメーションのいずれからも参照されない PNG |
| `create T [--type composite/particle] [--name NAME] [--memo TEXT]` | 空の制作対象を作成。省略時は複合スプライト。--name は画面に示す名前（日本語可）で、省略時はフォルダ名 |
| `duplicate T --to PATH` | 別の T へ PNG を含めて複製 |
| `rename T [--name NAME] [--parent DIR]` | 名前またはプロジェクトフォルダ相対の移動先親フォルダを少なくとも一方指定する。例 `rename Players/Blue --parent Characters`。ルート直下は `.` |
| `import T --image FILE [--mode pad/resize/crop] [--align center] [--dithering MODE]` | 元 PNG を保持し拡張子を除いた名前で取り込み。8 の倍数制約を適用 |
| `import T --atlas FILE` | 出力された複合スプライト定義 JSON を指定し、未作成の T に全矩形と、同梱のアニメーション、アニメーションステート群を展開。通常の import と同じ変更応答 |
| `apply T --input FILE [--image NAME] [--preview FILE] [--before FILE] [--diff FILE] [--diff-mode MODE]` | 操作列の変更明細。変更前後・差分を個別に指定可 |
| `backup T` | バックアップを作成して id を返す |
| `backups T` | items に復元可能な ID、日時、バックアップ・自動保存の区別 |
| `restore T --id ID` | 保存済みバックアップから復元 |
| `recover T --id ID` | 自動保存から復旧 |
| `work begin TEXT` | 作業を始め、GUI の操作を止める。TEXT は画面に示す 1～200 文字。state、text、screenOpen、elapsedSeconds |
| `work end` | 作業を終え、GUI の操作を戻す。作業中でなくても成功。上記に加え、作業中だったかを ended で返す |
| `work status` | 現在の作業状態。応答は begin と同じ |
| `migrate [--dry-run]` | プロジェクトフォルダ内の formatVersion 1 を版 2 の `#AARRGGBB` に変換し、changed、committed、modifiedFiles、skippedFiles を返す。対象名は取らない |

操作 JSON の formatVersion は 2。版 1 は旧表記 #RRGGBBAA のため UNSUPPORTED_FORMAT_VERSION（終了 3）で実行しない。応答の色は常に大文字 8 桁の #AARRGGBB とする。

migrate は全件の検査に成功してから変換を始める。対象ごとにバックアップを作り、保存と同じ復旧記録を使って置換する。途中で止まっても残りは版 1 として読めるため、再実行で続けられる。共通パレットの変更前の内容は `.SpriteMaster/Backups/` に残す。管理記録のある出力先は探索しない。ルート内のアトラス参照の定義は読み取り専用のため変換せず、skippedFiles と MIGRATION_SKIPPED の警告で示す。版 1 がなければ changed は false。

複合スプライト全体の削除は v1 の対象外。作成・複製・改名・取り込みは対応する一括操作と同じ検査・変更明細を使う。

### 画素と描画

- pixels の `--point X,Y` と `--rect X,Y,W,H` は排他。省略時は画像全体。画像左上原点、右と下が正。矩形の `--format` は rgba（既定、二次元配列）、indexed（色表とインデックス行列）、text（width、height、colors、rows）、png（--output 必須）。text の colors と rows は DrawPixelMap に再利用できる。
- order、bounds、hit、pose、render、export の時刻指定には `--animation NAME --frame F` と `--loop` を使う。評価時刻は非負の小数も可、保存キーは非負整数。省略可能な場合はアニメーションなしで基本姿勢、アニメーション指定時は既定 0。
- 論理画面は `--screen 384x216`、出力倍率は `--scale 1`、補間は `--filter nearest|bilinear`、丸めは `--pixel-snap on|off`。例の既定値は最近傍・オン。引数、Project、組み込み値の順で解決し、拡大でアンカーを変えない。
- render、export の `--area screen|bounds|custom` は画面全体（既定）、描画範囲、論理画面上の `--rect X,Y,W,H`。複数フレームの bounds は全コマの和集合。背景と合成方式は下記に従う。render は `--element ID`、`--bones`、`--pivots`、`--grid 8|16|32|64`、`--sheet` に対応。export には補助線を含めない。
- bounds は画面外も含め、倍率と PixelSnap を適用した出力ピクセル単位で返す。既定の geometry は透明余白を含む。visible は背景・補助表示を除く最終 A が 1 以上の画素に限定する。render と export の --area bounds は既定で visible。--bounds-mode geometry または visible で変更できる。screen と custom はそれぞれ画面と指定矩形でクリップし、親画像の矩形では子をクリップしない。
- hit は元 PNG の A=0 を既定で除く。--include-transparent は矩形内の透明部分だけを追加し、ロック・非表示を解除しない。GUI の一時指定は CLI に引き継がない。
- render と export は複合スプライトの useGroupOpacity に従う。`--opacity`（既定 1）、`--blend-factor`（既定 0）は 0～1、`--blend-color`（既定 #FFFFFFFF）は #AARRGGBB か #RRGGBB で指定し、A は無視する。これらは描画時のみ有効。例として `sm.bat render Players/Player00 --opacity 0.5 --output Half.png` で半透明時の重なりを確認できる。
- 一覧・連番は正整数の `--step`（既定 1）で 0 から採取し、シートは `--columns` 列で左上から右へ並べる。60 フレーム、step 5 のループなら 0～55 の 12 枚。非ループは終端も含む。尺 0 は静止画 1 枚。export の sheet は同名の [SpriteSheet JSON](02-JsonFormat.md#81-spritesheet) を併記。
- render --sheet と export の sequence・sheet は `--include-end-frame` を指定できる。ループ時も F のリセット前の姿勢を最後に 1 回出力する。F = 30、step = 10 のループは通常 0,10,20、指定時は 0,10,20,30。刻みで割り切れなくても F を含め、非ループや尺 0 で重複させない。
- visible は背景合成前の通常 RGBA で範囲を決める。空なら bounds は null、余白除去した静止画は透明 1×1。連番・シートの空コマは共通寸法、全コマが空なら各 1×1。背景込みではその寸法に背景を描く。Project.limits を検査し、上限超過は LIMIT_EXCEEDED（終了 3）。

### 複合スプライト単位の出力

```powershell
.\sm.bat export Players/Player00 --format elements --output Build/Player00
.\sm.bat export Players/Player00 --format atlas --output Packed/Player00
.\sm.bat export Players/Player00 --format atlas --atlas-size-mode power-of-two --output PackedPOT/Player00
```

--output は複合スプライト名と同名の出力フォルダそのもの。基本仕様書第 8 章に従い、elements は PNG 群、atlas は 1 枚の PNG と SpriteAtlas JSON を定義・アニメーションと一緒に出力する。描画専用の背景・フレーム・倍率等の指定は受け付けない。既存出力の置換は --confirm が必要。--dry-run は出力予定を検査し files に予定ファイルを返す。

- elements と atlas は `--animations Walk,Run` で拡張子なしの名前を列挙する。省略時は全件、`--no-animations` で基本姿勢のみ。併用・空リスト・重複は終了 2、存在しない名前は終了 3。既定では基本姿勢と選択分が使う画像だけを含める。`--include-unused` で全 PNG を出力する。
- 両方式の成功応答には files に加えて createdFiles、replacedFiles、unchangedFiles、removedFiles を必ず返す。順に今回の全成果物、新規・更新・変更なしの各部分集合、削除する旧成果物のパスで、該当なしは空配列。管理記録と外部ファイルは除く。事前確認も同形式。置換・削除の未確認は終了 7、管理外との衝突・外部変更は終了 6、管理記録不正は終了 3。基本仕様書第 8.5 節に従う。 files は削除を除く 3 集合の重複なしの和集合。件数は各配列長で示す。変更なしは確認不要。
- `import T --atlas FILE` は --image とその加工オプションを併用できない。基本仕様書第 8.6 節に従い、既存 T や不正な領域表は終了 3。--dry-run では書き込まない。入力の照合には定義、領域表、PNG、同梱アニメーションを含める。

```text
sm.bat export Players/Player00 --format atlas --animations Walk,Run --output Build/Player00 --dry-run
sm.bat import Players/Restored --atlas Build/Player00/Player00.json
```

atlas 専用の `--atlas-size-mode multiple-of-8|power-of-two` で各辺の揃え方を指定する。省略時は Project.atlasSizeMode、未設定なら MultipleOf8。SetProject の values.atlasSizeMode でも変更できる。配置の規則と切り上げは事前確認・本出力で共通。ミップマップは無効固定。

アトラス各辺の上限は Project.limits.maxAtlasDimension。切り上げ後の超過・配置不能時は warnings に ATLAS_SIZE_EXCEEDED、errors に EXPORT_ABORTED を返し、終了 3 で無出力とする。警告には上限と求まった寸法または配置不能の理由を含める。--confirm でも続行しない。 参照検査に成功し絞り込み後の PNG が 0 枚の場合、elements は空の Elements を含めて成功する。atlas は warnings に ATLAS_NO_IMAGES、errors に EXPORT_ABORTED を返し、事前確認でも終了 3 とする。

ATLAS_SIZE_EXCEEDED の value は基本仕様書第 8.4 節に従い、target（制作元相対パス）、reason（順に ImageTooLarge、AreaExceeded、PackingFailed）、limit、usableSide、imageCount、occupiedArea、capacity、largest を返す。largest の各項目は image、width、height、paddedWidth、paddedHeight。affectedImages は順に全超過画像名、空配列、配置失敗した 1 件。画像名は拡張子なし。上限設定の逆転は INVALID_ATLAS_LIMITS（終了 3）。

完全透明の対象 PNG ごとに TRANSPARENT_IMAGE を警告し通常は続行する。--strict は共通規則に従う。import --atlas では Project.limits.maxAtlasReadDimension 超過を ATLAS_READ_LIMIT_EXCEEDED（終了 3）、出力上限のみの超過を ATLAS_OUTPUT_LIMIT_WARNING とする。SetProject の limits でも両上限を変更できる。

### 出力の検証と復旧

```text
sm.bat export Players/Player00 --format atlas --output Build/Player00 --verify
```

- --verify は elements／atlas の単体・一括用。省略時はオフ。管理情報の再構築と併用不可。--dry-run でもメモリ上で同じ検証を行う。任意の `--verify-mode standard|detailed|all-frames` は --verify 必須（違反は終了 2）。例 `export Players/Player00 --format atlas --output Build/Player00 --verify --verify-mode detailed`。
- 指定成功時だけ data に verificationPlan（予定）、verifyMode（Standard／Detailed／AllFrames）、verifiedImages（第 1 段階の画像数）、verifiedComparisons（第 2 段階の両補間方式を含む描画比較数）をまとめて返す。一括時は対象別の件数の合計。基本仕様書第 8.11 節の標準 7 フレームと基本姿勢なら描画比較は 16 回。
- all-frames は detailed の小数時刻も含む。第 1 段階の前に基本仕様書第 8.11 節に従い全件分を集計する。--verify 成功時は --dry-run と本出力の両方で data.verificationPlan に imageCount、animationCount、plannedComparisons、highWorkload（10,000 回以上）を返す。--dry-run も従来どおり検証を実施する。
- 10,000 回以上では開始前に標準エラーへ予定回数と注意を表示し、応答の infos に LARGE_VERIFICATION を記録する。情報通知なので --strict で停止せず、件数だけを理由に --confirm を要求しない。--json の標準出力は最終応答だけとする。
- 参照・寸法異常は終了 3。画素または描画の不一致は終了 8、errors に IMAGE_DIFFERENCE、data に compare と同じ最初の不一致の比較結果を返す。診断の value に target、stage（Pixels／Render）を含める。Pixels は image、Render は animation、frame（小数可）、filter（Nearest／Bilinear）を追加する。基本姿勢では animation と frame は null。全件の成果物と管理記録を変更しない。
- 進捗は標準エラーだけに表示する。第 8.12 節の受付期間に Ctrl+C で中断した場合、後片付け完了後に終了 130、success=false、errors に EXPORT_CANCELLED、data=null を返す。--json の標準出力は最終応答 1 件のみ。正式反映・復旧中は中断を受け付けない。
- 基本仕様書第 8.10 節に従い、書き込み可能なコマンドの開始時に未完了の出力を復旧する。出力先ロック取得不可は終了 5（OUTPUT_LOCKED）、読み取り・事前確認時の復旧待ちは終了 5（EXPORT_RECOVERY_REQUIRED）、破損・入出力失敗は終了 4、外部変更は終了 6。--confirm でも強行できない。

### 一括出力と管理情報の再構築

```text
sm.bat export . --batch --format atlas --output Build --dry-run
sm.bat export Players --batch --select Player00 --select Player01 --format elements --output Build
sm.bat export Players/Player00 --format atlas --output Build/Player00 --rebuild-manifest --dry-run
```

- いずれも既存の export の elements／atlas 専用で相互排他。GUI の個人設定を参照・変更しない。
- --batch は T をプロジェクトフォルダ相対の対象フォルダ（. はルート）、--output を出力の親とする。--select は対象フォルダ相対の複合スプライトを繰り返し指定し、省略時は配下全件。--flat で階層維持を解除する。画像条件・寸法方式・アニメーション指定は全件共通。基本仕様書第 8.8 節に従い全件検査し、診断に対象パスを含める。成功時は通常の files、createdFiles、replacedFiles、unchangedFiles、removedFiles を全件分まとめ、targets に各プロジェクトフォルダ相対パスを昇順で返す。--flat での同名衝突・空の対象は終了 3。置換・削除には一括で --confirm が必要。
- --rebuild-manifest は単体専用。基本仕様書第 8.7 節に従い files に一致分、mismatchedFiles、missingFiles、unmanagedFiles に不一致・欠落・予定外のパスを返す。すべて出力先相対。--dry-run では照合のみ、本登録は --confirm 必須（未確認は終了 7）。必須構成不足は終了 3、第 8.9 節の外部移動以外の既存記録や再照合時の変更は終了 6。管理記録だけを更新する。
- rename と RenameSprite は基本仕様書第 8.9 節の設定・管理記録更新も変更対象に含める。改名後は旧出力先を流用せず、新名に一致する --output の明示指定を再確認とする。外部移動後の再構築は旧 source と新 source を確認対象に含める。
- 両操作とも --dry-run では無変更。実行例の Build は制作元と重ならない外部フォルダを想定する。

### 合成方式と背景

- render と apply の --preview、--before、--diff は `--blend-mode alpha|additive` を明示できる。省略時は各状態の保存値、さらに未設定なら Alpha。操作自体や保存済みの設定を上書きしない。--diff は通常同士なら従来通り背景合成前の RGBA を比較する。片方でも加算なら同じ不透明背景（未指定は黒）を使い、合成後の両プレビューを比較する。
- `--background` は transparent、black、white、gray、checker、または #AARRGGBB（#RRGGBB も可）。通常は透明、加算時の省略は黒。加算時に透明・半透明の単色背景を明示した場合は終了 2。プレビュー専用の `--background-image FILE` は --background と排他。外部画像は素材に取り込まない。
- 描画済み画像の export（png、sequence、sheet）は既定で通常合成の RGBA。背景込みは `--with-background` を指定し、保存値または --blend-mode で選んだ方式で不透明な背景に合成する。背景未指定は黒。既存の不透明な --background 指定も背景込みとして扱う。背景なしで加算を明示した場合は終了 2。

```powershell
.\sm.bat render Effects/Fire --blend-mode additive --background black --output Fire.png
.\sm.bat apply Effects/Fire --input sparks.json --dry-run --preview Check.png --blend-mode additive --background-image Stage.png
.\sm.bat export Effects/Fire --format sheet --animation Burst --loop --step 10 --include-end-frame --with-background --background black --output Burst.png
```
- compare は寸法を下記規則で整えた PNG の各成分差が `--tolerance 0～255`（既定 0）を一つでも超える画素を数える。`--ignore-transparent-rgb` は双方の A が 0 の場合のみ RGB を除外。差がなければ changedBounds は null。`--output FILE` で差分 PNG、`--fail-on-difference` で差分ありを終了 8 とする。

### 差分画像

- compare の `--size-mode strict`（既定）は寸法不一致を終了 3 とする。pad は幅・高さそれぞれの最大値に合わせ透明黒で補い、intersection は整列した画像の共通部分だけを比較する。拡縮しない。`--align center` は既定で、取り込みと同じ 9 方向を選べる。32×64 と 64×32 なら pad は 64×64、intersection は 32×32。返却寸法と左上原点の changedBounds は比較領域基準。
- compare の --output と apply の --diff は `--diff-mode mask|absolute|overlay` を受け付ける。compare は入力 PNG の RGBA を直接比較し、apply は上記の合成方式別の規則に従う。mask は変更箇所を #FFFF00FF、それ以外を #00000000 とする既定表示。absolute は変更なしを透明、変更ありを A=255 とし、RGB に各成分の絶対差を表示する。アルファだけが変化した場合は A の絶対差を RGB すべてに入れる。赤 #FFFF0000 から青 #FF0000FF への変更は #FFFF00FF となる。overlay は変更後に変更箇所を強調表示する。表示方式で差分件数を変えない。

```powershell
.\sm.bat compare Before.png After.png --size-mode pad --align center --diff-mode mask --output Diff.png --json
.\sm.bat capabilities --json
```

初回公開は SetPixel を本適用できる P1d とする。それまでは help で対応範囲を確認する。capabilities は実行環境の対応状況を返す。段階開発中も実際に利用可能なコマンドと操作だけを列挙する。部分対応の引数と制約は help に明記し、未対応指定は実行前に拒否する。Schema の掲載だけでは利用可能とみなさない。features は pixelEditing、animation、palette、spritePacking を必須とする。複合スプライトの atlas 出力に対応する場合は spritePacking を true とする。コマンドの引数は help、操作の定義は schema Operations で取得する。

```powershell
.\sm.bat list --folder Players --pattern "Player*" --json
.\sm.bat pixels Players/Player00 --image Head --rect 0,0,8,8 --format text --json
.\sm.bat pose Players/Player00 --animation Walk --frame 15.5 --json
.\sm.bat bounds Players/Player00 --mode visible --json
.\sm.bat hit Players/Player00 --point 192,108 --include-transparent --json
.\sm.bat events Players/Player00 --animation Walk --from 20 --to 80 --loop --json
.\sm.bat export Players/Player00 --animation Walk --format sheet --loop --step 5 --columns 4 --area bounds --output Walk.png
.\sm.bat compare Before.png After.png --tolerance 2 --ignore-transparent-rgb --output Difference.png --fail-on-difference --json
```

### 出力量と診断の取得

info は既定で概要だけを返す。pixels は必要な矩形に絞り、大きな領域では indexed または png を推奨する。rgba の配列名は rgba、indexed は colors（RGBA 配列）と indices（0 始まりの二次元配列）。この色表は画像内の色を表し、共通パレットの並びとは限らない。使用色集計と置換では A=0 同士の RGB を無視する。画素の直接取得・保存は元の RGBA を維持する。

全コマンドの診断は `--limit N`（正整数）と `--offset K`（0 始まり、既定 0）で部分取得する。既定は全件。検査と終了判定は全件に対して行う。errors、warnings、infos の順に連結してから切り出し、各配列に戻す。指定時は応答直下の page に totalCount（全件）、returnedCount（切り出した件数）、truncated（未返却あり）を返す。失敗時にページ内にエラーがない場合は、先頭エラー 1 件を errors に再掲し、ページ件数には数えない。

```json
{
	"success": true, "exitCode": 0, "command": "validate", "target": "Players/Player00",
	"data": { "checkedCount": 12 },
	"page": { "totalCount": 3, "returnedCount": 1, "truncated": true },
	"warnings": [{ "code": "UNUSED_IMAGE", "message": "OldHead.png は未使用です。" }],
	"errors": []
}
```

## 3. 出力 JSON と診断

[CommandResult](../sprite_master/schema/CommandResult.schema.json) は応答専用。ファイル用の type、formatVersion は付けない。success とプロセス終了値を一致させる。対象がない場合は target を null、失敗時に明細がなければ data を null とする。warnings、errors は常に配列。情報のみの診断は任意の infos。data のコマンド固有部分は第 2、4 節に従い、成功時は全 32 コマンドで data の型も検証する。失敗時は変更明細、検査件数、終了 8 の比較結果を個別に検証する。

```json
{
	"success": true,
	"exitCode": 0,
	"command": "order",
	"target": "Players/Player00",
	"data": { "elementIds": ["Head", "Body"] },
	"warnings": [],
	"errors": []
}
```

```json
{
	"success": false,
	"exitCode": 5,
	"command": "apply",
	"target": "Players/Player00",
	"data": { "operationCount": 3, "failedOperationIndex": 1, "committed": false },
	"warnings": [],
	"errors": [
		{
			"code": "IMAGE_LOCKED",
			"message": "Head の画像ロックを解除してから実行してください。",
			"file": "operations.json",
			"path": "/operations/1/image",
			"value": "Head",
			"operationIndex": 1,
			"operationType": "DrawPixelMap"
		}
	]
}
```

診断には固定の英語 code と日本語 message が必須。該当時に file、JSON Pointer の path、elementId、value、0 始まりの operationIndex、operationType を返す。機械判定には code を使う。構文エラーでは可能な限り、意味上のエラーでも位置を取得できる場合は line と column を 1 始まりで返す。標準入力でも同じ規則を使う。

| 終了 | 意味と代表的な code |
| --- | --- |
| 0 | 成功。UNUSED_IMAGE などの警告を含み得る |
| 1 | その他の実行エラー INTERNAL_ERROR |
| 2 | コマンド・引数不正 INVALID_ARGUMENT |
| 3 | データ不正。下記参照 |
| 4 | 入出力 READ_FAILED、BACKUP_FAILED、WRITE_FAILED |
| 5 | ELEMENT_LOCKED、IMAGE_LOCKED、SESSION_LOCKED |
| 6 | EXTERNAL_MODIFICATION。再取得して計画を作り直す |
| 7 | CONFIRMATION_REQUIRED。影響を確認して明示的に承認する |
| 8 | IMAGE_DIFFERENCE。比較結果を data に保持する |
| 130 | EXPORT_CANCELLED。出力のキャンセル完了 |

終了 3 の代表例は SPRITE_NOT_FOUND、ELEMENT_NOT_FOUND、IMAGE_NOT_FOUND、ANIMATION_NOT_FOUND、PALETTE_NOT_FOUND、DUPLICATE_ID、INVALID_NAME、INVALID_SIZE、INVALID_COLOR、INVALID_EASE、INVALID_FRAME、PARENT_NOT_FOUND、CIRCULAR_REFERENCE、PALETTE_LIMIT_EXCEEDED、KEY_ALREADY_EXISTS、KEY_NOT_FOUND、DURATION_EXCEEDED、UNSUPPORTED_VERSION、UNKNOWN_OPERATION。既存の孤立トラックなど [診断表](02-JsonFormat.md#9-検証と診断) の警告と、存在しない対象を直接編集するエラーを区別する。

## 4. 事前確認と保存

1. 入力形式と対象を確認し、読み取った状態の revision を取得する。形式は sha256: に続く小文字 16 進数 64 桁。`--expect-revision` と照合し、保存直前にも外部変更を再検査する。
2. 作業用データに配列順で適用する。各段階で対象、ロック、値、競合を検査する。最後に成果物全体の構造と参照を再検証する。validate は可能な限り全件を報告し、apply は続行できない操作で停止する。
3. dryRun、changed、operationCount、createdFiles、modifiedFiles、deletedFiles、addedElements、affectedElements、changedPixels、requiresConfirmation、revision、operationHash、committed を data に返す。事前確認では変更前の revision を返す。ファイル一覧は変更があるものだけ。失敗時は取得できた明細と該当時の failedOperationIndex を返す。
4. `--dry-run` は確認待ちでも検証成功なら 0、requiresConfirmation で通知する。制作データ、バックアップ、通常の書き出し先は変更しない。明示した --before、--preview、--diff だけを出力できる。
5. UnlockElement、UnlockImage、子孫・参照を伴う要素削除、PNG・アニメーション・パレット削除、既存画像の取り込み上書き、衝突先の上書き、貼り付けに伴う尺の延長、復元、復旧、編集設定の初期化には `--confirm` を要求する。通常の描画、基本値変更、明示的な SetKey 更新は不要。確認でロック、不正値、AddKey の重複、参照中 PNG の削除、外部変更を許可しない。
6. 本適用は再検証し、バックアップ指定を反映して変更分だけ保存する。バックアップ指定は排他。途中失敗時は一括操作全体を取り消す。事前確認と失敗時は committed が false。GUI と同様に破損した Editor.json の自動上書きを禁止する。

変更判定は基本仕様書第 6 章に従う。最終的に保存対象がない場合も成功（終了 0）。changed と committed は false、変更対象の各配列は空、changedPixels は 0。事前確認で変更予定があれば changed は true、committed は false。本適用で保存されれば両方 true。Normalize の書式変更も対象に含める。変更なしでも入力・権限・ロック・照合の検査は省略しない。

編集時の changedPixels は操作列開始前と終了後の画像を左上基準で照合する。共通領域で RGBA のいずれかが異なる座標と片側だけの領域の座標を各 1 とする。透明 RGB の差を含む。明示的な改名を先に対応付け、残りは操作列の開始・終了時の同じ画像パスで比較する。同名での削除・再作成も比較し、差がなくても削除確認は必要。対応しない追加・削除は各画像の全画素、改名だけなら 0。共有画像は 1 枚として数え、構造変更だけでは加算しない。compare の差分条件は適用しない。

プロジェクトフォルダの排他制御は基本仕様書に従う。GUI 起動中の読み取りは正式保存済みの状態に限定する。

GUI が開いているときに変更する場合は、作業全体を `work begin` と `work end` で囲む。動作は基本仕様書の「AI の作業中の画面ロック」に従う。

- 画面に未保存の変更があれば、begin は、利用者が扱いを選ぶまで最長 90 秒待つ。終了 5 なら、message の理由を利用者に伝え、確かめてからやり直す。
- 失敗して作業をやめるとき、利用者に質問して返答を待つときも、必ず end を実行する。
- 作業中に SESSION_LOCKED で拒否されたら、強制解除または 5 分の経過による解除。利用者に確かめてから begin をやり直す。
- 変更系コマンドを連続して実行しない 5 分以上の待ち時間がある場合は、`work status` を実行すると作業が続く。

```powershell
.\sm.bat apply Players/Player00 --input heart.json --dry-run --preview Preview.png --json
.\sm.bat apply Players/Player00 --input heart.json --expect-revision $revision --expect-operation-hash $operationHash --backup --json
```

2 行目には 1 行目の data.revision と data.operationHash を渡す。以下は既存の Head に子要素を追加する heart.json。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "CreateImage", "image": "Heart", "width": 8, "height": 8 },
		{
			"type": "DrawPixelMap",
			"image": "Heart",
			"colors": { ".": "#00000000", "R": "#FFFF3040", "H": "#FFFF9090" },
			"rows": [".RR..RR.", "RHRRRRRR", "RHRRRRRR", "RRRRRRRR", ".RRRRRR.", "..RRRR..", "...RR...", "........"]
		},
		{
			"type": "AddElement",
			"element": {
				"id": "Heart", "parentId": "Head", "image": "Heart",
				"size": { "width": 8, "height": 8 },
				"anchor": { "x": 0.5, "y": 1 }, "pivot": { "x": 0.5, "y": 0 },
				"position": { "x": 0, "y": 2 }, "priority": 1
			}
		}
	]
}
```

60 フレームで 1 回転し、30 でイベントを通知する例。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "CreateAnimation", "animation": "Spin", "durationFrames": 60 },
		{
			"type": "SetKeys", "animation": "Spin", "elementId": "Heart", "property": "rotation",
			"keys": [{ "frame": 0, "value": 0 }, { "frame": 60, "value": 360, "direction": 1, "ease": "Linear" }]
		},
		{ "type": "AddEvent", "animation": "Spin", "event": { "frame": 30, "name": "Half", "value": "" } }
	]
}
```

### 変更検出と複数ファイルの保存

- ハッシュの表記はすべて sha256: と小文字 16 進 64 桁。revision はルート相対パスを / 区切り、元の大小文字のまま UTF-8 バイト順に昇順ソートする。各ファイルの「パスのバイト長、パス、内容のバイト長、内容」を連結し SHA-256 を取る。長さは符号なし 64 ビットのビッグエンディアンとする。JSON と PNG は生バイト列を使い、改行だけの変更も検出する。更新日時は含めない。
- operationHash は対象と操作内容の照合に使う。apply ではコマンド名、対象の相対パス、既定画像名（未指定は空）、入力 JSON の生バイト列をこの順に各バイト長付きで連結して SHA-256 を取る。標準入力も同じ。単独の変更コマンドでは入力の代わりに変更に関わる引数名と解決後の値を名前順に各長さ付きで使う。確認・表示・事前確認・照合用の引数は除外する。 import、ImportImage、ImportPalette および将来の外部取り込みについて、操作順に各入力ファイルの長さと生バイト列を追記してからハッシュを確定する。同一ファイルも参照ごとに含める。検査した内容を取り込みに使用し、保存直前にも変更・消失を再検査する。
- 本適用時の --expect-operation-hash は任意。AI が --confirm を使う場合は --expect-revision と両方の指定を推奨する。照合不一致は終了 6 で、確認指定では回避できない。取り込み元が見つからない場合も本適用を中止する。初回の読み込み失敗は終了 4、照合対象の消失は終了 6 とする。
- palette NAME の paletteHash は maxColors と各色の名前・RGBA を登録順に連結した SHA-256。maxColors は符号なし 16 ビットのビッグエンディアン。各色は UTF-8 の名前のバイト長（上記 64 ビット）、名前、R・G・B・A の各 1 バイト。補った #00000000 も含める。パレットの ID と名前、空白、改行、インデント、16 進表記の大小は含めない。DrawIndexedMap の expectedPaletteHash は直前の操作まで反映した論理値と照合し、不一致なら終了 6。書式だけが変われば paletteHash は同じでも revision は変わる。

- revision の対象は複合スプライト定義、Elements 内の全 PNG、Animations 内の全 JSON、Editor.json、Animation.json、ルートの *.sm.json（保存した日時 savedAt と書き方の違いを除く）、関連付けたパレット。追加・削除・改名も検出する。無関係なパレット、個人設定、バックアップ、自動保存を除く。
- 別スプライトからのコピーではコピー元も検査する。操作固有の入力を含む事前確認の revision を同じ操作列の本適用に渡す。依存先に変更があれば終了 6。
- RenamePalette はプロジェクトフォルダ全体を検索し、全階層の Editor.json と *.sm.json の参照を更新する。事前確認では対象ファイルをすべて列挙し、保存時はパレット本体と全参照先を一括で扱う。1 件でも失敗すれば全件を取り消す。参照中の DeletePalette は --confirm でも禁止する。
- ロック解除は --confirm を必須とする。承認後は同じ操作列で解除、編集、再ロックできる。暗黙の解除は行わない。
- --before は変更前、--preview は仮適用後、--diff は両者の差分 PNG。同じ画面・倍率・描画条件を使い、別々の出力先を指定する。

```powershell
.\sm.bat apply Players/Player00 --input operations.json --dry-run --before Before.png --preview After.png --diff Difference.png --json
```

## 5. 一括操作一覧（133 種）

[Operations Schema](../sprite_master/schema/Operations.schema.json) の各 type に対応する。表は JSON のプロパティを空白区切りで示す。? は省略可、型なしは識別名。個別に指定のなかった引数名・既定値は本版の案とする。

- id は英数字、ハイフン、下線。nullableId は null も許可。path はルート相対、text は空でない文字列。bool は真偽値、yes は true 固定。int は整数、nat は 0 以上の整数、positive は正整数、dim は 8 以上の 8 の倍数。duration は nat または null。
- image? は操作自身、次に --image の順で解決し、両方なければエラー。ReplaceColor 系の allImages が true の場合は全 PNG を 1 回ずつ処理する。color は #AARRGGBB か #RRGGBB（A は FF）。既定は透明黒で新規作成・クリアする。
- project は preview、atlasSizeMode、limits、defaults の部分更新、editor は referenceImage。element は基本設定の省略項目に新規作成値を補う。patch は id、parentId、image を除く 1 項目以上。指定しなかった項目は保持する。改名時にイベントの自由文字列は書き換えない。
- importMode は Pad、Resize、Crop。align は Top/Center/Bottom と Left/Center/Right の組（中央のみ Center）。filter は Nearest、Bilinear。PNG の加工では表示サイズやキーを書き換えない。
- rect は x、y、width、height。points は x、y の配列、pixels は各点に color を追加。brush は 1、3、5、7。axis は X または Y。turn は −90、90、180、270 度。replacements は from、to の色対の配列。blend、mirrorX、mirrorY は既定 false。画像外の描画制限は基本仕様書に従う。
- DrawPixelMap の始点は既定 (0,0)。rows は同じ長さの非空文字列を上から並べる。1 コードポイントが 1 画素。colors は 1 文字から RGBA、または指定 palette 内の色名への対応表。使えない色の名前はエラー。skip に指定した文字は元の画素を維持する。未定義文字はエラー。透明色を blend 無効で描くと透明に置換する。
- limit は 4、16、64、256。entries は name、color の配列。paletteMode は None、Warning、Nearest。dither は None、Bayer2x2、Bayer4x4、Bayer8x8、FloydSteinberg。
- property と key は Animation の項目名と対応するキー本体。keys は同一項目の非空配列。時刻重複は禁止。continuous は position、rotation、scale、size、color のみ。ease は [Ease 一覧](06-Easing.md) に従う。画像・キーの buffer は一括適用内だけで有効。コピー後は別画像、別要素、別アニメーションにも貼れる。
- MirrorKeys は X、角度、方向の符号を反転する。60 フレームで offsetFrames が 30、wrap が true なら半周期ずらす。scope が Elements なら非空・重複なしの elementIds が必須でアニメーションイベントは固定。All では elementIds を禁止し、アニメーションイベントと明示尺も基本仕様書第 6.3 節に従って編集する。
- event は frame、name、文字列 value。eventPatch は name、value の一方または両方。index は操作直前の同一フレーム内で 0 始まり。空の name は入力エラー。削除には RemoveEvent を使う。

### 要素複製とキーの省略値

DuplicateElement の idMap は includeChildren が true のときに使える子孫の旧 ID から新 ID への対応表。後続操作で子孫を指定する場合は idMap の明示を推奨する。例えば LHand を RHand に対応付け、次の SetElement で RHand を指定する。変数や式は扱わない。親自身は newId で指定する。子孫以外、重複、既存 ID との衝突はエラー。明示した名前を先に確保し、残りは elements 順に旧 ID に _Copy、_Copy2、_Copy3 と付けて空きを探す。大小文字だけ違う衝突も避ける。複製した親子の参照とコピーしたキーに対応表を適用する。事前確認と本適用の data.idMaps は複製ごとの operationIndex と親を含む idMap を返す。

DuplicateElements は子孫を含めず、元を残して count 件を同じ親の末尾に昇順で追加する。ID は idPrefix と startIndex（既定 0）からの十進連番。digits（既定 1）はゼロ埋めの最小桁数で、桁あふれ時に切り捨てない。copyImages と copyKeys は既定 false で、PNG を共有し、キーは複製しない。true の場合はそれぞれ DuplicateElement と同じ複製規則を適用する。ID 衝突や要素数上限を全件確認し、1 件でも違反すれば操作列全体を中止する。結果は addedElements に生成順で返す。idMaps は同じ operationIndex で複製 1 件ごとに元と新 ID の組を返す。後続の操作で個別に姿勢やキーを設定できる。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "SetBlendMode", "blendMode": "Additive" },
		{
			"type": "DuplicateElements", "elementId": "Spark", "count": 32,
			"idPrefix": "Spark", "startIndex": 0, "digits": 2,
			"copyImages": false, "copyKeys": false
		},
		{ "type": "SetElement", "elementId": "Spark00", "values": { "rotation": 15 } }
	]
}
```

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{
			"type": "DuplicateElement", "elementId": "LArm", "newId": "RArm",
			"includeChildren": true, "copyImages": false, "copyKeys": true,
			"idMap": { "LHand": "RHand", "LFinger": "RFinger" }
		}
	]
}
```

| Ease を省略した場面 | 処理 |
| --- | --- |
| Animation ファイルの読み込み | 保存形式の項目別既定値を使う |
| GUI での追加 | 直前の Ease を引き継ぐ設定を優先する |
| AI での追加 | Project の defaults.animationEase、未設定なら Linear。サイズは Step を優先。新規回転の direction は 0 |
| AI での更新 | 既存の ease と direction をそれぞれ省略した場合に維持する |
| image、visible、flipX、flipY、priority | 常に Step 相当で ease の指定は禁止 |

SetKey と SetKeys は対象の要素・項目・時刻ごとに新規か更新かを判断する。明示値があれば許可されている項目に限りその指定を使う。

### 添字を使う操作と周回コピー

- UpdateEvent、MoveEvent、ReorderEvent、RemoveEvent は任意の expectedName を操作直前に照合する。不一致は EVENT_NAME_MISMATCH（終了 3）で一括操作を取り消す。
- DrawIndexedMap は DrawPixelMap と同じ始点・描画規則を使う。indices は上から順に並ぶ同幅・非空の行。0～255 の整数は指定パレットの番号（0 始まり。0 は必ず完全透明）で、範囲外の番号と使えない色の番号はエラー。使える番号は palette の usableColors で確認する。null は描画しない。透明色の番号は blend 無効なら透明色で上書きする。
- MirrorKeys の wrap 有効時は尺 F > 0 が必要。元の [0,F) だけをコピーし、移動先を F で折り返す。0 と F の評価値が異なる場合は警告する。halfCycle が true なら offsetFrames との併用は禁止し、F=61 なら 30 ずらす。generateEndKey が true ならコピー後の先頭評価値を終端に設定する。両フラグは既定 false、true には wrap が必要。既存キーの上書き確認は維持する。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "DrawIndexedMap", "image": "Head", "palette": "Hero256", "indices": [[null, 12], [0, 255]] },
		{ "type": "RemoveEvent", "animation": "Jump", "frame": 10, "index": 1, "expectedName": "Effect" },
		{ "type": "MirrorKeys", "animation": "Walk", "sourceElementId": "LArm", "targetElementId": "RArm", "mirrorX": true, "wrap": true, "halfCycle": true, "generateEndKey": true }
	]
}
```

### 制作データと共有設定

| type | 引数 | 動作 |
| --- | --- | --- |
| `CreateSprite` | `kind? name? memo?` | 対象を新規作成する。kind は CompositeSprite（既定）または Particle。name を省くとフォルダ名にする |
| `SetGroupOpacity` | `enabled:bool` | 複合スプライトの useGroupOpacity を変更する。実行時の不透明度は変更しない |
| `SetBlendMode` | `blendMode`（Alpha / Additive） | 共有する合成方式を変更する |
| `SetDescription` | `name? memo?` | 画面に示す名前と説明を変更する。一方以上を指定する。memo の空文字は説明を除く。フォルダ名は変えない |
| `DuplicateSprite` | `destination:path` | 同じプロジェクトフォルダ内の別フォルダへ複製する |
| `RenameSprite` | `newName? parentFolder?` | 一方以上を指定し rename と同じ移動・改名を行う。後続操作は移動後の対象を使う |
| `SetProject` | `values:project` | プロジェクト設定を部分更新する |
| `SetEditor` | `values:editor` | 共有の参照画像を設定・解除する |
| `SetPaletteBinding` | `palette mode?:paletteMode dithering?:dither` | パレットを関連付ける |
| `RemovePaletteBinding` | なし | パレットの関連付けを解除する |

### 要素とボーン

| type | 引数 | 動作 |
| --- | --- | --- |
| `AddElement` | `element:element` | 必須の id と任意の初期値で追加する |
| `SetElement` | `elementId values:patch` | 基本値の指定項目だけを更新する |
| `RemoveElement` | `elementId` | 子孫を含めて要素を削除し、PNG とキーは残す |
| `DuplicateElement` | `elementId newId includeChildren?:bool copyImages?:bool copyKeys?:bool idMap?:idMap` | 子孫・画像の独立化・キー複製を個別に指定する |
| `DuplicateElements` | `elementId count:positive idPrefix startIndex?:nat digits?:positive copyImages?:bool copyKeys?:bool` | 同じ親の下で指定要素を連番複製する |
| `RenameElement` | `elementId newId` | ID とその参照を更新する |
| `ReparentElement` | `elementId parentId:nullableId keepWorldTransform?:bool` | 親を変更する。null はルート |
| `ReorderElement` | `elementId index:nat` | 兄弟内の配列順を変更する |
| `SetElementImage` | `elementId image:nullableId` | 画像を割り当てる。null で解除する |
| `MakeImageUnique` | `elementId newName` | PNG を複製し対象だけ参照を変更する |
| `LockElement` | `elementId` | 要素をロックする |
| `UnlockElement` | `elementId` | 要素ロックを解除する |
| `LockImage` | `image` | 共有元の PNG をロックする |
| `UnlockImage` | `image` | 画像ロックを解除する |

### 画像ファイル

| type | 引数 | 動作 |
| --- | --- | --- |
| `CreateImage` | `image width:dim height:dim color?:color` | 8 の倍数の PNG を作成する |
| `ImportImage` | `image source:text mode?:importMode align?:align width?:dim height?:dim filter?:filter dithering?:dither` | 外部 PNG のコピーを取り込む |
| `DuplicateImage` | `image newName` | 画像を複製する |
| `RenameImage` | `image newName` | PNG と参照を改名する |
| `DeleteImage` | `image` | 指定した未使用画像を削除する |
| `ResizeImage` | `image? width:dim height:dim filter?:filter` | 画素を再サンプリングする |
| `ResizeCanvas` | `image? width:dim height:dim align?:align` | 絵を拡縮せず余白を変更する |
| `ClearImage` | `image? color?:color` | 全画素を指定色で置換する |

### ピクセル描画

| type | 引数 | 動作 |
| --- | --- | --- |
| `SetPixel` | `image? x:int y:int color:color blend?:bool mirrorX?:bool mirrorY?:bool` | 1 画素を描く |
| `SetPixels` | `image? pixels:pixels blend?:bool mirrorX?:bool mirrorY?:bool` | ミラー展開後に同一座標へ届く指定は入力配列の最後の色を採用し、操作開始時の画素へ 1 回だけ適用する |
| `DrawPixelMap` | `image? x?:int y?:int palette? colors:map rows:rows skip?:char blend?:bool mirrorX?:bool mirrorY?:bool` | 文字マップを描く |
| `DrawIndexedMap` | `image? x?:int y?:int palette indices expectedPaletteHash?:hash blend?:bool mirrorX?:bool mirrorY?:bool` | パレットの登録順で画素を描く。null は変更しない |
| `Stroke` | `image? points:points size?:brush color:color blend?:bool mirrorX?:bool mirrorY?:bool` | 点列を結び 1 ストロークで描く |
| `Erase` | `image? points:points size?:brush mirrorX?:bool mirrorY?:bool` | 点列を透明色で消す |
| `Line` | `image? x1:int y1:int x2:int y2:int color:color size?:brush blend?:bool mirrorX?:bool mirrorY?:bool` | 両端を含む直線を描く。Stroke と共通の丸め規則は Editing 第 4.1 節に従う |
| `Rectangle` | `image? x:int y:int width:positive height:positive color:color filled:bool size?:brush blend?:bool mirrorX?:bool mirrorY?:bool` | 矩形を描く |
| `Ellipse` | `image? x:int y:int width:positive height:positive color:color filled:bool size?:brush blend?:bool mirrorX?:bool mirrorY?:bool` | 外接矩形で楕円を描く |
| `Fill` | `image? x:int y:int color:color blend?:bool mirrorX?:bool mirrorY?:bool` | 上下左右の連結領域を塗りつぶす |
| `ReplaceColor` | `image? from:color to:color rect?:rect allImages?:bool` | 一致色を置換する |
| `ReplaceColors` | `image? replacements:replacements rect?:rect allImages?:bool` | 変更前の画素を基準に複数色を同時置換する |
| `Gradient` | `image? rect:rect startColor:color endColor:color axis:axis blend?:bool mirrorX?:bool mirrorY?:bool` | 矩形内に線形グラデーションを描く |

### 矩形領域

| type | 引数 | 動作 |
| --- | --- | --- |
| `CopyRegion` | `image? buffer rect:rect` | 画素を一時バッファへコピーする |
| `PasteRegion` | `image? buffer x:int y:int flipX?:bool flipY?:bool blend?:bool` | バッファを貼り付ける |
| `MoveRegion` | `image? rect:rect x:int y:int blend?:bool` | 元を透明化し移動する |
| `ClearRegion` | `image? rect:rect` | 範囲を透明化する |
| `FlipRegion` | `image? rect?:rect axis:axis` | X で左右、Y で上下を反転する |
| `RotateRegion` | `image? rect?:rect degrees:turn x?:int y?:int` | 90 度単位で回転する |
| `CopyFromImage` | `sourceImage sourceRect:rect image? x:int y:int blend?:bool` | 別の画像からコピーする |
| `CopyFromSprite` | `sourceSprite:path sourceImage sourceRect:rect image? x:int y:int blend?:bool` | 別の複合スプライトから画素をコピーする |

### パレット

- 色の対象は name か colorIndex（0 始まり）のどちらか一方で指定する。無名の色は name に #AARRGGBB か #RRGGBB を指定できる。0 番は色の変更、削除、移動ができない。
- palette と newName はパレットの ID、CreatePalette などの name は GUI に示すパレット名。name は 100 文字以内で日本語も使え、空文字は名前なしとする。memo はパレット説明で、1000 文字以内（改行可）、空文字は説明なしとする。
- AI が画像用にパレットを作るときは、色の役割が分かる名前を付けてよい。

| type | 引数 | 動作 |
| --- | --- | --- |
| `CreatePalette` | `palette name?:string memo?:string maxColors:limit colors?:entries` | 作成する。残りの色は無名の #00000000 で埋める。colors の先頭が透明でなければ 0 番に透明を加え、後ろへ 1 つずらす |
| `DuplicatePalette` | `palette newName name?:string memo?:string` | パレットを複製する。name を省くと、複製先は名前なしにする。memo を省くと説明も複製する |
| `RenamePalette` | `palette newName name?:string memo?:string` | ID を変え、ルート内の関連付けと共通設定も直す。name と memo は、省くと変えない |
| `SetPaletteName` | `palette name:string` | パレット名だけを変える。空文字で名前なしに戻す |
| `SetPaletteMemo` | `palette memo:string` | パレット説明だけを変える。空文字で説明なしに戻す |
| `DeletePalette` | `palette` | 未使用のパレットだけを削除する |
| `ImportPalette` | `palette source:text name?:string memo?:string` | 外部の Palette JSON を取り込む。name と memo は、省くと取り込む JSON の値を使う |
| `ExportPalette` | `palette output:text` | Palette JSON を書き出す |
| `SetPaletteLimit` | `palette maxColors:limit` | 上限を変更する。外れる枠に色か名前が残っていれば拒否する |
| `AddPaletteColor` | `palette name?:string color:color` | 最初の空き枠（無名の #00000000）に色を入れる。登録済みの色と、空きがないときは拒否する |
| `SetPaletteColor` | `palette name?:text colorIndex?:nat color:color` | 色だけを変更する |
| `RenamePaletteColor` | `palette name?:text colorIndex?:nat newName:string` | 色名を変更する。空文字で無名に戻す |
| `RemovePaletteColor` | `palette name?:text colorIndex?:nat` | 色を無名の #00000000 に戻す。ほかの色の番号は変わらない |
| `ReorderPaletteColor` | `palette name?:text colorIndex?:nat index:nat` | index の色と位置を入れ替える |
| `ExtractPalette` | `image? palette name?:string memo?:string maxColors:limit` | 使用色を抽出してパレットを作成する |
| `QuantizeImage` | `image? palette dithering?:dither` | パレットに合わせて減色する |

### アニメーション

| type | 引数 | 動作 |
| --- | --- | --- |
| `CreateAnimation` | `animation name?:string memo?:string durationFrames?:nat` | 空のアニメーションを作成する。animation は ID、name は画面に示す名前、memo は説明 |
| `DuplicateAnimation` | `animation newName` | 全トラック、イベント、説明を複製する。複製先は名前なしにする |
| `RenameAnimation` | `animation newName` | ID を変更する。画面に示す名前は変えない |
| `SetAnimationDescription` | `animation name?:string memo?:string` | 画面に示す名前と説明を変更する。一方以上を指定する。空文字は項目を除く |
| `DeleteAnimation` | `animation` | アニメーションを削除する |
| `SetDuration` | `animation durationFrames:duration` | 尺を明示する。null で自動算出に戻す |
| `ClearAnimation` | `animation` | キーとイベントをすべて消し明示尺は残す |
| `SetTrackTarget` | `animation elementId targetElementId` | トラックの対象 ID を変更する |
| `RemoveTrack` | `animation elementId` | 指定トラックを削除する |

### キーと時間編集

| type | 引数 | 動作 |
| --- | --- | --- |
| `AddKey` | `animation elementId property:property key:key` | 既存キーがあれば失敗する |
| `SetKey` | `animation elementId property:property key:key` | 新規追加または更新する |
| `SetKeys` | `animation elementId property:property keys:keys` | 同じ項目の複数キーを追加・更新する |
| `UpdateKey` | `animation elementId property:property key:key` | 対象時刻に既存キーがなければ失敗する |
| `RemoveKey` | `animation elementId property:property frame:nat` | 指定項目のキーだけを削除する |
| `MoveKey` | `animation elementId property:property frame:nat toFrame:nat` | キーを移動する |
| `CopyKeys` | `animation elementId property?:property from:nat to:nat buffer` | 指定範囲をキーバッファへコピーする |
| `PasteKeys` | `animation elementId buffer frame:nat` | 先頭時刻を合わせてキーを貼る |
| `MirrorKeys` | `animation sourceElementId targetElementId mirrorX:yes offsetFrames?:int wrap?:bool halfCycle?:bool generateEndKey?:bool` | 左右反転コピーと周期内の時間移動を行う |
| `SetEase` | `animation elementId property:continuous frame:nat ease:ease` | 指定キーの Ease を変更する |
| `InsertFrames` | `animation frame:nat count:positive scope:scope elementIds?:ids` | 指定位置にフレームを挿入する |
| `DeleteFrames` | `animation frame:nat count:positive scope:scope elementIds?:ids` | 指定位置から連続するフレームを削除する |
| `ShiftKeys` | `animation elementId property?:property from:nat to:nat offsetFrames:int` | 範囲内のキーだけを時間移動する |

#### フレーム 0 のキー（推奨）

AI がアニメーションを作るときは、次のとおりにする。必須ではなく、フレーム 0 のキーがなくてもエラーや警告にはしない。

- 開始直後から大きく動く場合は、動かす要素の position、rotation、scale の 3 項目すべてにフレーム 0 のキーを打ち、開始時の姿勢を明示する。この 3 項目は、途中で変えないものも含める。
- 値は、そのアニメーションの開始姿勢とする。基本姿勢から始めるなら、基本姿勢と同じ値を記録する。
- 動きが小さい場合や、基本姿勢から徐々に動き出す場合は、省いてよい。

理由は、今後、複数のアニメーションを連続して再生するときに、モーションブレンドで間を補間する可能性があるため。開始姿勢がキーとして残っていれば、つなぐ先の姿勢がデータから決まる。

次は、基本姿勢の位置が (30, 12)、拡縮が 1 の RArm を、振り上げた角度から始める例。位置と拡縮には基本姿勢と同じ値を記録する。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "SetKey", "animation": "Attack", "elementId": "RArm", "property": "position", "key": { "frame": 0, "x": 30, "y": 12 } },
		{ "type": "SetKey", "animation": "Attack", "elementId": "RArm", "property": "rotation", "key": { "frame": 0, "value": 120 } },
		{ "type": "SetKey", "animation": "Attack", "elementId": "RArm", "property": "scale", "key": { "frame": 0, "value": 1 } },
		{ "type": "SetKey", "animation": "Attack", "elementId": "RArm", "property": "rotation", "key": { "frame": 8, "value": -30, "ease": "OutQuad" } }
	]
}
```

### イベント

| type | 引数 | 動作 |
| --- | --- | --- |
| `AddEvent` | `animation event:event` | 同時刻の末尾に追加する |
| `UpdateEvent` | `animation frame:nat index:nat expectedName?:text values:eventPatch` | 名前または値を更新する |
| `RemoveEvent` | `animation frame:nat index:nat expectedName?:text` | 指定した 1 件を削除する |
| `MoveEvent` | `animation frame:nat index:nat expectedName?:text toFrame:nat` | 移動先の同時刻末尾へ移す |
| `CopyEvents` | `animation from:nat to:nat toFrame:nat targetAnimation?` | 範囲先頭を合わせて複製する |
| `ReorderEvent` | `animation frame:nat index:nat expectedName?:text toIndex:nat` | 同一フレーム内で順序を変える |
| `ClearEvents` | `animation` | イベントだけを全削除する |


### 挙動とエミッター

パーティクル専用。behavior と emitter の id、emitter の elementId は必須で、他の項目を省略すると [パーティクル仕様書 第 2 章](05-ParticleSpecification.md) の既定値を補う。values は指定した末端の項目だけを更新し、配列、shape、animation は全体を置き換える。

| type | 引数 | 動作 |
| --- | --- | --- |
| `AddBehavior` | `behavior` | 挙動を追加する。emitters も同時に指定できる |
| `SetBehavior` | `behaviorId values` | id と emitters を除く設定を更新する。name（画面に示す名前）と memo（説明）は、空文字で除く |
| `RenameBehavior` | `behaviorId newId` | 識別名を変更する |
| `DuplicateBehavior` | `behaviorId newId` | エミッターと説明を含めて複製する。複製先は名前なしにする |
| `RemoveBehavior` | `behaviorId` | 確認後に削除する |
| `ReorderBehavior` | `behaviorId index:nat` | 並べ替える。先頭が既定の挙動になる |
| `AddEmitter` | `behaviorId emitter` | エミッターを追加する |
| `SetEmitter` | `behaviorId emitterId values` | id を除く設定を更新する |
| `RenameEmitter` | `behaviorId emitterId newId` | 識別名を変更する。乱数の割り当てが変わるため警告する |
| `DuplicateEmitter` | `behaviorId emitterId newId targetBehaviorId?` | 同じ挙動または別の挙動に複製する |
| `RemoveEmitter` | `behaviorId emitterId` | 確認後に削除する |
| `ReorderEmitter` | `behaviorId emitterId index:nat` | 描画順を変更する。後ろほど手前に描く |

### アニメーションステート群

複合スプライト専用。規則は [アニメーションステート群仕様書](15-AnimationStates.md) に従う。グループは `groupId`、レイヤーは番号（0～15）、遷移はレイヤーの中の優先順（0 始まり）で指定する。

| type | 引数 | 動作 |
| --- | --- | --- |
| `CreateStateGroup` | `group` | グループを追加する。parameters と layers も同時に指定できる。layers を省くと、空のレイヤー 0 を作る |
| `DuplicateStateGroup` | `groupId newId` | 複製する。複製先は名前なしにする |
| `RenameStateGroup` | `groupId newId` | ID を変更する |
| `DeleteStateGroup` | `groupId` | 確認後に削除する |
| `SetStateGroupInfo` | `groupId name? memo?` | 名前と説明を変更する。空文字で除く |
| `SetParameter` | `groupId parameter` | 追加するか、指定した項目だけを更新する。追加には type が必要。default と holdFrames は null で除く |
| `RenameParameter` | `groupId parameterId newId` | ID と、条件と、変数をオンにする操作の参照を変更する |
| `DeleteParameter` | `groupId parameterId` | 削除する。使用中なら PARAMETER_IN_USE |
| `SetStateLayer` | `groupId layer newLayer? name? initial?` | 追加するか、番号、名前、最初のステートを変更する |
| `DeleteStateLayer` | `groupId layer` | 削除する。ステートがあれば確認が必要 |
| `SetState` | `groupId state layer?` | 追加するか、指定した項目だけを更新する。追加には layer が必要。animation の null は「なし」。レイヤーの間は移せない |
| `RenameState` | `groupId stateId newId` | ID と、遷移の参照を変更する |
| `DeleteState` | `groupId stateId` | 付いている遷移とともに削除する。遷移があれば確認が必要 |
| `AddTransition` | `groupId transition index?` | 先のステートのレイヤーに追加する。index を省くと最後 |
| `UpdateTransition` | `groupId layer index values` | 指定した項目だけを更新する。conditions は全体を置き換える |
| `MoveTransition` | `groupId layer index toIndex` | 優先順を変更する |
| `DeleteTransition` | `groupId layer index` | 削除する |
| `ArrangeStates` | `groupId layer?` | 図の位置を整列する。layer を省くと全レイヤー |

例は、待機から歩きへの遷移を加える。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "SetParameter", "groupId": "Game", "parameter": { "id": "Walking", "name": "歩き中", "type": "Bool" } },
		{ "type": "SetState", "groupId": "Game", "layer": 0, "state": { "id": "Idle", "animation": "Idle", "loop": true } },
		{ "type": "SetState", "groupId": "Game", "layer": 0, "state": { "id": "Walk", "animation": "Walk", "loop": true } },
		{
			"type": "AddTransition", "groupId": "Game",
			"transition": { "from": "Idle", "to": "Walk", "blend": 8, "conditions": [{ "parameter": "Walking", "value": true }] }
		}
	]
}
```

- 応答の affectedStateGroups に、変更のあったグループの ID を返す。
- RenameAnimation は、ステートの参照も変更する。イベントを改名しても、遷移とステートの marker は変えず、MARKER_MISSING で警告する。marker は UpdateTransition か SetState で変更する。

`states-run T --group ID --to F` は、グループをフレーム 0 から F（36000 まで）まで進めた結果を返す。データは変えない。

| 引数 | 内容 |
| --- | --- |
| `--set F:PARAMETER[=VALUE],...` | 時刻 F にパラメータを変える。VALUE は true、false、数値。省くと true で、`Trigger` に使う。例 `0:Walking=true,30:Attack` |
| `--state ID` | 始めるステート。省くと、全レイヤーが最初のステートで始まる |
| `--blend N` | 始めるときに、基本姿勢からつなぐフレーム数 |

応答の log は、起きた順に Transition（frame、layer、index、from、to）と Event（frame、layer、state、name、value、オンにした `Trigger` の signals）を並べる。layers は最後のステート、アニメーション、再生位置、つなぐ途中か、parameters は最後の値、settledFrame は落ち着いた時刻（落ち着いていなければ null）。同じ時刻の遷移が上限に達したら TRANSITION_LIMIT で警告する。

### 参照修復と整理

| type | 引数 | 動作 |
| --- | --- | --- |
| `ReplaceElementReferences` | `sourceElementId targetElementId animation?` | 欠落した対象 ID を一括置換する |
| `RemoveOrphanTracks` | `animation?` | 欠落参照のトラックを削除する |
| `DeleteUnusedImages` | なし | 全アニメーションを含めて未使用の画像を削除する |
| `ResetEditor` | なし | 共有編集設定を明示的に初期化する |
| `Normalize` | なし | 保存形式を正規化する |

[P5 第4節](records/P5Plan.md) に従う。破損時の ResetEditor は単独・退避必須。restore と recover は種別を照合し、確認後に現状を退避して正式反映する。世代は削除しない。

### 配布出力の照合

export は revision に対象一覧と制作元・出力先・管理記録の状態、operationHash に解決した出力条件と出力先を反映する。事前確認後の --expect-revision または --expect-operation-hash 不一致は終了 6。連番は Walk_000005.png のように命名し、画像出力は全件新規のみ。

## 6. パーティクル

種類は同名 JSON の type で自動判別する。設定項目と計算規則は [パーティクル仕様書](05-ParticleSpecification.md)、再生の共通指定は同 6.1 節に従う。画像、描画、パレット、アニメーション、キー、保存世代の操作は複合スプライトと共用する。

| 対象 | 使い方 |
| --- | --- |
| 挙動 | `render`、`bounds`、`simulate` に `--behavior --time --seed --loop --emitter` を指定する。`--origin X,Y` は render と bounds で使う |
| 一覧画像 | `render T --sheet --from S --to S --step N --columns N`。N は 1/60 秒単位。--to の時刻は含まず、`--include-end-frame` で加える |
| パーツのアニメーション | `render`、`bounds` に `--animation NAME --frame F` を指定する。挙動の指定とは併用できない |
| 変更前後の比較 | `apply --before --preview --diff` に `--behavior --time --seed --emitter --origin` を指定する。前後は同じ乱数の値で描く |

- 応答の behavior、seed、loop、time で同じ結果を再現できる。apply は affectedBehaviors に変更のあった挙動を返し、プレビューを作成したときは seed も返す。
- `--loop` は on と off を受け付け、値の省略は on と同じ。複合スプライトでは従来どおり値なしで使える。
- 加算のエミッターがある挙動は、背景を省略すると黒の上に描く。透明背景を指定した場合は全粒子を通常合成とする。
- `order`、`hit`、`pose`、`events`、`states-run`、アニメーションステート群の 18 操作と、ReparentElement、SetGroupOpacity、SetBlendMode、イベントの 7 操作はパーティクルでは使えない。挙動の指定と 12 操作は複合スプライトでは使えない。いずれも UNSUPPORTED_TARGET（終了 3）。
- 使用中のパーツは ELEMENT_IN_USE、使用中のアニメーションは ANIMATION_IN_USE（いずれも終了 3）で削除を拒否し、参照元を示す。
- 未使用のパーツ・画像・アニメーションの警告は `validate` だけで返す。
- `export` の png は `--time`、sequence と sheet は `--from --to --step` で挙動の時刻を指定する。`--animation` を指定するとパーツのアニメーションを出力する。連番の名前は採取順（例 `Burn_000000.png`）で、応答に使用した seed を返す。透明背景では全粒子を通常合成し、加算の見た目が必要なら不透明な `--background` を指定する。
- elements と atlas の出力では、挙動が使うアニメーションを除外できない（ANIMATION_IN_USE、終了 3）。`--verify` は各パーツ、アニメーション、挙動を比較する。比較時刻は [パーティクル仕様書 第 7 章](05-ParticleSpecification.md) に従う。

```json
{
	"type": "Operations",
	"formatVersion": 2,
	"operations": [
		{ "type": "AddElement", "element": { "id": "Spark", "image": "Spark" } },
		{
			"type": "AddBehavior",
			"behavior": {
				"id": "Pop", "duration": 0.5,
				"emitters": [{
					"id": "Spark", "elementId": "Spark", "blendMode": "Additive",
					"emission": { "endTime": 0, "rate": 0, "bursts": [{ "time": 0, "count": 32 }] },
					"initial": { "lifetime": { "min": 0.4, "max": 0.8 }, "directionMode": "Outward" }
				}]
			}
		},
		{ "type": "SetEmitter", "behaviorId": "Pop", "emitterId": "Spark", "values": { "initial": { "speed": { "max": 80 } } } }
	]
}
```
