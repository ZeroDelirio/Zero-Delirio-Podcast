#!/usr/bin/env bash
# Empuja los cambios de data/public a GitHub Pages (rama principal del repositorio).
# El token se lee de GITHUB_TOKEN; si no existe, se usan las credenciales configuradas en git.
# No guardes el token en este archivo, en .git/config ni en el chat.
# Tras un empuje con cambios nuevos, verifica que el feed remoto sirva el mismo número de episodios.
set -euo pipefail
cd "$(dirname "$0")/.."
BRANCH="${PAGES_BRANCH:-main}"
OWNER="${PAGES_OWNER:-ZeroDelirio}"
REPO="${PAGES_REPO:-Zero-Delirio-Podcast}"

BASE_URL="$(python3 -c "import tomllib; print(tomllib.load(open('config.toml', 'rb'))['publishing'].get('public_base_url', ''))" 2>/dev/null || true)"
FEED_URL="${BASE_URL%/}/feed.xml"
EXPECTED="$(grep -o '<item>' data/public/feed.xml | wc -l)"

git add data/public
COMMITTED=0
if git diff --cached --quiet; then
    echo "Sin cambios en data/public para publicar"
else
    git commit -m "public: $(date -u +'%Y-%m-%dT%H:%M:%SZ')"
    COMMITTED=1
fi

if [[ -n "${GITHUB_TOKEN:-}" ]]; then
    git push "https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER}/${REPO}.git" "HEAD:${BRANCH}"
else
    git push "https://github.com/${OWNER}/${REPO}.git" "HEAD:${BRANCH}"
fi
echo "Publicado en la rama ${BRANCH}"

if [[ "$COMMITTED" == "1" && "$FEED_URL" != "/feed.xml" ]]; then
    echo "Verificando ${FEED_URL} (esperados ${EXPECTED} episodios)"
    VERIFIED=0
    for _ in $(seq 1 30); do
        remote="$(curl -fsS "$FEED_URL" 2>/dev/null | grep -o '<item>' | wc -l || true)"
        if [[ "$remote" == "$EXPECTED" ]]; then
            echo "Feed remoto verificado con ${remote} episodios"
            VERIFIED=1
            break
        fi
        sleep 10
    done
    if [[ "$VERIFIED" != "1" ]]; then
        echo "ERROR: el feed remoto no coincide tras 5 minutos; revisa la ejecución de pages.yml en GitHub Actions" >&2
        exit 1
    fi
fi