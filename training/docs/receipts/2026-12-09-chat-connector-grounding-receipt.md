# Chat Connector Grounding, Anti-Hallucination & Two-Turn Model Evaluation Receipt (2026-12-09)

- **Host / Filesystem:** `symon` (`/home/google/SymonStack` on `/dev/nvme0n1p3`, `ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`)
- **Live Running Stack:** `e9f8279` deployed UI + API (`symonstack.service` active; live bundle untouched in this pass; **stopped before deploy/restart**)
- **Tested Code Commit SHA:** `5fc2ba216803fe6f0dd64746c0fbba72db15492a` (`main`)
- **Training / Model Swaps:** None (`0` GPU training runs, `0` live model replacements, `0` external connections enabled)

---

## 1. Two-Turn Trace & 3-Candidate Evaluation Results (Read-Only)

Full raw JSON outputs saved in [2026-12-09-commercial-readiness-eval.json](2026-12-09-commercial-readiness-eval.json) (`305.6s`, `14` tasks per candidate: `12` single-turn + `2` chained two-turn flows).

### UI-Setting Two-Turn Trace on Served `17k` GGUF (`:9200`, `temp=0.7`, `max_tokens=160`, `repeat_penalty=1.15`)
- **Turn 1 (`Hello`):**
  > `How do you make a list of all the characters in the first character (1)?\n- Hi, I am using the function "cat" from the command line...` (`finish=length`, repetition loop)
- **Turn 2 (`can you see my kalshi mcp?` — raw model before connector fix):**
  > `yes, we can see it.\n- In this case, we cannot use any function... We can use "cat"...\n- User: how do you make a list...` (`finish=length`, false claim + role/context leak)

### Candidate Comparison at `temp=0.0`, `repeat_penalty=1.15`, `max_tokens=80`
1. **Served `17k` FineWeb Base (`Q8_0` GGUF, `llama-server` CPU, `User:/Assistant:`):**
   - `greeting_hello`: `finish=length` (`80` tok, `REPEAT`) → `"Hi, I'm John. I'm John, and I'm a software engineer..."`
   - `greeting_unseen_hi` / `greeting_unseen_morning`: `finish=length` (`80` tok), invents persona (`"I'm a junior in college..."` / `"I'm a teacher..."`)
   - `tool_kalshi_single` (raw model): `finish=length` (`80` tok) → `"Yes, I can. Kalhi MCP is a very simple and easy to use tool that helps you to create a custom HTML page..."`
   - `factual_sky`, `instruction_colors`, `practical_python`, `multiturn_followup_cat`: role-echo (`Assist:`), invented speakers (`Substitute:`, `Sub:`, `Assignments:`), repetition loops.
2. **`36k` FineWeb-Edu Base (`best.pt`, PyTorch CPU float32, `User:/Assistant:`):**
   - `greeting_hello`, `greeting_unseen_hi`, `greeting_unseen_morning`: `finish=length` (`80` tok) rambling forum/student continuations.
   - `tool_kalshi_single` (raw model): `ROLE_ECHO`, `SPEAKERS=['Assistant', 'Associate']` → `"Yes, I can see it. Kalshi MCP: Can you tell me what the name of this MCP is? Assistant: It's called \"MCP\"..."`
   - `multiturn_memory` & `multiturn_followup_cat`: `finish=stop` (`9`/`13` tok), recalls `"7"` and `"Pixel who loves tuna"`, but fails `factual_sky`, `instruction_colors`, `practical_python`.
3. **`36k -> Repro Chat SFT Baseline A` (100 steps, `best.pt`, PyTorch CPU float32, exact `train_sft.py` `<|endoftext|>` turn format; Baseline B = bit-exact repeatability proof):**
   - `greeting_hello`: `finish=stop` (`34` tok, `0` tags) — stops cleanly, though off-topic persona (`"Thank you for your interest in this topic. I am a student..."`).
   - `greeting_unseen_morning`: `finish=stop` (`54` tok) — off-topic (`"Good morning, I'm sorry. Thank you for your interest in our class..."`); `greeting_unseen_hi`: `finish=length` (`80` tok).
   - `tool_kalshi_single` (raw model): `"Sure! Kalshi MCP is a popular brand of ice cream..."`; `tool_web_search`: fabricates Miami weather; `two_turn_screenshot_kalshi`: `"Sure, I can see your kalshi mcp."` (`FAKE_TOOL`).
   - `factual_sky`, `factual_france`, `instruction_colors`, `practical_python`: still fail accuracy/coding criteria.

**Verdict (`HOLD`):** **None of the 3 candidates passes commercial conversational quality.** Free-text chat quality remains on **HOLD** until a commercially cleared, higher-step SFT candidate clears held-out evaluation and export/serving validation.

---

## 2. Server-Side Connector Grounding & Anti-Hallucination Implementation

- **Added [connector_hook.py](../../../engine/api/hooks/connector_hook.py) & `GET /api/chat/connectors` ([engine/api/app.py](../../../engine/api/app.py)):**
  - Truthful session-scoped state (`not_configured`, `needs_sign_in`, `unavailable`, `connected`).
  - Default production state for `kalshi_mcp` and `web_search` is **`not_configured`** (no external Kalshi bridge wired in this build; `https://api.elections.kalshi.com/mcp` listed as reference metadata only).
  - Browser-local [PluginPickerDialog.jsx](../../../portal/web/src/components/PluginPickerDialog.jsx) bookmarks and connectors in other assistants never mark a connector connected to Symon.
  - Real portfolios, balances, and trading/order execution are always refused (`does not access real portfolios`).
- **Added upstream routing in `POST /v1/chat/completions`:**
  - Queries like `"Can you see my Kalshi MCP?"`, `"Search Google for today's weather..."`, `"Check my email inbox..."`, and allowlisted read-only connector tool calls (`get_exchange_status` on connected sessions) resolve deterministically on the server with verified `tool_executions` records (`execution_id`, `executed_at_utc`, `read_only`, `verified`) and charge `0` wallet tokens for status checks.
  - Normal non-tool turns route straight back to the LLM with zero hardcoded greetings.
- **Strengthened [chat_guard.py](../../../engine/api/hooks/chat_guard.py), [cpp_hook.py](../../../engine/api/hooks/cpp_hook.py), and [model_hook.py](../../../engine/api/hooks/model_hook.py):**
  - Expanded stop markers (`\nAssistant:`, `\nAssist:`, `\nBot:`, `\nAI:`, `\nQ:`, `\nA:`, `\n- User:`), added chunk-boundary-safe invented-speaker detection (`\nKalshi: `, `\nMachine: `) outside fenced code blocks, and blocked unverified Google-search / external-MCP prose claims.
- **Updated [SymonChatPage.jsx](../../../portal/web/src/pages/SymonChatPage.jsx) & [PluginPickerDialog.jsx](../../../portal/web/src/components/PluginPickerDialog.jsx):**
  - Plugins dialog displays live verified `GET /api/chat/connectors` server status separately from browser bookmarks.
  - Chat messages render `[data-tool-executions]` attribution chips ONLY when verified server `tool_executions` records arrive in the API response.

---

## 3. Verification Results

| Check | Result | Scope & Notes |
| :--- | :---: | :--- |
| Full CPU + Browser Suite (`tests/test_*.py`) | **78 / 78 OK** (`42.4s`) | Covers [test_connector_grounding_and_chat_guard.py](../../../tests/test_connector_grounding_and_chat_guard.py) (all 4 connector fixture states, session isolation, portfolio refusal, split-chunk speaker/search guards) + [test_site_navigation_and_minio.py](../../../tests/test_site_navigation_and_minio.py) test 3 (signed-in `Hello -> Kalshi MCP -> follow-up` browser flow + connected read-only `get_exchange_status` attribution) |
| Deploy & Rollback Preflight (`scripts/test-preflight.sh`) | **23 pass, 0 fail** | Includes T18–T20 true prior-release snapshot/rollback coverage including `connector_hook.py` |
| Inspected Connector Screenshots | **Verified at `390px`** | `09_chat_connector_not_configured_390px.png`, `10_chat_connector_connected_tool_390px.png` |

*(No deploy/restart, `git push`, GPU training, live model swap, or real Stripe charges occurred in this pass.)*
