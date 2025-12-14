#!/bin/bash
# ==============================================================================
# Self-Terminating Worker - NVIDIA Driver Setup Script (Stage 2)
# ==============================================================================
# Purpose: Install NVIDIA GPU driver and Container Toolkit
# Usage: sudo ./scripts/02-nvidia-driver-setup.sh
#
# Based on: llamastack-demo/scripts/02-nvidia-driver-setup.sh
#
# Prerequisites:
#   - Stage 1 (01-system-upgrade.sh) completed
#   - System rebooted after Stage 1 (to load new kernel)
#
# This script must be run AFTER system reboot from Stage 1
# Another reboot is required after this script completes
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
    log_error "Please run with sudo: sudo ./scripts/02-nvidia-driver-setup.sh"
    exit 1
fi

LOG_FILE="/var/log/stw-nvidia-driver.log"
exec > >(tee -a "$LOG_FILE")
exec 2>&1

log_info "Starting NVIDIA driver installation (Stage 2)..."
log_info "Log file: $LOG_FILE"
echo ""

# ==============================================================================
# Step 1: Verify GPU Detection
# ==============================================================================
log_info "Step 1/6: Verifying NVIDIA GPU detection..."

if ! lspci | grep -i nvidia > /dev/null; then
    log_error "No NVIDIA GPU detected!"
    log_error "This script requires an NVIDIA GPU"
    log_error "For PoC without GPU, use: ./scripts/04-deploy-worker.sh with DUMMY_MODE=true"
    exit 1
fi

log_success "NVIDIA GPU detected:"
lspci | grep -i nvidia
echo ""

# ==============================================================================
# Step 2: Install Kernel Development Tools
# ==============================================================================
log_info "Step 2/6: Installing kernel headers and development tools..."
log_info "Current kernel: $(uname -r)"

dnf install -y \
    kernel-devel-$(uname -r) \
    kernel-headers-$(uname -r) \
    dkms \
    acpid \
    libglvnd-glx \
    libglvnd-opengl \
    libglvnd-devel \
    pkgconfig

log_success "Kernel development tools installed"
echo ""

# ==============================================================================
# Step 3: Install NVIDIA Driver
# ==============================================================================
log_info "Step 3/6: Installing NVIDIA open-source driver..."

# Enable NVIDIA driver module (may fail on AWS RHUI, continue anyway)
log_info "Attempting to enable nvidia-driver:open-dkms module..."
dnf module enable nvidia-driver:open-dkms -y 2>/dev/null || \
    log_warning "nvidia-driver:open-dkms module not available (will try direct install)"

# Install NVIDIA driver
log_info "Installing nvidia-open driver package..."
dnf install -y nvidia-open nvidia-modprobe

log_success "NVIDIA driver installed"
echo ""

# ==============================================================================
# Step 4: Install NVIDIA Container Toolkit
# ==============================================================================
log_info "Step 4/6: Installing NVIDIA Container Toolkit..."

# Add NVIDIA Container Toolkit repository (in case not added in Stage 1)
log_info "Adding NVIDIA Container Toolkit repository..."
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/rpm/nvidia-container-toolkit.repo | \
    tee /etc/yum.repos.d/nvidia-container-toolkit.repo > /dev/null

# Install Container Toolkit (pin version for RHEL 9 compatibility)
log_info "Installing nvidia-container-toolkit (version 1.17.8-1)..."
dnf install -y \
    nvidia-container-toolkit-1.17.8-1 \
    nvidia-container-toolkit-base-1.17.8-1 \
    libnvidia-container-tools-1.17.8-1 \
    libnvidia-container1-1.17.8-1

log_success "NVIDIA Container Toolkit installed"
echo ""

# ==============================================================================
# Step 5: Generate CDI Configuration
# ==============================================================================
log_info "Step 5/6: Generating NVIDIA CDI specification..."

# Create CDI directory
mkdir -p /etc/cdi

# Generate CDI specs (may fail before reboot, that's OK)
if nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml 2>/dev/null; then
    # Fix NVIDIA_VISIBLE_DEVICES=void bug (common nvidia-ctk issue)
    log_info "Applying CDI bug fix..."
    sed -i 's/NVIDIA_VISIBLE_DEVICES=void/NVIDIA_VISIBLE_DEVICES=all/g' /etc/cdi/nvidia.yaml
    log_success "CDI configuration generated and fixed"
else
    log_warning "CDI generation skipped (will succeed after reboot)"
fi
echo ""

# ==============================================================================
# Step 6: Initialize NVIDIA UVM Device
# ==============================================================================
log_info "Step 6/6: Initializing NVIDIA UVM device..."

nvidia-modprobe -u -c=0 2>/dev/null || \
    log_warning "nvidia-modprobe failed (will succeed after reboot)"

log_success "NVIDIA setup attempted"
echo ""

# ==============================================================================
# Completion Message
# ==============================================================================
echo ""
log_success "==============================================="
log_success "Stage 2: NVIDIA Driver Setup COMPLETED"
log_success "==============================================="
echo ""
log_warning "IMPORTANT: You MUST reboot to activate the NVIDIA driver"
echo ""
echo "After reboot:"
echo "  1. Verify GPU: ./scripts/03-verify-gpu.sh"
echo "  2. Deploy worker: ./scripts/04-deploy-worker.sh"
echo ""
log_info "To reboot now: sudo reboot"
echo ""
log_info "Log file: $LOG_FILE"
echo "==============================================="
