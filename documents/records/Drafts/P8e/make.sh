#!/usr/bin/env bash
# CLI だけで見本を作り直す。制作ルートは実行のたびに空から作る。プロジェクトのルートで実行する。
set -euo pipefail
export PYTHONIOENCODING=utf-8
here=documents/records/Drafts/P8e
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
sm() { .venv/Scripts/python.exe -m sprite_master "$@" --root "$root" --json; }
mkdir -p "$here/Project"
printf '{\n\t"type": "Project",\n\t"formatVersion": 1\n}\n' > "$root/Project.sm.json"
for name in Campfire Sparks; do
	sm create "Effects/$name" --type particle
	sm apply "Effects/$name" --input "$here/$name.json" --confirm
	sm validate "Effects/$name"
done
view="--screen 96x96 --scale 2 --background #FF141824 --origin 48,20"
sm render Effects/Campfire --behavior Burn --sheet --from 0 --to 2 --step 12 --columns 5 $view --output "$root/Campfire_Burn.png"
sm render Effects/Campfire --behavior Smolder --sheet --from 0 --to 2 --step 24 --columns 5 $view --output "$root/Campfire_Smolder.png"
sm render Effects/Campfire --behavior Pop --seed 3 --sheet --from 0 --to 1 --step 6 --columns 5 $view --output "$root/Campfire_Pop.png"
view="--screen 128x96 --scale 2 --background #FF141824"
sm render Effects/Sparks --behavior Burst --sheet --from 0 --to 1 --step 6 --columns 5 $view --output "$root/Sparks_Burst.png"
sm render Effects/Sparks --behavior Grind --sheet --from 0 --to 1 --step 6 --columns 5 $view --origin 100,60 --output "$root/Sparks_Grind.png"
sm simulate Effects/Sparks --behavior Burst --time 0.2 > "$root/Sparks_Burst.json"
cp "$root"/*.png "$root/Sparks_Burst.json" "$here/"
cp -r "$root/Effects" "$root/Project.sm.json" "$here/Project/"
