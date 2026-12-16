Read HANDOFF.md before doing anything here. It has the owner's decisions, the layout, the contracts between modules, and how to test.

- Never edit ~/Desktop/negatune (reference only).
- Don't push to GitHub or publish to PyPI unless the owner asks in this chat.
- Use `uv sync` / `uv run`, never `uv pip`.
- Tests that touch the model folder set PRINTFORGE_HOME to a temp dir.
