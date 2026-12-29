#!/usr/bin/env bash
# deploy_azure.sh — Despliega el sitio estático de OpenWAQ Chile en una VM Linux de Azure
# (Ubuntu/Debian con nginx + SSH). Publica SOLO los archivos estáticos que necesita el
# navegador: HTML, JS, JSON y GeoJSON. No sube .git, scripts Python, notebooks, DuckDB,
# cachés ni archivos crudos.
#
# Uso:
#   AZURE_HOST=20.1.2.3 AZURE_USER=azureuser AZURE_KEY=~/.ssh/id_rsa \
#     ./tools/deploy_azure.sh
#
#   ./tools/deploy_azure.sh --host monitor.ejemplo.cl --user azureuser --key ~/.ssh/azure \
#     --domain monitor.ejemplo.cl --email admin@ejemplo.cl
#
# Requisitos:
#   - Acceso SSH por clave a la VM (ssh-copy-id o clave configurada en Azure).
#   - Usuario con sudo sin contraseña (azureuser por defecto en Azure) o root.
#   - Puertos 80/443 abiertos en el Network Security Group de Azure:
#       az vm open-port -g <RESOURCE_GROUP> -n <VM_NAME> --port 80  --priority 1001
#       az vm open-port -g <RESOURCE_GROUP> -n <VM_NAME> --port 443 --priority 1002
#
# El estilo de despliegue es por releases: sube a releases/<timestamp>, activa el
# symlink current y conserva las últimas N releases para rollback.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# ---------- valores por defecto (sobrescribibles con variables de entorno) ----------
HOST="${AZURE_HOST:-}"
USER_NAME="${AZURE_USER:-azureuser}"
PORT="${AZURE_PORT:-22}"
KEY="${AZURE_KEY:-}"
SITE_ROOT="${AZURE_SITE_ROOT:-/var/www/openwaq}"
DOMAIN="${AZURE_DOMAIN:-}"
EMAIL="${AZURE_TLS_EMAIL:-}"
KEEP="${AZURE_KEEP_RELEASES:-5}"
INSTALL_DEPS="${AZURE_INSTALL_DEPS:-1}"
SKIP_NGINX=0
SKIP_VERIFY=0
DRY_RUN=0

die() { echo "ERROR: $*" >&2; exit 1; }
say() { echo "==> $*"; }
warn() { echo "AVISO: $*" >&2; }

usage() {
  cat <<'EOF'
Uso: deploy_azure.sh [opciones]

Opciones:
  --host HOST           IP pública o DNS de la VM Azure (o AZURE_HOST) [obligatorio]
  --user USER           Usuario SSH (por defecto azureuser, o AZURE_USER)
  --port PORT           Puerto SSH (por defecto 22, o AZURE_PORT)
  --key PATH            Clave privada SSH (o AZURE_KEY)
  --site-root PATH      Directorio remoto (por defecto /var/www/openwaq)
  --domain DOMAIN       Dominio para server_name de nginx (o AZURE_DOMAIN)
  --email EMAIL         Email para emitir TLS con Let's Encrypt/certbot
                        (requiere --domain; o AZURE_TLS_EMAIL)
  --keep N              Releases a conservar (por defecto 5)
  --no-install          No instalar nginx/certbot/curl con apt
  --skip-nginx          No tocar la configuración de nginx (solo subir archivos)
  --skip-verify         No comprobar la URL pública al finalizar
  --dry-run             Mostrar qué se subiría sin conectarse a la VM
  -h, --help            Mostrar esta ayuda

Variables de entorno equivalentes:
  AZURE_HOST, AZURE_USER, AZURE_PORT, AZURE_KEY, AZURE_SITE_ROOT,
  AZURE_DOMAIN, AZURE_TLS_EMAIL, AZURE_KEEP_RELEASES, AZURE_INSTALL_DEPS

Ejemplos:
  AZURE_HOST=20.1.2.3 AZURE_KEY=~/.ssh/azure ./tools/deploy_azure.sh
  ./tools/deploy_azure.sh --host 20.1.2.3 --domain agua.midominio.cl \
      --email yo@midominio.cl
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="${2:-}"; shift 2 ;;
    --user) USER_NAME="${2:-}"; shift 2 ;;
    --port) PORT="${2:-}"; shift 2 ;;
    --key) KEY="${2:-}"; shift 2 ;;
    --site-root) SITE_ROOT="${2:-}"; shift 2 ;;
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --email) EMAIL="${2:-}"; shift 2 ;;
    --keep) KEEP="${2:-}"; shift 2 ;;
    --no-install) INSTALL_DEPS=0; shift ;;
    --skip-nginx) SKIP_NGINX=1; shift ;;
    --skip-verify) SKIP_VERIFY=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "opción desconocida: $1 (usa --help)" ;;
  esac
done

[[ -n "$HOST" ]] || die "falta --host (o AZURE_HOST). Usa --help para ver ejemplos."
[[ "$KEEP" =~ ^[0-9]+$ && "$KEEP" -ge 1 ]] || die "--keep debe ser un entero >= 1"
[[ "$PORT" =~ ^[0-9]+$ ]] || die "--port inválido"
[[ -n "$DOMAIN" || -z "$EMAIL" ]] || die "--email requiere --domain"
if [[ -n "$KEY" ]]; then
  [[ -f "$KEY" ]] || die "no existe la clave SSH: $KEY"
fi

# ---------- comprobar herramientas locales ----------
for cmd in ssh tar; do
  command -v "$cmd" >/dev/null 2>&1 || die "falta '$cmd' en el equipo local"
done

# ---------- construir staging con solo archivos estáticos ----------
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

copy_file() {
  local src="$REPO_ROOT/$1" dest="$STAGE/$2"
  [[ -f "$src" ]] || die "falta archivo requerido: $1"
  mkdir -p "$(dirname "$dest")"
  cp "$src" "$dest"
}
copy_dir() {
  local src="$REPO_ROOT/$1" dest="$STAGE/$2"
  [[ -d "$src" ]] || die "falta carpeta requerida: $1"
  mkdir -p "$dest"
  cp -R "$src/." "$dest/"
}

say "Preparando archivos estáticos en staging…"
copy_file index.html index.html
copy_file endpoints/index.html endpoints/index.html
copy_file dataflow/index.html dataflow/index.html
copy_file dataflow/github-actions.svg dataflow/github-actions.svg
copy_file dataflow/duckdb.svg dataflow/duckdb.svg

copy_file water_monitor/index.html water_monitor/index.html
copy_file water_monitor/app.js water_monitor/app.js
for d in latest live stations history geo; do
  copy_dir "water_monitor/data/$d" "water_monitor/data/$d"
done
for f in stations_geo.json alerts.json standards.json cities.json hydrology.json; do
  copy_file "water_monitor/data/$f" "water_monitor/data/$f"
done

copy_file air_monitor/index.html air_monitor/index.html
copy_file air_monitor/app.js air_monitor/app.js
copy_file air_monitor/data/air.json air_monitor/data/air.json
copy_file air_monitor/data/openaq.json air_monitor/data/openaq.json

copy_file mapocho/index.html mapocho/index.html
copy_file mapocho/app.js mapocho/app.js
copy_dir mapocho/data mapocho/data

copy_file cosechas/index.html cosechas/index.html
copy_file cosechas/app.js cosechas/app.js
copy_dir cosechas/data cosechas/data
copy_file endpoints/cosechas/index.html endpoints/cosechas/index.html

# Hoja de ruta de ideas (/ideas/)
copy_file ideas/index.html ideas/index.html

# Prototipos en revisión (/test/)
copy_file test/index.html test/index.html
copy_file test/test.css test/test.css
for i in 1 2 3 4 5; do
  copy_file "test/idea${i}/index.html" "test/idea${i}/index.html"
done
copy_file test/idea4/data/event.json test/idea4/data/event.json
copy_file test/idea5/data/reservoirs.json test/idea5/data/reservoirs.json

RELEASE="$(date -u +%Y%m%dT%H%M%SZ)"
COMMIT="$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
{
  echo "release=$RELEASE"
  echo "commit=$COMMIT"
  echo "built_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$STAGE/release.txt"

FILE_COUNT="$(find "$STAGE" -type f | wc -l | tr -d ' ')"
SIZE_HUMAN="$(du -sh "$STAGE" | awk '{print $1}')"
say "Staging listo: $FILE_COUNT archivos, $SIZE_HUMAN (release $RELEASE, commit $COMMIT)"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo
  echo "--- DRY RUN: archivos que se desplegarían ---"
  (cd "$STAGE" && find . -type f | sort | sed 's#^\./#  #')
  echo
  echo "--- DRY RUN: destino ---"
  echo "  ${USER_NAME}@${HOST}:${PORT} → ${SITE_ROOT}/releases/${RELEASE}"
  echo "  symlink: ${SITE_ROOT}/current → releases/${RELEASE}"
  [[ "$SKIP_NGINX" -eq 0 ]] && echo "  nginx: sites-available/openwaq (server_name ${DOMAIN:-_}, root ${SITE_ROOT}/current)"
  echo "  (no se ejecutó ningún comando remoto)"
  exit 0
fi

# ---------- conexión SSH ----------
SSH_OPTS=(-p "$PORT" -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new)
if [[ -n "$KEY" ]]; then
  SSH_OPTS+=(-i "$KEY")
fi
SSH_TARGET="${USER_NAME}@${HOST}"

say "Comprobando conexión SSH con ${SSH_TARGET}:${PORT}…"
ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "echo 'conexión SSH OK'" \
  || die "no se pudo conectar por SSH. Verifica IP/DNS, usuario, puerto, clave y NSG (puerto 22)."

# ---------- preparar directorio remoto ----------
say "Preparando ${SITE_ROOT} en la VM…"
ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "
  set -euo pipefail
  if [ \"\$(id -u)\" -eq 0 ]; then SUDO=''; else
    sudo -n true 2>/dev/null || { echo 'ERROR: el usuario necesita sudo sin contraseña o ser root' >&2; exit 1; }
    SUDO='sudo -n'
  fi
  \$SUDO mkdir -p '${SITE_ROOT}/releases' '${SITE_ROOT}/shared'
  \$SUDO chown -R \"\$(id -un):\$(id -gn)\" '${SITE_ROOT}'
"

# ---------- subir release (tar sobre SSH, sin requerir rsync) ----------
say "Subiendo release ${RELEASE}…"
tar -C "$STAGE" -czf - . | ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "
  set -euo pipefail
  mkdir -p '${SITE_ROOT}/releases/${RELEASE}'
  tar -xzf - -C '${SITE_ROOT}/releases/${RELEASE}'
  chmod -R a+rX '${SITE_ROOT}/releases/${RELEASE}'
"

# ---------- activar release y limpiar antiguas ----------
say "Activando ${SITE_ROOT}/current → releases/${RELEASE}…"
ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "
  set -euo pipefail
  ln -sfn '${SITE_ROOT}/releases/${RELEASE}' '${SITE_ROOT}/current'
  # conservar las últimas ${KEEP} releases (la recién creada es la más nueva)
  ls -1dt '${SITE_ROOT}/releases'/* 2>/dev/null | tail -n +$(( ${KEEP} + 1 )) | xargs -r rm -rf
  echo 'Release activa:' \$(readlink -f '${SITE_ROOT}/current')
"

# ---------- instalar/actualizar nginx ----------
if [[ "$SKIP_NGINX" -eq 0 ]]; then
  say "Configurando nginx en la VM…"
  SERVER_NAME="${DOMAIN:-_}"
  ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "bash -s -- '${SITE_ROOT}' '${SERVER_NAME}' '${INSTALL_DEPS}' '${DOMAIN}' '${EMAIL}'" <<'REMOTE'
set -euo pipefail
SITE_ROOT="$1"
SERVER_NAME="$2"
INSTALL_DEPS="$3"
DOMAIN="$4"
EMAIL="$5"

if [ "$(id -u)" -eq 0 ]; then
  SUDO=""
else
  sudo -n true 2>/dev/null || { echo "ERROR: se requiere sudo sin contraseña o root" >&2; exit 1; }
  SUDO="sudo -n"
fi

if [ "$INSTALL_DEPS" = "1" ]; then
  NEED_PKGS=()
  command -v nginx >/dev/null 2>&1 || NEED_PKGS+=(nginx)
  command -v curl  >/dev/null 2>&1 || NEED_PKGS+=(curl)
  if [ -n "$DOMAIN" ] && [ -n "$EMAIL" ] && ! command -v certbot >/dev/null 2>&1; then
    NEED_PKGS+=(certbot python3-certbot-nginx)
  fi
  if [ "${#NEED_PKGS[@]}" -gt 0 ]; then
    echo "Instalando paquetes: ${NEED_PKGS[*]}"
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -y
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y "${NEED_PKGS[@]}"
  fi
fi

command -v nginx >/dev/null 2>&1 || {
  echo "ERROR: nginx no está instalado y se pasó --no-install" >&2
  exit 1
}

CONF_DIR=/etc/nginx/sites-available
ENABLED_DIR=/etc/nginx/sites-enabled
$SUDO mkdir -p "$CONF_DIR" "$ENABLED_DIR"

$SUDO tee "$CONF_DIR/openwaq" >/dev/null <<CONF
server {
    listen 80;
    listen [::]:80;
    server_name ${SERVER_NAME};

    root ${SITE_ROOT}/current;
    index index.html;
    charset utf-8;

    gzip on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_types text/plain text/css application/javascript application/json application/geo+json image/svg+xml;

    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options SAMEORIGIN always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;

    location = /healthz {
        access_log off;
        default_type text/plain;
        return 200 "ok";
    }

    # Los datos se refrescan cada hora: evitar caché intermedia en JSON/GeoJSON.
    location ~* \.(?:html|js|json)$ {
        add_header Cache-Control "no-cache" always;
        try_files \$uri =404;
    }

    location ~* \\.geojson$ {
        types { application/geo+json geojson; }
        add_header Cache-Control "no-cache" always;
        try_files \$uri =404;
    }

    location ~* \\.(?:svg|png|jpe?g|gif|ico|webp)$ {
        add_header Cache-Control "public, max-age=3600" always;
        try_files \$uri =404;
    }

    location / {
        try_files \$uri \$uri/ =404;
    }
}
CONF

$SUDO ln -sfn "$CONF_DIR/openwaq" "$ENABLED_DIR/openwaq"
# En una VM nueva, el sitio "default" de nginx responde en la IP y tapa a openwaq.
if [ -L "$ENABLED_DIR/default" ] || [ -f "$ENABLED_DIR/default" ]; then
  $SUDO rm -f "$ENABLED_DIR/default"
  echo "Sitio 'default' de nginx deshabilitado (respaldo en $CONF_DIR/default)."
fi

if ! $SUDO nginx -t; then
  echo "ERROR: nginx -t falló; desactivando el sitio openwaq" >&2
  $SUDO rm -f "$ENABLED_DIR/openwaq"
  exit 1
fi

if command -v systemctl >/dev/null 2>&1; then
  $SUDO systemctl enable nginx >/dev/null 2>&1 || true
  $SUDO systemctl reload nginx || $SUDO systemctl restart nginx
else
  $SUDO service nginx reload || $SUDO service nginx restart
fi
echo "nginx recargado correctamente."

if [ -n "$DOMAIN" ] && [ -n "$EMAIL" ]; then
  if command -v certbot >/dev/null 2>&1; then
    echo "Solicitando certificado TLS con Let's Encrypt para $DOMAIN…"
    $SUDO certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" --redirect
    echo "TLS configurado."
  else
    echo "AVISO: certbot no está instalado; se omitió TLS. Instálalo y ejecuta: sudo certbot --nginx -d $DOMAIN" >&2
  fi
fi
REMOTE
fi

# ---------- verificación ----------
if command -v curl >/dev/null 2>&1; then
  say "Verificando nginx localmente en la VM…"
  if [[ "$SKIP_NGINX" -eq 0 ]]; then
    ssh "${SSH_OPTS[@]}" "$SSH_TARGET" \
      "curl -fsSL --max-time 10 http://127.0.0.1/healthz | grep -q 'ok' && echo 'healthz local OK' && curl -fsSL -o /dev/null -w 'index local HTTP %{http_code}\n' http://127.0.0.1/" \
      || die "la verificación local con curl falló; revisa 'sudo nginx -t' y los logs en la VM"
  fi

  if [[ "$SKIP_VERIFY" -eq 0 ]]; then
    SCHEME="http"
    if [[ -n "$DOMAIN" && -n "$EMAIL" ]]; then SCHEME="https"; fi
    PUBLIC_URL="${SCHEME}://${DOMAIN:-$HOST}/"
    say "Comprobando URL pública ${PUBLIC_URL}…"
    code="$(curl -sS -o /dev/null -w '%{http_code}' -L --max-time 15 "$PUBLIC_URL" 2>/dev/null || true)"
    if [[ "$code" == "200" ]]; then
      echo "URL pública OK (HTTP 200): $PUBLIC_URL"
    else
      warn "no se obtuvo HTTP 200 desde el equipo local (código: ${code:-sin respuesta})."
      warn "Si la VM responde internamente, abre los puertos en el NSG de Azure:"
      warn "  az vm open-port -g <RESOURCE_GROUP> -n <VM_NAME> --port 80 --priority 1001"
      [[ -n "$DOMAIN" && -n "$EMAIL" ]] && warn "  az vm open-port -g <RESOURCE_GROUP> -n <VM_NAME> --port 443 --priority 1002"
      warn "y comprueba que el DNS de ${DOMAIN:-$HOST} apunte a la IP pública de la VM."
    fi
  fi
else
  warn "curl no está disponible en el equipo local; se omite la verificación HTTP."
fi

SCHEME="http"
if [[ -n "$DOMAIN" && -n "$EMAIL" ]]; then SCHEME="https"; fi
echo
echo "✅ Despliegue completado: ${SCHEME}://${DOMAIN:-$HOST}/"
echo "   Release: ${RELEASE} (commit ${COMMIT})"
echo "   Directorio: ${SITE_ROOT}/current -> releases/${RELEASE}"
echo "   Rollback: ssh -p ${PORT} ${SSH_TARGET} \"ln -sfn ${SITE_ROOT}/releases/<release-anterior> ${SITE_ROOT}/current\""
