# Deep SQL Agent (PoC)

Proof-of-concept (PoC) for a deep SQL agent with two subagents.
Single-notebook, happy-path demo with prompts and a tiny SQLite database.
Everything lives in `deepagent.ipynb`.

## Run
- Install dependencies: `uv add deepagents langchain-openai python-dotenv`
- Create `.env` with `OPENAI_API_KEY=...`
- Open `deepagent.ipynb` and run the cells

## Notes
- This is a demo only and skips production-grade safety checks.
