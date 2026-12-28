#!/bin/sh
# Ollama on loopback, then the agent and its hooks (main.py). Lambda snapshots both processes at /ready.
set -eu
mkdir -p "$OLLAMA_HOME"
# OLLAMA_HOST here is the bind address of the server only (no scheme); the python process never gets it.
HOME="$OLLAMA_HOME" OLLAMA_HOST=127.0.0.1:11434 ollama serve &
exec python /app/microvm/main.py
