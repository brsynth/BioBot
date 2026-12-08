"""Keep incomplete physical setup in clarification rather than failed protocols."""
import json
import re


def delegated_choices(query, history):
    texts = [query, *(message.get('content', '') for message in history if message.get('role') == 'user')]
    for text in texts:
        text = str(text or '').replace('’', "'").casefold()
        if (text.lstrip().startswith('[protocol_params]') and "don't know" in text
                or any(phrase in text for phrase in ('choose for me', 'make all the choices', 'choose a documented default', 'choose all compatible labware'))):
            return True
    return False


def request_history(history, assistant_limit=8):
    """Keep the original request and all user answers, alongside recent assistant context."""
    recent = [index for index, message in enumerate(history) if message.get('role') == 'assistant'][-assistant_limit:]
    return [message for index, message in enumerate(history)
            if message.get('role') == 'user' or index in recent]


def clarification_state(query, history):
    messages = list(history)
    if not messages or messages[-1].get('role') != 'user' or messages[-1].get('content') != query:
        messages.append({'role': 'user', 'content': query})
    rounds, answered, pending = 0, set(), []
    for message in messages:
        text = (message.get('content') or '').strip()
        if message.get('role') == 'assistant':
            text = text.removeprefix('__QUESTIONS__:')
            text = re.sub(r'^```(?:json)?\s*\n?|\s*```$', '', text).strip()
            try:
                questions = json.loads(text).get('questions', [])
            except (ValueError, AttributeError):
                continue
            if not isinstance(questions, list):
                continue
            pending = [question.get('id') for question in questions if isinstance(question, dict)]
        elif message.get('role') == 'user':
            if text.startswith('[PROTOCOL_PARAMS]'):
                rounds += 1
                answered.update(identifier for identifier in pending if identifier)
                pending = []
            else:
                rounds, answered, pending = 0, set(), []
    return rounds, answered


def followup_questions(questions, query, history):
    """A completed questionnaire can only be followed by one concrete correction."""
    rounds, answered = clarification_state(query, history)
    if not rounds:
        return questions
    blocker = questions.get('blocker') or {}
    identifiers = {question['id'] for question in questions.get('questions', [])
                   if isinstance(question, dict) and isinstance(question.get('id'), str)}
    if (not isinstance(blocker, dict) or blocker.get('kind') not in ('contradiction', 'missing_user_fact')
            or not isinstance(blocker.get('detail'), str) or not blocker['detail'].strip()
            or not isinstance(blocker.get('question_ids'), list) or not blocker['question_ids']
            or any(not isinstance(identifier, str) or identifier not in identifiers for identifier in blocker['question_ids'])):
        return None
    if blocker['kind'] == 'missing_user_fact' and identifiers & answered:
        return None  # Already supplied or delegated with Don't know.
    if rounds >= 2:
        raise ValueError('I could not resolve this protocol after reviewing your answers: ' + blocker['detail']
                         + ' Please correct this specific issue in chat; I will keep your other answers.')
    return questions

QUESTION_SCHEMA = '''Return a questionnaire JSON object instead of a protocol when an indispensable physical setup fact cannot be inferred or defaulted from documentation:
{"message": "Briefly explain the missing setup fact", "questions": [{"id": "stable_descriptive_id", "question": "One plain-language question", "type": "single", "options": [{"value": "documented_choice", "label": "Documented choice"}], "allow_other": true}], "constraints": []}.
Ask only about the unresolved physical fact, never internal identifiers or how to bind BioBot definitions. Do not invent hardware or compatibility. For demos or delegated choices, choose compatible documented defaults yourself instead of asking routine setup questions. State adopted defaults in the protocol. Preserve the requested executable actions; do not replace them with a blocked status, empty program, or a plan stored in parameters or comments.
If the request includes completed questionnaire answers, a further questionnaire requires a concrete blocker:
"blocker": {"kind": "contradiction or missing_user_fact", "detail": "The specific conflicting supplied values, or indispensable user-only fact that documentation and defaults cannot resolve", "question_ids": ["only affected question IDs"]}.
Do not re-ask supplied or delegated facts. A missing hardware identifier or a routine implementation choice is not a user-only blocker.'''


class SetupClarification(Exception):
    def __init__(self, questions):
        super().__init__('The physical setup needs clarification.')
        self.questions = questions


def design_blocker(value):
    """Keep a documented inability to prepare a protocol out of the protocol-file path."""
    if (not isinstance(value, dict) or 'program' in value or 'questions' in value
            or not isinstance(value.get('message'), str) or not value['message'].strip()):
        return None
    details = [value['message'].strip()]
    def add(item):
        if isinstance(item, str) and item.strip():
            details.append(item.strip())
        elif isinstance(item, list):
            for entry in item:
                add(entry)
        elif isinstance(item, dict):
            for entry in item.values():
                add(entry)
    # Refusals vary in their metadata names. A human message without a program
    # is already a blocker; retain supporting details without requiring one dialect.
    for field in ('missing_documentation', 'documentation_gap', 'required_next_step', 'required_resolution'):
        add(value.get(field))
    return '\n'.join(details)


def setup_questions(value):
    """Accept only the plain-choice clarification schema requested during design."""
    if not isinstance(value, dict) or 'program' in value:
        return None
    questions = value.get('questions')
    if not isinstance(questions, list) or not questions:
        return None
    for question in questions:
        if (not isinstance(question, dict) or not question.get('id') or not question.get('question')
                or question.get('type') != 'single' or not isinstance(question.get('options'), list)
                or any(not isinstance(option, dict) or 'value' not in option or not option.get('label')
                       for option in question['options'])):
            return None
    return value


def is_setup_problem(problems):
    """Only missing physical setup is routed to questions; genuine limits still fail."""
    markers = ('unknown labware', 'unknown tip rack', 'unknown deck position',
               'documented trash position', 'no executable operations')
    return bool(problems) and all(any(marker in str(problem).lower() for marker in markers) for problem in problems)


def require_executable_design(expansion):
    if not expansion.get('steps'):
        raise ValueError('No executable operations were generated. Complete the physical setup and implement the requested experiment; do not return a blocked or empty protocol.')
