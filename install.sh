#!/bin/sh
# Копирует агента в проект. Данные исследования не трогает.
set -eu

usage() { echo "Использование: ./install.sh /путь/к/продукту [claude|codex]" >&2; exit 2; }

[ $# -ge 1 ] && [ $# -le 2 ] || usage
[ -d "$1" ] || { echo "Нет папки: $1" >&2; exit 2; }

case "${2:-claude}" in
  claude) folder=".claude/skills" ;;
  codex) folder=".agents/skills" ;;
  *) usage ;;
esac

source_dir="$(cd "$(dirname "$0")" && pwd)/skills/product-research"
marker=".research-agent-install"
target="$(cd "$1" && pwd)/$folder/product-research"

if [ -L "$target" ]; then
  echo "По этому адресу символическая ссылка, не трогаю: $target" >&2
  exit 1
fi
if [ -e "$target" ] && [ ! -f "$target/$marker" ]; then
  echo "Эту папку создал не установщик, не трогаю: $target" >&2
  exit 1
fi

mkdir -p "$(dirname "$target")"
staging="$(mktemp -d "$(dirname "$target")/.product-research.XXXXXX")"
trap 'rm -rf "$staging"' EXIT
cp -R "$source_dir/." "$staging/"
rm -rf "$staging/scripts/__pycache__"
echo "Копия Research Agent. Обновляется через install.sh, правки здесь пропадут." > "$staging/$marker"
chmod 755 "$staging"
rm -rf "$target"
mv "$staging" "$target"
trap - EXIT
echo "Установлено: $target"
