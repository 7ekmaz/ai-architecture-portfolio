"""Words that no model writes: the looked-up facts, and the best policy section quoted with its source.

Used in three places: when every model is down, when the Output Safeguard rejects a model's wording, and in the
release gate, where the same input must always give the same answer.
"""
from .text import sentences, tokens


def describe(result, arabic=False):
    """One plain sentence for a tool result."""
    data = result.get("data", {})
    if result["tool"] == "get_order_status":
        late = data["hours_late"]
        if arabic:
            return f"الطلب {data['order_id']} " + (f"متأخر {late} ساعة" if late else "ليس متأخرًا") + f" (الموعد المتوقع {data['promised_date']})."
        timing = f"is {late} hours late, {data['lateness'].replace(' late', '')}" if late else "is not late"
        return f"Order {data['order_id']} {timing} (status: {data['status']}, promised {data['promised_date']})."
    if result["tool"] == "get_invoice":
        return f"Invoice {data['invoice_id']} for order {data['order_id']} is {data['status']}: {data['total_sar']} SAR, including {data['vat_sar']} SAR VAT."
    return f"Customer {data['customer_id']} is in the {data['tier']} tier with {data['open_tickets']} open ticket(s)."


def extract_answer(prompt):
    if not prompt["sources"]:
        return "I don't know."
    quoted = prompt["sources"][0]["text"]
    if len(quoted.split()) > 60:                 # a long section: keep its three most relevant sentences, in order
        wanted, every = set(tokens(prompt["question"])), sentences(quoted)
        best = sorted(every, key=lambda s: -len(wanted & set(tokens(s))))[:3]
        quoted = " ".join(sentence for sentence in every if sentence in best)
    return f"{quoted} [1]"
