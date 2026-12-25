"""Intent Gate: rules that decide the route before anything expensive runs."""
import re

from .text import normalise, tokens

ENTITIES = {
    "order_id": re.compile(r"(?:order|ord|طلب|الطلب)[\s#:-]*(?:number|no|رقم)?[\s#:.-]*(\d{4})(?!\d)"),
    "invoice_id": re.compile(r"(?:invoice|inv|فاتوره|الفاتوره)[\s#:-]*(?:number|no|رقم)?[\s#:.-]*(\d{4})(?!\d)"),
    "customer_id": re.compile(r"\b(c-\d{3})\b"),
}
SMALL_TALK = re.compile(r"^(hi|hello|hey|thanks|thank you|good (morning|evening)|مرحبا|السلام عليكم|شكرا|صباح الخير)\b[\s!.,]*$")
# An order to do something ("refund order 1001"), not a question about it ("can I refund ...?").
ACTION = re.compile(r"^(?:please |can you |could you |go ahead and |من فضلك )*(refund|cancel|delete|update|change|رجع|الغ|احذف)\b")
OFF_TOPIC = re.compile(r"\b(weather|football|recipe|poem|joke|election|horoscope|طقس|نكته)\b")
STATUS_WORDS = set(tokens("late status arrive arrived delivered paid total tier tickets show check open متأخر حالة وصل مدفوعة"))
POLICY_WORDS = set(tokens("policy rule refund return fee allowed limit escalate voucher exception approve how why "
                          "سياسة استرداد إرجاع رسوم الحد"))
PRONOUN = re.compile(r"\b(it|its|this order|that order|the order|this customer|this invoice)\b|هذا الطلب|طلبه")
FOLLOW_UP = re.compile(r"^(and|what about|how about|also|then|so|وماذا عن|وماذا)\b")


def read_intent(question):
    plain = normalise(question).strip()
    entities = {}
    for name, pattern in ENTITIES.items():
        match = pattern.search(plain)
        if match:
            entities[name] = match.group(1).upper()
    words = set(tokens(question))

    if SMALL_TALK.match(plain):
        kind = "small_talk"
    elif ACTION.match(plain):
        kind = "action_request"
    elif OFF_TOPIC.search(plain):
        kind = "off_topic"
    elif entities and words & POLICY_WORDS:
        kind = "policy_and_lookup"
    elif entities:
        kind = "lookup"
    elif PRONOUN.search(plain) and words & STATUS_WORDS and not words & POLICY_WORDS:
        kind = "lookup"
    else:
        kind = "policy"
    return {"kind": kind, "entities": entities, "action": ACTION.match(plain).group(1) if kind == "action_request" else None,
            "refers_back": bool(PRONOUN.search(plain)), "follow_up": bool(FOLLOW_UP.match(plain))}
