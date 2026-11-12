# tavo-agent

A reservation agent for Cafe Jolie (Tavo), stage 2 of the AI-engineer roadmap: agents and tool use.
Guests chat (WhatsApp, mocked for now), the agent collects booking details, asks the guest to confirm,
and sends a pending request to the manager (human-in-the-loop).

## Layout

| Path | What |
|---|---|
| `agent.py` | System prompt + the agent loop (`run_turn`) |
| `handlers.py` | Runs the tools the model asks for (`run_tool` + one function per tool) |
| `cases.py` | Loads and validates the golden set |
| `data/restaurant.json` | Jolie's facts and rules — the single source of truth |
| `data/tools.json` | Tool definitions sent to the model |
| `eval/conversations.json` | Golden set: scripted guest conversations + expected outcomes |
| `tests/` | pytest specs for each module |
| `demo/` | Browser chat demo + manager view (FastAPI, written by Claude) |
| `scratch/` | One-off exploration scripts (not tested) |

## Run

```bash
source .venv/bin/activate
pytest -v                      # all tests, no API calls
python scratch/explore.py      # one real API call (needs ANTHROPIC_API_KEY in .env)
```

## Web demo

```bash
pip install fastapi uvicorn          # once
uvicorn demo.web:app --reload        # from the project root
```
Open http://127.0.0.1:8000 — chat on the left (Hebrew displays correctly), the requests the bot submitted on the right.
