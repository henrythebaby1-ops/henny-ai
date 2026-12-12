#!/bin/bash
# Starts the ACE-Step 1.5 music server for Henny (port 8001, local only).
cd "$(dirname "$0")/ACE-Step-1.5"
export PATH="$HOME/.local/bin:$PATH"
export ACESTEP_LM_BACKEND=mlx            # Apple Silicon
export ACESTEP_LM_MODEL_PATH=acestep-5Hz-lm-0.6B   # small helper model, fits 16 GB
export ACESTEP_INIT_LLM=auto
export TOKENIZERS_PARALLELISM=false
exec uv run --offline acestep-api --host 127.0.0.1 --port 8001 --lm-model-path acestep-5Hz-lm-0.6B
