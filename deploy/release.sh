#!/bin/bash
set -euo pipefail

SHA=${1:?usage: release.sh <commit>}
BASE=/opt/coruscant-health
APP=$BASE/app
VENV=$BASE/venv
PREVIOUS=$(cat "$BASE/current" 2>/dev/null || true)

as_app() {
  runuser -u cha -- env $(grep -v '^#' /etc/coruscant-health/env | xargs) APP_VERSION="$SHA" "$@"
}

healthy() {
  for _ in $(seq 1 20); do
    if curl -fsS -H "Host: 127.0.0.1" http://127.0.0.1:8000/health/ >/dev/null; then
      return 0
    fi
    sleep 2
  done
  return 1
}

build() {
  cd "$APP"
  as_app "$VENV/bin/pip" install --quiet --disable-pip-version-check -r requirements.txt
  as_app "$VENV/bin/python" manage.py migrate --noinput
  as_app "$VENV/bin/python" manage.py collectstatic --noinput --verbosity 0
  as_app "$VENV/bin/python" manage.py check --deploy --fail-level ERROR
}

install_units() {
  install -m 644 "$APP/deploy/coruscant-health.service" /etc/systemd/system/
  install -m 644 "$APP/deploy/coruscant-health-demo-reset.service" /etc/systemd/system/
  install -m 644 "$APP/deploy/coruscant-health-demo-reset.timer" /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable --quiet coruscant-health coruscant-health-demo-reset.timer
  systemctl start coruscant-health-demo-reset.timer
}

echo "Releasing $SHA (previous: ${PREVIOUS:-none})"
build
as_app "$VENV/bin/python" manage.py seed_demo
install_units
echo "APP_VERSION=$SHA" > /etc/coruscant-health/version.env
systemctl restart coruscant-health

if healthy; then
  echo "$SHA" > "$BASE/current"
  echo "Release $SHA is live"
  exit 0
fi

echo "Health check failed for $SHA" >&2
journalctl -u coruscant-health -n 40 --no-pager >&2 || true
if [ -n "$PREVIOUS" ]; then
  echo "Rolling back to $PREVIOUS" >&2
  runuser -u cha -- git -C "$APP" checkout --quiet --force --detach "$PREVIOUS"
  SHA=$PREVIOUS
  build
  echo "APP_VERSION=$PREVIOUS" > /etc/coruscant-health/version.env
  systemctl restart coruscant-health
  healthy && echo "Rolled back to $PREVIOUS" >&2
fi
exit 1
