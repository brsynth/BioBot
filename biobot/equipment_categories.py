"""Editable equipment families, inferred from capabilities for older profiles."""
import re

# These labels organize the catalog; they never restrict supported instruments.
CAPABILITY_CATEGORIES = {
    'Liquid handling': r'liquid[\s_-]+handl|pipett|dispens|acoustic[\s_-]+(?:droplet[\s_-]+)?(?:eject|transfer)|(?:liquid|fluid)[\s_-]+transfer',
    'Imaging & microscopy': r'imag|microscop|camera',
    'Analysis & detection': r'(?:analyte|assay|sample|signal|molecular|optical)[\s_-]+detect|detect(?:ion)?[\s_-]+(?:of[\s_-]+)?(?:analyte|sample|signal)|spectro|fluorescen|absorbance|plate.read|measurement|sequenc|cytometr',
    'Separation & purification': r'chromatograph|purif|electrophores|filtrat|extract',
    'Centrifugation': r'centrifug',
    'Thermal processing': r'thermocycl|thermal.cycl|\bpcr\b|heating|cooling|temperature.control',
    'Mixing & incubation': r'mixing|shak|stirr|incubat',
    'Cultivation & bioprocessing': r'cultivat|bioreactor|ferment|cell.cultur',
    'Sample transport & positioning': r'plate.handl|sample.transport|robotic.arm|positioning|motorized.stage',
    'Fluid control': r'microfluid|fluid.control|pump|valve',
    'Fabrication': r'bioprint|3d.print|fabricat',
}


def clean_categories(values):
    if not isinstance(values, list) or len(values) > 20 or any(
        not isinstance(value, str) or not 1 <= len(value.strip()) <= 80 for value in values
    ):
        raise ValueError('Categories must be a list of up to 20 names, each 1–80 characters.')
    result, seen = [], set()
    for value in values:
        label = ' '.join(value.split())
        label = next((known for known in CAPABILITY_CATEGORIES if known.casefold() == label.casefold()), label)
        if label.casefold() not in seen:
            seen.add(label.casefold())
            result.append(label)
    return result


def categories_for(profile):
    if 'categories' in profile:
        return clean_categories(profile['categories'])
    # Use recorded capabilities and interfaces, never brand names or physical model identity.
    features = profile.get('features', [])
    evidence = ' '.join(value for value in features if isinstance(value, str)).casefold() if isinstance(features, list) else ''
    interface = profile.get('programming_interface')
    if isinstance(interface, str):
        evidence += ' ' + interface.casefold()
    return [label for label, pattern in CAPABILITY_CATEGORIES.items() if re.search(pattern, evidence)]


def require_discovered_categories(profile):
    """Catalog builders must classify drafts; explicit administrator edits stay authoritative."""
    documented = {key: value for key, value in profile.items() if key != 'categories'}
    inferred = categories_for(documented)
    supplied = clean_categories(profile.get('categories', []))
    categories = clean_categories(supplied + [label for label in inferred if label not in supplied])
    categories = [label for label in categories if label.casefold() not in {'uncategorized', 'unclassified', 'unknown', 'other'}]
    if not categories:
        raise ValueError('Discovery did not establish an equipment category from documented capabilities. Retry discovery to complete this entry.')
    return {**profile, 'categories': categories}


ROBOT_SCOPE = """BioBot supports exact programmable biology instruments. For liquid handlers, require
automated, user-programmable transfer of liquids between addressable source and destination wells or
vessels, with documented control over sources, destinations and volumes. Do not infer this from a
Liquid handling category, dispensing, or a generic interface. Other programmable biology instruments
may be considered only through an administrator-reviewed, exact-model integration request, and only
when official documentation establishes the programming interface, how BioBot can generate the
device's code or method, and how that code can be checked (for example with an official simulator,
validator, or documented verification procedure). A programmable display or fixed cycle is not enough.
Require evidence for this exact physical model from official documentation. General market discovery
remains limited to the separate liquid-handler shortlist."""


def is_liquid_handling_robot(profile):
    """Fail closed unless discovery recorded explicit, source-backed robot eligibility."""
    from urllib.parse import urlparse
    if not isinstance(profile, dict) or profile.get('programmable') is not True:
        return False
    if profile.get('is_liquid_handling_robot') is not True:
        return False
    evidence = profile.get('robot_evidence')
    if not isinstance(evidence, list):
        return False
    for source in evidence:
        if not isinstance(source, dict) or not isinstance(source.get('claim'), str) or not source['claim'].strip():
            continue
        try:
            url = urlparse(source.get('url', ''))
            if url.scheme in {'http', 'https'} and url.hostname:
                return True
        except (ValueError, TypeError, AttributeError):
            continue
    return False


class DeviceScopeRejected(ValueError):
    """An identified model failed the capability check and may be submitted for review."""
    def __init__(self, device, message='This device is not yet verified as a supported programmable biology instrument.'):
        super().__init__(message)
        self.device = device.strip()[:200]


def _official_evidence_list(value, manufacturer=None):
    """Evidence must point to a manufacturer-matching source and make a concrete claim."""
    from urllib.parse import urlparse
    if not isinstance(value, list) or not value:
        return False
    vendor_terms = []
    if isinstance(manufacturer, str):
        vendor_terms = [term for term in re.findall(r'[a-z0-9]+', manufacturer.casefold())
                        if len(term) >= 4 and term not in {'life', 'science', 'sciences', 'company', 'technologies', 'technology', 'laboratory', 'laboratories', 'systems', 'group', 'limited', 'ltd'}]
    for source in value:
        if not isinstance(source, dict) or not isinstance(source.get('claim'), str) or not source['claim'].strip():
            continue
        try:
            url = urlparse(source.get('url', ''))
        except (ValueError, TypeError, AttributeError):
            continue
        if (url.scheme in {'http', 'https'} and url.hostname
                and (not vendor_terms or any(term in (url.hostname + url.path).casefold() for term in vendor_terms))):
            return True
    return False


def _evidence_claims(value):
    if not isinstance(value, list):
        return []
    return [item['claim'].casefold() for item in value
            if isinstance(item, dict) and isinstance(item.get('claim'), str) and item['claim'].strip()]


def is_programmable_biology_device(profile):
    """Verified catalog eligibility; non-liquid devices need evidence for the full code lifecycle."""
    if is_liquid_handling_robot(profile):
        return True
    if not isinstance(profile, dict) or profile.get('programmable') is not True:
        return False
    if profile.get('is_liquid_handling_robot') is not False:
        return False
    identity = profile.get('identity')
    if not isinstance(identity, dict) or not identity.get('manufacturer') or not identity.get('model'):
        return False
    if not isinstance(profile.get('output_type'), str) or not profile['output_type'].strip():
        return False
    if not isinstance(profile.get('programming_interface'), str) or not profile['programming_interface'].strip():
        return False
    manufacturer = identity.get('manufacturer')
    if not _official_evidence_list(profile.get('sources'), manufacturer):
        return False
    evidence_fields = ('programmability_evidence', 'code_generation_evidence', 'code_verification_evidence')
    if not all(_official_evidence_list(profile.get(field), manufacturer) for field in evidence_fields):
        return False
    programmable_claims = _evidence_claims(profile['programmability_evidence'])
    generation_claims = _evidence_claims(profile['code_generation_evidence'])
    verification_claims = _evidence_claims(profile['code_verification_evidence'])
    return (any(re.search(r'programm|automati|method|command|api|sdk|software|control', claim) for claim in programmable_claims)
            and any(re.search(r'format|method|program|command|api|sdk|code|script|protocol', claim) for claim in generation_claims)
            and any(re.search(r'simulat|validat|verif|test|check|compil|syntax|execut|editor|procedur|inspect|review', claim) for claim in verification_claims))
