import os
import re
import subprocess
import numpy as np
import time
import json
import tempfile
from openai import OpenAI
from api_budget import metered_openai
OpenAI = metered_openai(OpenAI)
import sys
from config import get_api_key
from model_settings import model_for
from documentation_index import load_or_build_index, get_text_embedding_with_retry as _embed
from feasibility_check import check_feasibility, format_feasibility_response
from handlers import detect_handler
from questionnaire import check_sufficient_info
from workspace_context import DECK_MESSAGE, WORKSPACE_GUIDANCE, current_workspace_context
import protocol_lang
from protocol_setup import QUESTION_SCHEMA, SetupClarification, setup_questions, is_setup_problem, require_executable_design


def strip_code_fences(text):
    """Remove markdown code fences (```python ... ```) that LLMs wrap around code.
    If the text is wrapped in fences, return the inner content; otherwise return as-is."""
    stripped = text.strip()
    m = re.match(r'^```\w*\s*\n([\s\S]*?)```\s*$', stripped)
    if m:
        return m.group(1).strip()
    return stripped


# ----------- ARGS & AUTH -------------
if len(sys.argv) > 1:
    user_query = sys.argv[1]
    chat_history = json.loads(sys.argv[2]) if len(sys.argv) > 2 else []
else:
    raise ValueError("Usage: python3 main_rag.py '<question>' '<chat_history_json>'")

user_api_key = get_api_key()
if not user_api_key:
    raise ValueError("API_KEY environment variable not set")
# Export implements a saved protocol as device code; otherwise BioBot designs the protocol.
export_mode = bool(os.environ.get("BIOBOT_EXPORT"))
# Every run is logged to logs/<mode>-<time>.log next to this file (shared with the host through the code mount).
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs",
                        f"{'export' if export_mode else 'chat'}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log")


def log(title, body=""):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%H:%M:%S')} {title} =====\n{body}\n")
    except OSError:
        pass


def discard_log():
    """A run that ends successfully keeps no log, unless an admin turned debug on; failed runs keep theirs."""
    if os.environ.get("BIOBOT_DEBUG_LOGS") == "1":
        return
    try:
        os.remove(LOG_PATH)
    except OSError:
        pass




def get_openai_client(api_key):
    return OpenAI(api_key=api_key)




def consolidate_request(query, history, api_key):
    from protocol_setup import request_history
    from workspace_context import DELEGATED_SETUP_GUIDANCE
    client = get_openai_client(api_key)

    recent = request_history(history)
    conversation = "\n".join(
        f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
        for m in recent
    )

    response = client.responses.create(
        model=model_for("light"),
        input=[
            {
                "role": "system",
                "content": """You are an expert in lab automation. 
Given a conversation between a user and an assistant about a protocol request, 
write a structered, complete, self-contained protocol description that consolidates 
ALL the information provided across the entire conversation. Preserve the requested output language or file format; otherwise use the format documented for the selected device.
Do not turn schematic loading coordinates or routine choices delegated to the model into experimental constraints.
Preserve "Don't know" answers as delegated choices, not supplied facts. Distinguish justified defaults from unresolved essential facts, retain actual values and units, and require adopted defaults to be stated explicitly in the output.

Note that the request will be sent to an LLM. Restructure it and write it in natural langage in 3th person (the user wants to...) describing what the user wants to do, as if he had provided everything upfront.
Return ONLY the consolidated request. No preamble, no explanation.""" + '\n' + DELEGATED_SETUP_GUIDANCE
            },
            {
                "role": "user",
                "content": f"Conversation:\n{conversation}\n\nLatest message: {query}"
            }
        ]
    )
    return response.output_text.strip()


# ----------- EMBEDDINGS -------------
def get_text_embedding_with_retry(text, retries=5, delay=2):
    return _embed(text, user_api_key, retries, delay)


# ----------- COMPLETION -------------
def run_gpt(user_message, model=None, web_search=False):
    from workspace_context import DELEGATED_SETUP_GUIDANCE
    model = model or model_for("main")
    client = get_openai_client(user_api_key)
    messages = [
        {
            "role": "system",
            "content": "You are an expert assistant specialized in programmable biology instruments. Produce the requested artifact using documented capabilities and formats. Never invent proprietary file serialization, hardware definitions, command syntax, or access to unavailable tools. State limitations honestly when the requested complete artifact cannot be produced. Never represent a partial result as a complete application."
        },
        {
            "role": "user",
            "content": user_message
        }
    ]
    options = {}
    if web_search:
        options['tools'] = [{'type': 'web_search'}]
        messages[0]['content'] += (' Search official manufacturer documentation to resolve missing compatibility, labware, adapter or operating-limit information before reporting a documentation gap. '
                                   'Verify compatibility for the exact device. Respect hardware the user confirms is fixed, and state any adopted defaults or remapped source arrangement explicitly. '
                                   'Only use documented defaults for choices the user delegated. If a necessary fact cannot be verified, explain the specific evidence gap.')
        messages[0]['content'] += '\n' + DELEGATED_SETUP_GUIDANCE
    response = client.responses.create(
        model=model,
        input=messages,
        **options
    )
    return response.output_text


# ----------- VALIDATION STRATEGIES -------------

def content_extension(code, default=".txt"):
    """File extension implied by the content itself; simulators often refuse files whose extension does not match."""
    stripped = code.lstrip()
    first = stripped.split("\n", 1)[0]
    if re.search(r"^(import \w|from [\w.]+ import |def \w+\(|class \w+)", code, re.M) or stripped.startswith(('"""', "'''", "#!")):
        return ".py"
    if stripped.startswith(("{", "[")):
        return ".json"
    if stripped.startswith("<"):
        return ".xml"
    if "," in first and not first.startswith("#"):
        return ".csv"
    return default


def validate_simulation(code, handler_config, save_path=None):
    """
    Strategy: SIMULATION
    Run the handler's simulator tool against the generated code.
    Returns (passed: bool, feedback: str)
    """
    simulate_cmd = handler_config.get("simulate_cmd")
    if not simulate_cmd:
        return True, ""

    try:
        with tempfile.TemporaryDirectory(prefix="biobot-validation-") as directory:
            extension = handler_config.get("file_extension", ".txt")
            if not isinstance(extension, str) or not re.fullmatch(r"\.[a-zA-Z0-9]{1,16}", extension):
                extension = ".txt"
            if extension == ".txt":  # unknown at discovery: trust the content
                extension = content_extension(code)
            path = save_path or os.path.join(directory, "protocol" + extension)
            with open(path, "w") as f:
                f.write(code)
            full_cmd = simulate_cmd + [path]
            print(f"STEP:Running simulation: {' '.join(simulate_cmd)}", flush=True)
            result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=120)
            log("SIMULATION", f"command: {' '.join(full_cmd)}\nexit code: {result.returncode}\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}")
    except subprocess.TimeoutExpired:
        log("SIMULATION", "timed out after 120 seconds")
        return False, "Simulation timed out after 120 seconds."

    # Primary check: return code (0 = success for any CLI tool)
    if result.returncode == 0:
        print(f"STEP:Simulation passed (exit code 0)", flush=True)
        return True, ""

    # Non-zero return code — build useful feedback from stderr + stdout
    feedback_parts = []
    if result.stderr.strip():
        feedback_parts.append(result.stderr.strip())
    if result.stdout.strip():
        feedback_parts.append(result.stdout.strip())
    return False, "\n".join(feedback_parts) if feedback_parts else "Simulation failed (non-zero exit code)."


def validate_llm_review(code, handler_config, context_chunks, question):
    """
    Strategy: LLM_REVIEW
    Ask the LLM to review the generated code against the handler's documentation,
    known API patterns, syntax rules, and best practices.
    Returns (passed: bool, feedback: str)
    """
    from partial_export import IMPORT_SCOPE
    handler_name = handler_config["name"]
    output_type = handler_config.get("output_type", "script")
    verification_evidence = handler_config.get("code_verification_evidence", [])
    code_generation_evidence = handler_config.get("code_generation_evidence", [])


    client = get_openai_client(user_api_key).with_options(timeout=120, max_retries=0)
    response = client.responses.create(
        model=model_for("main"),
        tools=[{"type": "web_search"}],
        input=[
            {
                "role": "system",
                "content": f"""You are a specialized reviewer in {handler_name} biology instrument protocol automation.

Your task is to analyze and compare a generated {output_type} script for a {handler_name} robot with similar existing protocols, files and references in order to determine if it is correct and functional.

You have access to web search. USE IT to look up the official {handler_name} documentation, verify function signatures, check valid labware names, and confirm correct usage patterns.

Note that sometimes, the generated output can be a script to generate another file usable for the instrument (example: python script to generate csv file that will be used). Make sure to make the difference and analyze the logic of the usable file.

RESPONSE FORMAT:
- If the code is correct and would work: respond with exactly and only "PASS".
- If there are issues: explain why

Reject refusal prose, instructions masquerading as code, guessed proprietary formats, or claims to use an unavailable exporter/simulator.
Check documented import compatibility and operational meaning. Minor presentation issues are not failures.
Use the device's source-backed code-generation and code-verification references below. Apply a documented simulator, validator, syntax checker, or verification procedure when BioBot can run it; otherwise compare the output against the cited official procedure and documentation. Do not claim a verification step was run when it was not.
Code-generation evidence: {json.dumps(code_generation_evidence)}
Code-verification evidence: {json.dumps(verification_evidence)}
{IMPORT_SCOPE}
Only return PASS when the requested file genuinely meets its stated scope."""
            },
            {
                "role": "user",
                "content": f"User's request: {question}\n\nRetrieved device documentation:\n"
                           + "\n\n".join(context_chunks)
                           + f"\n\nGenerated script to review:\n```\n{code}\n```"
            }
        ]
    )

    review = response.output_text.strip()
    review = str(review)

    if review.strip().upper() == 'PASS':
        return True, "PASS"
    else:
        # Extract the feedback (everything after "FAIL")
        feedback = review
        return False, feedback


def validate_code(code, handler_config, context_chunks, question, save_path=None):
    """
    Unified validation dispatcher.
    Routes to the correct strategy based on handler_config["validation_strategy"].
    Returns (passed: bool, feedback: str)
    """
    strategy = handler_config.get("validation_strategy", "llm_review")

    # An export that just returns the BioBot protocol (the input) is not device code.
    braces = code[code.find("{"):code.rfind("}") + 1] if "{" in code else ""
    if export_mode and protocol_lang.parse(braces):
        return False, (f"This output is the BioBot protocol (the input), not {handler_config['name']} code. "
                       "Write the device's own documented protocol file format instead.")

    if strategy == "simulation":
        return validate_simulation(code, handler_config, save_path)
    elif strategy == "llm_review":
        return validate_llm_review(code, handler_config, context_chunks, question)
    else:
        # Unknown strategy — fall back to LLM review
        print(f"WARNING: Unknown validation strategy '{strategy}', using llm_review", flush=True)
        return validate_llm_review(code, handler_config, context_chunks, question)


# ----------- REVERSE CHECK -------------
def reverse_check(user_query, generated_code, handler_name):
    """
    Verify if the generated code actually matches the user's intention.
    """
    reverse_prompt = f"""
    You are an expert lab assistant in scripts for {handler_name} laboratory robots.

    Here is a script:
    ```
    {generated_code}
    ```
    
    And this is what the user requested: "{user_query}"

    Does this script match what the user requested? Just in a general point of view, we don't need a precise comparison.
    Answer strictly with "Yes" or "No", followed by a short explanation.
    If the answer is no, ALWAYS suggest a corrected script right after.
    """
    verdict = run_gpt(reverse_prompt).strip()
    return verdict


def run_query_and_fix(question, chunks, chunk_sources, index, handler_config, max_attempts=5, search_query=None):
    from partial_export import IMPORT_SCOPE
    print("STEP:Analyzing your request...", flush=True)
    question_embedding = np.array([get_text_embedding_with_retry(search_query or question)])

    print("STEP:Checking available resources...", flush=True)
    D, I = index.search(question_embedding, k=5)
    retrieved_chunks = [chunks[i] for i in I.tolist()[0]]
    retrieved_sources = [chunk_sources[i] for i in I.tolist()[0]]

    context = "\n\n".join(retrieved_chunks)
    context += "\nCurrent local device profile (including administrator corrections):\n" + json.dumps({key: handler_config.get(key) for key in ("features", "constraints", "output_type", "output_format", "programming_interface", "programmability_evidence", "code_generation_evidence", "code_verification_evidence")})
    handler_name = handler_config["name"]
    log("REQUEST", question)
    log("HANDLER", json.dumps({k: handler_config.get(k) for k in ("name", "validation_strategy", "simulate_cmd", "output_type", "file_extension")}, indent=2))
    log("RETRIEVED SOURCES", "\n".join(map(str, retrieved_sources)))
    strategy = handler_config.get("validation_strategy", "llm_review")
    output_type = handler_config.get("output_type", "script")

    prompt_rag = f"""
Context information is below.
---------------------
{context}
---------------------
Given the context information and/or prior knowledge, answer the query.
Generate a complete, functional {output_type} script for the {handler_name} platform.
{IMPORT_SCOPE}
Query: {question}
"""
    print("STEP:Generating protocol...", flush=True)
    last_error = ""
    last_code = ""

    strategy_label = "simulation" if strategy == "simulation" else "LLM review"

    for attempt in range(1, max_attempts + 1):
        
        if attempt == 1:
            response = run_gpt(prompt_rag)
            code = strip_code_fences(response)

        else:
            response = run_gpt(prompt)
            code = strip_code_fences(response)

        if not code:
            break

        last_code = code
        if export_mode:
            from partial_export import is_refusal
            if is_refusal(code):
                last_error = code
                break

        print("STEP:Checking the generated code...", flush=True)
        time.sleep(1)
        log(f"ATTEMPT {attempt} — CODE", code)
        passed, feedback = validate_code(code, handler_config, retrieved_chunks, question)
        log(f"ATTEMPT {attempt} — {'PASSED' if passed else 'FAILED'}", feedback)

        if passed and strategy_label == "simulation":
            print("STEP:Validation passed — verifying semantic intent...", flush=True)
            verdict = reverse_check(question, code, handler_name)
            blocks = re.findall(r"```(?:\w*)\n(.*?)```", verdict, re.DOTALL)
            if blocks:
                suggested_code = blocks[0].strip()
                # Re-validate the suggested code too
                passed2, _ = validate_code(suggested_code, handler_config, retrieved_chunks, question)
                if passed2:
                    code = suggested_code
            print("STEP:All checks passed! Returning final code...", flush=True)
            time.sleep(2)
            return code, retrieved_chunks, retrieved_sources, attempt, "", code
        
        if passed:
            print("STEP:All checks passed! Returning final code...", flush=True)
            time.sleep(2)
            return code, retrieved_chunks, retrieved_sources, attempt, "", code
            

        print("STEP:Correcting issues found during code checks...", flush=True)
        prompt = f"""
The following {output_type} output for the {handler_name} platform has issues:

{feedback}

Here is the file that needs fixing:
{code}

Original user request: {question}

Retrieved device documentation and current device profile:
{context}

{IMPORT_SCOPE}
Please correct ALL the issues listed above and return the full corrected output.
Do not ask me to complete anything — return the complete, working output file."""

        last_error = feedback

    return None, retrieved_chunks, retrieved_sources, attempt, last_error, last_code


def _json_answer(prompt):
    return json.loads(strip_code_fences(run_gpt(prompt)))


def _expected_end_state(question, protocol):
    """Expected final volumes, written from the request alone (never from the program)."""
    answer = _json_answer(
        "From this request only, state the final volume of every well whose content follows from it. "
        f"Use these labware ids: {json.dumps(protocol.get('labware'))} and parameters: {json.dumps(protocol.get('parameters'))}. "
        'Use each labware entry\'s "id" in "at", never its "position" or "identifier". '
        'Return ONLY JSON: {"expected": [{"at": "labware_id:WELLS", "volume_ul": number}]}, WELLS as "A1", "A1,A2" or "B2..B6". '
        f"Leave out wells you cannot derive.\n\nRequest: {question}")
    return answer.get("expected", []) if isinstance(answer, dict) else []




def deck_positions(history):
    """Position ids of the deck shown to the user (sent with each chat message), or None if unknown."""
    for message in reversed(history):
        content = message.get("content", "")
        if message.get("role") == "assistant" and content.startswith(DECK_MESSAGE) and "{" in content:
            try:
                layout = json.loads(content[content.index("{"):])
            except ValueError:
                return None
            ids = [str(pos.get("id")) for pos in layout.get("positions", []) if isinstance(pos, dict) and pos.get("id") is not None]
            return ids or None
    return None


def design_protocol(question, chunks, index, handler_config, max_attempts=3, positions=None, history=None, user_query=None):
    """Write the request in the BioBot language, grounded in the device documentation.
    Returns (protocol text, problems): problems is empty when it expands cleanly and
    reaches the end state expected from the request."""
    from protocol_setup import followup_questions, clarification_state, design_blocker, delegated_choices
    from workspace_context import DELEGATED_SETUP_GUIDANCE
    history = history or []
    user_query = user_query if user_query is not None else question
    delegated = delegated_choices(user_query, history)
    recovered_default = False
    print("STEP:Checking available resources...", flush=True)
    # The request's context, plus the device's limits (volume range and resolution, well capacity, dead volume).
    limits = f"{handler_config['name']} specifications, limits, requirements and compatible labware"
    found = [i for query in (question, limits) for i in index.search(np.array([get_text_embedding_with_retry(query)]), k=5)[1].tolist()[0]]
    context = "\n\n".join(chunks[i] for i in dict.fromkeys(found))
    context += "\nCurrent local device profile (including administrator corrections):\n" + json.dumps({key: handler_config.get(key) for key in ("features", "constraints", "output_type", "output_format", "programming_interface", "programmability_evidence", "code_generation_evidence", "code_verification_evidence")})
    prompt = (f"Documentation for {handler_config['name']}:\n---\n{context}\n---\n"
              f"Write this request as a protocol for BioBot's simulator; device code is generated later.\n{protocol_lang.LANGUAGE_SPEC}\n"
              + WORKSPACE_GUIDANCE + '\n' + QUESTION_SCHEMA + '\n'
              + (f"\nThe deck's positions are exactly: {json.dumps(positions)}. Labware must use these ids.\n" if positions else "")
              + f"\nRequest: {question}")
    if delegated:
        prompt += '\nThe user delegated unknown implementation choices. Apply this latest permission to earlier example hardware descriptions:\n' + DELEGATED_SETUP_GUIDANCE
    expected, text, problems = None, "", []
    for attempt in range(1, max_attempts + 1):
        print("STEP:Preparing and checking your protocol..." if attempt == 1 else "STEP:Correcting issues found during protocol checks...", flush=True)
        log(f"PROTOCOL ATTEMPT {attempt}")
        non_protocol_reply = True
        try:
            text = strip_code_fences(run_gpt(prompt, web_search=True))
            log(f'PROTOCOL ATTEMPT {attempt} — DRAFT', text)
            protocol = json.loads(text)
            blocker = design_blocker(protocol)
            if blocker:
                if delegated and not recovered_default and attempt < max_attempts:
                    recovered_default = True
                    log(f'PROTOCOL ATTEMPT {attempt} — DEFAULT RECOVERY', blocker)
                    prompt += ('\nThe previous attempt stopped at an unverified example hardware arrangement: ' + blocker
                               + '\nThe user answered Don\'t know and delegated this choice. Search manufacturer documentation for a compatible standard alternative, including a different source-container arrangement if necessary. '
                                 'Keep all liquid quantities and requested destination operations. State the adopted default and remap source locations explicitly. '
                                 'Do not require the user to confirm a routine alternative. Return the executable protocol if a documented alternative is available.\n'
                               + DELEGATED_SETUP_GUIDANCE)
                    continue
                log(f'PROTOCOL ATTEMPT {attempt} — BLOCKED', blocker)
                return '', [blocker]
            clarification = setup_questions(protocol)
            if clarification:
                clarification = followup_questions(clarification, user_query, history)
                if clarification is None:
                    raise ValueError('The questionnaire was already completed. Preserve its supplied answers and delegated choices; use documented defaults and return an executable protocol instead of another questionnaire.')
                raise SetupClarification(clarification)
            if os.environ.get("BIOBOT_DEVICE") and isinstance(protocol, dict):
                protocol["device"] = os.environ["BIOBOT_DEVICE"]  # the chat's locked device
            if not isinstance(protocol, dict):
                raise ValueError("A protocol must be a JSON object.")
            non_protocol_reply = not isinstance(protocol.get('program'), list)
            declared = protocol.setdefault("constraints", [])
            if not isinstance(declared, list):
                raise ValueError("Protocol constraints must be a list.")
            for rule in handler_config.get("constraints") or []:
                if rule.get("rule") and rule.get("applies_to") in {"transfer", "mix", "step", "well", "device_op"} and rule not in declared:
                    declared.append(rule)
            expansion = protocol_lang.expand(protocol, positions)
            require_executable_design(expansion)
            if expected is None:
                expected = _expected_end_state(question, protocol)
            problems = protocol_lang.end_state_mismatches(protocol, expected)
        except ValueError as error:  # invalid JSON or a ProtocolError
            problems = [str(error)]
        log(f'PROTOCOL ATTEMPT {attempt} — CHECK', '\n'.join(problems) if problems else 'PASS')
        if not problems:
            return json.dumps(protocol, indent=2, ensure_ascii=False), []
        prompt += f"\n\nYour previous protocol:\n{text}\nfails these checks:\n- " + "\n- ".join(problems) + "\nReturn the corrected protocol."
    if is_setup_problem(problems) and clarification_state(user_query, history)[0] < 2:
        try:
            clarification = setup_questions(_json_answer(
                f'{prompt}\n\nThe remaining setup problems are: {json.dumps(problems)}. '
                'Return only the setup questionnaire described above, asking the minimum physical facts needed '
                'to complete this request. Do not return an empty or failed protocol.'))
        except (ValueError, TypeError):
            clarification = None
        if not clarification and not clarification_state(user_query, history)[0]:
            clarification = {'message': 'I need one detail to finish setting up the requested experiment.',
                             'questions': [{'id': 'available_sample_holders',
                                            'question': 'Which sample holders are available for the source and destination?',
                                            'type': 'single', 'options': [], 'allow_other': True}], 'constraints': []}
        if clarification:
            clarification = followup_questions(clarification, user_query, history)
            if clarification:
                raise SetupClarification(clarification)
    return '' if non_protocol_reply else text, problems


def read_back_difference(code, handler_config, protocol):
    """Translate exported code back into the BioBot language; compare liquid movements and general instrument operations."""
    print("STEP:Checking that the code reproduces the protocol...", flush=True)
    try:
        back = _json_answer(
            f"Translate this {handler_config['name']} script into the BioBot protocol language, describing only what the script does. "
            f"Reuse these labware and liquids declarations: {json.dumps({k: protocol.get(k) for k in ('labware', 'instruments', 'liquids')})}.\n"
            f"{protocol_lang.LANGUAGE_SPEC}\n\nScript:\n{code}")
        return protocol_lang.execution_difference(back, protocol)
    except ValueError as error:
        return f"the script could not be read back: {error}"


# ============================================================
# EXECUTION
# ============================================================

# 1. Check if we have enough info (skip for one-shot mode)
if not os.environ.get("BIOBOT_SKIP_SUFFICIENT_CHECK"):
    try:
        questions = check_sufficient_info(user_query, chat_history, user_api_key)
    except ValueError as error:
        print(str(error), flush=True)
        sys.exit(0)
    if questions is not None:
        print("QUESTIONS:" + json.dumps(questions), flush=True)
        sys.exit(0)

# 2. Consolidate the request
if export_mode:
    # Same path as before the simulator: the chat's request and questionnaire answers, enriched with what the
    # user changed in the simulator. Preserve both structured and legacy source files.
    current = protocol_lang.parse(user_query)
    workspace = current if current is not None else {}
    chat_only = [m for m in chat_history if not (m.get("role") == "assistant" and '"program"' in m.get("content", ""))]
    deck = "; ".join(f"{lab.get('name') or lab.get('identifier')} ({lab.get('identifier')}) at position {lab.get('position')}"
                     for lab in workspace.get("labware", []) if isinstance(lab, dict))
    tools = "; ".join(" ".join(str(x) for x in (i.get("model"), f"on mount {i.get('mount')}" if i.get("mount") else "") if x)
                      for i in workspace.get("instruments", []) if isinstance(i, dict))
    latest = "Write the device script for this experiment."
    if workspace.get("parameters"):
        latest += f" In the simulator the user has since set these values, which override any earlier ones: {json.dumps(workspace['parameters'])}."
    if deck:
        latest += f" The deck is now set up as follows: {deck}."
    if tools:
        latest += f" Instruments: {tools}."
    consolidated_query = consolidate_request(latest, chat_only, user_api_key)
    # The current workspace, including visual edits, is authoritative. A prose
    # consolidation of older chat messages must not replace its actual operations.
    source_label = 'BioBot protocol' if current is not None else 'protocol source text'
    consolidated_query += (f"\n\nAuthoritative current {source_label} (input to translate, not the output file):\n"
                           + (json.dumps(current, ensure_ascii=False) if current is not None else user_query)
                           + "\nPreserve its operations, quantities, units, labware and liquids. "
                             "If it conflicts with earlier chat messages, this current protocol takes precedence.")
    feasibility_result = None
    search_query = None
else:
    search_query = None
    consolidated_query = consolidate_request(user_query, chat_history, user_api_key)
    workspace = current_workspace_context(chat_history)
    if workspace:
        consolidated_query += "\n\n" + WORKSPACE_GUIDANCE + "\nCurrent workspace (apply the latest requested changes to this baseline):\n" + workspace
    # 2b. Feasibility check — is the protocol physically/logically possible?
    print("STEP:Checking protocol feasibility...", flush=True)
    feasibility_result = check_feasibility(consolidated_query, user_api_key)

if feasibility_result is not None:
    if not feasibility_result.get("feasible"):
        # Protocol is NOT feasible — tell user and stop
        print("FAILED_CODE:" + format_feasibility_response(feasibility_result), flush=True)
        sys.exit(0)
    elif feasibility_result.get('issues'):
        # Notices are metadata, never part of the JSON protocol sent to playback.
        warnings_msg = format_feasibility_response(feasibility_result)
        print('STEP:__NOTICE__:' + json.dumps(warnings_msg, ensure_ascii=False), flush=True)

# 3. Detect which handler the user needs
# The chat's device is locked once picked: documentation and code target it, not a device guessed from the text.
LOCKED_DEVICE = os.environ.get("BIOBOT_DEVICE")
handler_id, handlers = detect_handler(LOCKED_DEVICE or consolidated_query, [] if LOCKED_DEVICE else chat_history, user_api_key)
if handler_id is None:
    print("QUESTIONS:" + json.dumps({
        "message": "Which robot or instrument should this protocol use?",
        "questions": [{"id": "platform", "question": "Robot/instrument and model",
                       "type": "single", "options": []}]
    }), flush=True)
    sys.exit(0)
handler_config = handlers[handler_id]
print("STEP:__DEVICE__:" + handler_config.get("name", handler_id), flush=True)
print(f"STEP:Detected platform: {handler_config['name']}", flush=True)
time.sleep(1)

# 4. Load or build the index for this handler
chunks, chunk_sources, index = load_or_build_index(handler_id, handler_config, api_key=user_api_key)

if index is None or not chunks:
    print(f"STEP:No documentation available for {handler_config['name']}. "
          f"Please add documents to {handler_config['docs_path']}/", flush=True)
    # Give the user a friendly message as the final output
    print(f"I couldn't find any documentation for {handler_config['name']}. "
          f"To generate accurate protocols, please add documentation files "
          f"(PDF, RST, or TXT) to the {handler_config['docs_path']}/ folder.", flush=True)
    sys.exit(0)

# 5. Design the protocol for the simulator; device code is generated only at export.
log("RUN", f"mode: {'export' if export_mode else 'chat'}\nuser query:\n{user_query}\n\nconsolidated query:\n{consolidated_query}")
if not export_mode:
    try:
        protocol, problems = design_protocol(consolidated_query, chunks, index, handler_config, positions=deck_positions(chat_history), history=chat_history, user_query=user_query)
    except SetupClarification as clarification:
        print('QUESTIONS:' + json.dumps(clarification.questions), flush=True)
        sys.exit(0)
    print("FORMAT:json", flush=True)
    if problems:
        print("FAILED_CODE:The protocol still fails these checks:\n- " + "\n- ".join(problems) + "___CODE_SEP___" + protocol, flush=True)
    else:
        print(protocol, flush=True)
        discard_log()
    sys.exit(0)

# Export: the output is the device's own file format, never the BioBot language used as input.
fmt = handler_config.get("output_format") or ""
consolidated_query += (f"\n\nWrite the output in the {handler_config['name']}'s own documented protocol file format"
                       + (f" ({fmt}, {handler_config.get('file_extension')})" if fmt and fmt != "text" else "")
                       + ", exactly as the device's software imports it, as described in the documentation. "
                       "Never answer in BioBot's own JSON protocol language.")

# Export read-back checks liquid movements and general instrument operations.
# A validated script is kept even if the read-back still differs; the difference is reported as a warning.
source_protocol = protocol_lang.parse(user_query)
source_artifact = source_protocol if source_protocol is not None else user_query
difference = None
partial = None
partial_errors = []
for attempt in range(2):
    final_code, sources_used, file_refs, attempts, last_error, last_code = \
        run_query_and_fix(consolidated_query, chunks, chunk_sources, index, handler_config, search_query=search_query)
    difference = final_code and source_protocol and read_back_difference(final_code, handler_config, source_protocol)
    if not difference:
        break
    if attempt == 0:
        consolidated_query += f"\n\nA previous script did not reproduce the protocol: {difference}."
if not final_code and source_artifact:
    print('STEP:Preparing a supported partial export...',flush=True)
    from partial_export import generate_partial_export
    def fetch_source_text(url):
        from doc_fetcher import fetch_page_content
        import fitz
        content, _, kind = fetch_page_content(url)
        if kind == 'pdf':
            with fitz.open(stream=content, filetype='pdf') as document:
                return '\n'.join(page.get_text() for page in document)
        return content if isinstance(content, str) else None
    def ask_partial_json(prompt):
        response = get_openai_client(user_api_key).with_options(timeout=120,max_retries=0).responses.create(
            model=model_for('main'), tools=[{'type':'web_search'}],
            input=[{'role':'system','content':'You prepare documented device-importable files. Partial exports are allowed only with complete and accurate limitations. Use official primary documentation; never invent unsupported formats. Return only the requested JSON object.'},
                   {'role':'user','content':prompt}])
        return json.loads(strip_code_fences(response.output_text))
    def log_partial_export(title, body):
        log(title, body)
        if title == 'PARTIAL EXPORT REJECTED':
            partial_errors.append(body.split('\n', 1)[0])
    try:
        partial = generate_partial_export(source_artifact,handler_config['name'],
            '\n\n'.join(sources_used),ask_partial_json,log_partial_export,fetch_source_text)
    except (ValueError,TypeError,KeyError) as error:
        partial_errors.append(str(error))
        log('PARTIAL EXPORT UNAVAILABLE',str(error))
    if partial:
        final_code = partial['code']
        difference = None
        print('STEP:__WARNING__:' + json.dumps(partial['warning'],ensure_ascii=False),flush=True)
log("OUTCOME", f"final code: {'yes' if final_code else 'no'}\nread-back difference: {difference or 'none'}\nlast error:\n{last_error}")
if final_code:
    discard_log()
if difference:
    print(f"STEP:__WARNING__:The code passed validation, but reading it back found a difference with the protocol: {difference}. Check it before running.", flush=True)

if final_code:
    # Detect the output format from the content
    content = final_code.strip()

    # Priority 1: Check if the LLM wrapped the output in markdown fences (```format ... ```)
    fence_match = re.match(r'^```(\w+)\s*\n([\s\S]*?)```\s*$', content)
    if partial:
        fmt = partial['format']
    elif fence_match:
        fmt = fence_match.group(1).lower()
        content = fence_match.group(2).strip()
        # Normalize common aliases
        fmt_map = {"py": "python", "javascript": "js", "yml": "yaml"}
        fmt = fmt_map.get(fmt, fmt)
    else:
        # Priority 2: Detect from content itself
        first_line = content.split("\n")[0]
        if first_line.startswith(("import ", "from ", "def ", "class ")) or re.match(r"^#!.*\bpython[\d.]*\b", first_line):
            fmt = "python"
        elif "," in first_line and not first_line.startswith(("#", "import", "from", "def")):
            fmt = "csv"
        elif content.startswith(("{", "[")):
            fmt = "json"
        elif content.startswith("<?xml") or (content.startswith("<") and not content.startswith("#")):
            fmt = "xml"
        else:
            fmt = handler_config.get("output_format", "text")

    print(f"FORMAT:{fmt}", flush=True)
    print(content)
else:
    print("STEP:Generation failed — preparing last attempt for review...", flush=True)
    time.sleep(2)
    fail_msg = (
        "No device file was generated. BioBot could not verify a complete native application "
        "or a supported partial import for this device. Your protocol and deck have been kept.\n\n"
        f"Export details: {(partial_errors[-1] if partial_errors else last_error or 'The generated file did not pass validation.').strip()[:1400]}"
    )
    print("FAILED_CODE:" + fail_msg + "___CODE_SEP___" + (last_code or "# No code was generated."), flush=True)
