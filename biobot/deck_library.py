"""Persistent device layouts, private protocol bindings, and published layout copies."""
from api_budget import shared_setup
import copy
import hashlib
import json
import math
import re
import uuid

from psycopg2.extras import Json, RealDictCursor
from config import get_db_connection
from deck_visualizer import identify_device, generate_device_layout, bind_protocol

BINDING_VERSION = 9  # Generic instrument operations carry resolved settings and targets.
CATALOG_VERSION = 4  # Broad catalogs with geometry and hardware schematics.


def init_deck_tables(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS deck_templates (
            id UUID PRIMARY KEY,
            device_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            name TEXT NOT NULL,
            owner_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            parent_id UUID REFERENCES deck_templates(id) ON DELETE SET NULL,
            published BOOLEAN NOT NULL DEFAULT FALSE,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            layout JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE UNIQUE INDEX IF NOT EXISTS deck_default_device
            ON deck_templates(device_id) WHERE is_default;
        CREATE TABLE IF NOT EXISTS deck_protocols (
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL,
            device_id TEXT NOT NULL,
            template_id UUID REFERENCES deck_templates(id) ON DELETE SET NULL,
            binding JSONB NOT NULL,
            PRIMARY KEY (user_id, code_hash)
        );
        CREATE TABLE IF NOT EXISTS deck_catalogs (
            platform_key TEXT NOT NULL,
            position_type TEXT NOT NULL,
            catalog JSONB NOT NULL,
            PRIMARY KEY (platform_key, position_type)
        );
    """)


@shared_setup()
def get_hardware_catalog(platform, position_type="labware", api_key=None, position=None):
    """Reuse a public hardware catalog across page loads and concurrent requests."""
    from deck_visualizer import get_catalog
    key = re.sub(r"[\s_-]", "", platform.strip().casefold())
    context = None
    if isinstance(position, dict):
        context = {key: position[key] for key in ("id", "interface", "role", "allowed_types") if key in position}
        if context:
            key += ":position:" + hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()[:24]
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"catalog:{key}:{position_type}",))
            cursor.execute("SELECT catalog FROM deck_catalogs WHERE platform_key = %s AND position_type = %s", (key, position_type))
            row = cursor.fetchone()
            # A position's compatible items belong to the device and come from its documentation; they are
            # rebuilt from evidence rather than merged with older, unsourced suggestions.
            version = f"{CATALOG_VERSION}+evidence" if context else CATALOG_VERSION
            if row and row[0].get("_version") == version:
                return row[0]
            catalog = get_catalog(platform, position_type, api_key=api_key, existing_catalog=row[0] if row and not context else None, **({"position": context} if context else {}))
            if not isinstance(catalog, dict) or not isinstance(catalog.get("categories"), list) or not catalog["categories"]:
                raise ValueError("No hardware suggestions were returned. Please retry.")
            if row and not context:
                catalog = merge_catalogs(row[0], catalog)
            catalog["_version"] = version
            cursor.execute("INSERT INTO deck_catalogs (platform_key, position_type, catalog) VALUES (%s, %s, %s) ON CONFLICT (platform_key, position_type) DO UPDATE SET catalog = EXCLUDED.catalog",
                           (key, position_type, Json(catalog)))
            return catalog
    finally:
        conn.close()


def merge_catalogs(previous, updated):
    """Enrich a catalog without losing options omitted by a later model reply."""
    result = copy.deepcopy(updated)
    categories, items = {}, {}
    for catalog in (previous, updated):
        for category in catalog.get("categories", []):
            key = category["name"].casefold()
            group = categories.setdefault(key, {"name": category["name"], "items": []})
            for item in category.get("items", []):
                identity = item["id"]
                if identity in items:
                    items[identity].update(copy.deepcopy(item))
                else:
                    items[identity] = copy.deepcopy(item)
                    group["items"].append(items[identity])
    result["categories"] = [group for group in categories.values() if group["items"]]
    return result


# Only physical layout/default hardware is shared; protocol data never enters a template.
FIELDS = {
    "grid": {"rows", "cols", "labels"},
    "positions": {"configurable", "fixed", "id", "labware", "labware_display", "type", "module", "row", "col", "x", "y", "width", "height", "shape", "aspect_ratio", "well_count", "well_rows", "well_columns", "visual"},
    "instruments": {"configurable", "fixed", "name", "model", "mount", "tipracks"},
    "plate": {"name", "type", "format", "well_rows", "well_columns", "aspect_ratio"},
    "carrier": {"name", "type", "track", "positions"},
    "carrier_position": {"configurable", "fixed", "index", "labware", "labware_display", "type", "well_count", "well_rows", "well_columns", "aspect_ratio", "visual"},
}


def clean_layout(state):
    if not isinstance(state, dict) or state.get("layout_type") not in {"grid", "linear", "plates", "spatial"}:
        raise ValueError("Choose a supported deck layout.")

    def take(value, fields):
        if not isinstance(value, dict):
            raise ValueError("Invalid layout fields.")
        return {key: copy.deepcopy(value[key]) for key in fields if key in value}

    layout = {"platform": state.get("platform", ""), "layout_type": state["layout_type"]}
    if state.get("arrangement") in {"side_by_side", "facing"}:
        layout["arrangement"] = state["arrangement"]
    if isinstance(state.get("sources"), list):  # what the layout is based on
        # Free-text provenance (URLs, quoted excerpts): not a label, so only markup and control characters go.
        text = lambda value, limit: re.sub(r"[<>\x00-\x1f]+", " ", str(value))[:limit]
        layout["sources"] = [{"claim": text(s.get("claim", ""), 300), "source": text(s.get("source", ""), 500)}
                             for s in state["sources"][:40] if isinstance(s, dict)]
    mounts = state.get("mounts")
    if mounts is None:
        mounts = []
    if not isinstance(mounts, list):
        raise ValueError("Instrument mounts must be a list of physical identifiers.")
    identifiers = []
    for mount in mounts:
        if isinstance(mount, dict):
            mount = next((mount[key] for key in ("id", "identifier", "mount", "name") if key in mount), None)
        if not isinstance(mount, str) or not mount.strip():
            raise ValueError("Each instrument mount must provide a non-empty physical identifier.")
        identifiers.append(mount.strip())
    layout["mounts"] = list(dict.fromkeys(identifiers))
    layout["grid"] = take(state.get("grid") or {}, FIELDS["grid"])
    layout["positions"] = [take(item, FIELDS["positions"]) for item in (state.get("positions") or [])]
    layout["instruments"] = [take(item, FIELDS["instruments"]) for item in (state.get("instruments") or [])]
    layout["plates"] = {role: take(plate, FIELDS["plate"]) for role, plate in (state.get("plates") or {}).items()
                        if role in {"source", "destination"} and isinstance(plate, dict)}
    # A library plate has a role, not a protocol/sample name.
    for role, plate in layout["plates"].items():
        plate["name"] = role.capitalize() + " plate"
    layout["carriers"] = {"items": []}
    for item in (state.get("carriers") or {}).get("items", []):
        carrier = take(item, FIELDS["carrier"])
        carrier["positions"] = [take(pos, FIELDS["carrier_position"]) for pos in item.get("positions", [])]
        layout["carriers"]["items"].append(carrier)

    def plain_values(value):
        if isinstance(value, str) and (len(value) > 500 or re.search(r'[<>"&\x00-\x1f]', value)):
            raise ValueError("Layout labels must be plain text without markup or quotation marks.")
        if isinstance(value, dict):
            for child in value.values():
                plain_values(child)
        if isinstance(value, list):
            if len(value) > 4096:
                raise ValueError("Too many layout items.")
            for child in value:
                plain_values(child)

    plain_values({key: value for key, value in layout.items() if key != "sources"})
    def text_fields(item, keys):
        if any(item.get(key) is not None and not isinstance(item[key], str) for key in keys):
            raise ValueError("Hardware names and identifiers must be text.")

    text_fields(layout, ("platform",))
    for item in [*layout["positions"], *layout["instruments"]]:
        for flag in ("configurable", "fixed"):
            if flag in item and type(item[flag]) is not bool:
                raise ValueError("Configurability and fixed-location flags must be booleans.")
    for pos in layout["positions"]:
        if pos.get("aspect_ratio") is not None and (type(pos["aspect_ratio"]) not in (int, float) or not 0.1 <= pos["aspect_ratio"] <= 10):
            raise ValueError("Invalid hardware aspect ratio.")
        text_fields(pos, ("labware", "labware_display", "type", "module"))
        for key in ("well_count", "well_rows", "well_columns"):
            if pos.get(key) is not None and (type(pos[key]) is not int or not 1 <= pos[key] <= 4096):
                raise ValueError("Well dimensions must be positive whole numbers up to 4096.")
    for instrument in layout["instruments"]:
        text_fields(instrument, ("name", "model", "mount"))
        if not isinstance(instrument.get("tipracks", []), list) or any(not isinstance(item, str) for item in instrument.get("tipracks", [])):
            raise ValueError("Tip racks must be a list of position identifiers.")
    for plate in layout["plates"].values():
        text_fields(plate, ("name", "type"))
        if plate.get("format") is not None and (type(plate["format"]) is not int or not 1 <= plate["format"] <= 4096):
            raise ValueError("Plate well counts must be positive whole numbers up to 4096.")
    for carrier in layout["carriers"]["items"]:
        text_fields(carrier, ("name", "type"))
        for pos in carrier["positions"]:
            text_fields(pos, ("labware",))
            if type(pos.get("index")) is not int or not 0 <= pos["index"] < 4096:
                raise ValueError("Invalid carrier position index.")
    if layout["layout_type"] == "spatial":
        workspace = take(state.get("workspace") or {}, {"width", "height", "shape", "view", "units", "label"})
        def positive(value):
            return type(value) in (int, float) and math.isfinite(value) and 0 < value <= 1000000
        if not layout["positions"] and not all(positive(workspace.get(key)) for key in ("width", "height")):
            workspace.update(width=1, height=1, units="relative")  # empty display, not physical dimensions
        if not all(positive(workspace.get(key)) for key in ("width", "height")):
            raise ValueError("Workspace dimensions must be finite positive numbers.")
        if workspace.get("shape", "rectangle") not in {"rectangle", "ellipse"} or workspace.get("view", "top") not in {"top", "front"}:
            raise ValueError("Invalid workspace shape or view.")
        if workspace.get("units", "relative") not in {"mm", "relative"}:
            raise ValueError("Workspace units must be mm or relative.")
        for pos in layout["positions"]:
            if not all(positive(pos.get(key)) for key in ("width", "height")):
                raise ValueError("Physical positions need positive dimensions.")
            for axis, size in (("x", "width"), ("y", "height")):
                value = pos.get(axis)
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or value + pos[size] > workspace[size] + 1e-6:
                    raise ValueError("Physical positions must fit inside the workspace.")
            if pos.get("shape", "rectangle") not in {"rectangle", "ellipse"}:
                raise ValueError("Invalid physical position shape.")
        text_fields(workspace, ("label",))
        # This description is rendered with textContent/setAttribute, not interpolated HTML.
        # Keep strict identifier validation separate from ordinary descriptive punctuation.
        plain_values({key: value for key, value in workspace.items() if key != "label"})
        label = workspace.get("label")
        if label is not None:
            if re.search(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f]", label):
                raise ValueError("Workspace description must be plain text without markup or control characters.")
            label = " ".join(label.split())
            if len(label) > 2000:
                raise ValueError("Workspace description must be at most 2000 characters.")
            workspace["label"] = label
        layout["workspace"] = workspace
    positions = layout["positions"]
    ids = [pos.get("id") for pos in positions]
    if any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
        raise ValueError("Deck positions need unique, non-empty identifiers.")
    if layout["layout_type"] == "grid":
        grid = layout["grid"]
        if any(type(grid.get(key)) is not int or not 1 <= grid[key] <= 128 for key in ("rows", "cols")) or grid["rows"] * grid["cols"] > 4096:
            raise ValueError("Invalid grid dimensions.")
        coordinates = []
        for pos in positions:
            if any(type(pos.get(axis)) is not int or not 0 <= pos[axis] < grid[size]
                   for axis, size in (("row", "rows"), ("col", "cols"))):
                raise ValueError("Position coordinates must fit the grid.")
            coordinates.append((pos["row"], pos["col"]))
        if len(set(coordinates)) != len(coordinates):
            raise ValueError("Two positions cannot occupy the same grid cell.")
        # Labels follow coordinates, including deliberately empty cells.
        grid["labels"] = [None] * (grid["rows"] * grid["cols"])
        for pos in positions:
            grid["labels"][pos["row"] * grid["cols"] + pos["col"]] = pos["id"]
    return layout


def compose_state(layout, binding):
    """Overlay only protocol contents; never let extraction replace device geometry."""
    state = copy.deepcopy(layout)
    positions = {pos["id"]: pos for pos in state.get("positions", [])}
    for patch in binding.get("positions", []):
        pos = positions.get(str(patch.get("id")))
        if pos is None:
            if patch.get("labware"):
                raise ValueError(f"This deck has no position {patch.get('id')} required by the protocol.")
            continue
        pos.update({key: patch[key] for key in ("labware", "labware_display", "variable", "type", "module") if key in patch})
        if not pos.get('labware_display') and pos.get('variable') and pos.get('type') not in (None,'','empty'):
            pos['labware_display'] = pos['type'] or pos['variable']
        for key in ("well_count", "well_rows", "well_columns"):
            value = patch.get(key)
            if type(value) is int and 0 < value <= 4096:
                pos[key] = value
        ratio = patch.get("aspect_ratio")
        if type(ratio) in (int, float) and 0.1 <= ratio <= 10:
            pos["aspect_ratio"] = ratio
    if "instruments" in binding:
        state["instruments"] = copy.deepcopy(binding["instruments"])
    # Plate-style decks draw their source/destination plates from state["plates"]: give each role the geometry
    # of the loaded position the renderer matches to it (by "source"/"dest" in its id, variable or labware).
    if state.get("layout_type") == "plates" and not binding.get("plates"):
        for role, plate in (state.get("plates") or {}).items():
            key = "dest" if role.startswith("dest") else role
            match = next((pos for pos in state.get("positions", []) if pos.get("well_rows") and key in
                          " ".join(str(pos.get(k) or "") for k in ("id", "variable", "labware", "labware_display")).lower()), None)
            if isinstance(plate, dict) and match:
                plate.update(well_rows=match["well_rows"], well_columns=match.get("well_columns"),
                             format=match.get("well_count"), type=match.get("labware"),
                             name=match.get("labware_display") or plate.get("name"))
    for role in ("source", "destination"):
        plate = (binding.get("plates") or {}).get(role)
        if isinstance(plate, dict):
            state.setdefault("plates", {}).setdefault(role, {}).update(copy.deepcopy(plate))
        rendered_plate = state.get("plates", {}).get(role)
        if rendered_plate:
            count = rendered_plate.get("format")
            if isinstance(count, str):
                match = re.fullmatch(r"(\d+)(?:[- ]?well)?", count.strip(), re.IGNORECASE)
                count = int(match[1]) if match else None
            rendered_plate["format"] = count if type(count) is int and 0 < count <= 4096 else None
    for carrier in (state.get("carriers") or {}).get("items", []):
        for patch in (binding.get("carriers") or {}).get("items", []):
            if str(patch.get("track")) == str(carrier.get("track")):
                for pos in carrier.get("positions", []):
                    match = next((p for p in patch.get("positions", []) if p.get("index") == pos.get("index")), None)
                    if match:
                        pos.update({key: match[key] for key in FIELDS["carrier_position"] | {"variable"} if key in match and key != "index"})
    state["title"] = binding.get("title", "")
    state["steps"] = copy.deepcopy(binding.get("steps", []))
    state["initial_wells"] = copy.deepcopy(binding.get("initial_wells", []))
    state["parameters"] = copy.deepcopy(binding.get("parameters", []))
    state["parameter_constraints"] = copy.deepcopy(binding.get("parameter_constraints", []))
    return state


def _visible(cursor, user_id, template_id):
    try:
        template_id = str(uuid.UUID(str(template_id)))
    except ValueError:
        raise ValueError("Invalid library deck.")
    cursor.execute("SELECT * FROM deck_templates WHERE id = %s AND (is_default OR published OR owner_id = %s)", (template_id, user_id))
    row = cursor.fetchone()
    if not row:
        raise ValueError("Library deck not found or unavailable.")
    return row


def _choices(cursor, user_id, device_id):
    cursor.execute("""SELECT t.id::text, t.name, t.owner_id, t.parent_id::text, t.published, t.is_default,
                      CASE WHEN t.owner_id IS NULL THEN 'BioBot'
                           ELSE COALESCE(NULLIF(TRIM(CONCAT(u.first_name, ' ', u.last_name)), ''), 'Community member') END AS author
                      FROM deck_templates t LEFT JOIN users u ON u.id = t.owner_id
                      WHERE t.device_id = %s AND (t.is_default OR t.published OR t.owner_id = %s)
                      ORDER BY t.is_default DESC, t.created_at, t.id""", (device_id, user_id))
    return [dict(row) for row in cursor.fetchall()]


def _generate_layout(name, api_key, previous=None):
    options = {'previous': previous} if previous is not None else {}
    layout = generate_device_layout(name, api_key, **options)
    try:
        return clean_layout(layout)
    except ValueError as error:
        # One repair addresses generated schema errors; do not invent missing physical facts locally.
        repaired = generate_device_layout(name, api_key, correction={'error':str(error),'layout':layout}, **options)
        return clean_layout(repaired)


def _default_deck(cursor, name, device_id, api_key):
    cursor.execute("SELECT * FROM deck_templates WHERE device_id = %s AND is_default", (device_id,))
    cached = cursor.fetchone()
    if cached is not None and cached["layout"].get("layout_type") == "plates" and not cached["layout"].get("sources"):
        # Plate layouts stored without sources: ground their arrangement in the documentation (positions stay the same).
        from deck_visualizer import plate_arrangement
        arrangement, source = plate_arrangement(name, api_key)
        layout = {**cached["layout"], "arrangement": arrangement,
                  "sources": cached["layout"].get("sources", []) + [{"claim": f"plate arrangement: {arrangement}", "source": source or "not found in sources"}]}
        cursor.execute("UPDATE deck_templates SET layout = %s WHERE id = %s RETURNING *", (Json(layout), cached["id"]))
        cached = cursor.fetchone()
    if cached is not None:
        return cached
    cursor.execute("SET LOCAL lock_timeout = '10s'")
    cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"deck-device:{device_id}",))
    cursor.execute("SELECT * FROM deck_templates WHERE device_id = %s AND is_default", (device_id,))
    default = cursor.fetchone()
    if default is None:
        layout = _generate_layout(name, api_key)
        layout["platform"] = name
        cursor.execute("""INSERT INTO deck_templates (id, device_id, device_name, name, is_default, layout)
                          VALUES (%s, %s, %s, %s, TRUE, %s) RETURNING *""",
                       (str(uuid.uuid4()), device_id, name, f"{name} default", Json(layout)))
        default = cursor.fetchone()
        from device_identity import register_cached_device
        register_cached_device(cursor,device_id,name)
    return default


def regenerate_default_deck(device_id, api_key=None):
    """Rebuild a device's default layout from its documentation, keeping matching position ids."""
    conn = get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT * FROM deck_templates WHERE device_id = %s AND is_default FOR UPDATE", (device_id,))
            default = cursor.fetchone()
            if default is None:
                raise ValueError("Unknown device.")
            layout = _generate_layout(default["device_name"], api_key, previous=default["layout"])
            layout["platform"] = default["device_name"]
            cursor.execute("UPDATE deck_templates SET layout = %s WHERE id = %s", (Json(layout), default["id"]))
            return default["device_name"]
    finally:
        conn.close()


def known_device(known, name):
    """Match exact physical-model names; documented aliases are resolved through the catalog."""
    norm = lambda value: re.sub(r"[^a-z0-9]", "", str(value or "").lower())
    key = norm(name)
    exact = [item for item in known if key and norm(item["device_name"]) == key]
    return exact[0] if exact else None



def transfer_physics(profile):
    """Use documented capabilities and drop-volume constraints, never a device-name rule."""
    evidence = ' '.join(str(feature) for feature in profile.get('features', []))
    if not re.search(r'acoustic.*(?:droplet|eject|transfer)', evidence, re.I):
        return None
    result = {'mechanism': 'acoustic_droplets'}
    increments = []
    units = {'nl': 1, 'ul': 1000, 'µl': 1000, 'μl': 1000, 'ml': 1000000}
    for constraint in profile.get('constraints', []):
        if not isinstance(constraint, dict):
            continue
        label = ' '.join(str(constraint.get(key, '')) for key in ('name','description'))
        value, factor = constraint.get('multiple_of'), units.get(str(constraint.get('unit', '')).lower())
        if constraint.get('source') and re.search(r'drop(?:let)?|transfer.*(?:increment|resolution)',label,re.I) and type(value) in (int,float) and math.isfinite(value) and value > 0 and factor:
            increments.append(float(value)*factor)
    if increments and len(set(increments)) == 1:
        result['droplet_volume_nl'] = increments[0]
    return result


def _attach_transfer_physics(cursor, state, device_id):
    cursor.execute('SELECT profile FROM device_catalog_jobs WHERE device_id=%s AND canonical_key IS NULL', (device_id,))
    row = cursor.fetchone()
    physics = transfer_physics((row or {}).get('profile') or {})
    if physics:
        state['_transfer_physics'] = physics


@shared_setup()
def get_device_deck(name, user_id, api_key=None, template_id=None, identified_device=None):
    """Open shared physical geometry before a protocol exists."""
    conn = get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT DISTINCT device_id, device_name FROM deck_templates")
            known = [dict(row) for row in cursor.fetchall()]
            # Resolve the selected model by exact name or verified alias before opening its saved deck.
            match = (next((item for item in known if item["device_id"] == identified_device["device_id"]), None)
                     if identified_device else known_device(known, name))
            device = ({"device_id": match["device_id"], "name": match["device_name"]} if match else identified_device
                      or {"device_id": re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:64] or "device", "name": name.strip()})
            from device_identity import cached_device
            device = cached_device(cursor,device)
            default = _default_deck(cursor, device["name"], device["device_id"], api_key)
            selected = _visible(cursor, user_id, template_id) if template_id else default
            if selected["device_id"] != device["device_id"]:
                raise ValueError("Choose a deck for the selected device.")
            state = copy.deepcopy(selected["layout"])
            choices = _choices(cursor, user_id, device["device_id"])
            state["_library"] = {"selected": next(item for item in choices if item["id"] == str(selected["id"])),
                                 "alternatives": choices, "layout": copy.deepcopy(selected["layout"])}
            state["steps"] = []
            _attach_transfer_physics(cursor,state,device["device_id"])
            return state
    finally:
        conn.close()


def get_deck(code, user_id, api_key=None, history=None, template_id=None, refresh_parameters=False, device_name=None):
    """device_name: the device validated for the chat, used before any name found in the protocol."""
    digest = hashlib.sha256(code.replace("\r\n", "\n").rstrip("\n").encode()).hexdigest()
    conn = get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            requested = _visible(cursor, user_id, template_id) if template_id else None
            # Requests for the same code/device share the first successful generation.
            cursor.execute("SELECT * FROM deck_protocols WHERE user_id = %s AND code_hash = %s", (user_id, digest))
            protocol = cursor.fetchone()
            if protocol is None or refresh_parameters:
                cursor.execute("SET LOCAL lock_timeout = '10s'")
                cursor.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (f"deck-code:{user_id}:{digest}",))
                cursor.execute("SELECT * FROM deck_protocols WHERE user_id = %s AND code_hash = %s", (user_id, digest))
                protocol = cursor.fetchone()
            if protocol is None:
                import protocol_lang
                cursor.execute("SELECT DISTINCT device_id, device_name FROM deck_templates")
                known, structured = [dict(row) for row in cursor.fetchall()], protocol_lang.parse(code)
                def same(name):
                    if not name:
                        return None
                    from device_identity import lookup
                    match = lookup(cursor,name) or known_device(known,name)
                    return {"device_id": match["device_id"], "name": match["device_name"]} if match and match.get("device_id") else None
                device = same(device_name) or (structured and same(structured.get("device"))) \
                    or identify_device(code, history or [], known, api_key)
                from device_identity import cached_device
                device = cached_device(cursor,device)
                device_id, name = device["device_id"], device["name"]
                if requested and requested["device_id"] != device_id:
                    raise ValueError("Choose a deck for the protocol's device.")
                default = _default_deck(cursor, name, device_id, api_key)
                # Keep a successful device layout even if extracting this protocol fails.
                # The code's session lock remains held until this connection closes.
                conn.commit()
                binding = (protocol_lang.binding(protocol_lang.match_positions(structured, [p.get("id") for p in default["layout"].get("positions", [])]))
                           if structured else bind_protocol(code, default["layout"], api_key))
                binding["_version"] = BINDING_VERSION
                protocol = {"device_id": device_id, "template_id": default["id"], "binding": binding}
                cursor.execute("""INSERT INTO deck_protocols (user_id, code_hash, device_id, template_id, binding)
                                  VALUES (%s, %s, %s, %s, %s)""", (user_id, digest, device_id, default["id"], Json(binding)))
            elif refresh_parameters and protocol["binding"].get("_version") != BINDING_VERSION:
                # Upgrade extraction artifacts without regenerating the shared device layout.
                import protocol_lang
                cursor.execute("SELECT layout FROM deck_templates WHERE id=%s OR (device_id=%s AND is_default) ORDER BY (id=%s) DESC NULLS LAST LIMIT 1",
                               (protocol["template_id"],protocol["device_id"],protocol["template_id"]))
                structured = protocol_lang.parse(code)
                layout = cursor.fetchone()["layout"]
                binding = (protocol_lang.binding(protocol_lang.match_positions(structured, [p.get("id") for p in layout.get("positions", [])]))
                           if structured else bind_protocol(code, layout, api_key))
                binding["_version"] = BINDING_VERSION
                protocol["binding"] = binding
                cursor.execute("UPDATE deck_protocols SET binding = %s WHERE user_id = %s AND code_hash = %s", (Json(binding), user_id, digest))
            selected_id = template_id or protocol["template_id"]
            if selected_id is None:
                cursor.execute("SELECT id FROM deck_templates WHERE device_id = %s AND is_default", (protocol["device_id"],))
                selected_id = cursor.fetchone()["id"]
            selected = requested or _visible(cursor, user_id, selected_id)
            if selected["device_id"] != protocol["device_id"]:
                raise ValueError("Choose a deck for the protocol's device.")
            state = compose_state(selected["layout"], protocol["binding"])
            if template_id:
                cursor.execute("UPDATE deck_protocols SET template_id = %s WHERE user_id = %s AND code_hash = %s", (selected["id"], user_id, digest))
            choices = _choices(cursor, user_id, protocol["device_id"])
            state["_library"] = {"selected": next(item for item in choices if item["id"] == str(selected["id"])),
                                 "alternatives": choices, "layout": selected["layout"]}
            _attach_transfer_physics(cursor,state,protocol["device_id"])
            state["_protocol_code"] = code
            state["_parameters_pending"] = protocol["binding"].get("_version") != BINDING_VERSION
            state["_playback_pending"] = state["_parameters_pending"] and not state.get("steps")
            return state
    finally:
        conn.close()


def save_copy(user_id, parent_id, name, state):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ValueError("Give the deck a name of up to 120 characters.")
    layout = clean_layout(state)
    conn = get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            parent = _visible(cursor, user_id, parent_id)
            layout["platform"] = parent["device_name"]
            template_id = str(uuid.uuid4())
            cursor.execute("""INSERT INTO deck_templates (id, device_id, device_name, name, owner_id, parent_id, layout)
                              VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                           (template_id, parent["device_id"], parent["device_name"], name.strip(), user_id, parent["id"], Json(layout)))
            return {"id": template_id, "name": name.strip()}
    finally:
        conn.close()


def publish_deck(user_id, template_id):
    conn = get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            template = _visible(cursor, user_id, template_id)
            if template["owner_id"] != user_id or template["is_default"]:
                raise ValueError("Only your own deck copies can be published.")
            cursor.execute("UPDATE deck_templates SET published = TRUE WHERE id = %s", (template["id"],))
            return {"id": str(template["id"]), "published": True}
    finally:
        conn.close()
