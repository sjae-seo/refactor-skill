# Example: the right answer is "leave it alone"

**Made-up example.** The shop is invented. The history output is real, from the repository that [`make_sample.sh`](make_sample.sh) builds. The answer is an illustration written by hand.

**The request:** `/refactor should checkout and label share the "50 or more" check? It is the same line.`

```python
# shop/checkout.py, line 7
    elif order["subtotal"] >= 50:
        fee = 0

# shop/label.py, line 6
    if order["subtotal"] >= 50:
        lines.append("Signature required")
```

## What the agent checks

Not "do they look the same?" but "**must they change together?**"

```
$ git log --reverse --format='%h %ad %s' --date=short -S'>= 50' base -- shop/checkout.py
d88daa1 2024-01-10 Order pricing: cart, checkout and quote

$ git log --reverse --format='%h %ad %s' --date=short -S'>= 50' base -- shop/label.py
52b32bd 2024-03-04 Label: the carrier wants a signature for parcels worth 50 or more
```

Two different changes, two different reasons. The shop decides when shipping is free. The carrier decides when it wants a signature.

## The answer it gives (illustration)

> **Leave both as they are. They share a number, not a rule.**
>
> | | Free shipping | Signature |
> | --- | --- | --- |
> | Who decides | The shop | The carrier |
> | Changes when | Marketing picks a new amount | The carrier contract changes |
>
> With one shared constant, raising free shipping to 75 would also stop asking for a signature on parcels worth 50 to 74. No test would fail, because no test covers the label.
>
> - **Changed:** nothing.
> - **Reopen when:** the carrier ties its signature rule to free shipping.
> - **If you want something small:** give the label's 50 a name, for example `SIGNATURE_FROM`, so the next reader does not ask again. One file, same behavior. Say so if you want it.

## A harder case: the same rule at another moment

This code is not in the sample repository.

```python
def refundable_shipping(order):        # how much shipping money goes back
    if order["country"] != "US":
        return 15
    if order["subtotal"] >= 50:
        return 0
    return 5
```

This is checkout's fee rule once more, about the same fee. It still must not call checkout's function. Checkout needs the fee of **today**. A refund needs the fee that **was charged**.

Take an order of 60, paid while shipping was free from 50. Then the shop raises the amount to 75. With one shared rule the refund now says 5, and the shop pays back money it never took.

A comparison of old and new code shows no difference on the day of the merge. The question that finds it is "what happens to old orders when this rule changes?" The copy that is there now has the same problem the day someone edits its 50. So the proposal lists it under "found, not fixed", with the likely answer: store the fee on the order when it is charged.

## Other times the answer is "leave it"

| It looks like work, but | Reason to leave it |
| --- | --- |
| Two copies already behave differently | Someone must first decide which one is right. It is a bug candidate, not a merge |
| A long file does one job and is under the split line | More files would only pass values along |
| A small file has one caller but isolates a heavy library | Merging it would load the library everywhere |
| Nobody seems to call it, but a stored job name or setting may | "No import" is not "no caller". Find the stored names first |

The full rules are in [structure judgment](../references/structure-judgment.md) §1, §2A, §2E and §4. Every kept item gets a reason and a condition for looking again. "Fine as it is" with no condition gets reviewed again by the next person.
