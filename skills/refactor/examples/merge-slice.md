# Example: one merge slice, from baseline to report

**Made-up example.** The shop is invented. Every command and output below is real and can be repeated in the repository that [`make_sample.sh`](make_sample.sh) builds: tag `base` is before, tag `slice-1` is after. Long temporary paths are cut to `...`. The report at the end is an illustration written by hand.

**The request:** `/refactor implement S1 and run the listed checks` (S1 is from [the area review](area-review.md)).

To repeat it, run these in the sample repository, with `pytest` and `pytest-cov` installed:

```
git switch --detach slice-1
git worktree add --detach ../base base
```

## The change

Before, the same rule in two files:

```python
# shop/checkout.py                            # shop/cart.py
def checkout_total(order):                    def cart_total(cart):
    if order["country"] != "US":                  # An empty cart has nothing to ship.
        fee = 15                                  if cart["items_total"] == 0:
    elif order["subtotal"] >= 50:                     return 0
        fee = 0                                   if cart["country"] != "US":
    else:                                             return cart["items_total"] + 15
        fee = 5                                   if cart["items_total"] >= 50:
    return order["subtotal"] + fee                    return cart["items_total"]
                                                  return cart["items_total"] + 5
```

After, one owner for the rule. What only the cart does stays in the cart:

```python
# shop/shipping.py (new)
FREE_FROM = 50

def shipping_fee(country, subtotal):
    if country != "US":
        return 15
    if subtotal >= FREE_FROM:
        return 0
    return 5

# shop/checkout.py
def checkout_total(order):
    return order["subtotal"] + shipping_fee(order["country"], order["subtotal"])

# shop/cart.py
def cart_total(cart):
    # An empty cart has nothing to ship.
    if cart["items_total"] == 0:
        return 0
    return cart["items_total"] + shipping_fee(cart["country"], cart["items_total"])
```

## The proof

**1. The same tests pass on the old and the new code.** `test_fee_before_and_after.py` uses only names that exist on `base`, and tries the odd inputs: 49, exactly 50, another country, an empty country, an empty cart. `../base` is the checkout of the old code.

```
$ refactor-run refactor_shared_tests --head . --base-tree ../base --run 'python -m pytest -q --junitxml={junit} {files}' tests/test_fee_before_and_after.py
base (.../base @ 52b32bd): exit 0 · 11 passed in 0.01s
head (.../shop): exit 0 · 11 passed in 0.01s
copied 1 file(s) into the baseline tree, removed again · logs ...
tests: base 11/11 passed · head 11/11 passed
```

**2. The tests run the changed lines.** With only the test that existed before (`tests/test_checkout.py`):

```
changed lines run: 7/11 = 63.6% · branches 2/4 = 50.0% · 3 files
  shop/shipping.py: lines 5/7 · branches 2/4 · unrun lines [8, 10]
  shop/cart.py: lines 0/2 · branches 0/0 · unrun lines [3, 10]
```

With the tests this slice adds:

```
$ python -m pytest -q --cov=shop --cov-branch --cov-report=json
$ refactor-run refactor_changed_cov --coverage coverage.json --repo . --base base
changed lines run: 11/11 = 100.0% · branches 4/4 = 100.0% · 3 files
```

**3. The tests notice when the code is wrong.** Four breaks, one at a time:

```
$ refactor-run refactor_break_check --repo . --list ../breaks.json --run 'python -m pytest -q --junitxml={junit} tests' --write
caught  shop/shipping.py: an order of exactly 50 must ship free  (3 failing: ...)
caught  shop/shipping.py: orders outside the US pay more  (7 failing: ...)
caught  shop/cart.py: the cart shows the total, not only the fee  (5 failing: ...)
caught  shop/cart.py: an empty cart costs nothing  (1 failing: ...)
caught 4/4 · missed 0 · bad entries 0 · logs ...
```

The old test alone caught 0 of these 4. "All tests pass" would have meant very little.

<details><summary>The break list, <code>../breaks.json</code></summary>

```json
[
  {"file": "shop/shipping.py", "find": ">= FREE_FROM", "replace": "> FREE_FROM", "why": "an order of exactly 50 must ship free"},
  {"file": "shop/shipping.py", "find": "return 15", "replace": "return 5", "why": "orders outside the US pay more"},
  {"file": "shop/cart.py", "find": "return cart[\"items_total\"] + shipping_fee(", "replace": "return shipping_fee(", "why": "the cart shows the total, not only the fee"},
  {"file": "shop/cart.py", "find": "if cart[\"items_total\"] == 0", "replace": "if False", "why": "an empty cart costs nothing"}
]
```

</details>

**4. The structure checks, with one `FAIL` that needs a reason and not a fix.** `refactor_check_py base slice-1 --limit 10000` passes. The score does not:

```
$ refactor-run refactor_score base slice-1 --repo . --only '^shop/'
propagation %                  11.1    14.3    +3.2   FAIL 10% or less; must not grow
...
FAIL propagation %: worse than before
```

Two files now import the shared rule, so a change in one file can reach more files. That is what sharing means. The measure of this slice is the task: places to edit went from 3 to 2 and the reading scope from 318 to 207 tokens, so the change stays. [Tools](../references/tools.md) says when such a `FAIL` does need a fix.

## The report (illustration)

> **S1 is done: the cart and checkout now ask one function for the shipping fee, and both give the same results as before.**
>
> - **Task "raise the free-shipping amount":** places to edit 3 → 2, reading scope 318 → 207 tokens (`52b32bd` → `51ddc75`).
> - **Files:** 3 production, 2 test.
> - **Same behavior:** 11 of 11 before-and-after tests pass on both commits.
> - **Coverage of the changed lines:** 7 of 11 → 11 of 11. Branches 2 of 4 → 4 of 4. Breaks caught: 4 of 4.
> - **Structure:** propagation 11.1% → 14.3%, because two files now import the shared rule. No cycle, no lost name.
> - **Not checked:** types, because the repository has no mypy settings.
> - **Still open:** S2, and the decision on B1 (the quote email at exactly 50).
>
> Nothing was pushed.
