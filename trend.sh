#!/bin/zsh
# Usage: ./trend.sh "chủ đề 1" "chủ đề 2" --geo VN --open
cd "$(dirname "$0")" && exec .venv/bin/python -m trendhunter scan "$@"
