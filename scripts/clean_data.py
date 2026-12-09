"""Replace the Bitext {{placeholders}} with consistent fictional ShopEase values.
Run from the project root:   python scripts/clean_data.py
Reads data/processed/{past,dev,test,abstain}.csv and writes the matching *_clean.csv files.
Everything is seeded by the ticket id, so the output is identical on every run, and the same ticket gets the same
values in its question and its answer. The checks at the end stop the script if rows were lost or reordered, if
placeholders or braces are left, or if a question or answer is empty."""
import random
import re
from collections import Counter
from pathlib import Path

import pandas as pd

PROCESSED = Path("data/processed")
PAT = re.compile(r"\{\{(.+?)\}\}")
REPEATED_WORD = re.compile(r"\b([A-Za-z]+)\s+\1\b", re.IGNORECASE)

SITE = "www.shopease.example"
PHONE = "+91 00000 00000"
EMAIL = "support@shopease.example"
HOURS = "Monday to Friday, 9 AM to 6 PM"

# Policy facts: the policy documents you write MUST state exactly these values.
POLICY = {
    "refund_time": "5 to 7 business days",
    "standard": "4 to 6 business days",
    "express": "1 to 2 business days",
    "min_days": "4",
    "max_days": "6",
    "cutoff": "12 PM",
    "guarantee": "30 days",
    "closure": "7 days",
}

EXACT = {
    "Live Chat Support": "live chat", "Live Chat": "live chat", "Live Chat Feature": "live chat",
    "Online Customer Support Channel": "live chat",
    "Online Company Portal Info": "the ShopEase customer portal",
    "Online Order Interaction": "My Orders",
    "Settings": "Account Settings", "Profile": "Profile",
    "Currency Symbol": "₹", "Profile Type": "Business",
}

PEOPLE = [("Priya", "Sharma", "Ms."), ("Rahul", "Verma", "Mr."), ("Anita", "Singh", "Ms."),
          ("Vikram", "Khan", "Mr."), ("Sara", "Brown", "Ms."), ("Daniel", "Lee", "Mr.")]
CITIES = ["Delhi", "Mumbai", "Pune", "Chennai", "Jaipur", "Kolkata"]
MONTHS = ["August", "September", "October"]
NAMES = ["past", "dev", "test", "abstain"]

FALLBACKS = Counter()   # placeholders left as their own text (should be UI labels)


# Note: some questions in the raw Bitext data mention account tiers ("Premium", "Basic") as plain text, not as
# placeholders. They stay as written, and the policy documents define no tiers (a known quirk, see the README).
def make_ctx(ticket_id):
    r = random.Random(int(ticket_id))          # same ticket, same values, every run
    first, last, sal = r.choice(PEOPLE)
    day, month = r.randint(1, 14), r.choice(MONTHS)
    return {
        "first": first, "last": last, "sal": sal, "full": f"{first} {last}",
        "cities": r.sample(CITIES, 3), "month": month,
        "date": f"{day} {month}", "date_range": f"{day} to {day + 14} {month}",
        "amount": r.randint(100, 5000),
        "order": f"ORD-{r.randint(10000, 99999)}", "invoice": f"INV-{r.randint(10000, 99999)}",
        "tracking": f"TRK{r.randint(100000000, 999999999)}", "ref": f"REF-{r.randint(10000, 99999)}",
        "acct": "ShopEase",
    }


def fill(name, ctx, in_response, asked, literal):
    n = name.strip()
    if n in EXACT:
        return EXACT[n]

    def has(p):
        return re.search(p, n, re.I) is not None

    # contact details
    if has(r"url"):
        slug = ("/login" if has(r"login") else "/contact" if has(r"contact") else
                "/claims" if has(r"claims") else "/reset-password" if has(r"pin|key|password") else
                "/profile" if has(r"profile") else "/help" if has(r"help|support") else "")
        return SITE + slug
    if has(r"website"):
        return SITE
    if has(r"phone|hotline|toll.?free|helpline|contact number|support number"):
        return PHONE
    if has(r"email"):
        return EMAIL
    if has(r"support days"):
        return "Monday to Friday"
    if has(r"opening time|start time"):
        return "9 AM"
    if has(r"closing time|end time"):
        return "6 PM"
    if has(r"hours"):
        return HOURS

    # policy facts
    if has(r"cut.?off|same-day"):
        return POLICY["cutoff"]
    if has(r"pickup"):
        return "2 hours"
    if has(r"guarantee"):
        return POLICY["guarantee"]
    if has(r"closure.*timeframe"):
        return POLICY["closure"]
    if has(r"refund.*time|refund processing|^timeframe$"):
        return POLICY["refund_time"]
    if has(r"number of days"):
        return "30"
    if has(r"(delivery|shipping).*(time|days)|^eta$"):
        if has(r"\bmin\b"):
            return POLICY["min_days"]
        if has(r"\bmax\b"):
            return POLICY["max_days"]
        if has(r"express|expedited"):
            return POLICY["express"]
        return POLICY["standard"]

    # money, names, dates, places
    if has(r"money amount"):
        return f"₹{ctx['amount']}"
    if has(r"refund amount"):
        return str(ctx["amount"])
    if has(r"salutation"):
        return ctx["sal"]
    if has(r"first name"):
        return ctx["first"]
    if has(r"last name"):
        return ctx["last"]
    if has(r"(person|full|client|representative|account|invoice) name|client name"):
        return ctx["full"]
    if has(r"date range"):
        return ctx["date_range"]
    if has(r"^month$"):
        return ctx["month"]
    if has(r"^year$"):
        return "2026"
    if has(r"\bdate\b"):
        return ctx["date"]
    if has(r"\bcity\b|destination"):
        digits = re.findall(r"\d", n)
        return ctx["cities"][(int(digits[0]) - 1) % 3] if digits else ctx["cities"][0]
    if has(r"zip"):
        return "110001"
    if has(r"country"):
        return "India"
    if has(r"store address"):
        return "12 MG Road, Pune"
    if has(r"store location"):
        return "Pune"
    if has(r"retail stores"):
        return "our retail stores"

    # company and misc
    if has(r"support team"):
        return "ShopEase Support Team"
    if has(r"^company ?name$|business name|^company$|^online store$"):
        return "ShopEase"
    if has(r"carrier"):
        return "SwiftShip"
    if has(r"e-commerce platform|online marketplace"):
        return "an online marketplace"
    if has(r"social media"):
        return "our social media pages"
    if has(r"compensation type"):
        return "refund"
    if has(r"shipping method"):
        return "Standard Shipping"
    if has(r"contact method|^contact_method$"):
        return "email"
    if has(r"support channel"):
        return "live chat, email and phone"

    # PIN / access key / key variants all mean "password"
    if has(r"\b(pin|key)\b") and not has(r"keyword"):
        if has(r"forgot|lost|stolen"):
            return "Forgot Password"
        if has(r"reset|change|edit"):
            return "Reset Password"
        if has(r"recover|retriev|restor"):
            return "Password Recovery"
        if has(r"manage|setting"):
            return "Password Settings"
        return "Password"

    # IDs and numbers
    if has(r"number|\bid\b|identifier") and not has(r"number of"):
        kind = ("tracking" if has(r"tracking|shipment") else "invoice" if has(r"invoice")
                else "order" if has(r"order") else "ref")
        if in_response:
            if literal:
                return literal                  # reuse the number written in the question
            if n.lower() not in asked:
                return n.lower()                # the reply is asking for it, e.g. "order number"
        return ctx[kind]
    if has(r"account (type|category)"):
        return ctx["acct"]

    FALLBACKS[n] += 1
    return n     # UI labels such as 'Contact Us' stay as written


def tidy(text):
    text = re.sub(r"\{+([^{}]*)\}+", r"\1", text)                 # '{Cancel Order}}' -> 'Cancel Order'
    text = re.sub(r"\b(the|your|our)\s+the\b", r"\1", text, flags=re.I)   # 'your the X' -> 'your X'
    text = re.sub(r"""(['"])([^'"]+)\1\s+or\s+\1\2\1""", r"\1\2\1", text)  # 'X' or 'X' -> 'X'
    return text

def clean_row(row):
    ctx = make_ctx(row["ticket_id"])
    raw_q, raw_a = row["instruction"], row["response"]
    asked = {m.lower() for m in PAT.findall(raw_q)}
    m = re.search(r"#\s?([A-Za-z0-9-]*\d{3,})", PAT.sub("", raw_q))
    literal = m.group(1) if m else None

    row["instruction"] = tidy(PAT.sub(lambda x: fill(x.group(1), ctx, False, asked, literal), raw_q))
    row["response"] = tidy(PAT.sub(lambda x: fill(x.group(1), ctx, True, asked, literal), raw_a))
    return row


def check_outputs():
    for name in NAMES:
        raw = pd.read_csv(PROCESSED / f"{name}.csv", keep_default_na=False, encoding="utf-8")
        d = pd.read_csv(PROCESSED / f"{name}_clean.csv", keep_default_na=False, encoding="utf-8")
        text = d["instruction"] + " " + d["response"]
        assert len(raw) == len(d), f"{name}: row count changed"
        assert list(raw["ticket_id"]) == list(d["ticket_id"]), f"{name}: ticket order changed"
        braces = int(text.str.contains(r"[{}]").sum())
        empty = int(((d["instruction"].str.strip() == "") | (d["response"].str.strip() == "")).sum())
        repeats = int(text.apply(lambda t: bool(REPEATED_WORD.search(t))).sum())
        assert braces == 0, f"{name}: {braces} rows still contain braces"
        assert empty == 0, f"{name}: {empty} rows have an empty question or answer"
        print(f"{name}_clean.csv: {len(d)} rows | braces 0 | empty 0 | rows with a repeated word {repeats} (information only)")


def main():
    PROCESSED.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        d = pd.read_csv(PROCESSED / f"{name}.csv", keep_default_na=False, encoding="utf-8")
        d = d.apply(clean_row, axis=1)
        d.to_csv(PROCESSED / f"{name}_clean.csv", index=False, encoding="utf-8")
        left = (d["instruction"].str.contains("{{", regex=False).sum()
                + d["response"].str.contains("{{", regex=False).sum())
        print(f"{name}: {len(d)} rows, leftover placeholders: {left}")
    print("Left as written (should be UI labels):", FALLBACKS.most_common(30))
    check_outputs()


if __name__ == "__main__":
    main()