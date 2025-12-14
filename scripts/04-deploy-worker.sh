#!/bin/bash
# ==============================================================================
# Self-Terminating Worker Deployment Script
# ==============================================================================
# Purpose: Deploy the translation worker on EC2
# Usage: /opt/stw/scripts/04-deploy-worker.sh
#
# Prerequisites:
#   - Stage 1 (01-system-upgrade.sh) completed + reboot
#   - Stage 2 (02-nvidia-driver-setup.sh) completed + reboot
#   - Stage 3 (03-vllm-setup.sh) completed + vllm service started
#   - Project files transferred via scp directly to /opt/stw/
#   - systemd/worker.env configured (copy from worker.env.template)
# ==============================================================================

set -e

# Configuration
DEPLOY_DIR="/opt/stw"
SERVICE_FILE="/etc/systemd/system/translation-worker.service"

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

log_info "Starting Worker Deployment..."
log_info "Deploy directory: $DEPLOY_DIR"
echo ""

# ==============================================================================
# Step 1: Verify source files
# ==============================================================================
log_info "Step 1/4: Verifying source files..."

if [ ! -f "$DEPLOY_DIR/src/worker/worker.py" ]; then
    log_error "worker.py not found at $DEPLOY_DIR/src/worker/worker.py"
    log_error "Please ensure project files are transferred via: scp -r . ec2-user@<IP>:/opt/stw/"
    exit 1
fi

if [ ! -f "$DEPLOY_DIR/src/worker/pyproject.toml" ]; then
    log_error "pyproject.toml not found"
    exit 1
fi

if [ ! -f "$DEPLOY_DIR/systemd/translation-worker.service" ]; then
    log_error "translation-worker.service not found"
    exit 1
fi

if [ ! -f "$DEPLOY_DIR/systemd/worker.env" ]; then
    log_error "worker.env not found at $DEPLOY_DIR/systemd/worker.env"
    log_error "Copy from worker.env.template and configure before deploying"
    exit 1
fi

log_success "Source files verified"
echo ""

# ==============================================================================
# Step 2: Install uv
# ==============================================================================
log_info "Step 2/4: Installing uv..."

if ! command -v uv &> /dev/null; then
    log_info "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
    log_success "uv installed"
else
    export PATH="$HOME/.local/bin:$PATH"
    log_info "uv is already installed"
fi
echo ""

# ==============================================================================
# Step 3: Install Python dependencies
# ==============================================================================
log_info "Step 3/4: Installing Python dependencies..."

# Copy pyproject.toml for uv sync
cp "$DEPLOY_DIR/src/worker/pyproject.toml" "$DEPLOY_DIR/"

# Install Python dependencies
cd "$DEPLOY_DIR"
uv sync --python /usr/bin/python3.11

log_success "Python dependencies installed"
log_info "Virtual environment: $DEPLOY_DIR/.venv"
echo ""

# ==============================================================================
# Step 4: Install and configure systemd service
# ==============================================================================
log_info "Step 4/4: Installing systemd service..."

sudo cp "$DEPLOY_DIR/systemd/translation-worker.service" "$SERVICE_FILE"
sudo systemctl daemon-reload
sudo systemctl enable translation-worker

log_success "Systemd configured"
echo ""

# ==============================================================================
# Summary
# ==============================================================================
echo "=============================================="
echo "Worker Deployment Complete"
echo "=============================================="
log_success "Translation worker deployed successfully!"
echo ""
log_info "All files in: $DEPLOY_DIR/"
echo "  - src/worker/worker.py"
echo "  - systemd/worker.env"
echo "  - .venv/"
echo ""
log_info "Next steps:"
echo "  1. Verify vLLM is running: sudo systemctl status vllm"
echo "  2. Start worker: sudo systemctl start translation-worker"
echo "  3. Check logs: sudo journalctl -u translation-worker -f"
echo ""
log_info "Test the setup:"
echo "  curl http://localhost:8000/health"
echo "  sudo systemctl status translation-worker"
echo "=============================================="
