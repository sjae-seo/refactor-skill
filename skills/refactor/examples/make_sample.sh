#!/usr/bin/env bash
# Build the tiny invented shop repository that the examples in this folder use, so you can run every command yourself.
# Usage: make_sample.sh DEST [--before-only]    DEST: a folder that does not exist yet. Needs only git 2.28 or newer.
# --before-only leaves out the finished changes, so an agent that reviews the folder cannot find the answer in it.
# Same files, same commit hashes every time.
# Branch main and tag base: before the refactor. Tag slice-1: after merge-slice.md. Tag quote-fix: the change in logic-check.md.
set -euo pipefail
DEST="${1:?usage: make_sample.sh DEST [--before-only]}"; ONLY="${2:-}"
case "$ONLY" in ""|--before-only) ;; *) echo "unknown option: $ONLY" >&2; exit 2 ;; esac
[ -e "$DEST" ] && { echo "already exists, nothing written: $DEST" >&2; exit 1; }
mkdir -p "$DEST/shop" "$DEST/tests"; cd "$DEST"
export GIT_AUTHOR_NAME=example GIT_AUTHOR_EMAIL=example@localhost GIT_COMMITTER_NAME=example GIT_COMMITTER_EMAIL=example@localhost
save() {  # save DATE MESSAGE: commit everything with a fixed date, so the hash is the same on every machine
  git add -A
  GIT_AUTHOR_DATE="$1T12:00:00Z" GIT_COMMITTER_DATE="$1T12:00:00Z" git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -qm "$2"
}
git init -q -b main
git config core.autocrlf false

touch shop/__init__.py tests/__init__.py
printf '__pycache__/\n.coverage\ncoverage.json\n' > .gitignore
cat > shop/checkout.py <<'E'
"""Checkout: what the customer pays for an order."""


def checkout_total(order):
    if order["country"] != "US":
        fee = 15
    elif order["subtotal"] >= 50:
        fee = 0
    else:
        fee = 5
    return order["subtotal"] + fee
E
cat > shop/cart.py <<'E'
"""Cart page: the total we show while the customer is still shopping."""


def cart_total(cart):
    # An empty cart has nothing to ship.
    if cart["items_total"] == 0:
        return 0
    if cart["country"] != "US":
        return cart["items_total"] + 15
    if cart["items_total"] >= 50:
        return cart["items_total"]
    return cart["items_total"] + 5
E
cat > shop/quote.py <<'E'
"""Quote email: the price we show before the customer pays."""


def quote_lines(order):
    if order["country"] != "US":
        fee = 15
    elif order["subtotal"] > 50:
        fee = 0
    else:
        fee = 5
    label = "Free shipping" if fee == 0 else f"Shipping ${fee}"
    return [f"Items ${order['subtotal']}", label]


def old_quote_text(order):
    return "\n".join(quote_lines(order))
E
cat > shop/main.py <<'E'
"""Entry point: every action the shop can run."""

from shop.cart import cart_total
from shop.checkout import checkout_total
from shop.quote import quote_lines

ACTIONS = {
    "cart": cart_total,
    "checkout": checkout_total,
    "quote": quote_lines,
}
E
cat > tests/test_checkout.py <<'E'
from shop.checkout import checkout_total


def test_small_us_order_pays_the_flat_fee():
    assert checkout_total({"country": "US", "subtotal": 20}) == 25
E
save 2024-01-10 "Order pricing: cart, checkout and quote"

cat > shop/label.py <<'E'
"""Parcel label: what the warehouse prints."""


def label_lines(order):
    lines = [order["country"]]
    if order["subtotal"] >= 50:
        lines.append("Signature required")
    return lines
E
sed -i.bak -e 's/^from shop.quote/from shop.label import label_lines\nfrom shop.quote/' -e 's/^    "quote"/    "label": label_lines,\n    "quote"/' shop/main.py && rm shop/main.py.bak
save 2024-03-04 "Label: the carrier wants a signature for parcels worth 50 or more"
git tag base
[ "$ONLY" = --before-only ] && { echo "sample ready: $DEST (tag: base)"; exit 0; }

git switch -qc after

cat > shop/shipping.py <<'E'
"""Shipping fee: the one place that decides it."""

FREE_FROM = 50


def shipping_fee(country, subtotal):
    if country != "US":
        return 15
    if subtotal >= FREE_FROM:
        return 0
    return 5
E
cat > shop/checkout.py <<'E'
"""Checkout: what the customer pays for an order."""

from shop.shipping import shipping_fee


def checkout_total(order):
    return order["subtotal"] + shipping_fee(order["country"], order["subtotal"])
E
cat > shop/cart.py <<'E'
"""Cart page: the total we show while the customer is still shopping."""

from shop.shipping import shipping_fee


def cart_total(cart):
    # An empty cart has nothing to ship.
    if cart["items_total"] == 0:
        return 0
    return cart["items_total"] + shipping_fee(cart["country"], cart["items_total"])
E
cat > tests/test_fee_before_and_after.py <<'E'
"""Uses only names that exist before the refactor, so it runs on both sides."""

import pytest

from shop.cart import cart_total
from shop.checkout import checkout_total

CASES = [("US", 49, 5), ("US", 50, 0), ("CA", 20, 15), ("CA", 50, 15), ("", 50, 15)]


@pytest.mark.parametrize("country, subtotal, fee", CASES)
def test_checkout_adds_the_fee(country, subtotal, fee):
    assert checkout_total({"country": country, "subtotal": subtotal}) == subtotal + fee


@pytest.mark.parametrize("country, subtotal, fee", CASES)
def test_cart_adds_the_fee(country, subtotal, fee):
    assert cart_total({"country": country, "items_total": subtotal}) == subtotal + fee


def test_empty_cart_costs_nothing():
    assert cart_total({"country": "CA", "items_total": 0}) == 0
E
cat > tests/test_shipping.py <<'E'
"""Calls the new function directly. It does not exist before the refactor."""

from shop.shipping import shipping_fee


def test_each_branch():
    assert [shipping_fee("CA", 50), shipping_fee("US", 50), shipping_fee("US", 49)] == [15, 0, 5]
E
save 2024-05-20 "One shipping fee rule for cart and checkout"
git tag slice-1

cat > shop/quote.py <<'E'
"""Quote email: the price we show before the customer pays."""

from shop.shipping import shipping_fee


def quote_lines(order):
    fee = shipping_fee(order["country"], order["subtotal"])
    label = "Free shipping" if fee == 0 else f"Shipping ${fee}"
    return [f"Items ${order['subtotal']}", label]


def old_quote_text(order):
    return "\n".join(quote_lines(order))
E
cat > tests/test_quote.py <<'E'
import pytest

from shop.quote import quote_lines


@pytest.mark.parametrize("country, subtotal, label", [
    ("US", 49, "Shipping $5"), ("US", 50, "Free shipping"), ("US", 51, "Free shipping"), ("CA", 50, "Shipping $15"),
])
def test_quote_shows_the_fee(country, subtotal, label):
    assert quote_lines({"country": country, "subtotal": subtotal})[1] == label
E
save 2024-05-27 "Fix: the quote email shows free shipping for an order of exactly 50"
git tag quote-fix
git switch -q main
echo "sample ready: $DEST (main = base; tags: base, slice-1, quote-fix)"
