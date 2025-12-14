#!/bin/bash
# ==============================================================================
# Self-Terminating Worker - System Upgrade Script (Stage 1)
# ==============================================================================
# Purpose: Prepare the system for GPU driver installation or PoC deployment
# Usage: sudo ./scripts/01-system-upgrade.sh
#
# Based on: llamastack-demo/scripts/01-system-upgrade.sh
#
# This script prepares the system for NVIDIA driver installation (Stage 2)
# or can be used standalone for PoC without GPU (DUMMY_MODE=true)
#
# Must be run as root, followed by manual reboot (if kernel updated)
# ==============================================================================

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Prerequisite checks
if [ "$EUID" -ne 0 ]; then
    log_error "Please run with sudo: sudo ./scripts/01-system-upgrade.sh"
    exit 1
fi

LOG_FILE="/var/log/stw-system-upgrade.log"
exec > >(tee -a "$LOG_FILE")
exec 2>&1

log_info "Starting system upgrade (Stage 1)..."
log_info "Log file: $LOG_FILE"
echo ""

# ==============================================================================
# Step 1: System Update
# ==============================================================================
log_info "Step 1/6: Upgrading all system packages (including kernel)..."

# Record kernel version before upgrade
KERNEL_BEFORE=$(uname -r)
log_info "Current kernel: $KERNEL_BEFORE"

dnf upgrade -y

log_success "System packages upgraded"
echo ""

# ==============================================================================
# Step 2: Repository Configuration
# ==============================================================================
log_info "Step 2/6: Configuring repositories..."

# Enable CodeReady Builder (optional, for some build dependencies)
log_info "Attempting to enable CodeReady Builder repository..."
dnf config-manager --set-enabled rhel-9-codeready-builder-rhui-rpms 2>/dev/null || \
    dnf config-manager --set-enabled crb 2>/dev/null || \
    dnf config-manager --set-enabled codeready-builder-for-rhel-9-$(arch)-rpms 2>/dev/null || \
    log_warning "CodeReady Builder repository not available (not critical)"

# Install EPEL repository
log_info "Installing EPEL repository..."
dnf install -y https://dl.fedoraproject.org/pub/epel/epel-release-latest-9.noarch.rpm 2>/dev/null || \
    dnf install -y epel-release 2>/dev/null || \
    log_warning "EPEL installation failed (not critical)"

# Add NVIDIA CUDA repository (prepare for Stage 2)
log_info "Adding NVIDIA CUDA repository..."
curl -fsSL http://developer.download.nvidia.com/compute/cuda/repos/rhel9/$(uname -i)/cuda-rhel9.repo | \
    tee /etc/yum.repos.d/cuda-rhel9.repo > /dev/null

log_success "Repositories configured"
echo ""

# ==============================================================================
# Step 3: Install Basic Tools
# ==============================================================================
log_info "Step 3/6: Installing basic development tools..."

dnf install -y \
    python3 \
    python3-pip \
    python3-devel \
    gcc \
    make \
    curl \
    wget \
    git \
    vim \
    tmux \
    jq

# Upgrade pip
python3 -m pip install --upgrade pip

# Install Python 3.11 (required for worker venv - uv sync --python /usr/bin/python3.11)
log_info "Installing Python 3.11..."
dnf install -y python3.11
log_success "Python 3.11 installed"

log_success "Basic tools installed"
log_info "Python version: $(python3 --version)"
log_info "Python 3.11 version: $(python3.11 --version)"
log_info "pip version: $(pip3 --version)"
echo ""

# ==============================================================================
# Step 4: Configure SELinux for Containers (optional)
# ==============================================================================
log_info "Step 4/6: Configuring SELinux for container GPU access..."

setsebool -P container_use_devices on 2>/dev/null || \
    log_warning "SELinux boolean 'container_use_devices' not defined (may not be needed)"

log_success "SELinux configuration completed"
echo ""

# ==============================================================================
# Step 5: Set Timezone
# ==============================================================================
log_info "Step 5/6: Setting timezone to Asia/Tokyo..."

timedatectl set-timezone Asia/Tokyo

log_success "Timezone set: $(timedatectl | grep 'Time zone' | awk '{print $3}')"
echo ""

# ==============================================================================
# Step 6: Create /opt/stw directory for worker deployment
# ==============================================================================
log_info "Step 6/6: Creating /opt/stw directory..."

mkdir -p /opt/stw
chown ec2-user:ec2-user /opt/stw

log_success "/opt/stw created with ec2-user ownership"
echo ""

# ==============================================================================
# Check if kernel was updated
# ==============================================================================
NEWEST_KERNEL=$(rpm -q kernel --last | head -n1 | awk '{print $1}' | sed 's/kernel-//')
KERNEL_UPDATED=false

if [ "$KERNEL_BEFORE" != "$NEWEST_KERNEL" ]; then
    KERNEL_UPDATED=true
    log_warning "Kernel was updated: $KERNEL_BEFORE -> $NEWEST_KERNEL"
fi

# ==============================================================================
# Completion Message
# ==============================================================================
echo ""
log_success "==============================================="
log_success "Stage 1: System Upgrade COMPLETED"
log_success "==============================================="
echo ""

if [ "$KERNEL_UPDATED" = true ]; then
    log_warning "IMPORTANT: Kernel was updated!"
    log_warning "You MUST reboot before proceeding to Stage 2"
    echo ""
    echo "After reboot, run:"
    echo "    sudo ./scripts/02-nvidia-driver-setup.sh"
    echo ""
    log_info "To reboot now: sudo reboot"
else
    log_info "Kernel was NOT updated (already latest)"
    log_info "You may proceed without reboot"
    echo ""
    echo "Next step:"
    echo "    sudo ./scripts/02-nvidia-driver-setup.sh"
fi

echo ""
log_info "Log file: $LOG_FILE"
echo "==============================================="
