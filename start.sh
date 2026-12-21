#!/bin/zsh
# Start Notebeam on this Mac: http://localhost:8765
cd "$(dirname "$0")"
source .venv/bin/activate
exec uvicorn server.app:app --host 127.0.0.1 --port 8765
