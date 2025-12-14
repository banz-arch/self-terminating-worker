#!/bin/bash
# ==============================================================================
# vLLM Podman Setup Script
# ==============================================================================
# Purpose: Setup vLLM as a Podman container with systemd management
# Usage: sudo ./scripts/03-vllm-setup.sh
#
# Prerequisites:
#   - Stage 1 (01-system-upgrade.sh) completed + reboot
#   - Stage 2 (02-nvidia-driver-setup.sh) completed + reboot
#   - nvidia-smi shows GPU correctly
# ==============================================================================

set -e

# Log file configuration
LOG_FILE="/var/log/stw-vllm-setup.log"
exec > >(tee -a "$LOG_FILE")
exec 2>&1

# Configuration (can be overridden via environment variables)
VLLM_VERSION="${VLLM_VERSION:-v0.11.0}"
VLLM_MODEL_ID="${VLLM_MODEL_ID:-mistralai/Ministral-3-8B-Instruct-2512}"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Logging functions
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

# Check root
if [ "$EUID" -ne 0 ]; then
    log_error "Please run as root (sudo ./scripts/03-vllm-setup.sh)"
    exit 1
fi

log_info "Starting vLLM Podman Setup..."
log_info "Configuration:"
echo "  - VLLM_VERSION: ${VLLM_VERSION}"
echo "  - VLLM_MODEL_ID: ${VLLM_MODEL_ID}"
echo ""

# ==============================================================================
# Step 1: Verify GPU
# ==============================================================================
log_info "Step 1/5: Verifying GPU..."

if ! nvidia-smi &>/dev/null; then
    log_error "nvidia-smi failed. Please run 02-nvidia-driver-setup.sh first and reboot."
    exit 1
fi

# Show GPU info
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
log_success "GPU verified"
echo ""

# ==============================================================================
# Step 2: Install Podman
# ==============================================================================
log_info "Step 2/5: Installing Podman..."

dnf install -y podman podman-plugins

log_success "Podman installed"
podman --version
echo ""

# ==============================================================================
# Step 3: Create Podman volume for HuggingFace cache
# ==============================================================================
log_info "Step 3/5: Creating HuggingFace cache volume..."

podman volume create huggingface-cache 2>/dev/null || log_info "Volume already exists"

log_success "Volume ready"
echo ""

# ==============================================================================
# Step 4: Pull vLLM image
# ==============================================================================
log_info "Step 4/5: Pulling vLLM image ${VLLM_VERSION} (this may take a while)..."

podman pull "docker.io/vllm/vllm-openai:${VLLM_VERSION}"

log_success "vLLM image pulled (${VLLM_VERSION})"
echo ""

# ==============================================================================
# Step 5: Install and enable systemd services
# ==============================================================================
log_info "Step 5/5: Installing systemd services..."

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Install nvidia-uvm.service (creates /dev/nvidia-uvm on boot)
if [ ! -f "$PROJECT_ROOT/systemd/nvidia-uvm.service" ]; then
    log_error "nvidia-uvm.service not found at $PROJECT_ROOT/systemd/nvidia-uvm.service"
    exit 1
fi
cp "$PROJECT_ROOT/systemd/nvidia-uvm.service" /etc/systemd/system/
log_success "nvidia-uvm.service installed"

# Install vllm.service
if [ ! -f "$PROJECT_ROOT/systemd/vllm.service" ]; then
    log_error "vllm.service not found at $PROJECT_ROOT/systemd/vllm.service"
    exit 1
fi
cp "$PROJECT_ROOT/systemd/vllm.service" /etc/systemd/system/
log_success "vllm.service installed"

# Reload and enable
systemctl daemon-reload
systemctl enable nvidia-uvm vllm

log_success "Systemd services enabled"
echo ""

# ==============================================================================
# Summary
# ==============================================================================
echo "=============================================="
echo "vLLM Podman Setup Complete"
echo "=============================================="
log_success "vLLM is ready to start!"
echo ""
log_info "Installed components:"
echo "  - Podman: $(podman --version)"
echo "  - vLLM image: docker.io/vllm/vllm-openai:${VLLM_VERSION}"
echo "  - Model: ${VLLM_MODEL_ID}"
echo "  - Systemd service: /etc/systemd/system/vllm.service"
echo "  - HuggingFace cache volume: huggingface-cache"
echo ""
log_info "Next steps:"
echo "  1. Start vLLM: sudo systemctl start vllm"
echo "  2. Watch logs: sudo journalctl -u vllm -f"
echo "  3. Wait for model download (~5-10 min first time)"
echo "  4. Test: curl http://localhost:8000/health"
echo ""
log_warning "Note: First startup will download the model (~15GB)."
log_warning "This may take 5-10 minutes depending on network speed."
echo "=============================================="
