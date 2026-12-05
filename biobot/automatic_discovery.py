"""The user-selected automatic inventory; on-demand support uses robot capabilities."""
import re

SHORTLIST = """Automatic discovery is limited to these platforms and their documented physical variants:
- Hamilton Microlab STAR (including STARlet/STARplus), NIMBUS and VANTAGE
- Tecan Fluent 480/780/1080 and Freedom EVO 75/100/150/200
- Beckman Coulter Biomek i5/i7
- Opentrons OT-2 and Flex (not Flex Prep)
- Agilent Bravo (not AssayMAP Bravo)
- Eppendorf epMotion 5070/5075
- INTEGRA ASSIST PLUS
- Waters / Andrew Alliance Andrew+ (not earlier Andrew models)
- Beckman Coulter / Labcyte Echo 525 and Echo 650 Plus series (650/655/650T/655T Plus)
Do not expand this shortlist to other products from these manufacturers. Require an exact physical
model, source-backed programmability and usable documentation. Product families are search scope,
not extra devices. Do not invent variants or fill a numerical quota. Stop when no further eligible
models can be found within this shortlist. Other programmable liquid handling robots are on demand.
"""


def _key(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold().replace('+','plus'))


# These rules classify discovery scope only; they never merge physical identities or decks.
_RULES = (
    (r'hamilton(?:company|robotics)?',r'(?:microlab)?(?:star(?:let|plus)?|nimbus(?:[0-9]+|hd)?|vantage(?:13|20)?)'),
    (r'tecan(?:trading|schweiz)?(?:ag)?',r'(?:fluent(?:480|780|1080)|(?:freedom)?evo(?:75|100|150|200))'),
    (r'beckmancoulter(?:lifesciences)?',r'(?:biomek)?i[57](?:span8|multichannel|hybrid)?'),
    (r'opentrons(?:labworks)?',r'(?:ot2|flex)'),
    (r'agilent(?:technologies)?(?:inc)?',r'(?:bravo(?:g5563aa)?|g5563aa)'),
    (r'eppendorf(?:ag|se)?',r'(?:epmotion)?(?:5070|5075)(?:l|t|v|vt|tc)?'),
    (r'integra(?:biosciences)?(?:ag|corp|corporation)?',r'(?:assistplus(?:4505)?|4505)'),
    (r'(?:waters(?:corporation)?|andrewalliance|watersandrewalliance)',r'andrewplus'),
    (r'(?:beckmancoulter(?:lifesciences)?|labcyte(?:inc)?)',r'echo(?:525|65[05]t?plus)'),
)


def _model(value):
    value=_key(value)
    for description in ('automatedliquidhandlingworkstation','automatedliquidhandlingplatform','automatedliquidhandler','automatedworkstation',
                        'acousticliquidhandler','liquidhandlingworkstation','liquidhandlingplatform','liquidhandlingrobot','liquidhandler','pipettingrobot','pipettingsystem','ngssolution','workstation','platform'):
        value=value.replace(description,'')
    return value


def automatic_shortlisted(device):
    """Prefer verified identity over labels. Unverified names are only candidate filters."""
    if isinstance(device,dict):
        profile=device.get('profile') or device
        identity=profile.get('identity') or {}
        if identity.get('manufacturer') and identity.get('model'):
            manufacturer,model=_key(identity['manufacturer']),_model(identity['model'])
            return any(re.fullmatch(brand,manufacturer) and re.fullmatch(pattern,model) for brand,pattern in _RULES)
        names=[device.get('device_name'),device.get('requested_name'),profile.get('name')]
    else:
        names=[device]
    for name in names:
        value=_model(name)
        if any(re.fullmatch(brand+pattern,value) for brand,pattern in _RULES):
            return True
    return False


def incomplete_outside_shortlist(row):
    return (not row.get('on_demand') and not row.get('review_context')
            and row.get('status')!='ready' and not automatic_shortlisted(row))
