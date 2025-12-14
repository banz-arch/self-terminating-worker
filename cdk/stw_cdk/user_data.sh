#!/bin/bash
# ==============================================================================
# Self-Terminating Worker - User Data Script (Minimal)
# ==============================================================================
# This script runs on first boot to prepare the EC2 instance.
# Full setup is done via scp/ssh after CDK deploy.
# ==============================================================================

set -e

# Log function
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a /var/log/user-data.log
}

log "Starting User Data script..."

# System update
log "Updating system packages..."
dnf update -y

# Install basic tools
log "Installing basic tools..."
dnf install -y \
    git \
    curl \
    wget \
    python3 \
    python3-pip \
    jq \
    vim \
    tmux

# Create working directory
log "Creating working directory..."
mkdir -p /home/ec2-user/stw
chown -R ec2-user:ec2-user /home/ec2-user/stw

# Set timezone to JST
log "Setting timezone to Asia/Tokyo..."
timedatectl set-timezone Asia/Tokyo

log "User Data script completed successfully!"
log "Next steps:"
log "  1. scp project files to ~/stw/"
log "  2. Run setup script: sudo ./scripts/01-system-upgrade.sh && sudo reboot"
log "  3. After reboot: sudo ./scripts/02-nvidia-driver-setup.sh && sudo reboot"
log "  4. Verify GPU: ./scripts/03-verify-gpu.sh"
log "  5. Deploy worker: ./scripts/04-deploy-worker.sh"
