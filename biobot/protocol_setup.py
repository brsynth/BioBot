"""Keep incomplete physical setup in clarification rather than failed protocols."""

QUESTION_SCHEMA = '''Return a questionnaire JSON object instead of a protocol when an indispensable physical setup fact cannot be inferred or defaulted from documentation:
{"message": "Briefly explain the missing setup fact", "questions": [{"id": "stable_descriptive_id", "question": "One plain-language question", "type": "single", "options": [{"value": "documented_choice", "label": "Documented choice"}], "allow_other": true}], "constraints": []}.
Ask only about the unresolved physical fact, never internal identifiers or how to bind BioBot definitions. Do not invent hardware or compatibility. For demos or delegated choices, choose compatible documented defaults yourself instead of asking routine setup questions. State adopted defaults in the protocol. Preserve the requested executable actions; do not replace them with a blocked status, empty program, or a plan stored in parameters or comments.'''


class SetupClarification(Exception):
    def __init__(self, questions):
        super().__init__('The physical setup needs clarification.')
        self.questions = questions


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
