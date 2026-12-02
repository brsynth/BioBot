"""Validation for the task questionnaire and retained legacy results."""
KINDS = {'regular', 'student'}
GENERATED = 'Generated a device script'
FAILED = 'Tried, but could not generate a device script'


def hidden(question, answers):
    return any(answers.get(key) == value for key, value in question.get('unless', {}).items())


def incomplete(page, answers):
    return any(not answers.get(question['id']) and not question.get('optional') and not hidden(question, answers)
               for question in page['questions'])


def page_answers(page, sent, previous, runs):
    """Reject forged choices/run identifiers rather than treating non-empty text as proof."""
    merged = {**previous, **sent}
    values, errors = {}, []
    for question in page['questions']:
        key = question['id']
        answer = '' if hidden(question, merged) else sent.get(key, '')
        valid = len(answer) <= 10000
        if answer:
            if question['type'] == 'choice':
                valid = valid and answer in question['options']
            elif question['type'] == 'multi':
                valid = valid and all(value in question['options'] for value in answer.split('; '))
            elif question['type'] == 'scale':
                valid = valid and answer in {str(value) for value in range(question['min'], question['max'] + 1)}
            elif question['type'] == 'protocol_run':
                valid = valid and answer in runs
        if not valid:
            errors.append(question['text'])
            answer = ''
        values[key] = answer
    return values, errors
