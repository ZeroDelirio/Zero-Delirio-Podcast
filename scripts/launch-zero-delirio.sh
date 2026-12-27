#!/usr/bin/env bash
set -u
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1
case "${1:-}" in
  full) args=(run) ;;
  test) args=(run --no-publish) ;;
  *) printf 'Uso: %s full|test\n' "$0"; exit 2 ;;
esac
mkdir -p data
exec 9>data/desktop-run.lock
if ! flock -n 9; then
  printf 'Ya hay una ejecución iniciada desde el escritorio.\n'
  read -r -p 'Pulsa Intro para cerrar. ' _
  exit 1
fi
printf 'Zero Delirio · %s\n' "$1"
.venv/bin/python -m noticias "${args[@]}"
result=$?
printf '\nProceso terminado. Código: %s\n' "$result"
read -r -p 'Pulsa Intro para cerrar. ' _
exit "$result"
