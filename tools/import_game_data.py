"""Rebuild schematic metadata from extracted DRG UE4.27 game assets.

Inputs contain FSD/Content, including English Game.locres and paired
.uasset/.uexp files. See tools/README.md for extraction and catalog generation.
Only Schematic exports are forgeable core IDs; underlying cosmetic IDs are not.
"""
import argparse
import re
from collections import defaultdict
import hashlib
import io
import json
from pathlib import Path
import struct


def integer(stream, fmt="<i"):
    size = struct.calcsize(fmt)
    return struct.unpack(fmt, stream.read(size))[0]


def fstring(stream):
    length = integer(stream)
    size = length if length >= 0 else -length * 2
    return stream.read(size).decode("utf-8" if length >= 0 else "utf-16-le").rstrip("\0")


def read_locres(path):
    stream = io.BytesIO(path.read_bytes())
    if stream.read(16) != bytes.fromhex("0e147475674a03fc4a15909dc3377f1b"):
        raise ValueError(f"Unsupported localization format: {path}")
    version = integer(stream, "<B")
    if version not in (2, 3):
        raise ValueError(f"Unsupported localization version {version}")
    offset = integer(stream, "<q")
    entries_offset = stream.tell()
    stream.seek(offset)
    strings = []
    for _ in range(integer(stream)):
        strings.append(fstring(stream))
        integer(stream)  # reference count
    stream.seek(entries_offset)
    integer(stream)  # entry count
    result = {}
    for _ in range(integer(stream)):
        integer(stream)  # namespace hash
        namespace = fstring(stream)
        for _ in range(integer(stream)):
            integer(stream)  # key hash
            key = fstring(stream)
            source_hash = integer(stream, "<I")
            result[(namespace, key)] = (source_hash, strings[integer(stream)])
    return result


class Asset:
    """Read tagged properties in DRG's cooked UE4.27 metadata, not mesh data."""

    def __init__(self, path):
        self.path = path
        header = path.read_bytes()
        if header[:8] != bytes.fromhex("c1832a9ef9ffffff"):
            raise ValueError(f"Unsupported asset header: {path}")
        stream = io.BytesIO(header)
        count, offset = struct.unpack_from("<2i", header, 41)
        stream.seek(offset)
        self.names = []
        for _ in range(count):
            self.names.append(fstring(stream))
            stream.read(4)
        ec, eo, ic, io_offset = struct.unpack_from("<4i", header, 57)
        self.imports = [struct.unpack_from("<7i", header, io_offset + i * 28) for i in range(ic)]
        data = path.with_suffix(".uexp").read_bytes()
        self.exports = []
        for i in range(ec):
            fields = struct.unpack_from("<6i", header, eo + i * 104)
            size, position = struct.unpack_from("<2q", header, eo + i * 104 + 28)
            start = position - len(header)
            if start < 0 or start + size > len(data):
                raise ValueError(f"Invalid export bounds: {path}")
            self.exports.append({"class": self.reference(fields[0]),
                                 "name": self.names[fields[4]],
                                 "data": data[start:start + size]})

    def reference(self, index):
        if index >= 0:
            return index
        entry = self.imports[-index - 1]
        name = self.names[entry[5]]
        return f"{self.reference(entry[4])}.{name}" if entry[4] < 0 else name

    def properties(self, export):
        stream = io.BytesIO(export["data"])
        result = {}
        while stream.tell() + 8 <= len(export["data"]):
            name = self.names[integer(stream)]
            stream.read(4)
            if name == "None":
                break
            kind = self.names[integer(stream)]
            stream.read(4)
            size = integer(stream)
            stream.read(4)  # array index
            metadata = None
            if kind == "StructProperty":
                metadata = self.names[integer(stream)]
                stream.read(20)
            elif kind in ("ArrayProperty", "SetProperty", "ByteProperty", "EnumProperty"):
                metadata = self.names[integer(stream)]
                stream.read(4)
            elif kind == "MapProperty":
                metadata = self.names[integer(stream)]
                stream.read(4)
                metadata = (metadata, self.names[integer(stream)])
                stream.read(4)
            elif kind == "BoolProperty":
                metadata = bool(integer(stream, "<B"))
            if integer(stream, "<B"):
                stream.read(16)
            value = stream.read(size)
            if len(value) != size:
                raise ValueError(f"Truncated property {name}: {self.path}")
            result[name] = (kind, metadata, value)
        return result

    def value(self, properties, name):
        kind, metadata, data = properties[name]
        if kind == "ObjectProperty":
            return self.reference(struct.unpack("<i", data)[0])
        if kind == "SoftObjectProperty":
            stream = io.BytesIO(data)
            name, number = integer(stream), integer(stream)
            subpath = fstring(stream)
            if number or subpath:
                raise ValueError(f"Unsupported soft object reference in {self.path}")
            return self.names[name]
        if kind == "IntProperty":
            return struct.unpack("<i", data)[0]
        if kind == "StructProperty" and metadata == "Guid":
            return data.hex().upper()
        return data

    def text_key(self, property_value, english):
        stream = io.BytesIO(property_value[2])
        stream.read(4)
        history = integer(stream, "<B")
        if history == 0:
            namespace, key, source = fstring(stream), fstring(stream), fstring(stream)
            return (namespace, key), source
        if history == 11:
            table = self.names[integer(stream)].split(".")[0].rsplit("/", 1)[-1]
            stream.read(4)
            key = fstring(stream)
            matches = [k for k in english if k[1] == key]
            if (table, key) in english:
                matches = [(table, key)]
            if len(matches) == 1:
                return matches[0], english[matches[0]][1]
        raise ValueError(f"Unresolved localized name in {self.path}")


CATEGORY_NAMES = {
    "SCAT_Vanity_Beard": "Cosmetic - Beard",
    "SCAT_Vanity_Headwear": "Cosmetic - Headwear",
    "SCAT_Vanity_Moustache": "Cosmetic - Moustache",
    "SCAT_Vanity_Sideburn": "Cosmetic - Sideburns",
    "SCAT_Vanity_VictoryPose": "Victory Moves",
    "SCAT_Vanity_WeaponSkin": "Weapon Skins",
}
RESOURCE_NAMES = {"RES_Credits": "credits", "RES_CARVED_Bismor": "bismor",
                  "RES_VEIN_Croppa": "croppa", "RES_EMBED_Enor": "enor",
                  "RES_EMBED_Jadiz": "jadiz", "RES_CARVED_Magnite": "magnite",
                  "RES_CARVED_Umanite": "umanite"}


def collect_paths(inputs):
    paths, loc_paths = {}, {}
    for base in inputs:
        content = base / "FSD/Content"
        if not content.is_dir():
            raise ValueError(f"Expected extracted FSD/Content under {base}")
        for path in sorted(content.rglob("*.uasset")):
            paths["/Game/" + path.relative_to(content).as_posix()[:-7]] = path
        for path in sorted((content / "Localization/Game").glob("*/Game.locres")):
            loc_paths[path.parent.name] = path
    if "en" not in loc_paths:
        raise ValueError("Missing FSD/Content/Localization/Game/en/Game.locres")
    return paths, loc_paths


class AssetLibrary:
    """Resolve package/export references within one import operation."""

    def __init__(self, paths):
        self.paths = paths
        self.loaded = {}

    def load(self, reference):
        package = reference.split(".")[0]
        if package not in self.paths:
            raise ValueError(f"Missing extracted asset: {package}")
        if package not in self.loaded:
            self.loaded[package] = Asset(self.paths[package])
        return self.loaded[package]

    def resolve(self, owner, reference):
        if isinstance(reference, int):
            if not 1 <= reference <= len(owner.exports):
                raise ValueError(f"Invalid export reference {reference} in {owner.path}")
            return owner, owner.exports[reference - 1]
        target = self.load(reference)
        name = reference.rsplit(".", 1)[-1]
        for export in target.exports:
            if export["name"] == name:
                return target, export
        raise ValueError(f"Missing export: {reference}")

    def follow(self, owner, properties, field):
        target, export = self.resolve(owner, owner.value(properties, field))
        return target, target.properties(export)


def localized_name(owner, value, english):
    key, _ = owner.text_key(value, english)
    if key not in english:
        raise ValueError(f"Missing English localization: {key}")
    return key


def resolve_weapon_key(key, english, previous_weapon_keys):
    if key not in english:
        raise ValueError(f"Missing English localization: {key}")
    name = english[key][1]
    # Retain an existing translation identity when the asset uses an equivalent name.
    for previous_name, saved in previous_weapon_keys.items():
        if previous_name.casefold() == name.casefold():
            saved = tuple(saved)
            if saved not in english or english[saved][1] != previous_name:
                raise ValueError(f"Saved localization key no longer matches {previous_name!r}")
            return saved
    return key


def read_weapon_key(owner, properties, library, english, previous_weapon_keys):
    identifier, identifier_props = library.follow(owner, properties, "OwningItem")
    blueprint = identifier.value(identifier_props, "Item")
    package, class_name = blueprint.rsplit(".", 1)
    weapon, default = library.resolve(identifier, package + ".Default__" + class_name)
    upgrade, upgrade_props = library.follow(weapon, weapon.properties(default), "UpgradableItem")
    data, data_props = library.follow(upgrade, upgrade_props, "ItemData")
    key = localized_name(data, data_props["Name"], english)
    return resolve_weapon_key(key, english, previous_weapon_keys)


def read_crafting_cost(owner, properties):
    costs = io.BytesIO(properties["CraftingCost"][2])
    if integer(costs):
        raise ValueError(f"Unexpected removed crafting costs: {owner.path}")
    result = {}
    for _ in range(integer(costs)):
        resource = owner.reference(integer(costs)).rsplit(".", 1)[-1]
        result[RESOURCE_NAMES[resource]] = integer(costs)
    return result


def read_schematics(paths, library, english, inputs, previous_weapon_keys):
    catalog, item_keys, weapon_keys = defaultdict(dict), {}, {}
    for package, path in sorted(paths.items()):
        if not path.name.startswith(("OSB_", "VAN_", "SKN_", "VP_")):
            continue
        owner = library.load(package)
        bank_key = None
        for export in owner.exports:
            if export["class"] != "/Script/FSD.Schematic":
                continue
            properties = owner.properties(export)
            category = owner.value(properties, "Category").rsplit(".", 1)[-1]
            category = "Weapons" if category.startswith("SCAT_OC_") else CATEGORY_NAMES[category]
            guid = owner.value(properties, "SaveGameID")
            dwarf = owner.value(properties, "UsedByCharacter").rsplit(".", 1)[-1].removesuffix("ID")
            item_owner, item_properties = library.follow(owner, properties, "Item")
            link = {"Weapons": "Overclock", "Victory Moves": "VictoryPose",
                    "Weapon Skins": "Skin"}.get(category, "Item")
            target, target_properties = library.follow(item_owner, item_properties, link)
            text_property = {"Weapons": "Name", "Victory Moves": "Title",
                             "Weapon Skins": "SkinName"}.get(category, "ItemName")
            text_key = localized_name(target, target_properties[text_property], english)
            item = {"dwarf": dwarf, "name": english[text_key][1]}
            if category == "Weapons":
                if bank_key is None:
                    bank_key = read_weapon_key(item_owner, item_properties, library,
                                               english, previous_weapon_keys)
                item["weapon"] = english[bank_key][1]
                weapon_keys[item["weapon"]] = list(bank_key)
            item["cost"] = read_crafting_cost(owner, properties)
            base = next(base for base in inputs if target.path.is_relative_to(base))
            item["asset"] = target.path.relative_to(base).as_posix()
            catalog[category][guid] = item
            item_keys[guid] = list(text_key)
    return dict(catalog), item_keys, weapon_keys


def read_seasons(paths, library, english):
    seasons = {}
    for package, path in sorted(paths.items()):
        if not re.fullmatch(r"Season_\d{2}", path.stem) or path.stem == "Season_00":
            continue
        owner, export = library.resolve(None, package + "." + path.stem)
        properties = owner.properties(export)
        number = owner.value(properties, "SeasonNumber")
        if number < 1:
            continue
        text_key = localized_name(owner, properties["SeasonName"], english)
        seasons[str(number)] = {"guid": owner.value(properties, "SaveGameID"), "name_key": list(text_key)}
    return seasons


def build_catalog(inputs, previous, previous_weapon_keys=None):
    paths, loc_paths = collect_paths(inputs)
    english = read_locres(loc_paths["en"])
    library = AssetLibrary(paths)
    catalog, item_keys, weapon_keys = read_schematics(
        paths, library, english, inputs, previous_weapon_keys or {},
    )
    missing = {guid for items in previous.values() for guid in items} - {
        guid for items in catalog.values() for guid in items
    }
    if missing:
        raise ValueError(f"Existing schematics missing from extracted resources: {sorted(missing)}")
    return {
        "source": {"format": "DRG UE4.27 cooked assets / Game.locres",
                   "localization_sha256": {"en": hashlib.sha256(loc_paths["en"].read_bytes()).hexdigest()}},
        "seasons": read_seasons(paths, library, english), "items": catalog,
        "item_keys": item_keys, "weapon_keys": weapon_keys,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--previous", type=Path, required=True)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--output", type=Path, help="Write a new catalog; never overwrite")
    output.add_argument("--check", type=Path, help="Compare against an existing catalog without writing")
    args = parser.parse_args()
    previous_data = json.loads(args.previous.read_text(encoding="utf-8"))
    catalog = build_catalog(
        args.input, previous_data.get("items", previous_data),
        previous_data.get("weapon_keys", {}),
    )
    if args.check:
        if catalog != json.loads(args.check.read_text(encoding="utf-8")):
            parser.exit(1, f"Catalog differs from {args.check}\n")
        print(f"Catalog matches {args.check}")
    else:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(catalog, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    print(json.dumps({"seasons": list(catalog["seasons"]), "items": {k: len(v) for k, v in catalog["items"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
