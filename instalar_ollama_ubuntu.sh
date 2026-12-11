#!/usr/bin/env bash
set -euo pipefail

model=qwen3:4b-instruct

printf '\nEquipo y memoria\n'
hostname
free -h
df -h / /usr/share

if command -v nvidia-smi >/dev/null; then
    printf '\nGPU y controlador\n'
    nvidia-smi --query-gpu=name,driver_version,memory.total,memory.free --format=csv ||
        printf 'nvidia-smi no pudo comunicarse con el controlador.\n' >&2
else
    printf 'No se encontró nvidia-smi. Ollama puede terminar usando la CPU.\n' >&2
fi

if ! command -v ollama >/dev/null; then
    installer=$(mktemp)
    trap 'rm -f "$installer"' EXIT
    curl --fail --silent --show-error --location https://ollama.com/install.sh --output "$installer"
    sh "$installer"
fi

if ! ollama list >/dev/null 2>&1; then
    if (( EUID == 0 )); then
        systemctl start ollama
    else
        sudo systemctl start ollama
    fi
fi

ollama pull "$model"
python3 - "$model" <<'PY'
import json
import sys
from urllib.request import Request, urlopen

payload = {
    "model": sys.argv[1],
    "messages": [{"role": "user", "content": "Responde con un objeto JSON en español. La propiedad resultado vale OK."}],
    "format": {
        "type": "object",
        "properties": {"resultado": {"type": "string", "enum": ["OK"]}},
        "required": ["resultado"],
        "additionalProperties": False,
    },
    "stream": False,
    "options": {"num_ctx": 4096, "num_predict": 48, "temperature": 0},
}
request = Request("http://127.0.0.1:11434/api/chat", json.dumps(payload).encode(),
                  {"Content-Type": "application/json"})
with urlopen(request, timeout=120) as response:
    reply = json.load(response)
if json.loads(reply["message"]["content"]) != {"resultado": "OK"}:
    sys.exit("Ollama respondió, pero la prueba de JSON no pasó.")
print(f"JSON verificado con {reply['model']}.")
PY
ollama ps
