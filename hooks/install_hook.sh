#!/bin/sh
# Install the PR Guardian pre-push hook into a git repository.
# Usage: ./hooks/install_hook.sh [path/to/repo]   (default: current directory)
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"   # pr-guardian/
REPO="$(cd "${1:-.}" && git rev-parse --show-toplevel)"
HOOK="$REPO/.git/hooks/pre-push"
cp "$ROOT/hooks/pre-push" "$HOOK"
# Point the hook to this copy of pr_guard.py if the repo does not contain one
if [ ! -f "$REPO/pr_guard.py" ]; then
  sed -i.bak "s|^GUARD=.*|GUARD=\"\${PR_GUARD_PATH:-$ROOT/pr_guard.py}\"|" "$HOOK" && rm -f "$HOOK.bak"
fi
chmod +x "$HOOK"
echo "✓ PR Guardian pre-push hook installed in $REPO"
