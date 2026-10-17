#!/usr/bin/env bash
set -euo pipefail

# 1. Clean up any previous misconfigured docker repository entries
sudo rm -f /etc/apt/sources.list.d/docker.list

# 2. Update package index and install prerequisite packages
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg

# 3. Add Docker's official GPG key for Debian
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

# 4. Add the Docker repository using the 'bookworm' fallback channel for Debian
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian \
  bookworm stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

# 5. Update APT package index with the new repository
sudo apt-get update

# 6. Install Docker Engine, CLI, Containerd, Buildx, and Docker Compose
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# 7. Configure current user permissions to run Docker without sudo
sudo groupadd -f docker
sudo usermod -aG docker "$USER"

# 8. Verify the Docker installation
sudo docker run hello-world

echo "Docker installation complete. Log out and back in (or run 'newgrp docker') to use docker without 'sudo'."