#!/usr/bin/env bash
# Open the Alphaprint dashboard in the browser (starts it if it isn't running).
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
if curl -s -o /dev/null http://127.0.0.1:8501/_stcore/health; then
  xdg-open http://127.0.0.1:8501 >/dev/null 2>&1 &
else
  exec uv run alphaprint dashboard run
fi
