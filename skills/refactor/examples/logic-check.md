# Example: a logic check, with trees before and after

**Made-up example.** The shop and its code are invented. The first part can be followed in the repository that [`make_sample.sh`](make_sample.sh) builds: tag `slice-1` is before, tag `quote-fix` is after. The answers are illustrations written by hand.

## 1. A small bug fix

**The request:** `/logic-check is the quote fix logically clean?` The owner decided that an order of exactly 50 ships free (B1 in [the area review](area-review.md)).

> **Clean. The quote email now asks the same function as the cart and checkout, so they cannot disagree again.**
>
> **Which fee does the customer see in the quote email?**
>
> ```
> Before (quote.py had its own rule)         After (quote.py asks shipping_fee)
> order                                      order
> ├─ not US ........... "Shipping $15"       ├─ not US ........... "Shipping $15"
> └─ US                                      └─ US
>    ├─ more than 50 .. "Free shipping"         ├─ 50 or more .... "Free shipping"   <- exactly 50 moved here
>    └─ 50 or less .... "Shipping $5"           └─ less than 50 .. "Shipping $5"
> ```
>
> One leaf changed for customers: an order of exactly 50 showed `Shipping $5` and now shows `Free shipping`. Checkout already charged nothing.
>
> | Question | Answer |
> | --- | --- |
> | Is each piece of state owned in one place? | Yes. Nothing is stored. The fee is computed on each request |
> | Did the change add a path? | No. Quote still has one entry, `ACTIONS["quote"]` in `main.py` |
> | Is the same judgment computed in two places? | Before, yes: `quote.py:5-10` and `shipping.py:6-11`. After, no: `git grep '!= "US"'` finds only `shipping.py:7` |
> | What happens on failure, on every entry? | An order without a country raises `KeyError` in the cart, checkout and quote, before and after (an empty cart returns 0 first). No partial answer exists |
> | Does a caller depend on the old shape? | No. The result is still two lines of text |
>
> **Root fix or smallest fix.** Root: call `shipping_fee` (1 production file, 1 test file). Smallest: change `>` to `>=` (the same size), but the rule stays in two places and can drift apart again. The root fix costs no more, so it is the one to take.
>
> **Why did the old behavior exist?** `git log -S'> 50' -- shop/quote.py` leads to `d88daa1`, the first commit. Its message gives no reason and no test pinned it. So this ships as a behavior change, not as cleanup.

## 2. The finding this check is best at: one fact kept twice

**The request:** `/logic-check we let support cancel an order. Is it clean?` This code is not in the sample repository.

```python
def cancel_from_shop(order):           # the customer's button
    order.status = "cancelled"
    order.cancelled_at = now()

def cancel_from_support(order):        # new in this change
    order.cancelled_at = now()

def orders_to_ship(orders):            # the nightly job
    return [o for o in orders if o.status != "cancelled"]
```

All tests pass. The check still says no:

> **Not clean. "Is this order cancelled?" is kept in two fields, and the new path writes only one. An order that support cancels still ships.**
>
> **What happens to a cancelled order that night?**
>
> ```
> Before                                     After
> cancelled                                  cancelled
> └─ by the customer ... not shipped         ├─ by the customer ... not shipped
>                                            └─ by support ........ SHIPPED   <- new path, writes one field of two
> ```
>
> | Question | Answer |
> | --- | --- |
> | Is each piece of state owned in one place? | **No.** `status` and `cancelled_at` both say "cancelled" |
> | Did the change add a path? | Yes, support. It needs the same writes as the first one |
> | Is the same judgment computed in two places? | Not checked further: the first answer already blocks the change |
>
> | | What changes | Size | What stays wrong |
> | --- | --- | --- | --- |
> | Root fix | One `cancel(order)` that both paths call, and one field that decides | 3 places in production code, 1 test file, and a look at stored orders | Nothing |
> | Smallest fix | Support also sets `status` | 1 line, 1 test | Two fields. The next path can forget one again |
> | Middle | Both paths call one `cancel(order)`. The two fields stay for now | 2 places, 1 test file | Two fields, but one writer |
>
> **Recommendation:** the middle option in this change. Take the root fix after counting the stored orders where the two fields disagree.

The skill reads and reports. It does not edit code, so the choice stays with you.
