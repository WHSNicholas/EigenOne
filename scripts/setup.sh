#!/bin/bash
# ============================================================================
# Personal Finance - Setup Script
# ============================================================================
# This script installs system dependencies and configures the environment
# for the Personal Finance application.
#
# Usage:
#   ./scripts/setup.sh           # Full setup
#   ./scripts/setup.sh --check   # Check dependencies only
# ============================================================================

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Detect OS
detect_os() {
    case "$(uname -s)" in
        Darwin*)    echo "macos" ;;
        Linux*)     echo "linux" ;;
        *)          echo "unknown" ;;
    esac
}

OS=$(detect_os)

print_header() {
    echo ""
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${BLUE}  $1${NC}"
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
}

print_step() {
    echo -e "${YELLOW}▶${NC} $1"
}

print_success() {
    echo -e "${GREEN}✓${NC} $1"
}

print_error() {
    echo -e "${RED}✗${NC} $1"
}

print_info() {
    echo -e "${BLUE}ℹ${NC} $1"
}

# ============================================================================
# System Dependencies
# ============================================================================

check_brew() {
    if command -v brew &> /dev/null; then
        print_success "Homebrew is installed"
        return 0
    else
        print_error "Homebrew is not installed"
        return 1
    fi
}

install_brew() {
    print_step "Installing Homebrew..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
}

# WeasyPrint system dependencies (for PDF generation)
WEASYPRINT_DEPS=(
    "pango"
    "cairo"
    "gdk-pixbuf"
    "libffi"
    "gobject-introspection"
)

check_weasyprint_deps() {
    local missing=()
    for dep in "${WEASYPRINT_DEPS[@]}"; do
        if brew list "$dep" &> /dev/null; then
            print_success "$dep is installed"
        else
            print_error "$dep is not installed"
            missing+=("$dep")
        fi
    done

    if [ ${#missing[@]} -eq 0 ]; then
        return 0
    else
        echo "${missing[@]}"
        return 1
    fi
}

install_weasyprint_deps() {
    print_step "Installing WeasyPrint system dependencies..."
    for dep in "${WEASYPRINT_DEPS[@]}"; do
        if ! brew list "$dep" &> /dev/null; then
            print_step "Installing $dep..."
            brew install "$dep"
        fi
    done
    print_success "WeasyPrint dependencies installed"
}

# ============================================================================
# Environment Configuration
# ============================================================================

SHELL_PROFILE=""

detect_shell_profile() {
    if [ -n "$ZSH_VERSION" ] || [ "$SHELL" = "/bin/zsh" ]; then
        SHELL_PROFILE="$HOME/.zshrc"
    elif [ -n "$BASH_VERSION" ] || [ "$SHELL" = "/bin/bash" ]; then
        SHELL_PROFILE="$HOME/.bashrc"
    else
        SHELL_PROFILE="$HOME/.profile"
    fi
}

check_direnv() {
    if command -v direnv &> /dev/null; then
        print_success "direnv is installed"
        return 0
    else
        print_error "direnv is not installed"
        return 1
    fi
}

check_direnv_hook() {
    if grep -q "direnv hook" "$SHELL_PROFILE" 2>/dev/null; then
        print_success "direnv hook is configured in $SHELL_PROFILE"
        return 0
    else
        print_error "direnv hook is not configured"
        return 1
    fi
}

check_envrc_allowed() {
    local script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    if [ -f "$script_dir/.envrc" ] && direnv status 2>/dev/null | grep -q "Found RC allowed true"; then
        print_success ".envrc is allowed"
        return 0
    else
        print_error ".envrc is not allowed"
        return 1
    fi
}

setup_direnv() {
    if ! check_direnv; then
        print_step "Installing direnv..."
        brew install direnv
    fi

    detect_shell_profile
    if ! check_direnv_hook; then
        print_info "Add direnv hook to $SHELL_PROFILE:"
        echo ""
        echo "    echo 'eval \"\$(direnv hook zsh)\"' >> $SHELL_PROFILE"
        echo "    source $SHELL_PROFILE"
        echo ""
    fi

    local script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    if [ -f "$script_dir/.envrc" ]; then
        print_step "Allowing .envrc..."
        cd "$script_dir" && direnv allow 2>/dev/null || true
    fi
}

check_pf_alias() {
    if grep -q "alias pf=" "$SHELL_PROFILE" 2>/dev/null; then
        print_success "pf alias is configured"
        return 0
    else
        print_error "pf alias is not configured"
        return 1
    fi
}

configure_pf_alias() {
    detect_shell_profile
    local script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

    if ! check_pf_alias; then
        print_step "Adding pf alias to $SHELL_PROFILE..."

        cat >> "$SHELL_PROFILE" << EOF

# Personal Finance CLI alias
alias pf='python $script_dir/src/scripts/pf.py'
EOF

        print_success "pf alias added to $SHELL_PROFILE"
    fi
}

# ============================================================================
# Python Environment
# ============================================================================

check_python_venv() {
    if [ -d ".venv" ]; then
        print_success "Virtual environment exists"
        return 0
    else
        print_error "Virtual environment not found"
        return 1
    fi
}

create_python_venv() {
    if ! check_python_venv; then
        print_step "Creating virtual environment..."
        python3 -m venv .venv
        print_success "Virtual environment created"
    fi
}

install_python_deps() {
    print_step "Installing Python dependencies..."
    source .venv/bin/activate
    pip install -e ".[all]"
    print_success "Python dependencies installed"
}

# ============================================================================
# Verification
# ============================================================================

verify_weasyprint() {
    print_step "Verifying WeasyPrint installation..."

    # Set library path only for this subprocess (not exported globally)
    if DYLD_LIBRARY_PATH="/opt/homebrew/lib:$DYLD_LIBRARY_PATH" python -c "from weasyprint import HTML; print('WeasyPrint OK')" 2>/dev/null; then
        print_success "WeasyPrint is working correctly"
        return 0
    else
        print_error "WeasyPrint verification failed"
        print_info "Ensure direnv is set up: direnv allow"
        return 1
    fi
}

# ============================================================================
# Main
# ============================================================================

check_only=false
if [ "$1" = "--check" ]; then
    check_only=true
fi

print_header "Personal Finance Setup"

if [ "$OS" != "macos" ]; then
    print_error "This setup script is designed for macOS"
    print_info "For Linux, install: libpango-1.0-0 libcairo2 libgdk-pixbuf2.0-0"
    exit 1
fi

detect_shell_profile
print_info "Detected shell profile: $SHELL_PROFILE"
print_info "Operating system: $OS"

# Check/install Homebrew
print_header "Checking Homebrew"
if ! check_brew; then
    if [ "$check_only" = true ]; then
        exit 1
    fi
    install_brew
fi

# Check/install WeasyPrint dependencies
print_header "Checking WeasyPrint Dependencies"
if ! check_weasyprint_deps > /dev/null 2>&1; then
    if [ "$check_only" = true ]; then
        check_weasyprint_deps
        exit 1
    fi
    install_weasyprint_deps
else
    check_weasyprint_deps
fi

# Check/configure direnv (project-local environment)
print_header "Checking Environment Configuration"
if ! check_direnv; then
    if [ "$check_only" = true ]; then
        print_info "Install direnv: brew install direnv"
    else
        setup_direnv
    fi
else
    check_direnv_hook || print_info "Add to $SHELL_PROFILE: eval \"\$(direnv hook zsh)\""
fi

# Check pf alias (optional)
if ! check_pf_alias; then
    print_info "pf alias not configured (optional)"
    if [ "$check_only" = false ]; then
        configure_pf_alias
    fi
fi

# Python environment
print_header "Checking Python Environment"
if [ "$check_only" = false ]; then
    create_python_venv
    install_python_deps
fi

# Verify WeasyPrint
print_header "Verification"
if ! verify_weasyprint; then
    print_error "Setup incomplete - WeasyPrint not working"
    print_info "Try running: source $SHELL_PROFILE"
    exit 1
fi

print_header "Setup Complete!"
echo ""
print_success "All dependencies installed and configured"
echo ""
print_info "Next steps:"
echo "  1. Run 'source $SHELL_PROFILE' to apply environment changes"
echo "  2. Activate venv: source .venv/bin/activate"
echo "  3. Test: pf report balance --pdf"
echo ""
