# alive-agent

alive-agent is a small Python prototype for a continuously running AI agent. It is not designed as a normal chatbot. Its core unit is a heartbeat: every interval, the agent perceives time and its own state, forms a private inner thought, may speak, may act, and then records the result into memory.

The project explores an "alive agent" interaction model: an AI system with a private monologue layer, memory, personality, autonomous browsing, note writing, sleep/wake cycles, and the right to remain silent.

## Core Idea

Most chat products are driven by user turns:

```text
user message -> assistant reply -> stop
```

alive-agent is driven by a persistent life loop:

```text
heartbeat -> perception -> inner thought -> maybe action -> maybe speech -> memory update -> next heartbeat
```

The goal is not to make a better Q&A assistant. The goal is to test what changes when an agent is treated as a continuous subject instead of a stateless response function.

## What It Does

- Runs a heartbeat loop every 30 seconds.
- Maintains local state in `state.json`.
- Produces private inner thoughts and writes them to `inner_thoughts.log`.
- Usually stays silent, but may speak when it has something to say.
- Accepts user input from the terminal and processes it on the next heartbeat.
- Can write notes, read notes, list notes, and search the web.
- Has a simple sleep/wake cycle based on local time.
- During sleep, compresses recent thoughts and conversations into a dream, day summary, and long-term memories.

## Why This Exists

The prototype is built around several product and interaction questions:

- What is an agent product if it is not just a chat box with tools?
- How should an agent decide whether to speak, stay silent, refuse, defer, or act?
- How should autonomous behavior be made visible without becoming noisy?
- What does memory mean in an agent that runs continuously?
- How can an agent modify its environment while still staying understandable and controllable?
- How should QA evaluate a non-deterministic agent whose behavior is a sequence rather than a single output?

## Architecture

The current implementation is intentionally small and contained in `agent.py`.

```text
main()
  -> load_state()
  -> start input listener thread
  -> while true:
       heartbeat(state)
       sleep(HEARTBEAT_INTERVAL)

heartbeat(state)
  -> sleep check
  -> wake if needed
  -> drain pending user messages
  -> detect repetition and maybe inject a nudge
  -> call_llm()
  -> process_result()

process_result(result, state)
  -> remember inner thought
  -> maybe execute one action
  -> if action happened, call follow-up LLM pass
  -> maybe speak
  -> save state
```

## Agent State

The state file stores the agent's evolving identity and short-term continuity:

- `name`
- `personality`
- `mood`
- `current_focus`
- `recent_thoughts`
- `conversation_history`
- `long_term_memories`
- `day_summary`
- `is_sleeping`
- `days_lived`
- `heartbeat_count`
- timestamps for recent speech and user messages

Runtime state is ignored by git because it may contain private user messages, model outputs, and personal notes.

## Actions

The agent currently has four actions:

| Action | Purpose |
| --- | --- |
| `write_note` | Create or overwrite a Markdown note in `notes/`. |
| `read_note` | Read a note by exact title or title fragment. |
| `list_notes` | List existing note files. |
| `web_search` | Search the web through Tavily. |

Only one action is allowed per heartbeat. If an action runs, the agent receives the observation and performs a follow-up reflection pass where further actions are disabled.

This is a ReAct-like loop, but not yet a full multi-step ReAct executor.

## Setup

Install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create environment variables:

```bash
cp .env.example .env
```

Then fill in:

```bash
ALIVE_AGENT_API_KEY=...
ALIVE_AGENT_BASE_URL=...
TAVILY_API_KEY=...
```

You can also export them directly:

```bash
export ALIVE_AGENT_API_KEY="..."
export ALIVE_AGENT_BASE_URL="https://token-plan-cn.xiaomimimo.com/v1"
export TAVILY_API_KEY="..."
```

## Run

```bash
python3 agent.py
```

Once running, the terminal shows each heartbeat. You can type a message at any time. The input listener stores it, and the agent processes it during the next heartbeat.

Stop with `Ctrl+C`.

## Important Files

| File | Description |
| --- | --- |
| `agent.py` | Main implementation. |
| `requirements.txt` | Python dependencies. |
| `.env.example` | Required environment variables. |
| `state.json` | Runtime state, ignored by git. |
| `inner_thoughts.log` | Private thought/action/speech log, ignored by git. |
| `dreams.log` | Sleep consolidation log, ignored by git. |
| `notes/` | Agent-authored notes, ignored by git. |

## Current Limitations

This is a prototype, not a production system.

- Inner thoughts are prompted JSON fields, not true hidden model reasoning.
- Refusal is not explicitly modeled yet; silence exists, but refusal/defer/ignore should become first-class response stances.
- The agent can browse and write notes, but cannot yet modify its broader environment.
- The action loop allows only one action plus one follow-up per heartbeat.
- Search results are not strongly source-validated and can mislead the agent.
- Memory consolidation currently depends on recent state windows, not the full daily log.
- Repetition detection is shallow and can fail when the agent gets stuck in a theme.
- There is no test suite or evaluation harness yet.

## Product Direction

The prototype suggests that an agent product is not a chat UI with tool calls. It is a designed autonomous system whose product surface is behavior over time.

The next useful iteration would make these concepts explicit:

- Response stance: answer, refuse, ignore, defer, or ask for permission.
- Autonomy levels: what the agent can do silently, what requires notification, and what requires approval.
- Multi-step ReAct: bounded action loops with observations, recovery, and stopping criteria.
- Memory governance: write, recall, summarize, forget, correct, and user-visible memory controls.
- Agent QA: metrics for repetition, factuality, personality stability, memory consistency, action usefulness, and proactive behavior quality.
- Environment modification: safe file and command tools with permission boundaries.

## Safety Notes

Do not commit API keys, runtime logs, personal notes, or state files. The repository ignores those by default.

If a real key was ever committed or shared, rotate it immediately.
