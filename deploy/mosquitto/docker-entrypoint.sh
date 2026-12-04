#!/bin/sh
set -eu

USER="${MQTT_USER:-nilo}"
PASS="${MQTT_PASSWORD:-nilo}"
DATA="/mosquitto/data"
PASSFILE="${DATA}/passwordfile"
ACL="${DATA}/acl"

mkdir -p "${DATA}"

if [ ! -f "${PASSFILE}" ]; then
  echo "Creating MQTT password file for user '${USER}'"
  mosquitto_passwd -b -c "${PASSFILE}" "${USER}" "${PASS}"
elif ! mosquitto_passwd -b "${PASSFILE}" "${USER}" "${PASS}" 2>/dev/null; then
  mosquitto_passwd -b "${PASSFILE}" "${USER}" "${PASS}"
fi

cat > "${ACL}" <<EOF
user ${USER}
topic readwrite #
topic read \$SYS/#
EOF

exec /usr/sbin/mosquitto -c /mosquitto/config/mosquitto.conf