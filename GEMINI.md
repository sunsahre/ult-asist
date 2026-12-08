# EsliBot Project Rules (Token-Efficient Workflow)

## Environment
- OS/Shell: Windows, PowerShell 5.1 (use `;` instead of `&&`).
- Python interpreter: `.\.venv\Scripts\python.exe` (never install globally).
- Keep `requirements.txt` updated when adding dependencies.

## Token-Saving Workflow
- Never read, search, or list inside `.venv/`, `build/`, `dist/`, `__pycache__/`, or `*.log`.
- Run static checks in one command before executing the app:
  `.\.venv\Scripts\ruff.exe check . ; .\.venv\Scripts\pyright.exe`
- Prefer targeted edits over full-file rewrites; read line ranges on files >200 lines.
- Keep modules modular and concise (aim for <250 lines per file) so edits require minimal context.
- Combine multiple environment/import checks into single one-line commands.
- Keep responses concise; do not paste large unchanged code blocks or verbose logs.

## Security
- Never commit or log `config.json`, Telegram bot tokens, or user credentials.
