#!/bin/bash
set -euo pipefail

ENV_FILE="${ENV_FILE:-$(dirname "$0")/.env}"
if [ -f "$ENV_FILE" ]; then
  set -a
  . "$ENV_FILE"
  set +a
fi
DOMAIN="${SITE_DOMAIN:?set SITE_DOMAIN in deploy/.env}"
REPO="${REPO_URL:?set REPO_URL in deploy/.env}"
BASE=/opt/coruscant-health
DATA=/var/lib/coruscant-health
export DEBIAN_FRONTEND=noninteractive

apt-get update -q
apt-get install -y -q python3-venv python3-dev build-essential libpq-dev postgresql git curl \
  debian-keyring debian-archive-keyring apt-transport-https gnupg unattended-upgrades

curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
apt-get update -q
apt-get install -y -q caddy

if [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

id cha >/dev/null 2>&1 || useradd --system --create-home --home-dir "$BASE" --shell /usr/sbin/nologin cha
install -d -o cha -g cha -m 700 "$DATA" "$DATA/documents"
install -d -o root -g root -m 755 /etc/coruscant-health

if [ ! -f /etc/coruscant-health/env ]; then
  DB_PASSWORD=$(openssl rand -hex 24)
  sudo -u postgres psql -q -c "CREATE ROLE cha LOGIN PASSWORD '$DB_PASSWORD';"
  sudo -u postgres psql -q -c "CREATE DATABASE coruscant_health OWNER cha;"
  SECRET=$(openssl rand -base64 48 | tr -d '\n=+/')
  DOC_KEY=$(python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())")
  umask 077
  cat > /etc/coruscant-health/env <<ENV
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=$SECRET
DJANGO_ALLOWED_HOSTS=$DOMAIN,127.0.0.1,localhost
DJANGO_CSRF_TRUSTED_ORIGINS=https://$DOMAIN
DATABASE_URL=postgres://cha:$DB_PASSWORD@127.0.0.1:5432/coruscant_health
DOCUMENT_ENCRYPTION_KEYS=k1:$DOC_KEY
DOCUMENT_STORAGE_DIR=$DATA/documents
ENV
  umask 022
fi
chown root:cha /etc/coruscant-health/env
chmod 640 /etc/coruscant-health/env
echo "APP_VERSION=none" > /etc/coruscant-health/version.env

runuser -u cha -- python3 -m venv "$BASE/venv"

cat > /usr/local/bin/cha-deploy <<SCRIPT
#!/bin/bash
set -euo pipefail
SHA=\${1:?usage: cha-deploy <commit>}
APP=$BASE/app
[ -d "\$APP/.git" ] || runuser -u cha -- git clone --quiet $REPO "\$APP"
runuser -u cha -- git -C "\$APP" fetch --quiet --force origin
runuser -u cha -- git -C "\$APP" checkout --quiet --force --detach "\$SHA"
exec bash "\$APP/deploy/release.sh" "\$SHA"
SCRIPT
chmod 755 /usr/local/bin/cha-deploy

cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	encode zstd gzip
	request_body {
		max_size 20MB
	}
	header -Server
	reverse_proxy 127.0.0.1:8000
}
CADDY
systemctl enable --now caddy
systemctl reload caddy

touch "$BASE/.setup-done"
