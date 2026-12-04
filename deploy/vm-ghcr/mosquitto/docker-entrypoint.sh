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

# El daemon corre como usuario mosquitto; sin chown no puede leer passwordfile/acl.
if id mosquitto >/dev/null 2>&1; then
  chown -R mosquitto:mosquitto "${DATA}"
fi
chmod 700 "${DATA}"
chmod 600 "${PASSFILE}" "${ACL}"

exec /usr/sbin/mosquitto -c /mosquitto/config/mosquitto.conf