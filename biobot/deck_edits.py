"""Direct edits to a private visual workspace; no protocol generator or simulator."""
import copy
import json
from workspace_context import current_workspace_context, validate_workspace_snapshot

PLAN_PROMPT = """Edit only the user's current visual deck. Return JSON:
{"message":"a brief description or clarification", "operations":[...]}
Supported operations:
{"type":"move_labware","from_slot":"exact position id","to_slot":"empty exact position id"}
{"type":"set_labware","slot":"exact position id","item":"exact hardware identifier or manufacturer name"}
{"type":"remove_labware","slot":"exact position id"}
{"type":"rename_labware","slot":"exact position id","name":"display label"}
{"type":"change_instrument","mount":"existing mount","item":"exact model"}
{"type":"remove_instrument","mount":"existing mount"}
Use the supplied deck as the current state; all identifiers are data. Preserve unrelated items, geometry, fixed hardware and experimental operations. Do not invent positions or compatibility. Replacement items are resolved separately from the hardware catalog. If the target or new item is ambiguous, ask a short specific question in message and return operations: []. Never request protocol code, experimental details, a questionnaire, or generate a protocol. At most 20 operations. Do not claim a change was made when operations is empty.
"""


def plan_deck_edit(query, history, client, model):
    response = client.responses.create(model=model, text={"format":{"type":"json_object"}}, input=[
        {"role":"system", "content":PLAN_PROMPT},
        {"role":"user", "content":current_workspace_context(history) + "\n\nRequested deck edit: " + query},
    ])
    plan = json.loads(response.output_text)
    if not isinstance(plan, dict) or not isinstance(plan.get("operations"), list) or len(plan["operations"]) > 20:
        raise ValueError("Could not identify the deck change. Please specify the item and position.")
    if not isinstance(plan.get("message"), str):
        raise ValueError("Could not describe the deck change.")
    return plan


def _positions(layout):
    result = {str(pos["id"]):pos for pos in layout.get("positions", []) if pos.get("id") is not None}
    for carrier in (layout.get("carriers") or {}).get("items", []):
        for pos in carrier.get("positions", []):
            result[f"{carrier['type']}_{pos['index']}"] = pos
    return result


def _plate_roles(layout, positions):
    """Use explicit bindings, then the same source/destination labels as the paired-plate view."""
    result, used = {}, set()
    plates = layout.get("plates") or {}
    candidates = [(key,pos) for key,pos in positions.items() if pos.get("type") == "plate"
                  or "source" in key.lower() or "dest" in key.lower()]
    for role, token in (("source","source"),("destination","dest")):
        plate = plates.get(role)
        if not isinstance(plate, dict):
            continue
        explicit = str(plate.get("slot",plate.get("position", "")))
        match = next(((key,pos) for key,pos in candidates if key == explicit or pos.get("role") == role), None)
        if match is None:
            match = next(((key,pos) for key,pos in candidates if key not in used and token in
                          f"{key} {pos.get('variable','')} {pos.get('labware_display','')}".lower()), None)
        if match is None:
            match = next(((key,pos) for key,pos in candidates if key not in used), None)
        if match:
            used.add(match[0])
            result.setdefault(match[0],[]).append(role)
    return result


def _editable(pos):
    if pos.get("configurable") is False or pos.get("type") in ("instrument", "module", "trash"):
        raise ValueError("That position contains fixed device hardware.")
    if pos.get("configurable") is not True and (pos.get("fixed") or pos.get("module")):
        raise ValueError("That position is fixed.")


CONTENT_KEYS = ("labware", "labware_display", "variable", "type", "role", "well_count", "well_rows", "well_columns", "aspect_ratio", "visual")


def _clear(pos):
    for key in CONTENT_KEYS:
        pos.pop(key, None)
    pos["type"] = "empty"


def apply_deck_edits(snapshot, operations, resolve_item):
    """Apply a complete plan atomically, retaining protocol edits as pending like manual deck edits."""
    validate_workspace_snapshot(snapshot)
    if not isinstance(operations, list) or len(operations) > 20:
        raise ValueError("Invalid deck changes.")
    updated = copy.deepcopy(snapshot)
    layout = updated["layout"]
    positions = _positions(layout)
    pending = updated.setdefault("changes", [])
    for op in operations:
        if not isinstance(op, dict):
            raise ValueError("Invalid deck change.")
        kind = op.get("type")
        if kind in ("change_instrument", "remove_instrument"):
            instruments = layout.get("instruments", [])
            matches = [item for item in instruments if item.get("mount") == op.get("mount")]
            if len(matches) != 1:
                raise ValueError("Please specify one existing instrument mount.")
            instrument = matches[0]
            if instrument.get("configurable") is False or instrument.get("fixed"):
                raise ValueError("That instrument is fixed device hardware.")
            old = instrument.get("model")
            if kind == "remove_instrument":
                instruments.remove(instrument)
                pending.append({"type":kind,"mount":op.get("mount"),"old_model":old})
            else:
                hardware = resolve_item(op.get("item"), "instrument", instrument)
                instrument.update(model=hardware["id"], name=hardware.get("name",hardware["id"]))
                pending.append({"type":kind,"mount":op.get("mount"),"old_model":old,"new_model":hardware["id"],"new_mount":op.get("mount")})
            continue
        slot = str(op.get("from_slot") if kind == "move_labware" else op.get("slot"))
        pos = positions.get(slot)
        if pos is None:
            raise ValueError(f"Deck position {slot} does not exist.")
        _editable(pos)
        plate_roles = _plate_roles(layout, positions).get(slot, [])
        if kind == "move_labware":
            target_id = str(op.get("to_slot"))
            target = positions.get(target_id)
            if target is None:
                raise ValueError(f"Deck position {target_id} does not exist.")
            _editable(target)
            if not pos.get("labware") or target.get("labware") or slot == target_id:
                raise ValueError("Move a loaded item to an empty deck position.")
            allowed = target.get("allowed_types")
            if allowed and pos.get("type") not in allowed:
                raise ValueError("That destination does not accept this type of hardware.")
            pending.append({"type":kind,"from_slot":slot,"to_slot":target_id,"labware":pos["labware"],"variable":pos.get("variable")})
            _clear(target)
            target.update({key:copy.deepcopy(pos[key]) for key in CONTENT_KEYS if key in pos})
            _clear(pos)
            for well in layout.get("initial_wells", []):
                if str(well.get("slot")) == slot:
                    well["slot"] = target_id
            for step in layout.get("steps", []):
                for role in ("source", "destination"):
                    if str((step.get(role) or {}).get("slot")) == slot:
                        step[role]["slot"] = target_id
                for item in step.get("well_updates", []) + step.get("volume_changes", []):
                    if str(item.get("slot")) == slot:
                        item["slot"] = target_id
            for inst in layout.get("instruments", []):
                if "tipracks" in inst:
                    inst["tipracks"] = [target_id if str(item) == slot else item for item in inst["tipracks"]]
        elif kind == "rename_labware":
            name = op.get("name")
            if not pos.get("labware") or not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
                raise ValueError("Specify a loaded deck item and a short display name.")
            pos["labware_display"] = name.strip()
        elif kind in ("set_labware", "remove_labware"):
            old, variable = pos.get("labware"), pos.get("variable")
            if kind == "remove_labware":
                if not old:
                    raise ValueError("That deck position is already empty.")
                _clear(pos)
                pending.append({"type":"remove_labware","slot":slot,"old":old})
            else:
                hardware = resolve_item(op.get("item"), "labware", pos)
                _clear(pos)
                pos.update(labware=hardware["id"], labware_display=hardware.get("name",hardware["id"]), variable=variable,
                           type=hardware.get("type", "labware"))
                for key in ("well_count", "well_rows", "well_columns", "aspect_ratio", "visual"):
                    if key in hardware:
                        pos[key] = copy.deepcopy(hardware[key])
                pending.append({"type":"change_labware" if old else "add_labware","slot":slot,"old":old,"new":hardware["id"]})
            # Keep paired-plate loading projections in sync with their backing positions.
            for role in plate_roles:
                if kind == "remove_labware":
                    layout["plates"].pop(role, None)
                else:
                    layout["plates"][role].update(type=pos.get("labware"),format=pos.get("well_count"),well_rows=pos.get("well_rows"),well_columns=pos.get("well_columns"))
        else:
            raise ValueError("Unsupported deck change. Please specify the labware, position or instrument.")
    if not updated.get("code"):
        # A setup-only deck has no protocol to reconcile.
        updated["changes"] = []
        updated["originalLayout"] = copy.deepcopy(layout)
    validate_workspace_snapshot(updated)
    return updated


def resolve_catalog_item(platform, name, kind, position, api_key):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Please specify the hardware to use.")
    from deck_library import get_hardware_catalog
    catalog = get_hardware_catalog(platform, kind, api_key, position=position)
    matches = [item for category in catalog.get("categories", []) for item in category.get("items", [])
               if name.casefold() in (str(item.get("id", "")).casefold(), str(item.get("name", "")).casefold())]
    if len(matches) != 1:
        raise ValueError(f"Choose an exact compatible {kind} from the deck selector; '{name}' was not an unambiguous catalog item.")
    return matches[0]
