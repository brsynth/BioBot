"""Export a BioBot protocol to another lab-automation language — pythonLab.

Deterministic, no LLM. The protocol is first checked by `protocol_lang.expand`, then its program is
written out as it is: loops stay loops, parameters stay variables and `{expr}` stays an expression.
"""
import ast
import re

from protocol_lang import ProtocolError, expand, parse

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


FORMATS = {"pythonlab": (".py", _pythonlab)}


def export(text, fmt):
    """Return (code, file extension) of the protocol in format fmt. Raises ProtocolError."""
    if fmt not in FORMATS:
        raise ProtocolError(f"Unknown export format {fmt}.")
    expand(text)  # export only protocols that pass BioBot's checks
    return FORMATS[fmt][1](parse(text)), FORMATS[fmt][0]
