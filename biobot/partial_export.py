"""Device-neutral fallback artifacts with explicit, reviewed limitations."""
import csv
import io
import json
import re

import protocol_lang


IMPORT_SCOPE = '''Match the scope of the requested artifact. A documented transfer picklist/worklist or CSV
import is a valid device file; it need not serialize an entire native application. Verify the exact documented
columns, units and import route. Distinguish fields required in the file from settings configured in the
device software. Never invent plate definitions, fluid calibrations or proprietary serialization. Choose
documented compatible defaults when that choice was delegated. If a necessary choice cannot be established,
identify it specifically; do not replace the file with a transfer-summary table or claim it is ready to run.'''


def is_refusal(code):
    text = code.lstrip(' \n\t*"').replace('’', "'")
    return bool(re.match(r"(?:I (?:can(?:not|'t)|am unable|could(?:n't| not))|I'm (?:unable|sorry)|Unfortunately[, ])\b", text, re.I))


def _file_valid(code, fmt):
    if not isinstance(code,str) or not code.strip() or is_refusal(code) or '```' in code:
        return False
    if fmt == 'csv':
        try:
            dialect = csv.Sniffer().sniff(code,delimiters=',;\t')
            rows = list(csv.reader(io.StringIO(code),dialect))
            return len(rows) >= 2 and len(rows[0]) >= 2 and all(len(row) == len(rows[0]) for row in rows if row)
        except csv.Error:
            return False
    if fmt == 'json':
        try:
            return isinstance(json.loads(code),(dict,list)) and protocol_lang.parse(code) is None
        except ValueError:
            return False
    return True  # Vendor-specific syntax is checked by the independent documentation review below.


def _excerpts(evidence, fetch_text):
    """Verbatim passages found in the cited sources, with surrounding text, fetched by BioBot itself."""
    texts, found = {}, []
    for item in evidence if isinstance(evidence,list) else []:
        url, quote = (item.get('url'), item.get('quote')) if isinstance(item,dict) else (None,None)
        if not isinstance(url,str) or not isinstance(quote,str) or len(quote.split()) < 3:
            continue
        if url not in texts:
            texts[url] = ' '.join((fetch_text(url) or '').split())
        at = texts[url].lower().find(' '.join(quote.split()).lower())
        if at >= 0:
            found.append(f'From {url}:\n' + texts[url][max(0,at-3000):at+3000])
    return found


def generate_partial_export(protocol, device, documentation, ask_json, log=lambda title, text: None, fetch_text=None):
    """Return a real supported file plus warnings, or None when no useful artifact is possible (reason logged)."""
    def reject(reason, data):
        log('PARTIAL EXPORT REJECTED', reason + '\n' + json.dumps(data, ensure_ascii=False, indent=2))
    ask = lambda documentation: ask_json(f'''A previous device-file export attempt for {device} did not pass validation.
Generate the most useful real file the device software can import using an alternative documented route
(for example a transfer worklist or CSV import). This is a PARTIAL export, not a complete application.
{IMPORT_SCOPE}
Use official documentation and verify the actual import schema, software version, tool codes and units.
Never invent a proprietary serialization, hardware definition, tool binding, command or unsupported column.
Never pass off prose, a refusal, instructions, or BioBot's input protocol as an importable file.
Preserve the supported operations and their order. List every omitted operation, required manual setup,
unresolved definition, and software/version assumption. Mixing, tip changes, timing and interleaving matter:
if a transfer file cannot encode them, explain exactly where the user must add them in the software.
When the import route configures labware, fluid calibration or plate IDs in the software rather than in the
file, list their exact required setup here. Such external setup alone is not a reason to return no file.
An unresolved physical compatibility check must remain an explicit precondition, never a claim of validation.
Return only JSON with keys: code (raw file contents, or null if no real file can be made),
format (lowercase file format), included (nonempty list of what this file implements),
omitted (list of operations it does not implement), setup (nonempty list of remaining user actions),
sources (nonempty list of official documentation URLs supporting this import route),
evidence (nonempty list of {{url, quote}}: short verbatim passages from those sources documenting the import
format, columns, separators and codes used; they are checked against the sources).
Documentation:
{documentation}
Source protocol (structured BioBot JSON or original source text):
{json.dumps(protocol,ensure_ascii=False)}''')
    candidate = ask(documentation)
    excerpts = _excerpts(candidate.get('evidence'), fetch_text) if fetch_text and isinstance(candidate,dict) else []
    if excerpts:
        documentation += '\n\nVerbatim excerpts fetched by BioBot from the cited official sources:\n\n' + '\n\n'.join(excerpts)
    if excerpts and not _file_valid(candidate.get('code'),candidate.get('format')):
        candidate = ask(documentation)  # a second try with the real text of the sources it cited
        excerpts = _excerpts(candidate.get('evidence'), fetch_text) if isinstance(candidate,dict) else []
    if not isinstance(candidate,dict):
        return reject('Candidate is not a JSON object.', candidate)
    code,fmt = candidate.get('code'),candidate.get('format')
    if not isinstance(fmt,str) or not re.fullmatch(r'[a-z0-9_+-]{1,32}',fmt) or not _file_valid(code,fmt):
        return reject('No valid file in the candidate.', candidate)
    for key in ('included','omitted','setup','sources'):
        values = candidate.get(key)
        if not isinstance(values,list) or any(not isinstance(value,str) or not value.strip() for value in values) \
                or (key != 'omitted' and not values):
            return reject(f'Invalid or empty {key!r}.', candidate)
    if any(not re.match(r'^https?://[^/\s]+/',url) for url in candidate['sources']):
        return reject('A source is not a URL.', candidate)
    if fetch_text and not excerpts:
        return reject('No cited passage was found in the fetched sources.', candidate)
    review = ask_json(f'''Independently check this proposed PARTIAL {fmt} export for {device} against official documentation.
Verify the import syntax/schema, tool codes, units and supported operations. Check that the warning accurately
lists ALL omissions, unresolved labware/tool definitions, software-version assumptions and manual setup.
Pay particular attention to mixing, tip changes, and where manual steps must be inserted between transfers.
Do not demand a complete native application: a documented partial import is allowed. Refuse guessed formats,
unsupported claims, refusal prose, or a worklist that changes supported quantities or conceals omissions.
{IMPORT_SCOPE}
Do not reject a documented file solely because labware definitions or calibrations are configured externally
in the device software. Verify which settings the import format actually requires. All unresolved setup and
physical compatibility checks must be explicit in the warning; the file must not claim these were validated.
Return only JSON with usable (boolean), limitations_complete (boolean), and issues (list of strings).
Documentation: {documentation}
Source protocol: {json.dumps(protocol,ensure_ascii=False)}
Proposed artifact and warning details: {json.dumps(candidate,ensure_ascii=False)}''')
    if not isinstance(review,dict) or review.get('usable') is not True or review.get('limitations_complete') is not True:
        issues = review.get('issues') if isinstance(review,dict) else None
        details = '; '.join(item for item in issues if isinstance(item,str) and item.strip()) if isinstance(issues,list) else ''
        return reject('Independent review refused the candidate.' + (' ' + details if details else ''),
                      {'candidate':candidate,'review':review})
    warning = f'Partial {fmt.upper()} export — manual completion required.\n\n'
    warning += 'Included in this file:\n' + '\n'.join('- ' + item for item in candidate['included'])
    if candidate['omitted']:
        warning += '\n\nNot included:\n' + '\n'.join('- ' + item for item in candidate['omitted'])
    warning += '\n\nComplete these steps in the device software:\n' + '\n'.join('- ' + item for item in candidate['setup'])
    warning += '\n\nThis file is not a complete device application. Review and complete it before use.'
    notes = [note for note in review.get('issues') or [] if isinstance(note,str) and note.strip()]
    if notes:
        warning += '\n\nReview notes:\n' + '\n'.join('- ' + note for note in notes)
    warning += '\n\nDocumentation:\n' + '\n'.join(candidate['sources'])
    return {'code':code.strip(),'format':fmt,'warning':warning}
