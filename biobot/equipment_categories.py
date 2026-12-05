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


ROBOT_SCOPE = """Support only programmable liquid handling robots whose primary function is automated,
user-programmable transfer of liquids between addressable source and destination wells or vessels.
Include robotic pipetting workstations and programmable acoustic liquid-transfer robots.
Require documented control over transfers (sources, destinations and volumes), using methods,
protocol files, commands or an API. A programmable display, fixed dispensing cycle, or generic
integration interface alone is insufficient. Exclude manual/electronic handheld pipettes,
fixed-head assisted pipettors without programmable source-to-destination transfers, media/Petri-dish
fillers, bulk-only reagent dispensers, plate washers, pumps, and instruments whose primary function
is measurement, imaging, thermal processing or other non-liquid-transfer work. Do not infer robotic
liquid-transfer capability merely from dispensing or a Liquid handling category. On-demand support is based on documented capabilities; automatic discovery has a separate platform
shortlist. Require evidence for this exact physical model from official documentation."""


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
    """An identified model failed the robot-scope check and may be appealed."""
    def __init__(self, device, message='Only programmable liquid handling robots are supported. This device is outside that scope.'):
        super().__init__(message)
        self.device = device.strip()[:200]
