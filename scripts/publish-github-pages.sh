#!/usr/bin/env bash
# Empuja los cambios de data/public a GitHub Pages (rama principal del repositorio).
# El token se lee de GITHUB_TOKEN; si no existe, se usan las credenciales configuradas en git.
# No guardes el token en este archivo, en .git/config ni en el chat.
set -euo pipefail
cd "$(dirname "$0")/.."
BRANCH="${PAGES_BRANCH:-main}"
OWNER="${PAGES_OWNER:-ZeroDelirio}"
REPO="${PAGES_REPO:-Zero-Delirio-Podcast}"

git add data/public
if git diff --cached --quiet; then
    echo "Sin cambios en data/public para publicar"
else
    git commit -m "public: $(date -u +'%Y-%m-%dT%H:%M:%SZ')"
fi

if [[ -n "${GITHUB_TOKEN:-}" ]]; then
    git push "https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER}/${REPO}.git" "HEAD:${BRANCH}"
else
    git push "https://github.com/${OWNER}/${REPO}.git" "HEAD:${BRANCH}"
fi
echo "Publicado en la rama ${BRANCH}"