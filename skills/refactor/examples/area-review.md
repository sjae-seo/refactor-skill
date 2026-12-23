# Example: an area review and its proposal

**Made-up example.** The shop is invented. The numbers and tool output are real: they come from the small repository that [`make_sample.sh`](make_sample.sh) builds. The proposal text is an illustration written by hand, not a recorded session.

**The request:** `/refactor review the shop folder. Next month we raise the free-shipping amount from 50 to 75.`

The second sentence matters. It gives the review a real maintenance task, so the proposal can say what gets cheaper.

## What the agent runs

```
$ refactor-run refactor_score base base --repo . --only '^shop/'
refactor_score 52b32bd4..52b32bd4 (py, files 6 -> 6, import edges 4 -> 4; entries: shop/main.py; groups: dir:2; only ^shop/) (automatic settings)
score                          BASE    HEAD  change   rule
modularity Q                   0.00    0.00       0   0.30 or more; must not drop by more than 0.02
propagation %                  11.1    11.1       0   10% or less; must not grow
import cycles                     0       0       0   0; must not grow, no new cycle
unreachable files (maybe)         0       0       0   0; must not grow (a candidate only, never a failure)
files over the line               0       0       0   must not grow (no limit set: default 10,000 tokens)
note outside the target values (not worse than before): modularity Q 0.0 < 0.30 · propagation 11.1% > 10%
files over the split line of 10,000 tokens (default, no limit set): 0. Default is to split; to keep one, give a serious reason and a reopen condition
PASS no score got worse

$ git grep -nE '15|50' base -- shop
base:shop/cart.py:9:        return cart["items_total"] + 15
base:shop/cart.py:10:    if cart["items_total"] >= 50:
base:shop/checkout.py:6:        fee = 15
base:shop/checkout.py:7:    elif order["subtotal"] >= 50:
base:shop/label.py:6:    if order["subtotal"] >= 50:
base:shop/quote.py:6:        fee = 15
base:shop/quote.py:7:    elif order["subtotal"] > 50:
```

The scores find nothing here. Every file is small. The problem shows up only when you ask "how many places change for this task?" and compare the copies line by line.

## The proposal it hands back (illustration)

> **Shop folder at `52b32bd`: the free-shipping rule is written in three places, and one copy already disagrees.** Merge two copies now (S1), delete one unused function (S2), and decide what to do with the third copy (B1).
>
> The split line is the tool default of 10,000 tokens, not a team rule.
>
> **Judgments**
> - Delete: S2.
> - Split: none. No file is over the line, and no file mixes two jobs (read all six).
> - Merge: S1.
> - Move, reshape: none. The files sit together and nothing is stored twice.
> - Keep: K1, the signature rule in `shop/label.py`.
> - Comments: none are stale (read all six files). Folder guide: none exists. With six files it is not worth a slice.
>
> **Task: raise the free-shipping amount**
>
> | | Now | After S1 | After S1 and B1 |
> | --- | --- | --- | --- |
> | Places to edit | 3 | 2 | 1 |
> | Reading scope | 318 tokens: cart, checkout, quote, label | about 210: shipping, quote, label | about 55: shipping |
>
> **Slices**
>
> | ID | Action and effect | Evidence | Files (production, test) | Complexity and why | Order | Baseline and verification |
> | --- | --- | --- | --- | --- | --- | --- |
> | S1 | Merge the fee rule of cart and checkout into `shop/shipping.py`. Expected equivalent. | `checkout.py:5-10` and `cart.py:8-12` add the same fee for the same country and amount, and the cart must always show what checkout will charge. The cart returns 0 when it is empty: that stays in the cart. | 3, 2 | Low. No stored data, no outside caller. | 1 | One test covers checkout today, none covers the cart. Write the tests first and pass them on `52b32bd`. Then compare, measure changed lines, break the shared rule. |
> | S2 | Delete `old_quote_text`. Expected equivalent. | `quote.py:15`. `git grep old_quote_text` finds only the definition, and `ACTIONS` in `main.py` does not name it. | 1, 0 | Low. Ask the author first if someone else added it. | any | Search again right before deleting. Run all tests. |
>
> **Found, not fixed**
>
> | ID | What | Reproduction | Decision needed |
> | --- | --- | --- | --- |
> | B1 | For an order of exactly 50 the quote email shows a fee that checkout does not charge. `quote.py:7` has `> 50`, the other copies have `>= 50`. | On `52b32bd` the quote says `Shipping $5` and checkout charges 50. | Is 50 free? Checkout says yes. If so, let the quote call the shared rule, as its own change. |
>
> **Keep**
>
> | ID | What | Reason | Reopen when |
> | --- | --- | --- | --- |
> | K1 | `label.py:6` also says `>= 50` | It is the carrier's signature rule, added on its own in `52b32bd`. The number is the same by accident. | The carrier ties the signature to free shipping |
>
> **Entry points checked**
>
> | Entry point | User flow | Evidence status | Remaining verification |
> | --- | --- | --- | --- |
> | `cart` | Total while shopping | source traced | no test exists |
> | `checkout` | Customer pays | source traced; one test run on baseline | orders of 50 or more, orders outside the US |
> | `quote` | Email before paying | source traced; B1 reproduced | no test exists |
> | `label` | Warehouse prints | source traced | no test exists |
>
> No file was edited. To continue: `/refactor implement S1 and run the listed checks`.

Then it stops. The next step is yours: [the S1 slice](merge-slice.md).

## Why it looks like this

- **B1 is not part of S1.** Merging the third copy would change what customers see. That is a bug fix with a decision behind it, not a refactor.
- **K1 has a row.** Without it, the next person sees the same `50` and merges it ([why that would be wrong](leave-it-alone.md)).
- **An empty judgment says "none" and what was checked,** so you can tell "looked and found nothing" from "forgot".
