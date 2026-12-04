"""
Feasibility Check Module for BioBot RAG Pipeline
-------------------------------------------------
Validates whether a protocol described by the user is physically and logically
possible BEFORE code generation begins.  Runs after consolidation, before
handler detection / indexing / generation.

Uses the configured review model.
"""

import json
from openai import OpenAI
from api_budget import metered_openai
OpenAI = metered_openai(OpenAI)
from config import get_api_key
from model_settings import model_for

# ------------------------------------------------------------------ #
#  System prompt sent to the feasibility-check LLM                    #
# ------------------------------------------------------------------ #
FEASIBILITY_PROMPT = """\
You are a lab-automation feasibility reviewer.  You will receive a
consolidated protocol request that a user wants to execute on a programmable biology instrument.

Your job is to determine whether the described protocol is **physically
and logically feasible** given standard lab-automation constraints.

Derive the relevant feasibility checks from the selected instrument and requested operations. Do not require liquid-handling hardware, wells, tips or volumes for operations that do not use them. Check documented operation settings, timing, capacities, targets and instrument compatibility. The categories below are examples to use when relevant, not requirements for every device.

Reject only concrete contradictions supported by supplied facts or documentation. Routine choices the model can make are not infeasibility. Schematic loading positions do not establish internal operating geometry; do not infer alignment failures or collisions from drawing coordinates alone.
An empty or not-yet-configured deck, missing internal labware identifiers, and unspecified routine hardware are setup work, not physical contradictions. For demos or delegated choices, allow generation to select documented compatible defaults. If an indispensable physical setup fact is unknown, flag it as uncertainty for chat clarification rather than declaring the experiment infeasible solely for missing setup.
When revising a generated protocol, assess the requested corrected experiment, not the defects in the previous draft. Generated status/error/schema-conflict annotations are not evidence of physical impossibility. A non-configurable fixed station is still addressable at its supplied position. Empty destination wells with zero initial volume are valid; zero-volume operations are not.

Check the following categories when applicable:

### 1. Volume feasibility
- Are requested aspiration / dispense volumes within the specified instrument's range?
  Do not assume instrument limits that the request does not provide.
- Does the total liquid required fit in the source labware?
- Will the destination wells overflow given their specified capacity?
- Are serial-dilution ratios achievable with the stated volumes?

### 2. Labware feasibility
- Is the labware mentioned real and compatible with the specified platform?
- Are there enough wells / slots for the described operations?
- If a tiprack is mentioned, is its volume range correct for the pipette?

### 3. Operation feasibility
- Are the described instrument operations logically sound?
  (e.g. you cannot aspirate from an empty well; you cannot dispense more
  than you aspirated; you cannot mix 0 µL.)
- Is the order of operations correct?  (e.g. distribute diluent before
  serial dilution, not after.)
- Are there contradictions?  (e.g. requesting a volume above the specified instrument range)

### 4. Platform / hardware feasibility
- Does the specified robot configuration have enough positions for all the labware?
- Can the requested instruments be mounted in the specified configuration?
- If platform specifications are missing, report uncertainty rather than assuming capacities.
- If modules are mentioned (temperature, magnetic, thermocycler, heater-shaker),
  are they compatible with the platform?

### 5. Logical consistency
- Are there any internal contradictions in the protocol description?
- Do the numbers add up?  (e.g. "96 samples in a 48-well plate" is
  impossible.)

---

**Response format — you MUST return valid JSON and nothing else:**

If the protocol is feasible (possibly with minor warnings):
```json
{
  "feasible": true,
  "issues": [],
  "summary": "The protocol is feasible."
}
```

If the protocol has **warnings** (feasible but worth noting):
```json
{
  "feasible": true,
  "issues": [
    {
      "severity": "warning",
      "category": "volume",
      "description": "Total diluent required (11 mL) is close to the reservoir well capacity (15 mL). Ensure sufficient diluent is loaded.",
      "suggestion": "Consider using a larger reservoir or splitting across two wells."
    }
  ],
  "summary": "The protocol is feasible with minor considerations."
}
```

If the protocol is **NOT feasible**:
```json
{
  "feasible": false,
  "issues": [
    {
      "severity": "error",
      "category": "volume",
      "description": "The requested transfer volume exceeds the instrument's stated maximum capacity.",
      "suggestion": "Use a compatible instrument with sufficient capacity or reduce the transfer volume."
    }
  ],
  "summary": "The protocol cannot be executed as described."
}
```

Rules:
- severity is either "error" (blocks execution) or "warning" (can proceed
  but user should know).
- category is one of: volume, labware, operation, platform, logic.
- Return ONLY the JSON object.  No markdown fences, no explanation outside
  the JSON.
- If the request is vague but nothing is obviously wrong, return feasible
  with an empty issues list.
- Be practical: do not flag unlikely edge cases.  Focus on things that WILL
  fail or are clearly wrong.
"""


# ------------------------------------------------------------------ #
#  Public API                                                         #
# ------------------------------------------------------------------ #

def check_feasibility(consolidated_query: str, api_key: str | None = None) -> dict | None:
    """Run the feasibility check on a consolidated protocol query.

    Returns
    -------
    None
        If the protocol is feasible with no issues.
    dict
        ``{"feasible": bool, "issues": [...], "summary": str}``
        if there are warnings or errors.
    """
    client = OpenAI(api_key=api_key or get_api_key())

    response = client.responses.create(
        model=model_for("light"),
        input=[
            {"role": "system", "content": FEASIBILITY_PROMPT},
            {
                "role": "user",
                "content": (
                    "Please review the following consolidated protocol request "
                    "for feasibility:\n\n"
                    f"{consolidated_query}"
                ),
            },
        ],
    )

    raw = response.output_text.strip()

    # Strip markdown fences if the model wraps them anyway
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
        if raw.endswith("```"):
            raw = raw[:-3]
        raw = raw.strip()

    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        # Model returned something unparseable — assume feasible so we don't
        # block the pipeline on a formatting glitch.
        return None

    # Feasible with zero issues → nothing to report
    if result.get("feasible", True) and not result.get("issues"):
        return None

    return result


def format_feasibility_response(result: dict) -> str:
    """Turn a feasibility result dict into a user-friendly chat message.

    Called when the pipeline decides to stop and inform the user.
    """
    lines: list[str] = []

    if not result.get("feasible"):
        lines.append(
            "⚠️ **Protocol feasibility check failed** — the protocol as "
            "described cannot be executed.  Here's what I found:\n"
        )
    else:
        lines.append(
            "ℹ️ **Protocol feasibility notice** — the protocol can proceed, "
            "but please review the following:\n"
        )

    for issue in result.get("issues", []):
        severity_icon = "🔴" if issue["severity"] == "error" else "🟡"
        category = issue.get("category", "general").capitalize()
        lines.append(
            f"{severity_icon} **[{category}]** {issue['description']}"
        )
        if issue.get("suggestion"):
            lines.append(f"   💡 *Suggestion:* {issue['suggestion']}")
        lines.append("")  # blank line between issues

    summary = result.get("summary", "")
    if summary:
        lines.append(f"**Summary:** {summary}")

    if not result.get("feasible"):
        lines.append(
            "\nPlease adjust your request and try again, or let me know "
            "if you'd like help modifying the protocol."
        )

    return "\n".join(lines)
