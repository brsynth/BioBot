<p align="center">
  <img src="biobot/static/logo.png" alt="BioBot logo" width="300"/>
</p>

<p align="center">
  <strong>AI-powered protocol generation for programmable biology instruments</strong>
</p>

<p align="center">
  <em>Ask a quesiton or describe your experiment in plain English and get an answer or executable code for your biology instrument.</em>
</p>

---

BioBot is a robot-agnostic web assistant that generates, validates, and iterates on code for programmable biology instruments. A fresh install contains no device documentation, preset platform registry, or device SDKs; a shared device catalog is built in the background once an API key is available, and additional models are considered on demand. Non-liquid instruments require an exact-model integration request and official evidence for their programming interface, code format, and verification workflow. It combines a conversational chat interface with a RAG (Retrieval-Augmented Generation) pipeline, an interactive workspace visualizer, and a code validation loop.
It helps users interact with an AI assistant to get guidance, protocols, and device-compatible files for automating lab workflows.

[Watch the 69-second demo](biobot/static/media/biobot-demo.mp4) for a captioned walkthrough. The landing page also opens it in an embedded player, with a download link.
Background music: “Sunset Plains” by Yoiyami (CC0). [Music source and license](biobot/static/media/biobot-demo-music-license.txt).

Automatic inventory follows the agreed platform shortlist; model identity, capabilities and documentation remain source-backed runtime knowledge. BioBot discovers documentation, physical layouts, instruments, mounting identifiers, protocol formats and validation tools when users select a device, then stores and reuses them. New device support must come from these data and capabilities; do not add device-specific branches, SDK keywords, model names, mount names or well-layout defaults to the application source.

---

## Features

### Protocol Generation
- **Natural language → working code.** Describe what you want ("serial dilution, 1:10, 8 steps, 96-well plate") and BioBot generates a complete, executable protocol.
- **Structured clarification.** BioBot generates a questionnaire with numeric bounds and relationships inferred from the request. Answers are checked locally as you advance, and submitted parameters are reviewed for completeness and consistency before code generation.
- **Self-correcting generation loop.** Generated code is automatically simulated. If it fails, errors are fed back to the LLM for correction (up to 3 attempts) before delivering the final result.
- **Reverse semantic check.** After simulation passes, a second LLM call verifies that the code actually matches what the user asked for, not just that it runs without errors.

### First-launch device catalog
- **Background inventory.** Once a deployment API key or the first signed-in user's key is available, BioBot discovers an initial inventory from primary online sources, verifies each model's programmability, and stores its instruction profile and shared visual workspace locally. Startup stays responsive.
- **Requests during the build.** Ready entries are reused. A request for a device already being built waits for that same entry; another model is discovered separately, without waiting for the whole inventory. The landing page shows progress and failures remain retryable.
- **One identity per physical model.** Verified manufacturer, model and physical variant form the device identity; display names and model-generated IDs do not. Documented naming variants are persistent aliases. Database uniqueness and transactional identity assignment prevent concurrent alias requests from creating another device or deck. Similar model names and different physical variants remain separate.
- **Existing catalogs.** Startup reconciles exact, verified name bridges and rechecks older profiles in the background. Legacy IDs, poll links and device names resolve to the canonical record. Former default decks remain selectable shared alternatives with the same UUIDs; private copies, protocol text and cached protocol bindings remain intact. Previous catalog records are retained in the alias rows and `device_identity_merges`. Incomplete automatic entries outside the discovery shortlist are removed; ready entries and explicit user requests are retained.
- **Resumable and shared.** PostgreSQL stores the discovery queue, profiles, features, constraints, instruction formats, source evidence and build progress. Automatic discovery prepares up to three devices concurrently, including resumed jobs, and waits for the batch before marking discovery complete. Per-device locks prevent duplicate integration across server processes. Startup checks persisted completion and pending work, skips a finished catalog, and resumes an interrupted build on launch or the next authenticated request; API keys are never stored in catalog rows.
- **Automatic discovery scope.** General market discovery is restricted to Hamilton Microlab STAR/STARlet/STARplus, NIMBUS and VANTAGE; Tecan Fluent 480/780/1080 and Freedom EVO 75/100/150/200; Beckman Coulter Biomek i5/i7; Opentrons OT-2/Flex; Agilent Bravo; Eppendorf epMotion 5070/5075; INTEGRA ASSIST PLUS; Waters/Andrew Alliance Andrew+; and Beckman Coulter/Labcyte Echo 525 and Echo 650 Plus variants. Every exact physical model still needs documented programmability, robotic liquid transfers and usable documentation. Other liquid handlers remain available on explicit request. A non-liquid instrument can be considered only through an administrator-reviewed request for its exact model, with official evidence for programming, the code or method format BioBot can generate, and a simulator, validator or documented code-checking procedure. After integration, the regular profile and documentation refresh applies. Automatic discovery remains liquid-handler-only and stops after the first search round that adds no new eligible shortlisted models. The legacy `BIOBOT_CATALOG_INITIAL_LIMIT` setting no longer controls this finite inventory. Set `BIOBOT_CATALOG_ENABLED=0` to disable automatic inventory work while retaining on-demand requests and maintenance.

### Device documentation
A catalog entry is **ready** only after its model, deck and usable documentation index are prepared. Older identified entries without an index are labelled **discovered** and prepared when selected; source URLs alone do not count as usable documentation. Devices without usable documentation are marked **documentation unavailable**, logged as an expected warning, and kept outside the usable device list and survey assignments. Retrying the device or running an administrator update can prepare it once documentation is accessible. Other preparation failures also stay outside the usable device list and survey assignments. Shortlisted rejected candidates are retained for rechecking on a later catalog update. Incomplete automatic entries outside the shortlist are removed on startup or Sanitize. Documentation link checks use the same request headers as downloads and fall back to a streamed GET when a server rejects HEAD.

The book icon beside the workspace device name opens existing manuals and API references in a separate panel. Users can search document names and extracted text, read a text preview, download originals and follow recorded source links. Preparation progress refreshes while indexing is active. Opening documentation makes no AI requests. Saved protocol code and internal indexes are excluded from the shared files.

### Device search on the landing page
The home page shows preparation progress only while no device is ready and discovery is incomplete. It opens automatically as soon as a device is ready; further discovery and background checks keep the catalog accessible. Explicit database resets still show maintenance. Administration remains accessible to approved administrators, including during catalog resets.

The landing page asks **Which programmable device would you like to use?**
above a slim, single-line textbox.
Typing filters all matching exact models in one dropdown at the textbox's width,
without family drill-downs or API calls per keystroke. Search uses names and
source-backed capability descriptions across manufacturers; Enter can discover
additional matching physical models online. Categories do not restrict visibility.

Choosing an exact model verifies the device and opens its visual deck and chat
as soon as the workspace is ready. The device name stays visible in the workspace
header. Users can configure the deck or describe a protocol in chat; each request
includes the current physical deck configuration, including edits made before
writing the first prompt. There is no separate protocol question or device
attachment on the landing page. Preparation progress and retryable errors remain
visible while the device is being checked. A pending preparation and its workspace
reuse the same private chat rather than creating duplicates.
Deck configurations, visual metadata and unapplied edits are saved privately per
user and chat, encrypted alongside the conversation. They survive chat switches
and page reloads. A user-scoped, same-tab recovery copy protects edits while a
server save is pending and is removed after a successful save. A newer generated
result supersedes the earlier snapshot.
**Restore default deck** replaces only the current chat’s private workspace with
the shared device default; it does not modify the shared template or other users’
decks. Restoring the default clears the current protocol from the workspace;
earlier protocol messages remain in the chat history.
Chat requests include the latest workspace protocol as well as the current deck,
so chat can revise labware, positions and protocol settings without asking users
to paste code. Requested changes override the current configuration; other items
are preserved. A lightweight intent classifier routes deck-only requests to a direct workspace
editor and informational questions to chat. Neither enters protocol setup,
questionnaires, feasibility checks, generation or simulation. Hardware replacements
use the device catalog. With an existing protocol, deck edits are pending like
manual edits: **Ready** reconciles them with the existing protocol. Requests to
create or change experimental operations use the protocol pipeline. Use
**Generate code** to export the updated protocol as a device script.

Every physical model remains independently selectable even when documented models
share a programming engine. Manufacturer sources must establish compatible APIs
and protocol formats before BioBot learns a shared programming series; shared
languages, names or file extensions alone are insufficient. Learned grouping
metadata stays outside source control in `biobot/data/device_series.json`.
Hardware, consumables and physical limits remain model-specific. A discovered
family is offered as exact models instead of an error or an executable device. Family checks include documented hardware and suffix variants even when only a few models are saved; fresh verified choices enrich later suggestions without registering devices until selected. Downloaded source pages and embeddings are shared across models, while their physical identities and limits remain separate. Before fetching new documentation, BioBot reuses matching cached sources and public manuals from source-verified programming-compatible peers. GitHub documentation crawls stay within one repository and exclude profiles, pull requests and issue discussions.

Temporary AI timeouts retry within the same background chat task, with progress notices rather than an immediate error answer. Deck preparation retries reuse the generated protocol. Retries are bounded, remain cancellable, and preserve quota enforcement.

History and account tools open from the top-right icons. History keeps background
preparations and shows unread completion counts, including failures. Protocol tasks
finish only after their deck, parameters and playback are prepared and saved.
Transient discovery and layout API failures are retried twice; failed attempts
preserve completed work and report their cause. Chats and saved protocols use a
single header row for the home logo, chat name, playback and actions. The inspector
starts hidden and overlays the deck without resizing its items, the chat textbox stays on one line, and the funding note remains at
the bottom without a divider.

Device discovery progress is available with `docker compose logs -f biobot`: search rounds, queued and verified devices, workspace preparation, readiness with elapsed time, and failures.

### Automatic catalog updates

Normal chats, including survey protocols, reuse prepared local documentation without running online documentation discovery. Missing local documentation is prepared when needed. Online documentation refreshes run with the monthly device-profile recheck or a manual device update.

With an installation API key configured, BioBot searches the liquid-handler shortlist every 24 hours and refreshes the profiles and documentation of all verified catalog devices every 30 days. The daily search does not queue existing profiles for rechecks. Non-liquid models enter only through reviewed exact-model requests, then follow the same recurring maintenance as other catalog devices. `BIOBOT_CATALOG_ENABLED=0` disables automatic device updates as well as the initial automatic build.

The OpenAI models and prices catalog refreshes every 24 hours. There are no hourly checks or hourly retries. All schedules persist attempt times in PostgreSQL to avoid duplicate runs across server workers and restarts; a failed automatic attempt waits until its next scheduled interval (24 hours for discovery and prices, 30 days for profile rechecks). Device updates blocked by active discovery or editing are deferred for 24 hours without counting as a completed monthly update. A schedule without a configured key waits until its next scheduled wake-up. Manual administrator updates remain available. These background updates use the installation key and can consume LLM tokens and web-search fees.

Initial discovery, manual updates and catalog resets also save their attempt times in the same persistent schedule history. Discovery completion is saved separately, with the next automatic search due 24 hours after completion. Restarting preserves these dates and only resumes unfinished work or runs maintenance whose interval has elapsed. Existing installations seed missing history once from saved catalog progress. **Admin → Devices** shows the last discovery attempt, completion and profile update attempt.

### Administration
Set `BIOBOT_ADMINS` to the server owners' comma-separated email addresses, then use the shield button in the account menu to open the dedicated `/admin` workspace. Its interface is separate from protocol chat, with Users and Devices sections. The User/Admin switch returns to the regular workspace. Approved administrators also have access.

From the command line, grant access to an existing account with `./grant-admin.sh you@example.com`. No restart is needed. The script uses the configured Docker database and records the change in the administrator audit log.

- **Users tab:** review access requests and edit names, email, job role, country and administrator access. Password resets require a new password, revoke existing sessions and clear the password-encrypted API key; chats and protocols remain saved. Server owner addresses cannot be reassigned through this view.
- **Survey tab:** search results by user, expand their saved survey answers, and review the first recorded survey submission, successful **Generate code** completion, protocol download and protocol save. A survey submission is recorded only after the final page passes validation; saving an earlier page does not count. Downloads count when BioBot serves an authenticated file, including saved protocols, rather than when a link is displayed. Repeated actions preserve the first timestamp. Times are displayed in the browser's time zone. Existing generation/save times are recovered from the earliest retained records; historical survey submissions and downloads that were never tracked remain **Not recorded**.
  Everyone uses the same task-based questionnaire at `/survey` after signing in. The header shows a **Survey** link until the final valid submission; incomplete answers keep the link visible. BioBot assigns a different exercise with specific wells and liquid volumes to each new attempt. New survey assignments use only **Opentrons OT-2, Opentrons Flex, Echo 525, Echo 650T Plus, Echo 655 Plus, or Tecan Fluent 780**, and only when the exact model is ready with a usable documentation index. This shortlist applies only to surveys. Echo exercises request nanolitre acoustic transfers and Cherry Pick CSV picklists using documented compatible plates and fluid calibration, without tips, reservoirs or pipette mixing. Fluent exercises request GWL transfer worklists without mixing; Opentrons exercises include pipetting and mixing. Participants review their protocol in BioBot and click **Generate code**, then return to the survey. External software and physical runs are not requested, and external-testing questions are omitted. Unfinished existing tasks receive these instructions without changing the assigned device, wells, volumes or assignment time. Completed task history is retained. The device name is saved with the task. The task persists across refreshes and visits and is stored with its assignment time, answers and submission time in the admin results. Only scripts generated by that account after assignment can be linked; administrators can inspect an encrypted snapshot of the linked script and protocol. A completed attempt can be reviewed or followed by **Start a new task**, which preserves the earlier task, answers and script in the results. Unsuccessful attempts can also be reported. Historical responses from the previous general questionnaire are retained in storage. A linked run is evidence of activity under the account, not proof of independent work or protocol correctness.
- **Devices tab:** search a flat list of the local inventory and edit features, constraints (with scope, units, increments, bounds and optional validation formulas), instruction language/format, extension, programming interface and physical workspace geometry. The list refreshes every three seconds while the Devices tab is visible, preserving search and unsaved edits. For example, an increment of `2.5` with unit `nL` remains explicit rather than being silently treated as microlitres.
- **Deck editing in Devices:** search the device list to find a saved device; its capabilities and physical deck appear together. Edit device and Edit deck are independent pressed/unpressed toggles; hiding either editor preserves its unsaved draft. Inspect its physical map, edit position IDs, coordinates, dimensions, hardware labels and fixed components, or add/remove positions. Spatial components can be dragged. Saved ordinal layouts can be converted to explicitly relative coordinate geometry. Save updates the shared default while preserving private copies and instruction profiles; discard restores the saved draft. Existing track positions remain visible even when no carriers are loaded.
- **Update (Devices tab):** checks existing instruments against primary online sources, refreshes profiles without changing saved deck geometry, and searches for additional programmable models. Administrator-edited profiles retain their corrections while new source references are appended. Existing ready devices stay usable when an online check fails, with errors reported for retry. Each update searches only the automatic platform shortlist, without an additional-device quota. Update uses the configured or signed-in user API key and shows progress.
- **RESET DB (Devices tab):** confirms removal of all devices, aliases, learned profiles, hardware catalogs, cached series and default shared decks, then starts discovery again from scratch. Users, chats, saved protocols and personal decks are preserved; protocols using a shared default retain a private layout snapshot. During active discovery or editing, the list clears immediately and the reset waits for the current work to drain before flushing storage. The reset request survives restarts. Active protocol preparation blocks an immediate reset to protect saved work. The fresh discovery has live progress and the reset is recorded in the administrator audit log. An explicit reset starts discovery even when automatic startup discovery is disabled.
- **Reset from sources:** queues fresh verification, instruction discovery and default workspace generation for that device. It replaces administrator corrections after discovery succeeds, retains personal layout copies and saved protocols, and keeps the previous default geometry until the replacement is ready. Active builders cannot be edited or reset concurrently. Administrators can refresh the device list to follow progress.
- **Runtime corrections:** saved profile changes inform future protocol generation and export. Explicit simulator formulas are carried into structured protocol validation; descriptive constraints without formulas inform generation. Administrator mutations require a session token and are recorded in `admin_audit` without passwords or API keys.

### Model settings

In **Administration → Models**, select a model for each task from the latest
stable generation available to the installation's key, keeping the latest release
in each relevant tier and specialization. The catalog uses
official model documentation to display a short description for each model (fetched
independently from the public model index, even if the price lookup fails). The
bundled dated model-description reference cache supplies descriptions before the
first successful refresh or when the provider is unreachable. It never affects
model selection, recommendations or pricing. BioBot uses the official sources
to distinguish general-purpose models from task specializations. General-purpose models are considered for every compatible task;
specialized models are offered only for matching BioBot work such as code
generation, classification or documentation research. Recommendations use each
task's minimum capability level and prefer the least powerful model that meets it,
then task specialization and lower published token prices. Main requires high
capability for constrained code generation and cross-validation; Documentation
requires balanced capability for finding and reading official sources and extracting
constraints; Light requires fast capability for classification and quick checks.
Known general-purpose aliases remain selectable while catalog metadata is incomplete;
the Recommended badge prefers documented task suitability and sufficient capability.
If metadata is incomplete, provisional advice uses available capability information
or relative token prices as a rough tier proxy; hover over Recommended to see the basis.
The Recommended model is also the runtime default when no explicit model has
been configured, including when the recommendation is provisional. Explicit
selections take precedence; click the recommended model to pin it if desired.
If no eligible catalog model exists, the built-in fallback is used.
Missing information is fetched during catalog refresh.
The catalog rules use shared model metadata, release dates and capability labels,
rather than fixed recommendations for particular model versions. Existing selections are preserved even when
older than the latest releases. Automatic updates are off by default and can be
enabled separately for explicitly configured Main, Light and Documentation models:

- **Off:** keep the selected model.
- **Same price or cheaper:** choose a newer model in the same class only when
  input, output and published cached-input rates do not increase. Equal prices
  are eligible. Missing prices keep the current model.
- **Regardless of price:** choose the newest eligible model in the same class.

Updates run after the daily catalog refresh or **Refresh models and prices**.
Only models available to the installation's API key and documented as stable are
eligible. Main and Documentation require web-search support. Named model classes
stay separate; renamed equivalents need official documentation establishing the
same class. Automatic changes are recorded in the administrator audit log. A
failed catalog lookup leaves selections unchanged. The price comparison uses
Standard token rates, rather than estimating total workload or tool costs.

### Device workspaces

An empty deck is completed during protocol preparation. For demos or requests to choose the setup, BioBot selects documented compatible labware and states its defaults. If an indispensable physical setup fact cannot be inferred or defaulted, the chat asks a concise setup question. Missing labware is not presented as a failed protocol file, and a requested experiment cannot be accepted as an empty program with its steps stored only in parameters or comments. Physical constraints still apply.
- **Programmable instruments.** Select an integrated exact model. Liquid handlers require documented programmable source-to-destination transfers and volumes. Other instrument types require an administrator-reviewed integration request with official evidence for the exact model's programming interface, generatable code or method format, and code verification procedure. A programmable claim alone is insufficient.
- **Local data first.** Existing database layouts reopen without regeneration. New layouts use the selected device's local reference documents first, then search online when those references do not establish its geometry.
- **Documented geometry.** New workspaces use one coordinate-based representation for any physical context discovered from references, with proportional positions, sizes and shapes; no fixed list of contexts or device templates is used. Previously saved layout formats remain readable. Sources and uncertainties appear below the view. Missing geometry stays explicitly unavailable instead of showing invented hardware.
- **General operations.** Structured protocols can describe instrument operations and their settings without requiring liquid transfers, wells or pipettes. Documented numeric operation constraints are checked locally; scientific behavior still requires device-specific validation.

### Interactive Deck Visualizer
- **Shared photographic materials.** Plates, tip racks, tube racks, reservoirs, waste containers and documented hardware shapes use photographic material samples across existing and future devices. Catalog geometry defines physical shapes and well layouts; protocol state controls tip presence and liquid overlays. Generic materials do not imply an exact manufacturer photograph. Missing geometry remains unspecified. Asset provenance and the generation prompt are in `biobot/static/assets/labware/item-materials.md`.
- **Split-screen deck layout** alongside the chat, showing the robot's worktable with all labware, pipettes, and modules.
- **Platform-adaptive rendering.** The protocol determines whether the deck is shown as a grid, carriers on tracks, or source/destination plate maps.
- **Reusable deck library.** A device's physical layout is generated once and stored in PostgreSQL. Protocol contents and steps are cached privately per user and file, so reopening a deck makes no model calls.
- **Copies and community alternatives.** Choose a saved layout in the deck panel, use **Edit a copy** to change its geometry or default hardware, then **Save copy**. Copies are private until their owner clicks **Publish**; other users can then select them for the same device. Choosing a layout preserves the current protocol's actual labware and steps.
- **Click, double-click, and drag-and-drop** to move labware, swap slots, change instruments, and edit parameters. The code updates in real time.
- **Automatic coherence.** Changing a pipette auto-updates the tiprack; changing labware validates well references; volume edits are checked against pipette ranges.

### User Feedback Loop
- **Thumbs up (👍)** on a code block saves it as a verified working protocol into the documentation folder for the corresponding platform. Future generations retrieve these as examples via RAG.
- **Thumbs down (👎)** opens a remark field where you describe what went wrong. The failed code + your notes are saved as negative examples, teaching the system what to avoid.
- The RAG index rebuilds automatically after each feedback action, the system improves with every use.

### Authentication & Security
- **Conversation Trash.** The sidebar trash icon moves a conversation immediately without deleting its messages. Open **Trash** in the sidebar and use **Restore** to return it to the active conversation list.
- User registration with hashed passwords.
- API key encryption at rest using Fernet symmetric encryption.
- Chat message encryption using a server-side key.

---

## How Code Generation Works

When a user asks BioBot for a protocol, the request goes through a multi-stage pipeline that classifies the intent, gathers missing information, retrieves relevant documentation, generates code, and validates it, all before the user sees a single line of output.

**Classification.** The user's message is first sent to a lightweight LLM (GPT-4o-mini) that classifies it as one of three categories: *code* (the user wants a protocol script), *general* (a question about lab automation that doesn't require code), or *out* (unrelated to lab automation). General and out-of-scope messages are handled by a standard streaming chat response. Code requests enter the RAG pipeline.

**Sufficiency check.** The shared dispatcher checks completeness before choosing chat or generation. Missing protocol details are collected together in one questionnaire, with justified defaults for routine choices. The stepper supports suggested answers, custom quantities with units, and “Don't know.” Numeric constraints are checked as the user advances; submitted answers are reviewed for consistency before generation.

**Consolidation.** Multi-turn conversations are common, the user might say "serial dilution" in the first message, then "use my specified pipette" in a follow-up, then answer the structured questions in a third. Before retrieval, a consolidation step merges the entire conversation into one self-contained protocol description, as if the user had provided everything upfront. This ensures the RAG retrieval and code generation see the complete picture regardless of how the conversation unfolded.

**Retrieval.** The consolidated request is embedded using OpenAI's text-embedding model and searched against a FAISS vector index built from the platform's documentation (API references, labware guides, example protocols, and user-verified working code from the feedback system). The top-K most relevant documentation chunks are retrieved and injected into the generation prompt as context.

**Generation.** The LLM receives the consolidated request, the retrieved documentation chunks, and a system prompt tailored to the detected platform. It generates a complete protocol script.

**Simulation and validation.** The generated code goes through a validation step to catch errors before reaching the user. When a platform-specific simulation tool is available, BioBot runs the code against it, validating labware definitions, instrument constraints, and deck configuration without touching any hardware. When no simulator is available, BioBot falls back to an LLM-based validation: the generated script is compared against reference protocols, official documentation, and verified working code retrieved from the RAG index. The LLM checks for API misuse, invalid function calls, incompatible hardware combinations, and logical errors (such as aspirating more volume than a well contains or referencing a labware position that doesn't exist). If either validation method reports errors, the error details are fed back to the LLM along with the original code and request, and the generation step repeats. This correction loop runs up to 3 times, producing progressively cleaner output with each iteration.

**Reverse check.** Once the simulation passes, one final LLM call compares the generated code against the user's original request to verify semantic correctness. A protocol that runs without errors but performs the wrong experiment is caught here. If the reverse check suggests corrections, they are applied and re-simulated.

**Streaming.** The final validated code is streamed to the browser token-by-token. Throughout the pipeline, status messages ("Analyzing your request...", "Searching documentation...", "Attempt 2.. correcting errors...") are streamed to the frontend so the user sees progress in real time rather than a silent wait.

---

## Getting Started

### Prerequisites

- Docker with Docker Compose v2.24.0 or newer
- An OpenAI API key for AI features (enter it in the app)

### 1. Clone the repository

```bash
git clone https://github.com/brsynth/BioBot.git
cd BioBot
```

### 2. Build and start

No `.env` file is needed:

```bash
docker compose up --build -d
```

### 3. Access the app

Open http://localhost:5000 and register an account. Enter your OpenAI API key
at registration or add it later in Settings. You can start the app and create
an account without a key; AI features require one.

Database settings have local defaults. BioBot generates a random secret on first
startup and saves it in the `app_data` Docker volume so sessions and encrypted
chats remain usable after restarts. Keep this volume alongside `db_data`.

### 4. Check logs or stop

```bash
docker compose logs -f biobot
```

```bash
docker compose down
```

### Optional configuration

Compose still reads a `.env` file if present. For a shared deployment, override
the database password and set a stable `FLASK_SECRET_KEY`. The default web port
is bound to localhost; change the port binding if remote access is needed.

```dotenv
DB_HOST=postgres
DB_PORT=5432
DB_NAME=biobotdb
DB_USER=biobotuser
DB_PASSWORD=your_db_password
FLASK_SECRET_KEY=your_random_secret_key

# Optional default API key for new accounts
API_KEY=your_openai_api_key

# Optional password-reset email: Resend or SMTP
RESEND_API_KEY=re_your_resend_key
# SMTP_HOST=smtp.gmail.com
# SMTP_PORT=587
# SMTP_USER=your_email@gmail.com
# SMTP_PASSWORD=your_app_password
```

---

## Project Structure

```
BioBot/
├── biobot/
│   ├── app.py                  # Flask routes
│   ├── engine.py               # Chat and RAG dispatch
│   ├── main_rag.py             # Retrieval, protocol design, export, validation
│   ├── protocol_lang.py        # BioBot protocol language: expansion and checks
│   ├── handlers.py             # On-demand platform discovery
│   ├── doc_fetcher.py          # On-demand documentation download
│   ├── doc_loader.py           # Documentation parsing
│   ├── config.py               # Database and secrets
│   ├── crypt.py                # Encryption
│   ├── deck_visualizer.py      # Generic deck extraction and edits
│   ├── deck_library.py         # Persistent device layouts, copies, and private protocol cache
│   ├── feasibility_check.py    # Protocol feasibility review
│   ├── email_service.py        # Password-reset email
│   ├── templates/              # Chat and authentication pages
│   ├── static/                 # UI and universal deck renderer
│   └── data/                   # Generated at runtime; ignored by Git
├── tests/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
└── .env.example                # Optional configuration
```

---

## Usage

1. **Register** a new account or log in.
2. **Start a chat** and describe your protocol in plain English. Use **Edit** under a previous prompt, then **Save & regenerate**, to correct it. Saving replaces all replies and messages after that prompt; **Cancel** keeps the conversation unchanged.
3. If BioBot needs more details, it presents **structured questions** select your options and click "Generate Protocol."
4. BioBot writes the protocol in its own vendor-agnostic language ([PROTOCOL_LANGUAGE.md](PROTOCOL_LANGUAGE.md)) and checks it in the simulator.
5. The deck opens with the labware, liquids and ordered operations. Play through the steps, inspect wells, drag labware, change instruments, and edit parameters; changes update the protocol.
6. Click **Export code** to generate the device-specific code from the current protocol.
7. Test the code on your robot. Click **👍** if it works, **👎** if it doesn't (with a note about what went wrong). Your feedback improves future generations.

---

## Documentation for RAG

BioBot starts with no bundled platform documentation or fixed device registry. The initial catalog build discovers models and instruction profiles online; a user can request any model while it runs. Model-specific documentation is downloaded and indexed when needed, and local resources are reused. If no device is specified, BioBot asks for one.

All learned platform information is runtime data, excluded from Git:

```
biobot/data/
├── handlers.json               # Discovered platform settings
└── docs/
    └── <platform_id>/
        ├── reference.txt        # Downloaded documents (.rst, .txt, .pdf)
        ├── rag_store_<platform_id>.pkl
        ├── codes/               # Verified protocols, stored as text
        └── failed_codes/        # Failed protocols and user remarks
```

In Docker, `/app/data` is stored in the persistent `app_data` volume. Subsequent
runs reuse downloaded documentation and cached indexes. Feedback invalidates the
corresponding index so it rebuilds with the new examples. You can also add your
own documentation to the discovered platform's folder.

Robot SDKs and simulators are not installed by default. Discovered platforms use
LLM review; an administrator can install a simulator and configure `simulate_cmd`
and `validation_strategy` in the runtime registry when needed. Resetting with
`docker compose down -v` also removes downloaded documentation and the registry.

---

Administrators can set the **default daily quota** in **Admin → Users** for new users and users without a custom quota. Check **Apply to all existing users, including manually set quotas** to replace every custom quota with the default. Changes apply immediately to subsequent requests and preserve recorded usage and today’s extra recharges. Administrators can change the shared API key’s **daily allowance per user** in **Admin → Users → Edit user** (default **$0.50 USD**, **0** disables the protocol allowance, **Unlimited** removes the cap). **Recharge quota** adds a chosen amount for today only, expiring at **00:00 UTC**, without changing the daily limit or erasing usage history. The daily allowance also resets at **00:00 UTC**. Personal API keys use a separate **Personal API daily quota** in **Settings → Edit**, available when a personal key is entered. Users can choose an amount, **0** to pause personal-key requests, or **Unlimited** (the initial setting). Personal spending and shared spending are tracked separately; administrator defaults and recharges apply only to shared usage. Shared device setup is excluded from both quotas. Device identification, family discovery, workspace creation, hardware catalogs, documentation downloads and document indexing never consume a user’s daily allowance, even when that allowance is exhausted. Protocol design, edits and code generation reserve allowance before API calls; completed calls are charged using reported tokens and web-search fees. Search content costs are estimated before completion, so an in-flight call may exceed the remaining allowance. Interrupted calls conservatively keep their reservation for the day. Models need published prices in the admin catalog when a finite allowance applies.

Protocol clarification keeps the original request and all user answers across later steps. Regenerating or editing a prompt starts a fresh continuation: later questionnaires, answers and responses are discarded, and generation uses the selected prompt again. After a completed questionnaire, BioBot asks at most one targeted follow-up for a concrete contradiction or an indispensable user-only fact. Supplied or delegated choices are not requested again as missing information. If an issue remains unresolved, the chat explains the blocker instead of starting another questionnaire; documented defaults are used where possible. A **Don’t know** answer about hardware permits a documented compatible default, including an alternative source-container arrangement when an example layout cannot be verified. BioBot remaps sources and states the adopted setup while preserving the device, liquids, starting quantities, transfers, destinations and mixing. When several verified choices are suitable, it selects one without another preference question. One bounded recovery attempt searches for such an alternative before reporting a documentation blocker.

The account header shows the remaining quota for the active shared or personal key, including reservations for running requests and shared-key recharges. It refreshes automatically, after chat and export activity, and when returning to the tab. Accounts with no cap show **Quota: Unlimited** or **Personal quota: Unlimited**. Hover over the amount to see the quota type and usage. The quota resets at **00:00 UTC**.

Admin → Devices → **Sanitize** keeps verified programmable biology instruments in the shared catalog, including user-requested entries that meet the exact-model evidence requirements. Confirmed unsupported devices, incomplete unrequested entries, and incomplete automatic entries outside the platform shortlist are deleted from the database together with aliases, shared default decks, hardware catalogs, identity records and cached instruction profiles. Ready liquid handlers outside the shortlist and verified non-liquid instruments are retained. Devices with pending integration requests are protected, including aliases, shared decks and cached profiles; declined requests do not grant protection. Sanitize logs its start, inspected/removal/preservation counts, protected integrations, each removed device, completion, deferral and unexpected failures in the server logs. Private layout snapshots preserve protocols that referenced a removed default. Startup applies the incomplete-automatic-entry cleanup within the same database transaction; downloaded documentation can be reused by a later explicit request. Saved user protocols, chats and personal decks are preserved. Sanitization requires administrator access and waits for active device preparation to finish.

When a model is not yet verified, **Request integration** lets a signed-in user submit the exact model, explain the requested programming workflow, and provide an optional official documentation link. **My integration requests** shows status and review notes. Administrators review submissions in **Admin → Devices → Device integration requests**, then decline with a reason or choose **Recheck and integrate**. Rechecks verify official exact-model evidence for programmability, the interface and code format BioBot can generate, and the method for checking generated code. A successful integration gets a device profile, workspace, and usable documentation index, then receives the regular profile and documentation refresh. Requests persist independently of catalog resets and sanitization; submitting a request does not automatically add the device.
