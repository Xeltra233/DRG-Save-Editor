"""Small generated UE4.27 assets for exercising the importer without game files."""
import struct


def fstring(value):
    raw = value.encode("utf-8") + b"\0"
    return struct.pack("<i", len(raw)) + raw


def write_locres(root, entries):
    grouped = {}
    strings = bytearray(struct.pack("<i", len(entries)))
    for index, ((namespace, key), value) in enumerate(entries.items()):
        grouped.setdefault(namespace, []).append((key, index))
        strings += fstring(value) + struct.pack("<i", 1)
    table = bytearray(struct.pack("<ii", len(entries), len(grouped)))
    for namespace, keys in grouped.items():
        table += struct.pack("<I", 0) + fstring(namespace) + struct.pack("<i", len(keys))
        for key, index in keys:
            table += struct.pack("<I", 0) + fstring(key) + struct.pack("<Ii", 0, index)
    path = root / "FSD/Content/Localization/Game/en/Game.locres"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes.fromhex("0e147475674a03fc4a15909dc3377f1b")
                     + struct.pack("<Bq", 2, 25 + len(table)) + table + strings)


def write_asset(root, package, exports):
    names, imports = [], []

    def name(value):
        if value not in names:
            names.append(value)
        return names.index(value)

    def fname(value):
        return struct.pack("<ii", name(value), 0)

    def reference(value):
        if isinstance(value, int):
            return value
        outer, separator, leaf = value.rpartition(".")
        parent = reference(outer) if separator else 0
        entry = (0, 0, 0, 0, parent, name(leaf), 0)
        if entry not in imports:
            imports.append(entry)
        return -imports.index(entry) - 1

    def properties(values):
        result = bytearray()
        for field, (kind, value) in values.items():
            metadata = b""
            if kind == "ObjectProperty":
                payload = struct.pack("<i", reference(value))
            elif kind == "SoftObjectProperty":
                payload = fname(value) + struct.pack("<i", 0)
            elif kind == "StructProperty":
                metadata = fname("Guid") + bytes(16)
                payload = bytes.fromhex(value)
            elif kind == "MapProperty":
                metadata = fname("ObjectProperty") + fname("IntProperty")
                payload = struct.pack("<ii", 0, len(value))
                for resource, amount in value.items():
                    payload += struct.pack("<ii", reference(resource), amount)
            elif kind == "TextProperty":
                payload = struct.pack("<iB", 0, 0) + b"".join(fstring(part) for part in value)
            else:
                raise ValueError(kind)
            result += (fname(field) + fname(kind) + struct.pack("<ii", len(payload), 0)
                       + metadata + b"\0" + payload)
        return result + fname("None")

    records = [(reference(cls), name(label), properties(values)) for label, cls, values in exports]
    name_table = b"".join(fstring(value) + bytes(4) for value in names)
    import_table = b"".join(struct.pack("<7i", *entry) for entry in imports)
    import_offset = 80 + len(name_table)
    export_offset = import_offset + len(import_table)
    header_size = export_offset + 104 * len(records)
    summary = bytearray(80)
    summary[:8] = bytes.fromhex("c1832a9ef9ffffff")
    struct.pack_into("<2i", summary, 41, len(names), 80)
    struct.pack_into("<4i", summary, 57, len(records), export_offset, len(imports), import_offset)
    table, data = bytearray(), bytearray()
    for cls, label, payload in records:
        entry = bytearray(104)
        struct.pack_into("<6i", entry, 0, cls, 0, 0, 0, label, 0)
        struct.pack_into("<2q", entry, 28, len(payload), header_size + len(data))
        table += entry
        data += payload
    path = root / "FSD/Content" / (package.removeprefix("/Game/") + ".uasset")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(summary + name_table + import_table + table)
    path.with_suffix(".uexp").write_bytes(data)
    return path
