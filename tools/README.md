# Updating the game catalog

These tools read schematic metadata from the installed game's pak files and
produce `game_data.json`. Run the commands from the repository root with Python
3.12 or later and [repak](https://github.com/trumank/repak) on your PATH
(tested with repak v0.2.3).

## 1. Extract the metadata

Find `FSD/Content/Paks/FSD-WindowsNoEditor.pak` in your Steam installation.
On Linux, use the game directory in your Steam/Proton library. Choose a new
output directory outside the game installation.

Linux shell:

```sh
PAK="/path/to/Deep Rock Galactic/FSD/Content/Paks/FSD-WindowsNoEditor.pak"
OUT="$(mktemp -d)"
python tools/extract_game_assets.py --pak "$PAK" --output "$OUT/assets"
```

PowerShell:

```powershell
$pak = 'C:\path\to\Deep Rock Galactic\FSD\Content\Paks\FSD-WindowsNoEditor.pak'
$out = Join-Path ([IO.Path]::GetTempPath()) ('drg-catalog-' + [guid]::NewGuid())
python tools/extract_game_assets.py --repak repak.exe --pak $pak --output "$out/assets"
```

The helper extracts `.uasset`/`.uexp` pairs for schematic banks, overclocks,
cosmetics and seasons, plus `Game.locres`. It also includes weapon `ID_`,
`WPN_` and `IDAT_` metadata so new weapons can be identified without an entry in
the old catalog. Mesh and texture assets are not selected. The extracted tree
must retain the case-sensitive `FSD/Content` paths.

For multiple pak files, repeat `--pak` in base-to-patch order. Later files take
precedence. Extraction refuses an existing output directory and never writes
into the game installation. Keep extracted game files out of source control
and release packages.

## 2. Generate an updated catalog

Use `--output` to write a new JSON file:

```sh
python tools/import_game_data.py --input "$OUT/assets" --previous game_data.json --output "$OUT/game_data.next.json"
```

In PowerShell, use `$out` instead of `$OUT`. The destination must not already
exist. Review the generated file before replacing `game_data.json`.

The importer reads GUIDs, forging costs, item names and weapon associations
from the game assets. It follows each weapon's `OwningItem` through its item
identifier and blueprint to `ItemData.Name`. Names are resolved against the
English `Game.locres`.

`--previous` supplies the set of existing schematic GUIDs, which must not be
lost, and any explicit weapon localization keys to retain for equivalent
names. It does not supply weapon-bank associations or forging costs. A new
weapon therefore does not need a hand-written mapping. To build without an
existing catalog, pass a JSON file containing `{}` as `--previous`.

If extraction was split across directories, repeat `--input` in base-to-patch
order. The last copy of each package or locale wins. Missing required assets,
unresolved names and missing previous GUIDs stop the import rather than
producing a partial catalog.

## 3. Check reproducibility

Use `--check` to compare the catalog generated in memory with an existing file:

```sh
python tools/import_game_data.py --input "$OUT/assets" --previous game_data.json --check game_data.json
```

This command writes nothing. Exit code `0` means the JSON values match; `1`
means they differ. The comparison target is the file passed to `--check`,
which need not be the same as `--previous`. `--output` and `--check` are
mutually exclusive.

Use assets from the same game build when reproducing the bundled catalog.
After a game update, a difference is expected: generate a candidate with
`--output`, inspect its names, costs and GUIDs, then replace the bundled file
when the changes are correct. The catalog records the English resource's
SHA-256 for identifying the input used to generate it.

## Updating display translations

After extracting the assets, regenerate the base English, Simplified Chinese
and Traditional Chinese bundle:

```sh
python -m tools.import_localization --input "$OUT/assets" --languages en zh-CN zh-TW --output "$OUT/base_locales.next.json"
```

The importer uses `localization.json` for supported locales, UI resource keys
and editor-only translations. Official item text comes from each locale's
`Game.locres`. The output records resource hashes and translation coverage;
missing official strings fall back to English at runtime. This command changes
neither schematic identities nor forging costs.

Review the generated bundle before replacing `base_locales.json`. As with the
catalog importer, the output path must be new. The runtime bundle is included
in PyInstaller and Nix packages alongside `game_data.json` and `editor.ui`.

For the additional 14 languages, generate an overlay using the reviewed base
bundle and `editor_locales.json`:

```sh
python -m tools.import_localization --input "$OUT/assets" --editor-locales editor_locales.json --base-locales "$OUT/base_locales.next.json" --output "$OUT/game_locales.next.json"
```

This output contains only differences from the selected base, with source
hashes and coverage for all 17 languages. Review both files before replacing
`base_locales.json` and `game_locales.json` together. To reproduce the current
overlay alone, pass the bundled `base_locales.json` to `--base-locales` instead.
Both runtime bundles are included in the application packages.
