"""Export a BioBot protocol to other lab-automation formats: pythonLab, Autoprotocol, LabOP, PyLabRobot, Markdown.

Deterministic, no LLM: only protocols that pass `protocol_lang.expand` are exported.
pythonLab and Markdown keep the program as written (loops, parameters, formulas); Autoprotocol, LabOP and
PyLabRobot get it unrolled, one operation per well pair, as the simulator plays it. None of these formats
has documented device constraints: they are kept as comments or notes.
"""
import ast
import json
import re

from protocol_lang import ProtocolError, _Run, _number, _row_index, _split_well, evaluate, expand, parse, render

_KEYS = {"from": "source", "to": "target", "with": "instrument"}  # BioBot fields that are Python keywords
_NUMBERS = {"volume", "minutes", "temperature_c", "repeats", "mix_after"}


def _name(text):
    name = re.sub(r"\W", "_", str(text))
    return name if name[:1].isalpha() else "lw_" + name


def _expr(value):
    """A BioBot number or formula as a Python expression."""
    if not isinstance(value, str):
        return repr(value)
    code = re.sub(r"\{([^{}]+)\}", r"(\1)", value)
    try:
        ast.parse(code, mode="eval")
        return code
    except SyntaxError:
        return repr(value)


def _text(value):
    """A BioBot string as a Python string; an f-string when it holds {expr}."""
    return ("f" if "{" in str(value) else "") + repr(str(value))


def _pythonlab(protocol):
    labware = [lab for lab in protocol.get("labware", []) if lab.get("type") not in ("trash", "tiprack")]
    attr = {lab["id"]: "self." + _name(lab["id"]) for lab in labware}
    out = [f"# pythonLab export of the BioBot protocol: {protocol.get('description') or 'untitled'}",
           f"# Device: {protocol.get('device') or 'unspecified'}. Wells keep BioBot's notation (plate:B2..B6 → target='B2..B6').",
           "from pythonlab.process import PLProcess", "from pythonlab.resource import LabwareResource, ServiceResource", "", "",
           "class BioBotProcess(PLProcess):  # pythonLab reads the first class of the file as the process", "    def create_resources(self):",
           f"        self.device = Device(proc=self, name={_name(protocol.get('device') or 'device')!r})"]
    out += [f"        {attr[lab['id']]} = LabwareResource(proc=self, name={lab['id']!r}, plate_type={lab.get('identifier', '')!r}, "
            f"deck_position={str(lab.get('position'))!r})" for lab in labware]
    out += ["", "    def init_service_resources(self):", "        super().init_service_resources()"]
    out += [f"        {attr[lab['id']]}.set_start_position(self.device, position={i})" for i, lab in enumerate(labware)]
    out += ["", "    def process(self):"]
    out += [f"        {name} = {value!r}" for name, value in (protocol.get("parameters") or {}).items()]

    def write(program, pad):
        for item in program:
            if "for" in item:
                first, _, last = str(item.get("in", "")).partition("..")
                out.append(f"{pad}for {item['for']} in range({_expr(first)}, {_expr(last or first)} + 1):")
                write(item.get("do") or [], pad + "    ")
                continue
            action, op = next(iter(item.items()))
            used, kwargs = [], []
            for key, value in op.items():
                lab, colon, wells = str(value).partition(":")
                if lab in attr:
                    used.append(attr[lab])
                    if colon:
                        kwargs.append(f"{_KEYS.get(key, key)}={_text(wells)}")
                elif isinstance(value, dict):
                    kwargs.append(f"{key}={value!r}")
                elif key == "minutes":
                    kwargs.append(f"duration=({_expr(value)}) * 60")
                else:
                    kwargs.append(f"{_KEYS.get(key, key)}={_expr(value) if key in _NUMBERS else _text(value)}")
            out.append(f"{pad}self.device.step({action!r}, [{', '.join(used)}]{''.join(', ' + k for k in kwargs)})")

    write(protocol["program"], "        ")
    if out[-1].endswith("def process(self):"):
        out.append("        pass")
    out += ["", "", "class Device(ServiceResource):",
            f'    """{protocol.get("device") or "Liquid handler"}: the operations of the BioBot protocol (durations in seconds)."""', "",
            "    def step(self, fct, labware, duration=0, **kwargs):",
            "        self.proc.add_process_step(self, list(dict.fromkeys(labware)), fct=fct, duration=duration, **kwargs)", ""]
    return "\n".join(out)


def _value(value, scope):
    """A field with its {expr} and formulas resolved; text that is not a formula stays text."""
    if isinstance(value, dict):
        return {key: _value(item, scope) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    value = render(value, scope)
    try:
        return evaluate(value, scope)
    except ProtocolError:
        return value


def _flat(protocol):
    """The program unrolled: one dict per instruction, wells as (labware id, well) pairs."""
    run = _Run(protocol)

    def walk(program, scope):
        for item in program:
            if "for" in item:
                first, _, last = render(item.get("in", ""), scope).partition("..")
                for value in range(int(evaluate(first, scope)), int(evaluate(last or first, scope)) + 1):
                    yield from walk(item.get("do") or [], {**scope, item["for"]: value})
                continue
            action, op = next(iter(item.items()))
            step = {"action": action, **{key: _value(value, scope) for key, value in op.items() if key not in ("from", "to", "at")}}
            if action in ("transfer", "mix"):
                instrument = run.instrument(op.get("with"))
                step.update(instrument=instrument.get("id"), tips=bool(instrument.get("tips")))
            if action == "transfer":
                (src, sources), (dst, targets) = run.locate(op["from"], scope), run.locate(op["to"], scope)
                sources = sources * len(targets) if len(sources) == 1 else sources
                step["pairs"] = [((src, a), (dst, b)) for a, b in zip(sources, targets)]
            elif action == "mix":
                lab, wells = run.locate(op["at"], scope)
                step["wells"] = [(lab, well) for well in wells]
            elif "at" in op:
                step["at"] = op["at"]
            yield step
    return list(walk(protocol["program"], dict(run.params)))


def _held(protocol):
    """Labware that holds liquid (no tip racks, no trash)."""
    return [lab for lab in protocol.get("labware", []) if lab.get("type") not in ("trash", "tiprack")]


def _liquids(protocol):
    run = _Run(protocol)
    for liquid in protocol.get("liquids", []):
        lab, wells = run.locate(liquid.get("at", ""), run.params)
        for well in wells:
            yield liquid.get("name", "liquid"), (lab, well), _value(liquid.get("volume_ul", 0), run.params)


_WHERE = {4: "cold_4", -20: "cold_20", -80: "cold_80", 30: "warm_30", 35: "warm_35", 37: "warm_37"}


def _autoprotocol(protocol):
    labware = {lab["id"]: lab for lab in _held(protocol)}
    unit = lambda value, name: f"{_number(value)}:{name}"

    def ref(lab, well):  # Autoprotocol numbers wells row by row from 0
        columns = labware[lab].get("columns")
        if type(columns) is int:
            row, column = _split_well(well)
            well = (_row_index(row) - 1) * columns + column - 1
        return f"{lab}/{well}"

    instructions = []
    for step in _flat(protocol):
        action = step["action"]
        if action == "transfer":
            mix = {"mix_after": {"volume": unit(step["volume"], "microliter"), "repetitions": step["mix_after"]}} if step.get("mix_after") else {}
            instructions.append({"op": "pipette", "groups": [{"transfer": [
                {"from": ref(*a), "to": ref(*b), "volume": unit(step["volume"], "microliter"), **mix} for a, b in step["pairs"]]}]})
        elif action == "mix":
            instructions.append({"op": "pipette", "groups": [{"mix": [
                {"well": ref(*well), "volume": unit(step["volume"], "microliter"), "repetitions": step.get("repeats", 1)} for well in step["wells"]]}]})
        elif action == "incubate":
            instructions.append({"op": "incubate", "object": step["at"], "where": _WHERE.get(step.get("temperature_c"), "ambient"),
                                 "duration": unit(step.get("minutes", 0), "minute"), "shaking": False,
                                 "x_temperature": unit(step.get("temperature_c", 25), "celsius")})
        else:  # no Autoprotocol instruction: custom x_ operation
            name = step.pop("name", action) if action == "device_op" else action
            instructions.append({"op": "x_" + re.sub(r"\W", "_", str(name)), **{k: v for k, v in step.items() if k != "action"}})
    return json.dumps({"refs": {lab_id: {"new": lab.get("identifier") or lab.get("type"), "discard": True} for lab_id, lab in labware.items()},
                       "instructions": instructions,
                       "x_biobot": {"device": protocol.get("device"), "description": protocol.get("description"),
                                    "liquids": protocol.get("liquids", []), "constraints": protocol.get("constraints", [])}},
                      indent=2, ensure_ascii=False)


def _constraint_comments(protocol):
    return [f"#   - {rule.get('message') or ''} ({rule.get('rule')})" for rule in protocol.get("constraints", [])]


def _labop(protocol):
    name = protocol.get("description") or "BioBot protocol"
    labware = _held(protocol)
    var = {lab["id"]: _name(lab["id"]) for lab in labware}
    out = [f"# LabOP export of the BioBot protocol: {name}",
           f"# Device: {protocol.get('device') or 'unspecified'}. Run with labop installed: writes the protocol as RDF in biobot_protocol.nt.",
           "# The program is unrolled; instructions without a LabOP primitive are left as comments."]
    out += ["# Documented device constraints (no LabOP equivalent):", *_constraint_comments(protocol)] if protocol.get("constraints") else []
    out += ["import json", "", "import labop", "import sbol3", "import tyto", "",
            'sbol3.set_namespace("https://github.com/brsynth/BioBot/")',
            'for library in ("liquid_handling", "plate_handling", "sample_arrays"):', "    labop.import_library(library)",
            "doc = sbol3.Document()", f"protocol = labop.Protocol('biobot_protocol', name={name!r})", "doc.add(protocol)",
            'PREFIX_MAP = json.dumps({"cont": "https://sift.net/container-ontology/container-ontology#"})',
            'ONE = "http://www.ontology-of-units-of-measure.org/resource/om-2/one"', "",
            "def ul(volume):", "    return sbol3.Measure(volume, tyto.OM.microliter)", "",
            "def wells(container, coordinates):",
            '    return protocol.primitive_step("PlateCoordinates", source=container.output_pin("samples"), coordinates=coordinates).output_pin("samples")', ""]
    out += [f'{var[lab["id"]]} = protocol.primitive_step("EmptyContainer", specification=labop.ContainerSpec({var[lab["id"]]!r}, '
            f'name={str(lab.get("identifier") or lab.get("type"))!r}, queryString="cont:Plate", prefixMap=PREFIX_MAP))  # position {lab.get("position")}'
            for lab in labware]
    names = {}
    for liquid, (lab, well), volume in _liquids(protocol):
        if liquid not in names:
            names[liquid] = "liquid_" + _name(liquid)
            out += [f"{names[liquid]} = sbol3.Component({names[liquid]!r}, sbol3.SBO_SIMPLE_CHEMICAL, name={liquid!r})", f"doc.add({names[liquid]})"]
        out.append(f'protocol.primitive_step("Provision", resource={names[liquid]}, destination=wells({var[lab]}, "{well}:{well}"), amount=ul({volume!r}))')
    for step in _flat(protocol):
        action = step["action"]
        if action == "transfer":
            for (a, wa), (b, wb) in step["pairs"]:
                pins = f'source=wells({var[a]}, "{wa}:{wa}"), destination=wells({var[b]}, "{wb}:{wb}"), amount=ul({step["volume"]!r})'
                out.append(f'protocol.primitive_step("TransferInto", {pins}, mixCycles=sbol3.Measure({step["mix_after"]}, ONE))'
                           if step.get("mix_after") else f'protocol.primitive_step("Transfer", {pins})')
        elif action == "mix":
            out += [f'protocol.primitive_step("PipetteMix", samples=wells({var[lab]}, "{well}:{well}"), amount=ul({step["volume"]!r}), '
                    f'cycleCount=sbol3.Measure({step.get("repeats", 1)}, ONE))' for lab, well in step["wells"]]
        elif action == "incubate" and step["at"] in var:
            out.append(f'protocol.primitive_step("Incubate", location={var[step["at"]]}.output_pin("samples"), '
                       f'duration=sbol3.Measure({step.get("minutes", 0)!r}, tyto.OM.minute), '
                       f'temperature=sbol3.Measure({step.get("temperature_c", 25)!r}, tyto.OM.degree_Celsius))')
        else:
            out.append(f"# {action}: {json.dumps({k: v for k, v in step.items() if k != 'action'}, ensure_ascii=False)}")
    out += ["", 'doc.write("biobot_protocol.nt", sbol3.SORTED_NTRIPLES)', ""]
    return "\n".join(out)


def _pylabrobot(protocol):
    racks = {item.get("id"): item.get("tips") or [] for item in protocol.get("instruments", [])}
    lw = lambda lab, well: f"labware[{lab!r}][{well!r}]"
    out = [f"# PyLabRobot export of the BioBot protocol: {protocol.get('description') or 'untitled'}",
           f"# Device: {protocol.get('device') or 'unspecified'}. Put each labware's PyLabRobot resource in LABWARE, then run `await run(lh, LABWARE)`.",
           "# The program is unrolled; operations PyLabRobot has no generic call for go to device_op, to implement for your device."]
    out += ["# Documented device constraints:", *_constraint_comments(protocol)] if protocol.get("constraints") else []
    out += ["import asyncio", "", "from pylabrobot.liquid_handling import LiquidHandler", "", "LABWARE = {"]
    out += [f"    {lab['id']!r}: None,  # {lab.get('identifier') or lab.get('type')} at position {lab.get('position')}" for lab in protocol.get("labware", [])]
    out += ["}", "", "",
            "async def mix(lh, well, volume, repeats):", "    for _ in range(repeats):",
            "        await lh.aspirate(well, vols=[volume])", "        await lh.dispense(well, vols=[volume])", "", "",
            "async def device_op(name, *targets, **settings):",
            '    raise NotImplementedError(f"{name}: implement it for your device ({settings})")', "", "",
            "async def run(lh: LiquidHandler, labware: dict):",
            "    tips = {" + ", ".join(f"{i!r}: iter([spot for rack in {r!r} for spot in labware[rack].get_all_items()])" for i, r in racks.items() if r) + "}"]

    def pipette(step, body):
        once = step["tips"] and step.get("new_tip") == "once"
        pick = [f"    await lh.pick_up_tips([next(tips[{step['instrument']!r}])])"] if step["tips"] else []
        drop = ["    await lh.discard_tips()"] if step["tips"] else []
        out.extend(pick if once else [])
        for lines in body:
            out.extend(([] if once else pick) + lines + ([] if once else drop))
        out.extend(drop if once else [])

    for step in _flat(protocol):
        action = step["action"]
        if action == "transfer":
            v = step["volume"]
            pipette(step, [[f"    await lh.aspirate({lw(*a)}, vols=[{v!r}])", f"    await lh.dispense({lw(*b)}, vols=[{v!r}])"]
                           + ([f"    await mix(lh, {lw(*b)}, {v!r}, {step['mix_after']})"] if step.get("mix_after") else [])
                           for a, b in step["pairs"]])
        elif action == "mix":
            pipette(step, [[f"    await mix(lh, {lw(*well)}, {step['volume']!r}, {step.get('repeats', 1)})"] for well in step["wells"]])
        elif action == "wait":
            out.append(f"    await asyncio.sleep({step.get('minutes', 0)!r} * 60)")
        else:
            name = step.pop("name", action) if action == "device_op" else action
            target = step.pop("at", None) or step.pop("labware", None)
            settings = "".join(f", {_KEYS.get(k, _name(k))}={v!r}" for k, v in step.items() if k not in ("action", "description"))
            out.append(f"    await device_op({name!r}{', labware[' + repr(target) + ']' if target else ''}{settings})")
    return "\n".join(out) + "\n"


def _markdown(protocol):
    code = lambda value: f"`{value}`" if isinstance(value, str) else str(value)

    def say(action, op):
        if action == "transfer":
            text = f"Transfer {code(op.get('volume'))} µL from {code(op.get('from'))} to {code(op.get('to'))}"
            text += f", mix {op['mix_after']}× after" if op.get("mix_after") else ""
            return text + (", one tip for all" if op.get("new_tip") == "once" else "")
        if action == "mix":
            return f"Mix {code(op.get('volume'))} µL {op.get('repeats', 1)}× in {code(op.get('at'))}"
        if action == "incubate":
            return f"Incubate {code(op.get('at'))} at {op.get('temperature_c')} °C for {code(op.get('minutes'))} min"
        if action == "wait":
            return f"Wait {code(op.get('minutes'))} min"
        if action == "move":
            return f"Move {code(op.get('labware'))} to position {op.get('to')}"
        settings = ", ".join(f"{k} = {v}" for k, v in (op.get("parameters") or {}).items())
        return f"**{op.get('name')}**" + (f" on {code(op['at'])}" if op.get("at") else "") + (f" ({settings})" if settings else "") \
            + (f": {op['description']}" if op.get("description") else "")

    out = [f"# {protocol.get('description') or 'BioBot protocol'}", "",
           f"Device: **{protocol.get('device') or 'unspecified'}**. Exported from BioBot after its simulator's checks.", "",
           "## Deck", "", "| Position | Labware | Identifier | Type |", "|---|---|---|---|"]
    out += [f"| {lab.get('position')} | {lab.get('id')} | {lab.get('identifier') or ''} | {lab.get('type') or ''} |" for lab in protocol.get("labware", [])]
    if protocol.get("instruments"):
        out += ["", "## Instruments", ""]
        out += [f"- **{i.get('id')}**: {i.get('model') or ''}, {i.get('min_volume_ul', '?')}–{i.get('max_volume_ul', '?')} µL"
                + (f", tips from {', '.join(i['tips'])}" if i.get("tips") else "") for i in protocol["instruments"]]
    if protocol.get("liquids"):
        out += ["", "## Liquids", ""] + [f"- **{l.get('name')}**: {l.get('volume_ul')} µL in {code(l.get('at'))}" for l in protocol["liquids"]]
    if protocol.get("parameters"):
        out += ["", "## Parameters", "", "| Name | Value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in protocol["parameters"].items()]
    if protocol.get("constraints"):
        out += ["", "## Device constraints", ""] + [f"- {r.get('message') or ''} ({code(r.get('rule'))})" + (f" — {r['source']}" if r.get("source") else "")
                                                     for r in protocol["constraints"]]
    out += ["", "## Steps", ""]

    def write(program, pad):
        for number, item in enumerate(program, 1):
            if "for" in item:
                first, _, last = str(item.get("in", "")).partition("..")
                out.append(f"{pad}{number}. For {code(item['for'])} from {code(first)} to {code(last or first)}:")
                write(item.get("do") or [], pad + "   ")
            else:
                out.append(f"{pad}{number}. " + say(*next(iter(item.items()))))
    write(protocol["program"], "")
    return "\n".join(out) + "\n"


FORMATS = {"pythonlab": (".py", _pythonlab), "autoprotocol": (".json", _autoprotocol), "labop": (".py", _labop),
           "pylabrobot": (".py", _pylabrobot), "markdown": (".md", _markdown)}


def export(text, fmt):
    """Return (code, file extension) of the protocol in format fmt. Raises ProtocolError."""
    if fmt not in FORMATS:
        raise ProtocolError(f"Unknown export format {fmt}.")
    expand(text)  # export only protocols that pass BioBot's checks
    return FORMATS[fmt][1](parse(text)), FORMATS[fmt][0]
