#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
model="${1:-qwen3:1.7b}"
case "$model" in
    qwen3:0.6b|qwen3:1.7b|qwen3:4b|qwen3:8b) ;;
    *) echo "Выберите qwen3:0.6b, qwen3:1.7b, qwen3:4b или qwen3:8b"; exit 1 ;;
esac
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m jarvis.voice
.venv/bin/python -m jarvis.speech
if ! command -v espeak-ng >/dev/null; then
    echo "Для озвучки ответов установите espeak-ng."
fi
if ! command -v ollama >/dev/null; then
    echo "Голос готов. Для диалога установите Ollama с https://ollama.com/download/linux и выполните ollama pull $model"
elif ! ollama list >/dev/null 2>&1; then
    echo "Запустите ollama serve и выполните в другом терминале ollama pull $model"
else
    ollama pull "$model"
fi
echo "Запуск — ./start.sh"
