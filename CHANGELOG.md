# CHANGELOG

<!-- version list -->

## v1.8.0-rc.17 (2026-12-17)

### Features

- Support reviewed non-liquid device integrations
  ([`f4510f5`](https://github.com/brsynth/BioBot/commit/f4510f5a4d436efba62f2303ee69906eca8e1fc0))


## v1.8.0-rc.16 (2026-12-07)

### Bug Fixes

- Preserve protocol and documentation context during device export
  ([`8964288`](https://github.com/brsynth/BioBot/commit/89642884a54c7dd5f213881fa412e4acb3f9b497))


## v1.8.0-rc.15 (2026-12-07)

### Bug Fixes

- Quiet completed discovery checks on page refresh
  ([`2f40939`](https://github.com/brsynth/BioBot/commit/2f40939994f375eddc07ce55ca8bae9244fd5987))

### Features

- Configure default user quota with optional bulk application
  ([`888c6ba`](https://github.com/brsynth/BioBot/commit/888c6bad2ff499042cd0b66ba7ed7947fcd1d543))


## v1.8.0-rc.14 (2026-12-07)

### Bug Fixes

- Keep questionnaire replies separate from generation output
  ([`298e116`](https://github.com/brsynth/BioBot/commit/298e116efa35590a135b38a34881bc32fd5bf569))

- Log catalog sanitization and preserve permitted integrations
  ([`cc71077`](https://github.com/brsynth/BioBot/commit/cc71077cff067c4c14a77ec41ea53d7882e2f871))


## v1.8.0-rc.13 (2026-12-07)

### Bug Fixes

- Stop discovery after the first round without additions
  ([`2855671`](https://github.com/brsynth/BioBot/commit/2855671e30415618757b6c57342985b359382d9d))


## v1.8.0-rc.12 (2026-12-05)

### Features

- Restrict automatic discovery to selected liquid handling platforms
  ([`c1b7cbe`](https://github.com/brsynth/BioBot/commit/c1b7cbe94649ef22433a1db536332276b4d3b05f))


## v1.8.0-rc.11 (2026-12-05)

### Bug Fixes

- Show discovery progress only in admin Devices tab
  ([`ff819a1`](https://github.com/brsynth/BioBot/commit/ff819a1f740778d95b1882f3b60608de18db18d5))


## v1.8.0-rc.10 (2026-12-05)

### Bug Fixes

- Treat unavailable documentation as an expected outcome
  ([`53347c6`](https://github.com/brsynth/BioBot/commit/53347c6451dfdfc12fb071eccf15db7280839fcb))


## v1.8.0-rc.9 (2026-12-05)

### Bug Fixes

- Make survey task expandable by page
  ([`47faa3c`](https://github.com/brsynth/BioBot/commit/47faa3c5dee894fd1585060957737355b3e618f3))


## v1.8.0-rc.8 (2026-12-05)

### Bug Fixes

- Show integration requests contextually and anchor help panel
  ([`3fec66a`](https://github.com/brsynth/BioBot/commit/3fec66a50ecbd73d3cc7e234eb6d39e986630b99))

### Features

- Add device integration reviews and resilient discovery
  ([`60b6da3`](https://github.com/brsynth/BioBot/commit/60b6da36d125db7563b36c30ac6b46411cdd070b))


## v1.8.0-rc.7 (2026-12-05)

### Bug Fixes

- Preserve prepared devices during scope verification
  ([`8f34685`](https://github.com/brsynth/BioBot/commit/8f3468596da2d69168afe5c1ee34a51fd2b3c4d8))


## v1.8.0-rc.6 (2026-12-05)

### Bug Fixes

- Restrict device scope and sanitize catalog database
  ([`70d855f`](https://github.com/brsynth/BioBot/commit/70d855f887bf8030fa129c86e2052541a0c0140a))

### Features

- Scope survey tasks to shortlisted devices and compare manual coding time
  ([`6f53e7d`](https://github.com/brsynth/BioBot/commit/6f53e7d40dc4d4080a766c9a0f03ffcabbc69f4d))


## v1.8.0-rc.5 (2026-12-04)

### Bug Fixes

- Persist device discovery and update history across restarts
  ([`6789240`](https://github.com/brsynth/BioBot/commit/6789240a051d666310f1443484dabbab7f194d5e))

- Reuse cached documentation during protocol chats
  ([`7bd8a89`](https://github.com/brsynth/BioBot/commit/7bd8a893a11ed2662d4bb357fe1fdb8d939ba704))


## v1.8.0-rc.4 (2026-12-04)

### Bug Fixes

- Clarify missing protocol setup and resolve labware positions
  ([`95642ea`](https://github.com/brsynth/BioBot/commit/95642ea5452698f36ce5bbdf5233e9562a73805e))


## v1.8.0-rc.3 (2026-12-04)

### Bug Fixes

- Defer busy catalog updates and default documentation to Luna
  ([`32bd20a`](https://github.com/brsynth/BioBot/commit/32bd20ac6e21fb4d2ff231eaa34839eebb9be659))


## v1.8.0-rc.2 (2026-12-04)

### Features

- Schedule daily discovery and monthly device profile updates
  ([`b6f64b8`](https://github.com/brsynth/BioBot/commit/b6f64b8ea3e28f5d1792daa9bcd9adece0ce337b))


## v1.8.0-rc.1 (2026-12-03)

### Bug Fixes

- **feedback**: Clarify uploaded scripts and protect workspace actions
  ([`389689f`](https://github.com/brsynth/BioBot/commit/389689fe6ce8bcba9cd449edb8d936220f841528))

### Continuous Integration

- Versions rc sur main, versions stables sur stable
  ([`1d1316e`](https://github.com/brsynth/BioBot/commit/1d1316e6f5edf08c87297dbab8009edbbf14e642))

- **export**: Install IPython, an undeclared labop dependency
  ([`b53ab9c`](https://github.com/brsynth/BioBot/commit/b53ab9c1f125db8d238f96751787a31e9703368e))

- **export**: Run exported LabOP and PyLabRobot scripts in the real libraries
  ([`87696c6`](https://github.com/brsynth/BioBot/commit/87696c61765b9a2bfb4fce6a916e9dfc05a5eb71))

### Features

- **export**: Export protocols to LabOP, Autoprotocol, PyLabRobot and Markdown
  ([`b75ee6c`](https://github.com/brsynth/BioBot/commit/b75ee6c427033ef5a75a4b6ac2710b9d3633f8ad))

- **survey**: Accept an uploaded device script as the attempt's result
  ([`8345c4b`](https://github.com/brsynth/BioBot/commit/8345c4bccdab6591262829b3c2c7071eaf1a989a))

- **ui**: Confirm destructive actions, explain controls and keep unsent prompts
  ([`ae866d3`](https://github.com/brsynth/BioBot/commit/ae866d373874902ec2e72ba3e90052403653ad4c))


## v1.7.0 (2026-12-03)

### Features

- **header**: Keep account buttons always visible
  ([`47bc4c5`](https://github.com/brsynth/BioBot/commit/47bc4c5fe93f81010053baa073016d51b272adb8))


## v1.6.0 (2026-12-02)

### Bug Fixes

- A chat's device is never overwritten by what the page sends
  ([`5ae4131`](https://github.com/brsynth/BioBot/commit/5ae4131f213079c1a17613683b2ee44d3b9079d5))

- A request to regenerate the protocol asks no questions
  ([`759c0b7`](https://github.com/brsynth/BioBot/commit/759c0b7944a86e3930d573600217827e5b473460))

- A series name typed alone asks for its coding-rule groups instead of failing
  ([`d459d86`](https://github.com/brsynth/BioBot/commit/d459d86f155c26b1e678c8551968c547d0d17ceb))

- A site's stored pages replace a crawl only if it was crawled from that address
  ([`7a18896`](https://github.com/brsynth/BioBot/commit/7a188960800392d8aca3de9015c26f9af4f32036))

- Accept descriptive workspace labels during device discovery
  ([`9d709c3`](https://github.com/brsynth/BioBot/commit/9d709c3a23fe73eb457ec828eaedfab958ac20d4))

- Activate maintenance in open workspaces during catalog resets
  ([`6afd8c9`](https://github.com/brsynth/BioBot/commit/6afd8c90e5ee5ba5c6d3a65f2dc0d854e8aa883e))

- Admin icon styled like the other account-menu icons
  ([`f2e59cb`](https://github.com/brsynth/BioBot/commit/f2e59cbc11354bf609f817719a834430ac037e12))

- Allow moving and removing labware in fixed configurable slots
  ([`656861e`](https://github.com/brsynth/BioBot/commit/656861ede517146d084296081f668a9b82da72e7))

- Allow plate dragging from well grids and show consistent grab cursors
  ([`954813c`](https://github.com/brsynth/BioBot/commit/954813cc550b77fa30064bbedff972ed239ab705))

- Allow saving protocols before generating device code
  ([`cb71171`](https://github.com/brsynth/BioBot/commit/cb711714439b6d367ae7d5ba1a2be45420d880b8))

- An export that returns the BioBot protocol is rejected and repaired
  ([`8ea0d8e`](https://github.com/brsynth/BioBot/commit/8ea0d8ea6bacc4204daead909e4dc9f5bdff97bd))

- Browsers revalidate static files so edited scripts are not served from cache
  ([`2247239`](https://github.com/brsynth/BioBot/commit/2247239e275fafec2f46af8b7b375dc2761f12c2))

- Chat messages come back with their chat; working close cross in the top-right corner
  ([`4322473`](https://github.com/brsynth/BioBot/commit/4322473a0032d8f739d4e91d2759fa2b7e0862f9))

- Deck sizing keeps room for the playback bar
  ([`caa866e`](https://github.com/brsynth/BioBot/commit/caa866e65b1cd6a80aa86c44dc680d5ef4564408))

- Detect Python scripts that start with a docstring
  ([`11a07a3`](https://github.com/brsynth/BioBot/commit/11a07a35043cf4495e155a74abd7f915435b2e6c))

- Device lookup for the deck accepts an unambiguous near name
  ([`e019eb7`](https://github.com/brsynth/BioBot/commit/e019eb7924c529845a14f7e01e58ea3f90144c7b))

- Documentation crawler skips CAD, media, archives and binaries
  ([`dd68d43`](https://github.com/brsynth/BioBot/commit/dd68d43f50353624e76f5879d210eb91470bcc56))

- Documentation crawler skips past commit snapshots and repository chrome
  ([`c32fb07`](https://github.com/brsynth/BioBot/commit/c32fb079d523b5ef011d109333a112070185ecc4))

- Download/copy/save shown greyed from the start
  ([`482ac93`](https://github.com/brsynth/BioBot/commit/482ac9318a969a8b871a61b85cfdbee050cc5413))

- Drag preview only where the browser supports it
  ([`73d591f`](https://github.com/brsynth/BioBot/commit/73d591f535f97aadeeaf7844a32361bad44b9538))

- Dragged plates show an unclipped preview
  ([`bebb79e`](https://github.com/brsynth/BioBot/commit/bebb79e6eb99d9792f45bbbe14e8f7285bab97f9))

- Empty fixed positions (e.g. built-in plate stages) accept labware on every device
  ([`6e15361`](https://github.com/brsynth/BioBot/commit/6e15361fbf803781dd9ecba17add97db5d63183d))

- Enforce discovery scope and drain builders before catalog resets
  ([`6b2e223`](https://github.com/brsynth/BioBot/commit/6b2e2236ebd5516ad9585454050566ebcd2afede))

- Export reports the end of the validation error and references built-in hardware as documented
  ([`5fb1de5`](https://github.com/brsynth/BioBot/commit/5fb1de5263dbedd8e80f1fdc203a2a64fdbf9a33))

- Export searches the device documentation with a query built from the protocol
  ([`73e9462`](https://github.com/brsynth/BioBot/commit/73e94628cfa1c3303fa01316793dc89c1d5f6555))

- Export writes the device's own documented file format, never the BioBot JSON
  ([`c6be815`](https://github.com/brsynth/BioBot/commit/c6be81503456fc14085eb99b671f14d683bb008d))

- Floating chat card stays inside the pane when the deck is short
  ([`7aa1233`](https://github.com/brsynth/BioBot/commit/7aa1233ddc53e06f23263e1acea844c895dc98a5))

- Generate code keeps its shape while generating
  ([`5923fec`](https://github.com/brsynth/BioBot/commit/5923fecaa3cb621f7234a4babe8dbd9e40a01f84))

- Generated code survives chat switches and restarts; messages belong to their chat and can be
  closed
  ([`e8bf4ad`](https://github.com/brsynth/BioBot/commit/e8bf4adb9353c154b966b799d41687869d8be584))

- Keep the send arrow on the right
  ([`2490f9d`](https://github.com/brsynth/BioBot/commit/2490f9d153beba989cfc52c6f21212f9599e0870))

- Missing json import in export hashing; readable message for server errors
  ([`0440e30`](https://github.com/brsynth/BioBot/commit/0440e30db0e67e0734c9af562a0fbb109d3e316c))

- Open device decks before chat and preserve layouts on navigation
  ([`993bf6b`](https://github.com/brsynth/BioBot/commit/993bf6b68156c3faf32fdd1c90f1173b034ce203))

- Opening a picked device's deck never re-identifies it
  ([`f56e0dd`](https://github.com/brsynth/BioBot/commit/f56e0ddcbdbea846deef4c2d5ae4466c8abb7955))

- Persist deck edits and cache hardware catalogs
  ([`d18a32f`](https://github.com/brsynth/BioBot/commit/d18a32f3cc02a6297ee77138bb97893969bfb673))

- Plate rows sized by the grid's proportions so wells never overlap
  ([`a5f4d24`](https://github.com/brsynth/BioBot/commit/a5f4d24feda55fce597b6ba6723943e109efb1bd))

- Plate well matrix fills its card
  ([`bc19604`](https://github.com/brsynth/BioBot/commit/bc19604f30a4ea341fc5175c03b749798b915078))

- Plate wells spaced apart, row and column labels aligned with them
  ([`de7e54b`](https://github.com/brsynth/BioBot/commit/de7e54b3269f89af9fdb73c22c573c2c7f722351))

- Plate-style decks show the wells of BioBot-language protocols
  ([`50b8cac`](https://github.com/brsynth/BioBot/commit/50b8caca50afc7d43d2fa46b5023ed5d7acf1e3b))

- Protocol design is checked against the deck's real positions
  ([`3e7e194`](https://github.com/brsynth/BioBot/commit/3e7e194c4515867921e8dca9b2752ba00ea63fef))

- Protocol positions matched to the deck's real positions when unambiguous
  ([`46cc9cd`](https://github.com/brsynth/BioBot/commit/46cc9cd93bd2967ad99ca901f1db495ef6f405b3))

- Read-back warning tolerates volume rounding and says how the transfers differ
  ([`103e45f`](https://github.com/brsynth/BioBot/commit/103e45f20b6f9e959b66885993f92b2a3b59a7a8))

- Refine deck editing and questionnaire progress
  ([`eed3359`](https://github.com/brsynth/BioBot/commit/eed33596bc101c554d791ced59cab1ef08caa922))

- Refresh admin requests with setTimeout
  ([`d3748f9`](https://github.com/brsynth/BioBot/commit/d3748f9e4ee1eec17d2803069fe52d7574be1b37))

- Render declared labware with unresolved hardware identifiers
  ([`430fee8`](https://github.com/brsynth/BioBot/commit/430fee82f1bc6603abe4423f5d65a509a477f208))

- Repair invalid generated device layouts
  ([`73977fe`](https://github.com/brsynth/BioBot/commit/73977fef891af1e0ff610ca80cf15938e0c1a4d6))

- Repair protocol workflows and portal documentation
  ([`562d47f`](https://github.com/brsynth/BioBot/commit/562d47fa0a5736571552a435ff4806d22b25ff7a))

- Reset device catalogs and log discovery progress
  ([`85ff6ba`](https://github.com/brsynth/BioBot/commit/85ff6ba22b8e65a22a62a7bb7dc8ef13bfc50f67))

- Retry protocol preparation timeouts within the same chat task
  ([`32564b8`](https://github.com/brsynth/BioBot/commit/32564b8d30fca0e4a8d1776161f2a257645d2666))

- Retry transient embedding errors and preserve completed passages
  ([`bbb659e`](https://github.com/brsynth/BioBot/commit/bbb659eb3b2569facea5f32d523c9eed1253fb2c))

- Reuse compatible device documentation and constrain repository crawls
  ([`d22abce`](https://github.com/brsynth/BioBot/commit/d22abce7c14e2d445e67ba52c0ad6a61d980f738))

- Route deck edits directly and persist private workspaces across refresh
  ([`1ebfb13`](https://github.com/brsynth/BioBot/commit/1ebfb13c04205ec7ac8bdca757ba70b999e778e4))

- Send arrow looks disabled; code icons greyed while a device opens or without a protocol
  ([`e65bef9`](https://github.com/brsynth/BioBot/commit/e65bef92cfb44caa93cbfd5ade737a0b6a5a42ee))

- Stop chat responses promptly and discard late results
  ([`4bd21a3`](https://github.com/brsynth/BioBot/commit/4bd21a304781a8a2e9ae2a22a091f5658565d975))

- The deck uses the chat's validated device before any name in the protocol
  ([`95ca5b0`](https://github.com/brsynth/BioBot/commit/95ca5b01392e279b58ac12fe943116302a1c7fce))

- Trash dates go under the name instead of squeezing it out
  ([`fff2eb6`](https://github.com/brsynth/BioBot/commit/fff2eb6ea71719be65e005c9c4b93caf2f47d457))

- Validation names the file by its content when the device's extension is unknown
  ([`b982316`](https://github.com/brsynth/BioBot/commit/b9823164d7071bf5ce08c91612e9f585a3216740))

### Build System

- Add PyMuPDF so downloaded PDF manuals are indexed
  ([`03f9770`](https://github.com/brsynth/BioBot/commit/03f9770b93eae02cceb500c49ae5583bf6ddbc98))

### Chores

- Ignore macOS metadata files
  ([`5bd563d`](https://github.com/brsynth/BioBot/commit/5bd563d4bce43e7381a6de76f7a427fabe405d95))

### Code Style

- Device area fits its plates
  ([`b0700b1`](https://github.com/brsynth/BioBot/commit/b0700b11123ebc19e60d8f64627cdab99c450210))

- Facing plate cards keep their width inside the fitted device area
  ([`db938ab`](https://github.com/brsynth/BioBot/commit/db938abd92d72b541e9deef42170c03f51f39fcb))

- Undo/redo at the deck's top right
  ([`c8c6f0e`](https://github.com/brsynth/BioBot/commit/c8c6f0e627547278a010e508eb722ad4e977eb4a))

### Documentation

- Update the simulator-centred workflow figure
  ([`15ca451`](https://github.com/brsynth/BioBot/commit/15ca4518ae1c4d4a187f3529d020db0787fda0fe))

### Features

- /survey page — paged questions from survey.json, answers saved per user
  ([`3be5498`](https://github.com/brsynth/BioBot/commit/3be54982b508e0f6465e1ed3c299aef53549806c))

- Accept device series that share protocol code; picked devices open the deck at once
  ([`b6406cb`](https://github.com/brsynth/BioBot/commit/b6406cbd75d1d638d5be15273049c67bed5492bb))

- Add captioned BioBot demo with CC0 soundtrack
  ([`f45621f`](https://github.com/brsynth/BioBot/commit/f45621f67fef4fda29be4a3669de5da7a064ad1f))

- Add device-first workbench and persistent protocol playback
  ([`f2920d9`](https://github.com/brsynth/BioBot/commit/f2920d9ccf04938604a238d875b35dd81b97badd))

- Add executable script to grant administrator access
  ([`c53890e`](https://github.com/brsynth/BioBot/commit/c53890e2dd0b77219758af13a744d281f6363770))

- Add per-user survey results and protocol milestones
  ([`5b84e34`](https://github.com/brsynth/BioBot/commit/5b84e34d50d72b363bd0604c0c2d0f6bfa67f679))

- Admin access is requested in Settings and approved by an admin
  ([`8acf904`](https://github.com/brsynth/BioBot/commit/8acf9049c57cb488921d685a0138f5b3a71f1936))

- Admin accounts (BIOBOT_ADMINS) with a debug switch for chat-only code generation
  ([`b6650f1`](https://github.com/brsynth/BioBot/commit/b6650f12a48070d058c047129c68a7d51bfad989))

- Admin icon in the account menu with a pending-requests count
  ([`f83e285`](https://github.com/brsynth/BioBot/commit/f83e28537147cbae5c0c2a97dc427e2ee08faa4b))

- Admin panel of its own, opened from the leftmost account-menu icon
  ([`062ca3a`](https://github.com/brsynth/BioBot/commit/062ca3a010bb7a49d12d1daf72d44b3b2bc0d904))

- Admin.py reset EMAIL [--generate] resets a password from the command line
  ([`63a0404`](https://github.com/brsynth/BioBot/commit/63a0404d287e2a228d62e844282fa75720630a12))

- Admins can regenerate a device's deck from its documentation
  ([`227c167`](https://github.com/brsynth/BioBot/commit/227c167d8b1b9ed91de229274ea531539cfa3e55))

- Assign survey tasks and require usable device documentation
  ([`51426c3`](https://github.com/brsynth/BioBot/commit/51426c3ebfc9d8db473e6004f536117e1dc458ab))

- BioBot header and New chat open the landing page; the chat is created when the deck opens
  ([`d545ae3`](https://github.com/brsynth/BioBot/commit/d545ae3f51683e6adb151c4e845b48043b976544))

- Cancel edits button on the deck while edits are pending
  ([`fd1df26`](https://github.com/brsynth/BioBot/commit/fd1df2623cc01d974ba74b91fb338eb99bdd0bbe))

- Change password in Settings; the API key is re-encrypted with the new password
  ([`57cf3d8`](https://github.com/brsynth/BioBot/commit/57cf3d80541c878acccfd71f6989d06465d35016))

- Chat card collapses independently in each chat, to the width of the code bar
  ([`313139c`](https://github.com/brsynth/BioBot/commit/313139c18d753dfe4ed566077714117b522a7102))

- Code generation bar under the floating chat card
  ([`ff350e8`](https://github.com/brsynth/BioBot/commit/ff350e85cee5fa04e694522ba1b7d1adc96045d9))

- Code generation progress shown below the button
  ([`3ebba51`](https://github.com/brsynth/BioBot/commit/3ebba51090336e3d8f1ac9c4a7e31f7bd09c516f))

- Collapsible parameters pane
  ([`d1ad58c`](https://github.com/brsynth/BioBot/commit/d1ad58ce107a14a8c8dc261f82b0fab395e0e072))

- Contactless playback for facing plates (droplet instead of pipette)
  ([`fc40bcc`](https://github.com/brsynth/BioBot/commit/fc40bccbd1f997d5dff9042207af5f9edfe17f85))

- Dates in the saved protocols list and the Trash
  ([`645c97d`](https://github.com/brsynth/BioBot/commit/645c97dc94a24043f25ad64bd02acbd677cac8ca))

- Device decks are drawn from their documentation, with sources
  ([`13a999d`](https://github.com/brsynth/BioBot/commit/13a999d5b00e90c72cccdc6cc3781b8e50ec34cc))

- Documentation check = fast per-resource check, then search for new resources only
  ([`2c09ba3`](https://github.com/brsynth/BioBot/commit/2c09ba3881dd87358a955dd7350e72abca63b21c))

- Download and copy icons in the saved protocol view
  ([`52ee475`](https://github.com/brsynth/BioBot/commit/52ee47552e0283155caca80bb69664088fb09e49))

- Download/copy/save always shown, disabled until code is generated
  ([`8379747`](https://github.com/brsynth/BioBot/commit/8379747fec5a1bf730d83ada63f7edd31e7ab655))

- Each chat keeps its own undo/redo history
  ([`1dc8fb7`](https://github.com/brsynth/BioBot/commit/1dc8fb7dab370ece314b6231a1cc18f333dd9f1d))

- Each request checks online for new or changed device documentation (incremental)
  ([`94a9178`](https://github.com/brsynth/BioBot/commit/94a9178da2e34c0ba33c4272187e4ab5c32e3eed))

- Empty plate positions shown as empty slots, not unspecified plates
  ([`097ad91`](https://github.com/brsynth/BioBot/commit/097ad917dc3e1c760ff3d9749ab9cc8dc6412c3d))

- Enforce documented device limits (volume step, dead volume) in the simulator
  ([`92cf3d1`](https://github.com/brsynth/BioBot/commit/92cf3d14026fd243f0a2701d14120fdf2f25ca4f))

- Exempt shared device setup from quotas and add user recharges
  ([`894cd55`](https://github.com/brsynth/BioBot/commit/894cd554f8637a9e724ca67512c616235c43eec7))

- Export from the enriched request (answers, parameters, deck), no BioBot code; admin debug keeps
  logs
  ([`d44c18d`](https://github.com/brsynth/BioBot/commit/d44c18db59e847819ccf4aa8f70efd417fc47c0e))

- Export reuses the request-driven generation loop with the checked protocol
  ([`82032e7`](https://github.com/brsynth/BioBot/commit/82032e7e5aaca6c6b66f8eae098082d7ca807ffb))

- Export translates the expanded protocol steps into device code
  ([`0327bab`](https://github.com/brsynth/BioBot/commit/0327bab856d0ae224aa43772019ccbe45e16416a))

- Expose device documentation and expand verified model choices
  ([`b15f514`](https://github.com/brsynth/BioBot/commit/b15f51441fd697e95adf6225934d3df392883b72))

- Generate code stays disabled while the code is up to date with the protocol
  ([`5879aae`](https://github.com/brsynth/BioBot/commit/5879aaeafe08c976f17df2dcb253583bd26fd473))

- Keep logs only for failed runs; edited parameters override the chat request; download icon; hide
  Share menu
  ([`f9dfda0`](https://github.com/brsynth/BioBot/commit/f9dfda0e0b1f5fd9f37b544c593bdfec2a317330))

- Landing shows previous devices as bubbles and proposes models found online for incomplete names
  ([`02905cb`](https://github.com/brsynth/BioBot/commit/02905cb72a0747b6aabb8a179fb675f9a11c7591))

- One chat step, 'Checking available resources...', for local or online documentation
  ([`83fb556`](https://github.com/brsynth/BioBot/commit/83fb556fe7d9f4f2f606e2a35cdf84fa9b30e2f0))

- Open-ended device constraints declared from the documentation
  ([`829c3b6`](https://github.com/brsynth/BioBot/commit/829c3b64394cb8e0c555017344520bf7f60ca5d7))

- Out-of-date code keeps its icons disabled and can be reverted to
  ([`252dc50`](https://github.com/brsynth/BioBot/commit/252dc505b49c8c58d303aa1f2a2aa52bfe0694bb))

- Parameters pane folds independently in each chat
  ([`cf58519`](https://github.com/brsynth/BioBot/commit/cf58519a3c5c0513e6674fe227c19473720cda6f))

- Plate-based decks drawn as they physically sit (facing or side by side)
  ([`67a0b68`](https://github.com/brsynth/BioBot/commit/67a0b68e8804be018dfaece1480a33c8c6e305df))

- Prepare liquid handlers concurrently behind a maintenance page
  ([`7413125`](https://github.com/brsynth/BioBot/commit/7413125c6eae17e9c8a217429ce2264529e40947))

- Refine chat and deck views with appearance controls
  ([`6ed4c41`](https://github.com/brsynth/BioBot/commit/6ed4c4198891511c9ccace33fe7e472087f3e3f9))

- Shared documentation store across devices, with migration of stored docs
  ([`4503406`](https://github.com/brsynth/BioBot/commit/45034067cba28d0e5bcaaeb95197f9ee04765f55))

- Show a live searchable device list in administration
  ([`6ed9b23`](https://github.com/brsynth/BioBot/commit/6ed9b23c08710c9e25281572e8957265d0943db8))

- Show user name beside the header account icon
  ([`b254585`](https://github.com/brsynth/BioBot/commit/b254585faced320da5ab02ea7bf8cb9a2c4c3b0e))

- Simulator-centred workflow with the BioBot protocol language
  ([`5535ff5`](https://github.com/brsynth/BioBot/commit/5535ff53df14b4ea65d1c027009bb994a757ce7c))

- Spinner and progress on one line below Generate code
  ([`0715818`](https://github.com/brsynth/BioBot/commit/071581875a870418c871e3f608f736c811f82444))

- Stop button for the chat's running answer
  ([`995c9c1`](https://github.com/brsynth/BioBot/commit/995c9c1b9fc8555509685f8b8c447c9fd55df07e))

- Streamline onboarding, workspaces and per-user API budgets
  ([`b87f4a7`](https://github.com/brsynth/BioBot/commit/b87f4a7cec191efb727b7879373820047a54e70d))

- Survey ends on a thank-you page; pages open only once earlier pages are complete
  ([`cc5ef37`](https://github.com/brsynth/BioBot/commit/cc5ef3748063602b3eb34e5178c648f35097b39d))

- The chat's device is locked once picked; design, documentation and export target it
  ([`7ca4b62`](https://github.com/brsynth/BioBot/commit/7ca4b62c4cf61bbbe773e01fdd6f4f9330f30cc5))

- Unapplied deck edits make the generated code stale; Generate applies them first
  ([`5b0d836`](https://github.com/brsynth/BioBot/commit/5b0d83691ff04a7d69c33ab4a2dda4d284ea2bd0))

- Undo/redo for unapplied deck and parameter edits (replaces Cancel edits)
  ([`d9fb998`](https://github.com/brsynth/BioBot/commit/d9fb998d625b9784deb0e4a724e08562d85f89d3))

- **admin**: Remove User/Admin switch from the admin header
  ([`452ee9a`](https://github.com/brsynth/BioBot/commit/452ee9a14dfc7fccd3e3843fcd9bfb70a51d0094))

- **deck**: Shared photographic materials for labware and hardware
  ([`38a90eb`](https://github.com/brsynth/BioBot/commit/38a90eb61b27d3a3c190b4fbfb7001a3839570c1))

- **export**: Honest partial exports with persistent warnings
  ([`7b12333`](https://github.com/brsynth/BioBot/commit/7b12333db37be101204e9f7552c301812f97a4ec))

- **survey**: Add Back to BioBot link that closes the survey tab
  ([`907aff9`](https://github.com/brsynth/BioBot/commit/907aff95e10b61694c22b148cb20c7f0c12fae09))

- **survey**: Keep survey reachable after submission and record every filled survey
  ([`ea389ed`](https://github.com/brsynth/BioBot/commit/ea389edd10d7cc98bd46195816b3ac3dad0be1bd))

### Testing

- Deck fit keeps room for the playback bar
  ([`39f6cd8`](https://github.com/brsynth/BioBot/commit/39f6cd801ce601938e9d1016fd4c60b4822b5749))

- Trash rows now include a date
  ([`1747853`](https://github.com/brsynth/BioBot/commit/1747853d11f8b9d3f3ba68fe210f25b09a9083cb))


## v1.5.2 (2026-11-06)

### Performance Improvements

- **deck**: Use better model for deck generation
  ([`1ac4e05`](https://github.com/brsynth/BioBot/commit/1ac4e05a66901792bd1514c30f98e7af120dde6b))


## v1.5.1 (2026-11-06)


## v1.5.0 (2026-11-06)

### Features

- **deck**: Add step by step highlight in code during animation
  ([`527b7bc`](https://github.com/brsynth/BioBot/commit/527b7bcf0af57b47e98f46b10c67408771c35046))


## v1.4.1 (2026-11-06)

### Bug Fixes

- **code block**: Classify generated output correctly
  ([`7773dd8`](https://github.com/brsynth/BioBot/commit/7773dd82134a541ac0313b0ccad8e4683a9e8fb6))


## v1.4.0 (2026-11-03)

### Refactoring

- **validation**: Add simulation install library if not already installed
  ([`ea31a7d`](https://github.com/brsynth/BioBot/commit/ea31a7da9562dc196e355c13f6d316ac33742c52))


## v1.3.0 (2026-10-16)

### Bug Fixes

- **chat**: Distinguish API billing errors from rate limits
  ([`9d254c9`](https://github.com/brsynth/BioBot/commit/9d254c996974f81834f94bfa8ba2c0cab3625ad3))

### Features

- **chat**: Add prompt editing, copy, and regeneration controls
  ([`b1c7579`](https://github.com/brsynth/BioBot/commit/b1c7579a88aa7b2130f2a7b046d2e9de1e727270))

- **platforms**: Discover robot documentation on demand
  ([`d5f43f3`](https://github.com/brsynth/BioBot/commit/d5f43f39883dec644bda9194dea0df3bfe18085e))

- **setup**: Allow local startup without an env file
  ([`bd9785a`](https://github.com/brsynth/BioBot/commit/bd9785a01e5e01796982974c662e108c0f78a53d))


## v1.2.0 (2026-09-25)

### Documentation

- Add MIT license
  ([`e8b9d6b`](https://github.com/brsynth/BioBot/commit/e8b9d6bf7da95faff3e9c7ec75c9e5ef42d7ab6d))

- Rewrite README with detailed pipeline description and setup guide
  ([`1b7a855`](https://github.com/brsynth/BioBot/commit/1b7a8557750445b380f51c971cfa912103bfeb48))

### Features

- Add feasibility check to validation pipeline
  ([`057eabe`](https://github.com/brsynth/BioBot/commit/057eabe8bf4bbef617430aa4bc27fd6324f791e3))

### Refactoring

- **deck**: Generalize deck implementation and give up on parsing
  ([`7131f9a`](https://github.com/brsynth/BioBot/commit/7131f9a3919f9778cd2d1e00ba2700e1d57c8267))

- **deck title**: Remove hardcoded title
  ([`a5b1211`](https://github.com/brsynth/BioBot/commit/a5b121103eb1634244e89a7fb95d9458265378c8))


## v1.1.0 (2026-09-03)

### Bug Fixes

- **docker**: Use CMD-SHELL for postgres healthcheck
  ([`d6588b7`](https://github.com/brsynth/BioBot/commit/d6588b77b8084d9d69b72192adc5ec8a74267074))

### Chores

- Add multiple actions for cli usage
  ([`02d8a73`](https://github.com/brsynth/BioBot/commit/02d8a73735ee062c34949d288e805c6554ffcd66))

- **encryption_salt**: Handle the case where it is null
  ([`2e53ed6`](https://github.com/brsynth/BioBot/commit/2e53ed6c5204519b3105e11615ad8dd39db5a14c))

- **output type**: Optimize generated file detection
  ([`18874ae`](https://github.com/brsynth/BioBot/commit/18874ae81c53dbdfb88baafac366bc4943ec03bb))

- **rag**: Optimize validation by llm review step
  ([`eb9f467`](https://github.com/brsynth/BioBot/commit/eb9f4674c9d37acb29972f90c49e7899d9c27925))

### Code Style

- **auth**: Add auth-description class for helper text
  ([`558b511`](https://github.com/brsynth/BioBot/commit/558b511e6cb789857c87e39b29776c0814572270))

- **deck**: Add deck visualizer panel styles
  ([`fdd94bb`](https://github.com/brsynth/BioBot/commit/fdd94bb16c5a3d2480fa1dfacc5c072e3cceb631))

- **questions**: Add styling stepper questions UI
  ([`ae1abd2`](https://github.com/brsynth/BioBot/commit/ae1abd27d23ade2319b800f95e4aa9d6def9716e))

### Features

- Add routes for deck visualization and code feedback endpoints
  ([`62902d4`](https://github.com/brsynth/BioBot/commit/62902d403ab33988ce394cde1623e6e57ebf3604))

- Update app encryption and deck routes
  ([`6ffe8a1`](https://github.com/brsynth/BioBot/commit/6ffe8a13e0f853c31e6f20de3df80ab52a73531a))

- **auth**: Add email service for password reset
  ([`eecf0ff`](https://github.com/brsynth/BioBot/commit/eecf0ff011c4ecab95a93a0fe3980eca9b58880d))

- **auth**: Add forgot password link to login page
  ([`c4dbb22`](https://github.com/brsynth/BioBot/commit/c4dbb225345807921cc9b97bcfc97e584313489c))

- **auth**: Add forgot password page
  ([`ec1807b`](https://github.com/brsynth/BioBot/commit/ec1807b2adc434a7a0bd0f493b2238b762af75ba))

- **auth**: Add reset password page
  ([`58d23eb`](https://github.com/brsynth/BioBot/commit/58d23eb2a5ee9eccadf0e75d6945a0777935cbab))

- **chat**: Add code feedback actions, deck button, and structured questions UI
  ([`c6f4e8a`](https://github.com/brsynth/BioBot/commit/c6f4e8a50a33a6a4254b622213ea35a56463e882))

- **db**: Add password reset tokens table
  ([`9e7486a`](https://github.com/brsynth/BioBot/commit/9e7486a810692ff1c0a7bddc02b4583e108cc830))

- **deck**: Add coherence validation for deck edits
  ([`4dc8622`](https://github.com/brsynth/BioBot/commit/4dc8622ccdc47a75debd6679275614bd53354256))

- **deck**: Add editable parameter panel for protocol values
  ([`0bfeb0a`](https://github.com/brsynth/BioBot/commit/0bfeb0af15a354948b7b8777803c4dbba6e85b37))

- **deck**: Add interactive deck renderer
  ([`79364fb`](https://github.com/brsynth/BioBot/commit/79364fb980184769621395f2f6ba696f79110ed8))

- **deck**: Add interactive deck renderer with drag-and-drop
  ([`133e80b`](https://github.com/brsynth/BioBot/commit/133e80bb5d334cd6574e5ed720d61cf2062f38fc))

- **deck**: Add multi-platform protocol parser
  ([`0aab2c8`](https://github.com/brsynth/BioBot/commit/0aab2c8338b6f55ace1dc9f00402c11b376296cf))

- **questions**: Add style stepper UI for sufficiency-check questions
  ([`37645f0`](https://github.com/brsynth/BioBot/commit/37645f09744b80c3c17394873bdbc0b7ed171069))

- **rag**: Emit structured questions from sufficiency check
  ([`8d73518`](https://github.com/brsynth/BioBot/commit/8d7351814bdc5d9da962bb3060123ed21c75eca1))

- **ui**: Wire up deck panel and structured questions to index page
  ([`24387bf`](https://github.com/brsynth/BioBot/commit/24387bf1e3b9fa74dd51ce4fa4a58c9d89215e48))

### Refactoring

- **engine**: Stream structured questions
  ([`db4e7db`](https://github.com/brsynth/BioBot/commit/db4e7db01b80258ffa95f3a3fbe1500ed7d1c378))


## v1.0.2 (2026-04-15)

### Bug Fixes

- **ngnx**: Disable nginx buffering
  ([`c6926ec`](https://github.com/brsynth/BioBot/commit/c6926ec4871cda6682714ee18eed75b4dbc2aaba))

### Chores

- **decryption**: Handle silent decryption's fails
  ([`4bae4c9`](https://github.com/brsynth/BioBot/commit/4bae4c96bf92612e4f1d269ae099782adf39ff16))

- **gunicorn**: Add threaded workers
  ([`a4985fb`](https://github.com/brsynth/BioBot/commit/a4985fb7c3a79fd26ca78f04e94f1ee64780399e))

- **output**: Add additional step for code block detection
  ([`d6a270a`](https://github.com/brsynth/BioBot/commit/d6a270a4a7d56f8fffcc7be42772fa7bbbff5e8b))

- **output**: Handle new output file format for protocol generation
  ([`6ced33c`](https://github.com/brsynth/BioBot/commit/6ced33c6fe416cd13800b85c02343d5a41d18590))

- **prompt**: Edit system prompts for more accuracy
  ([`e620bf2`](https://github.com/brsynth/BioBot/commit/e620bf28159e3ab197807bb11f38608cd12d80da))


## v1.0.1 (2026-03-31)

### Bug Fixes

- **chat-stream**: Handle exceptions during streaming and DB save to prevent corrupted HTTP
  responses
  ([`8dfff82`](https://github.com/brsynth/BioBot/commit/8dfff82c840478bae8ee8f87f54cb8b3d3bc447c))

### Chores

- Docker compose modified for project's structure change
  ([`b6d4ab5`](https://github.com/brsynth/BioBot/commit/b6d4ab5c84c40882a8f1acfae8c176083334984b))

- Move venv to gitignore
  ([`80c9eae`](https://github.com/brsynth/BioBot/commit/80c9eae515e872c4668c3445dd3f966df0fdc97e))

- **cli**: Add command-line interface for app usage
  ([`c3f9ecb`](https://github.com/brsynth/BioBot/commit/c3f9ecb9a83dab6035076987a789a8ae25b1608d))

- **model**: Change model gpt-5 to gpt-5.4
  ([`23ca132`](https://github.com/brsynth/BioBot/commit/23ca132a12c68dd521a93636a45fd4a747f36846))

- **version**: Add version
  ([`722c367`](https://github.com/brsynth/BioBot/commit/722c36796ecf7e6824baba18ef0e450e80c2030c))

- **version**: Move version next to logo
  ([`e1fbdc0`](https://github.com/brsynth/BioBot/commit/e1fbdc06ce12a51fb6afc35dfdb57f90da4511e6))

### Refactoring

- **docker files**: Change structure by moving requirements and dockerfile to root dir
  ([`480d54a`](https://github.com/brsynth/BioBot/commit/480d54a6be23d47cad3dd85a056cb6ec1a9a6838))

- **project-structure**: Reorganize source code layout and move files to root
  ([`7ed574c`](https://github.com/brsynth/BioBot/commit/7ed574c600299c4baa6083c24de6cd7e1c3853f4))


## v1.0.0 (2026-03-26)

- Initial Release
