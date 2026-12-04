#!/usr/bin/env bash
#
# VM sin código fuente: pull GHCR + contenedor API (Mongo/MinIO en otro host).
#
#   ./deploy.sh                  # pull + up -d (manual)
#   sudo ./deploy.sh --install-systemd   # arranque automático al boot (+ pull)
#   sudo ./deploy.sh --uninstall-systemd
#
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CRED="${CREDENTIALS_FILE:-$DIR/credentials.env}"
UNIT_NAME="nilo-api-vm.service"
UNIT_DEST="/etc/systemd/system/${UNIT_NAME}"
export NILO_API_IMAGE="${NILO_API_IMAGE:-ghcr.io/neovisionsai/nilo-backend:latest}"

require_compose() {
  if ! docker compose version >/dev/null 2>&1; then
    echo "Se necesita 'docker compose'." >&2
    exit 1
  fi
}

require_credentials() {
  if [[ ! -f "$CRED" ]]; then
    echo "Falta $CRED — cp credentials.env.example credentials.env" >&2
    exit 1
  fi
}

sync_mosquitto_from_github() {
  if [[ ! -x "$DIR/bootstrap.sh" ]]; then
    echo "Falta bootstrap.sh; ejecuta ./update.sh" >&2
    return 1
  fi
  echo "==> Sincronizando mosquitto/ y compose desde GitHub (bootstrap) ..."
  "$DIR/bootstrap.sh"
}

require_mosquitto_files() {
  local conf="$DIR/mosquitto/mosquitto.conf"
  local entry="$DIR/mosquitto/docker-entrypoint.sh"
  if [[ ! -f "$conf" || ! -f "$entry" ]]; then
    sync_mosquitto_from_github || true
  fi
  if [[ ! -f "$conf" || ! -f "$entry" ]]; then
    echo "Faltan ficheros MQTT en mosquitto/ tras bootstrap." >&2
    exit 1
  fi
}

wait_for_mosquitto_healthy() {
  local max_sec="${NILO_MQTT_HEALTH_WAIT_SEC:-120}"
  local interval="${NILO_MQTT_HEALTH_POLL_SEC:-5}"
  local cid
  cid="$(compose ps -q mosquitto 2>/dev/null | head -1 || true)"
  if [[ -z "$cid" ]]; then
    echo "No hay contenedor mosquitto en ejecución." >&2
    return 1
  fi
  echo "==> Esperando Mosquitto healthy (hasta ${max_sec}s) ..."
  local deadline=$((SECONDS + max_sec))
  while ((SECONDS < deadline)); do
    local status
    status="$(
      docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}running{{end}}' "$cid" 2>/dev/null \
        || echo missing
    )"
    case "$status" in
      healthy|running)
        if [[ "$status" == "healthy" ]]; then
          echo "==> Mosquitto healthy"
          return 0
        fi
        ;;
      unhealthy)
        echo "ERROR: Mosquitto marcado unhealthy por Docker." >&2
        compose logs mosquitto --tail=40 >&2 || true
        return 1
        ;;
    esac
    sleep "$interval"
  done
  echo "ERROR: timeout esperando Mosquitto healthy." >&2
  compose logs mosquitto --tail=40 >&2 || true
  return 1
}

verify_mqtt_smoke() {
  echo "==> Comprobación MQTT (auth + \$SYS/broker/uptime) ..."
  if ! compose exec -T mosquitto sh -c \
    'mosquitto_sub -h 127.0.0.1 -p 1883 -u "$MQTT_USER" -P "$MQTT_PASSWORD" -i deploy-check -W 10 -t '"'"'$SYS/broker/uptime'"'"' -C 1 >/dev/null 2>&1'; then
    echo "ERROR: smoke test MQTT falló (credenciales o broker)." >&2
    compose logs mosquitto --tail=30 >&2 || true
    return 1
  fi
  echo "==> MQTT OK"
}

compose() {
  docker compose --env-file "$CRED" "$@"
}

wait_for_api_ready() {
  local url="${NILO_HEALTH_URL:-http://127.0.0.1:8001/health}"
  local max_sec="${NILO_HEALTH_WAIT_SEC:-360}"
  local interval="${NILO_HEALTH_POLL_SEC:-5}"
  local deadline=$((SECONDS + max_sec))
  echo "==> Esperando API lista (Whisper incluido, hasta ${max_sec}s): $url"
  while ((SECONDS < deadline)); do
    if resp="$(curl -sf --max-time 10 "$url" 2>/dev/null)"; then
      if command -v jq >/dev/null 2>&1; then
        if echo "$resp" | jq -e '.ready == true' >/dev/null 2>&1; then
          echo "==> API ready"
          echo "$resp" | jq '{ready, transcription, mongodb, minio}' 2>/dev/null || true
          return 0
        fi
      elif echo "$resp" | grep -q '"ready":true'; then
        echo "==> API ready (sin jq)"
        return 0
      fi
    fi
    sleep "$interval"
  done
  echo "AVISO: timeout esperando /health ready. Revisa: docker compose logs api" >&2
  return 1
}

cmd_deploy() {
  require_compose
  require_credentials
  require_mosquitto_files
  cd "$DIR"
  echo "==> Pull imágenes (api + mosquitto)"
  compose pull
  echo "==> Mosquitto: aplicar compose/config y recrear contenedor"
  compose up -d --force-recreate --no-deps mosquitto
  wait_for_mosquitto_healthy
  verify_mqtt_smoke
  echo "==> API: pull + up (espera mosquitto healthy)"
  compose pull api
  compose up -d --remove-orphans
  wait_for_api_ready || true
  echo "==> Health: curl -s http://127.0.0.1:8001/health | jq ."
  echo "==> MQTT: puerto ${MQTT_PORT:-1883} user ${MQTT_USER:-nilo} (docs/22.mqtt_broker.md)"
}

# systemd mantiene compose en primer plano (Restart=always si cae).
cmd_foreground() {
  require_compose
  require_credentials
  require_mosquitto_files
  cd "$DIR"
  echo "==> Pull ${NILO_API_IMAGE}"
  compose pull api || true
  exec docker compose --env-file "$CRED" up --remove-orphans
}

resolve_docker_compose() {
  if docker compose version >/dev/null 2>&1; then
    echo "docker compose"
  elif command -v docker-compose >/dev/null 2>&1; then
    echo "docker-compose"
  else
    echo "No hay docker compose." >&2
    exit 1
  fi
}

cmd_install_systemd() {
  if [[ "$(id -u)" -ne 0 ]]; then
    echo "Ejecuta: sudo $0 --install-systemd" >&2
    exit 1
  fi
  require_credentials
  local service_user="${SUDO_USER:-root}"
  if [[ "$service_user" == "root" ]]; then
    service_user="${NILO_SERVICE_USER:-root}"
  fi
  if ! groups "$service_user" 2>/dev/null | grep -q '\bdocker\b'; then
    echo "AVISO: $service_user no está en el grupo docker." >&2
  fi
  chmod +x "$DIR/deploy.sh"
  local dc
  dc="$(resolve_docker_compose)"
  local tmp
  tmp="$(mktemp)"
  sed \
    -e "s|@INSTALL_DIR@|${DIR}|g" \
    -e "s|@SERVICE_USER@|${service_user}|g" \
    -e "s|@DOCKER_COMPOSE@|${dc}|g" \
    "$DIR/nilo-api-vm.service" >"$tmp"
  install -m 0644 "$tmp" "$UNIT_DEST"
  rm -f "$tmp"
  systemctl daemon-reload
  systemctl enable "$UNIT_NAME"
  systemctl restart "$UNIT_NAME" || systemctl start "$UNIT_NAME"
  echo "Instalado: $UNIT_NAME (usuario $service_user)"
  echo "  systemctl status $UNIT_NAME"
  echo "  journalctl -u $UNIT_NAME -f"
}

cmd_uninstall_systemd() {
  if [[ "$(id -u)" -ne 0 ]]; then
    echo "Ejecuta: sudo $0 --uninstall-systemd" >&2
    exit 1
  fi
  systemctl stop "$UNIT_NAME" 2>/dev/null || true
  systemctl disable "$UNIT_NAME" 2>/dev/null || true
  rm -f "$UNIT_DEST"
  systemctl daemon-reload
  echo "Desinstalado: $UNIT_NAME"
}

case "${1:-}" in
  --foreground)
    cmd_foreground
    ;;
  --install-systemd)
    cmd_install_systemd
    ;;
  --uninstall-systemd)
    cmd_uninstall_systemd
    ;;
  -h|--help)
    sed -n '2,8p' "$0" | sed 's/^# \?//'
    ;;
  ""|deploy|up)
    cmd_deploy
    ;;
  *)
    echo "Opción desconocida: $1" >&2
    exit 1
    ;;
esac
