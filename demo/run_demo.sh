#!/bin/sh
# Builds a small sample repository with two branches and runs PR Guardian on both:
#   feat/add-discount  -> follows the guidelines      (expected: READY FOR PR)
#   quick-changes      -> breaks many guidelines      (expected: BLOCKED)
# Usage: ./demo/run_demo.sh [--no-ai]
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEMO="${DEMO_DIR:-$(mktemp -d)/shop-demo}"
AI_FLAG="${1:-}"
[ -z "$GEMINI_API_KEY" ] && [ -z "$AI_FLAG" ] && AI_FLAG="--no-ai" && echo "(no GEMINI_API_KEY: running rule checks only - free key: https://aistudio.google.com/apikey)"

rm -rf "$DEMO"; mkdir -p "$DEMO" && cd "$DEMO"
git init -q -b main
git config user.email "demo@example.com"; git config user.name "Demo"
cp "$HERE/CONTRIBUTING.md" "$HERE/.prguard.toml" .
mkdir -p src tests
cat > src/cart.py <<'PY'
"""Shopping cart."""


def cart_total(prices: list[float]) -> float:
    """Return the sum of all item prices."""
    return round(sum(prices), 2)
PY
cat > tests/test_cart.py <<'PY'
from src.cart import cart_total


def test_cart_total():
    assert cart_total([1.5, 2.5]) == 4.0
PY
printf '# Changelog\n\n## [Unreleased]\n' > CHANGELOG.md
git add . && git commit -q -m "chore: initial project"

# ---------- Good branch ----------
git switch -q -c feat/add-discount
cat >> src/cart.py <<'PY'


def apply_discount(total: float, percent: float) -> float:
    """Return the total after applying a percentage discount (0-100)."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return round(total * (1 - percent / 100), 2)
PY
cat >> tests/test_cart.py <<'PY'


def test_apply_discount():
    from src.cart import apply_discount
    assert apply_discount(100, 20) == 80.0
PY
printf -- '- Added `apply_discount()` to the cart.\n' >> CHANGELOG.md
git add . && git commit -q -m "feat(cart): add percentage discount"
cat > "$DEMO/../good_pr.md" <<'MD'
## Summary
Adds `apply_discount(total, percent)` so the checkout can apply promo codes. Invalid percentages raise `ValueError`.

## How to test
Run `pytest tests/test_cart.py` - `test_apply_discount` covers the new function.

## Related issue
Closes #42
MD

# ---------- Bad branch ----------
git switch -q main
git switch -q -c quick-changes
cat >> src/cart.py <<'PY'


def d(t, p):
    print("debug", t, p)
    # TODO handle negative values
    try:
        return t - t * p / 100
    except:
        return t
PY
printf 'API_KEY = "AIzaSyFAKE-demo-key-0000000000000000000"\n' > src/settings.py
printf 'SECRET=hunter2\n' > .env
git add . && git commit -q -m "WIP stuff"
git commit -q --allow-empty -m "Fixed things and more things and other things that needed to be fixed today"

echo ""
echo "================ 1) Branch that follows the guidelines ================"
git switch -q feat/add-discount
python3 "$HERE/pr_guard.py" --title "feat(cart): add percentage discount" --body-file "$DEMO/../good_pr.md" $AI_FLAG || true

echo ""
echo "================ 2) Branch that breaks the guidelines ================"
git switch -q quick-changes
python3 "$HERE/pr_guard.py" --title "update" $AI_FLAG --report "$DEMO/../bad_report.md" || true
echo ""
echo "Markdown report of the bad branch: $DEMO/../bad_report.md"
echo "Demo repository: $DEMO"
