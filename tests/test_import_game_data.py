import json
import subprocess
import sys
import struct

import pytest

from tools.extract_game_assets import catalog_entries, extract
from tools.import_game_data import build_catalog, read_locres, resolve_weapon_key
from tests.cooked_assets import write_asset, write_locres


def test_saved_weapon_key_disambiguates_localized_duplicate():
    shared_text = "Deepcore GK2"
    first = ("", "18CF5764481048BC5609CC9BA0DBD994")
    second = ("", "DUPLICATE")
    english = {first: (0, shared_text), second: (0, shared_text)}
    assert resolve_weapon_key(second, english, {shared_text: list(first)}) == first


def test_missing_weapon_key_does_not_guess_from_duplicate_names():
    shared_text = "Deepcore GK2"
    first = ("", "18CF5764481048BC5609CC9BA0DBD994")
    second = ("", "DUPLICATE")
    english = {first: (0, shared_text), second: (0, shared_text)}
    with pytest.raises(ValueError, match="Missing English localization"):
        resolve_weapon_key(("", "MISSING"), english, {})


def empty_locres(root):
    path = root / "FSD/Content/Localization/Game/en/Game.locres"
    path.parent.mkdir(parents=True)
    path.write_bytes(bytes.fromhex("0e147475674a03fc4a15909dc3377f1b")
                     + struct.pack("<Bqiii", 2, 33, 0, 0, 0))
    return path


def test_metadata_selection_preserves_linux_paths_and_excludes_meshes():
    wanted = [
        "FSD/Content/GameElements/Seasons/Season7/Season_07.uasset",
        "FSD/Content/GameElements/Seasons/Season7/Season_07.uexp",
        "FSD/Content/Weapons/OSB_Test.uasset",
        "FSD/Content/Weapons/OC_Test.uexp",
        "FSD/Content/Localization/Game/en/Game.locres",
        "FSD/Content/WeaponsNTools/Novel/ID_Novel.uasset",
        "FSD/Content/WeaponsNTools/Novel/IDAT_Novel.uexp",
        "FSD/Content/WeaponsNTools/Novel/WPN_Novel.uasset",
    ]
    ignored = ["FSD/Content/Weapons/Mesh.uasset", "FSD/Content/Weapons/OC_Test.png",
               "FSD/Content/WeaponsNTools/Novel/WPN_Novel.png",
               "FSD/Content/WeaponsNTools/Novel/SK_Mesh.uasset",
               "FSD/Content/Season_07_Challenge.uasset", "Engine/Content/OSB_Test.uasset"]
    assert catalog_entries("\n".join(wanted + ignored)) == sorted(wanted)


def test_extraction_rejects_paths_escaping_output():
    with pytest.raises(ValueError, match="Unsafe pak entry"):
        catalog_entries("FSD/Content/../../OC_Test.uasset")


def test_extraction_refuses_game_directory(tmp_path):
    pak = tmp_path / "game/FSD/Content/Paks/base.pak"
    pak.parent.mkdir(parents=True)
    pak.touch()
    with pytest.raises(ValueError, match="outside the game installation"):
        extract("repak", [pak], tmp_path / "game/extracted")
    assert not (tmp_path / "game/extracted").exists()


def test_catalog_missing_resources_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="FSD/Content"):
        build_catalog([tmp_path], {})


def test_catalog_does_not_drop_old_schematics(tmp_path):
    empty_locres(tmp_path)
    previous = {"Weapons": {"0123456789ABCDEF0123456789ABCDEF": {}}}
    with pytest.raises(ValueError, match="Existing schematics missing"):
        build_catalog([tmp_path], previous)


def test_locres_rejects_unsupported_version(tmp_path):
    path = empty_locres(tmp_path)
    data = bytearray(path.read_bytes())
    data[16] = 9
    path.write_bytes(data)
    with pytest.raises(ValueError, match="Unsupported localization version 9"):
        read_locres(path)


NEW_GUID = "0123456789ABCDEF0123456789ABCDEF"
WEAPON_KEY = ("UI", "NewWeapon")


@pytest.fixture
def weapon_assets(tmp_path):
    package = "/Game/WeaponsNTools/Novel/"
    identifier = package + "ID_Novel.ID_Novel"
    write_asset(tmp_path, package + "OSB_Novel", [
        ("OSB_Novel", "/Script/FSD.OverclockBank", {
            "OwningItem": ("ObjectProperty", identifier),
        }),
        ("Item", "/Script/FSD.OverclockShematicItem", {
            "OwningItem": ("ObjectProperty", identifier),
            "Overclock": ("ObjectProperty", package + "OC_Novel.OC_Novel"),
        }),
        ("SCE_Novel", "/Script/FSD.Schematic", {
            "Category": ("ObjectProperty", "/Game/Categories.SCAT_OC_Clean"),
            "UsedByCharacter": ("ObjectProperty", "/Game/Character.ScoutID"),
            "Item": ("ObjectProperty", 2),
            "CraftingCost": ("MapProperty", {"/Game/Resources.RES_Credits": 100,
                                             "/Game/Resources.RES_CARVED_Bismor": 2}),
            "SaveGameID": ("StructProperty", NEW_GUID),
        }),
    ])
    write_asset(tmp_path, package + "OC_Novel", [
        ("OC_Novel", "/Script/FSD.Overclock", {
            "Name": ("TextProperty", ("UI", "NewOverclock", "Official Overclock")),
        }),
    ])
    write_asset(tmp_path, package + "ID_Novel", [
        ("ID_Novel", "/Script/FSD.ItemID", {
            "Item": ("SoftObjectProperty", package + "WPN_Novel.WPN_Novel_C"),
        }),
    ])
    write_asset(tmp_path, package + "WPN_Novel", [
        ("WPN_Novel_C", "/Script/Engine.BlueprintGeneratedClass", {}),
        ("Default__WPN_Novel_C", 1, {"UpgradableItem": ("ObjectProperty", 3)}),
        ("Upgradable", "/Script/FSD.UpgradableItem", {
            "ItemData": ("ObjectProperty", package + "IDAT_Novel.IDAT_Novel"),
        }),
    ])
    write_asset(tmp_path, package + "IDAT_Novel", [
        ("IDAT_Novel", "/Script/FSD.ItemData", {
            "Name": ("TextProperty", (*WEAPON_KEY, "Official New Weapon")),
        }),
    ])
    write_locres(tmp_path, {
        ("UI", "DuplicateName"): "Official New Weapon",
        WEAPON_KEY: "Official New Weapon",
        ("UI", "NewOverclock"): "Official Overclock",
    })
    return tmp_path


def test_new_bank_imports_without_a_previous_weapon(weapon_assets):
    catalog = build_catalog([weapon_assets], {})
    assert catalog["items"]["Weapons"][NEW_GUID] == {
        "dwarf": "Scout", "name": "Official Overclock", "weapon": "Official New Weapon",
        "cost": {"credits": 100, "bismor": 2},
        "asset": "FSD/Content/WeaponsNTools/Novel/OC_Novel.uasset",
    }
    assert catalog["weapon_keys"] == {"Official New Weapon": list(WEAPON_KEY)}
    assert catalog["item_keys"][NEW_GUID] == ["UI", "NewOverclock"]


def test_existing_weapon_retains_saved_translation_identity(weapon_assets):
    saved = {"Official New Weapon": ["UI", "DuplicateName"]}
    catalog = build_catalog([weapon_assets], {}, saved)
    assert catalog["weapon_keys"] == saved
    assert catalog["items"]["Weapons"][NEW_GUID]["weapon"] == "Official New Weapon"


def test_missing_weapon_metadata_does_not_fall_back_to_previous_catalog(weapon_assets):
    (weapon_assets / "FSD/Content/WeaponsNTools/Novel/IDAT_Novel.uasset").unlink()
    previous = {"Weapons": {NEW_GUID: {"weapon": "Official New Weapon"}}}
    with pytest.raises(ValueError, match="Missing extracted asset: .*IDAT_Novel"):
        build_catalog([weapon_assets], previous, {"Official New Weapon": list(WEAPON_KEY)})


def test_patch_input_overrides_weapon_metadata(weapon_assets, tmp_path):
    patch = tmp_path / "patch"
    write_asset(patch, "/Game/WeaponsNTools/Novel/IDAT_Novel", [
        ("IDAT_Novel", "/Script/FSD.ItemData", {
            "Name": ("TextProperty", ("UI", "PatchedWeapon", "Updated Weapon")),
        }),
    ])
    write_locres(patch, {("UI", "PatchedWeapon"): "Updated Weapon",
                         ("UI", "NewOverclock"): "Official Overclock"})
    catalog = build_catalog([weapon_assets, patch], {})
    assert catalog["items"]["Weapons"][NEW_GUID]["weapon"] == "Updated Weapon"
    assert catalog["weapon_keys"] == {"Updated Weapon": ["UI", "PatchedWeapon"]}


def test_output_writes_new_catalog_and_check_compares_its_target(weapon_assets, tmp_path):
    previous = tmp_path / "previous.json"
    previous.write_text("{}", encoding="utf-8")
    output = tmp_path / "catalog.json"
    command = [sys.executable, "tools/import_game_data.py", "--input", str(weapon_assets),
               "--previous", str(previous)]

    def invoke(*options):
        return subprocess.run(command + list(options), capture_output=True, text=True)

    result = invoke("--output", str(output))
    assert result.returncode == 0, result.stderr
    generated = output.read_bytes()
    assert json.loads(generated)["items"]["Weapons"][NEW_GUID]["weapon"] == "Official New Weapon"
    result = invoke("--check", str(output))
    assert result.returncode == 0, result.stderr
    assert f"Catalog matches {output}" in result.stdout
    result = invoke("--check", str(previous))
    assert result.returncode == 1
    assert "Catalog differs" in result.stderr
    assert invoke("--output", str(output)).returncode != 0
    assert output.read_bytes() == generated
    assert previous.read_text(encoding="utf-8") == "{}"
