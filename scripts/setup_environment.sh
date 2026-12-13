#!/bin/bash

# Aurora CloudBank Environment Setup Script
# Prevents dependency conflicts and ensures clean builds

set -euo pipefail

echo "🌟 Aurora CloudBank Environment Setup"
echo "===================================="

# Configuration
PYTHON_VERSION="3.12"
VENV_DIR=".venv"
REQUIREMENTS_FILE="requirements-lock.txt"
BACKUP_DIR=".backup"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${BLUE}ℹ️ $1${NC}"
}

log_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

log_warning() {
    echo -e "${YELLOW}⚠️ $1${NC}"
}

log_error() {
    echo -e "${RED}❌ $1${NC}"
}

# Function to check Python version
check_python_version() {
    log_info "Checking Python version..."

    if ! command -v python3 &> /dev/null; then
        log_error "Python 3 is not installed"
        return 1
    fi

    CURRENT_VERSION=$(python3 --version | cut -d' ' -f2 | cut -d'.' -f1,2)
    if [[ "$CURRENT_VERSION" != "$PYTHON_VERSION" ]]; then
        log_warning "Expected Python $PYTHON_VERSION, found $CURRENT_VERSION"
    fi

    log_success "Python version: $(python3 --version)"
}

# Function to create clean virtual environment (#465)
# A .venv that exists but cannot be activated is repaired with `venv --clear`, which empties the
# directory in place, so it also works when .venv is a busy mount point that `rm -rf` cannot remove.
# If .venv is not writable (e.g. root-owned), fall back to .venv.local and say so; never silently
# continue on user-site installs.
create_venv() {
    local target="$1"
    python3 -m venv --clear "$target" 2>/dev/null && [[ -f "$target/bin/activate" ]]
}

setup_venv() {
    log_info "Setting up virtual environment..."

    if [[ -d "$VENV_DIR" ]] && [[ -f "$VENV_DIR/bin/activate" ]] && source "$VENV_DIR/bin/activate" 2>/dev/null; then
        log_info "Virtual environment already exists and is functional"
        deactivate 2>/dev/null || true
        return 0
    fi

    if [[ -d "$VENV_DIR" ]]; then
        log_warning "Repairing corrupted virtual environment in $VENV_DIR"
    fi
    if ! create_venv "$VENV_DIR"; then
        log_warning "$VENV_DIR is not writable (owner: $(stat -c %U "$VENV_DIR" 2>/dev/null || echo unknown))."
        log_warning "Fix with: sudo chown -R \"\$(id -u):\$(id -g)\" $VENV_DIR   (then re-run make setup)"
        VENV_DIR="${VENV_FALLBACK_DIR:-.venv.local}"
        log_warning "Falling back to $VENV_DIR for this setup"
        create_venv "$VENV_DIR" || { log_error "Could not create a virtual environment in $VENV_DIR"; return 1; }
    fi

    # shellcheck disable=SC1091
    source "$VENV_DIR/bin/activate"
    if ! python -c 'import sys; sys.exit(0 if sys.prefix != sys.base_prefix else 1)'; then
        log_error "Activation of $VENV_DIR did not switch interpreters; refusing to continue on system Python"
        return 1
    fi

    if [[ "${SKIP_PIP_UPGRADE:-0}" != "1" ]]; then
        pip install --upgrade pip
    fi

    log_success "Virtual environment created and activated ($VENV_DIR)"
}

# Function to backup current state
backup_state() {
    log_info "Backing up current state..."

    mkdir -p "$BACKUP_DIR/requirements"
    mkdir -p "$BACKUP_DIR/venv"

    # Backup requirements files
    for file in requirements.txt requirements-lock.txt pyproject.toml; do
        if [[ -f "$file" ]]; then
            cp "$file" "$BACKUP_DIR/requirements/$file.$(date +%Y%m%d_%H%M%S)"
            log_success "Backed up $file"
        fi
    done

    # Create freeze of current environment if it exists
    if [[ -d "$VENV_DIR" ]] && source "$VENV_DIR/bin/activate" 2>/dev/null; then
        pip freeze > "$BACKUP_DIR/requirements/pip_freeze.$(date +%Y%m%d_%H%M%S).txt"
        deactivate
        log_success "Backed up current pip freeze"
    fi
}

# Function to validate dependencies
validate_dependencies() {
    log_info "Validating dependencies..."

    if [[ -f "scripts/validate_dependencies.py" ]]; then
        if python scripts/validate_dependencies.py; then
            log_success "Dependency validation passed"
            return 0
        else
            log_error "Dependency validation failed"
            return 1
        fi
    else
        log_warning "Dependency validator not found, skipping validation"
        return 0
    fi
}

# Function to install dependencies
install_dependencies() {
    log_info "Installing dependencies..."

    source "$VENV_DIR/bin/activate"

    # Fallback to requirements.txt when lock file is missing
    if [[ ! -f "$REQUIREMENTS_FILE" ]]; then
        log_warning "Lock file $REQUIREMENTS_FILE not found; falling back to requirements.txt"
        REQUIREMENTS_FILE="requirements.txt"
    fi

    # Test dependency resolution first
    if pip install -r "$REQUIREMENTS_FILE" --dry-run; then
        log_success "Dependency resolution test passed"
    else
        log_error "Dependency resolution failed - check for conflicts"
        return 1
    fi

    # Install dependencies
    pip install -r "$REQUIREMENTS_FILE"

    # Optionally install development/testing dependencies
    if [[ -f "requirements-dev.txt" ]]; then
        log_info "Installing development dependencies from requirements-dev.txt..."
        pip install -r requirements-dev.txt || log_warning "Development dependency installation encountered issues"
    fi

    # Verify installation
    pip check

    log_success "Dependencies installed successfully"
}

# Function to verify Aurora functionality
verify_aurora() {
    log_info "Verifying Aurora CloudBank functionality..."

    source "$VENV_DIR/bin/activate"

    # Test critical imports
    python3 -c "
import fastapi
import httpx
import pandas
import numpy
print('✅ Core dependencies loaded successfully')
print(f'FastAPI: {fastapi.__version__}')
print(f'httpx: {httpx.__version__}')
print(f'pandas: {pandas.__version__}')
" || {
        log_error "Core dependency verification failed"
        return 1
    }

    # Test Aurora symbolic manifest
    if [[ -f "scripts/symbolic_manifest.py" ]]; then
        python scripts/symbolic_manifest.py --help-aurora > /dev/null || {
            log_warning "Aurora symbolic manifest test failed"
        }
    fi

    log_success "Aurora verification completed"
}

# Function to create environment status file
create_status_file() {
    source "$VENV_DIR/bin/activate"
    pip_version="$(pip --version | sed -E 's|^(pip [^ ]+) from .+ \(python ([^)]+)\)$|\1 (python \2)|')"
    cat > ".env_status.json" << EOF
{
    "setup_date": "$(date -Iseconds)",
    "python_version": "$(python --version)",
    "pip_version": "$pip_version",
    "requirements_file": "$REQUIREMENTS_FILE",
    "venv_path": "$VENV_DIR",
    "status": "ready",
    "validation_passed": true
}
EOF
    deactivate 2>/dev/null || true
    log_success "Environment status file created"
}

# Main execution
main() {
    echo

    # Check prerequisites
    check_python_version || exit 1

    # Backup current state
    backup_state

    # Setup clean environment
    setup_venv || exit 1

    # Validate dependencies before installation
    validate_dependencies || exit 1

    # Install dependencies
    install_dependencies || exit 1

    # Verify Aurora functionality
    verify_aurora || exit 1

    # Create status file
    create_status_file

    echo
    log_success "Aurora CloudBank environment setup completed successfully!"
    log_info "To activate the environment: source $VENV_DIR/bin/activate"
    echo
}

# Run main function (skipped when sourced, so tests can call individual functions)
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
