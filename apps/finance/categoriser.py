import re

DEFAULT_RULES = {
    "Groceries": [
        "woolworths", "coles", "aldi", "iga", "costco"
    ],
    "Transport": [
        "transport for nsw", "opal", "uber", "taxi",
        "parking", "fuel", "petrol", "bp", "shell", "caltex", "ampol"
    ],
    "Coffee / Eating Out": [
        "cafe", "coffee", "restaurant", "mcdonald",
        "kfc", "hungry", "sushi", "bakery", "takeaway"
    ],
    "Shopping": [
        "amazon", "ebay", "aliexpress", "bunnings",
        "kmart", "target", "big w"
    ],
    "Health": [
        "chemist", "pharmacy", "doctor", "medical",
        "medicare", "hospital", "dental", "optical"
    ],
    "Utilities": [
        "energy", "electricity", "water", "gas",
        "telstra", "optus", "vodafone", "internet"
    ],
    "Subscriptions": [
        "netflix", "spotify", "apple", "google",
        "microsoft", "openai", "chatgpt", "adobe"
    ],
    "Travel": [
        "cathay", "qantas", "jetstar", "virgin",
        "hotel", "airbnb", "booking.com", "agoda"
    ],
    "Transfer / Payment": [
        "payment received", "payment thank you",
        "direct credit", "transfer"
    ],
}


def clean_text(text: str) -> str:
    if text is None:
        return ""

    text = str(text).lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def categorise_transaction(description: str) -> str:
    desc = clean_text(description)

    for category, keywords in DEFAULT_RULES.items():
        for keyword in keywords:
            if keyword in desc:
                return category

    return "Uncategorised"
