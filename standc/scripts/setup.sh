#!/usr/bin/env bash
# One-time installation inside WSL Ubuntu: git, zip, Node.js 22, Docker Engine.
# Run:  bash scripts/setup.sh      (asks for the Ubuntu password once)
set -e
. "$(dirname "$0")/common.sh"
say "Встановлення пакетів (потрібен пароль Ubuntu)"
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl git zip unzip procps util-linux
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  say "Node.js 22"
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi
ok "node $(node -v)"
if ! command -v docker >/dev/null; then
  say "Docker Engine"
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo usermod -aG docker "$USER" || true
if [ "$(ps -p 1 -o comm=)" != systemd ]; then
  warn "systemd вимкнено – вмикаю в /etc/wsl.conf"
  printf '[boot]\nsystemd=true\n' | sudo tee /etc/wsl.conf >/dev/null
  NEED_RESTART=1
fi
sudo systemctl enable --now docker 2>/dev/null || true
say "Готово"
echo "Тепер закрийте це вікно Ubuntu, у PowerShell виконайте:  wsl --shutdown"
echo "потім знову відкрийте Ubuntu і запустіть:  cd ~/qn-mfe/standc && bash scripts/check.sh"
