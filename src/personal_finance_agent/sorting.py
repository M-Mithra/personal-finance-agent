"""Sort payments into groups when a file has none, as bank statements don't.

Fixed rules, no model: well-known shops, plain words such as "pharmacy", and
bank wording for fees and cash. A name the rules don't know stays unsorted; a
person's name is never guessed at. The user can sort any payee, and that
answer always wins. A file that brings its own categories is left alone.

Answers are kept beside the payee answers, in ``categories.json`` (payee
names and groups, no amounts).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import replace

from .models import CategoryOrigin, Direction, Transaction
from .own_accounts import PayeeFileError, _file, payee_key, payee_name, write_private

__all__ = ["GROUPS", "group_for", "load_groups", "save_group", "sort_transactions"]

GROUPS = ("Groceries", "Dining", "Shopping", "Transport", "Travel", "Housing", "Utilities", "Subscriptions",
          "Entertainment", "Health", "Education", "Insurance", "Fees", "Cash", "Other")

FEES_RE = re.compile(
    r"\b(?:bank charges?|(?:sms|service|annual|late(?: payment)?|overdraft|atm|minimum balance|min bal|maintenance|"
    r"non[- ]maintenance|foreign transaction|cash advance|finance|overlimit|processing) (?:fees?|charges?|chgs?|chrgs?))\b", re.I)
_CASH_RE = re.compile(r"\b(?:atm|atw|nwd|cash (?:withdrawal|wdl|wd)|cashpoint)\b", re.I)

# Shops by name. Names that are also people's names or everyday words are left out on purpose.
_SHOPS = {
    "Groceries": "bigbasket, blinkit, zepto, dmart, avenue supermarts, reliance fresh, reliance smart, jiomart, "
                 "swiggy instamart, instamart, natures basket, spencers, grofers, licious, country delight, walmart, "
                 "kroger, trader joes, whole foods, safeway, publix, aldi, lidl, tesco, sainsburys, asda, morrisons, "
                 "waitrose, coles, woolworths",
    "Dining": "swiggy, zomato, dominos, mcdonalds, starbucks, kfc, burger king, pizza hut, subway restaurant, "
              "cafe coffee day, chaayos, third wave coffee, haldirams, barbeque nation, faasos, eatsure, doordash, "
              "uber eats, ubereats, grubhub, deliveroo, just eat, chipotle, dunkin, nandos, greggs, costa coffee, pret a manger",
    "Shopping": "amazon, amzn, flipkart, myntra, ajio, nykaa, meesho, snapdeal, tata cliq, croma, reliance digital, "
                "vijay sales, lifestyle stores, shoppers stop, westside, zudio, decathlon, ikea, h&m, uniqlo, lenskart, "
                "firstcry, ebay, best buy, etsy, argos, primark, currys",
    "Transport": "uber, olacabs, ola cabs, rapido, namma yatri, blusmart, indian oil, indianoil, iocl, bharat petroleum, "
                 "bpcl, hindustan petroleum, hpcl, fastag, dmrc, delhi metro, bmtc, lyft, chevron, exxonmobil, "
                 "transport for london, tfl travel, trainline",
    "Travel": "irctc, makemytrip, goibibo, cleartrip, yatra online, ixigo, redbus, abhibus, oyo rooms, airbnb, booking.com, "
              "agoda, expedia, indigo airlines, interglobe aviation, air india, akasa air, spicejet, ryanair, easyjet, "
              "british airways, delta air, united airlines",
    "Utilities": "airtel, reliance jio, jio prepaid, jio postpaid, vodafone, bsnl, act fibernet, hathway, tata power, "
                 "adani electricity, bescom, tneb, tangedco, msedcl, mahadiscom, bses, torrent power, indane, "
                 "bharat gas, hp gas, mahanagar gas, comcast, verizon, t-mobile, british gas, thames water, octopus energy",
    "Subscriptions": "netflix, spotify, hotstar, jiohotstar, sonyliv, zee5, youtube premium, google one, google play, "
                     "apple.com/bill, icloud, amazon prime, prime video, audible, openai, chatgpt, anthropic, claude.ai, "
                     "disney plus, hulu, adobe, microsoft 365, dropbox, linkedin premium, cult.fit, cultfit",
    "Entertainment": "bookmyshow, pvr, inox, cinepolis, steam games, steampowered, playstation, nintendo, ticketmaster, "
                     "odeon, cineworld, amc theatres",
    "Health": "apollo pharmacy, apollo hospitals, apollo 247, pharmeasy, netmeds, tata 1mg, 1mg, medplus, practo, "
              "fortis hospital, manipal hospital, dr lal pathlabs, thyrocare, walgreens, cvs pharmacy, boots pharmacy",
    "Education": "byjus, unacademy, udemy, coursera, physicswallah, vedantu, upgrad",
    "Insurance": "lic of india, hdfc life, icici prudential life, icici lombard, sbi life, star health, policybazaar, "
                 "hdfc ergo, bajaj allianz, max life, acko, geico, aviva",
}
# Plain words that say what a place is. Not "hotel": in India that is often a restaurant.
_WORDS = {
    "Groceries": "supermarket|supermarkets|hypermarket|kirana|grocery|groceries|grocers?|provision stores?|fruits|vegetables",
    "Dining": "restaurants?|cafe|cafeteria|coffee|bakery|bakers|pizza|pizzeria|biryani|dhaba|tiffins?|canteen|eatery|"
              "sweets|juice|diner|food court|bar and grill|kitchen",
    "Shopping": "garments|textiles|footwear|electronics|furniture|boutique|clothing|bookstore|book store|jewell?ers|mall",
    "Transport": "petrol|fuels?|filling station|service station|gas station|petroleum|metro rail|taxi|cabs|parking|toll|toll plaza",
    "Travel": "airlines?|airways|resorts?|hostel|railways?|travels|tours",
    "Housing": "rent|house rent|apartment rent|mortgage",
    "Utilities": "electricity|broadband|water bill|gas bill|electric company|power supply|discom|dth|mobile recharge|recharge",
    "Entertainment": "cinemas?|theatres?|multiplex|movies?|games",
    "Health": "pharmacy|pharma|medicals?|medicines?|chemists?|hospitals?|clinic|diagnostics?|dental|dentist|pathlabs?|optical",
    "Education": "school|college|university|tuition|academy|coaching|institute",
    "Insurance": "insurance|assurance",
}


def _plain(text: str) -> str:
    """Lower case, with apostrophes dropped and other marks as spaces."""
    return " ".join(re.sub(r"[^\w&]+", " ", re.sub(r"['’]", "", text.lower())).replace("_", " ").split())


_NAMES = sorted(((_plain(name), group) for group, names in _SHOPS.items() for name in names.split(", ")),
                key=lambda pair: -len(pair[0]))  # "swiggy instamart" before "swiggy"
_WORD_RES = [(re.compile(rf"\b(?:{words})\b"), group) for group, words in _WORDS.items()]
_CUT = 8  # some banks keep only this many letters of a name


def group_for(transaction: Transaction) -> str | None:
    """The group the rules are sure of, or ``None``."""
    if FEES_RE.search(transaction.description):
        return "Fees"
    if _CASH_RE.search(transaction.description):
        return "Cash"
    name = _plain(payee_name(transaction))
    for shop, group in _NAMES:
        if re.search(rf"(?<!\w){re.escape(shop)}(?!\w)", name):
            return group
    joined = name.replace(" ", "")
    if len(joined) == _CUT:
        cut = {group for shop, group in _NAMES if len(shop.replace(" ", "")) > _CUT and shop.replace(" ", "").startswith(joined)}
        if len(cut) == 1:
            return cut.pop()
    found = {group for pattern, group in _WORD_RES if pattern.search(name)}
    return found.pop() if len(found) == 1 else None  # "Cinema Cafe" could be either


# --- the user's own answers ----------------------------------------------------

def load_groups() -> dict[str, dict[str, str]]:
    """Saved answers by payee key: ``{"name": ..., "group": ...}``."""
    path = _file("categories.json")
    try:
        payees = json.loads(path.read_text(encoding="utf-8"))["payees"]
        if not all(entry["group"] in GROUPS and isinstance(entry["name"], str) for entry in payees.values()):
            raise ValueError("unknown entry")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PayeeFileError(f"the saved groups in {path} cannot be read; fix or delete that file") from exc
    return payees


def save_group(name: str, group: str | None) -> None:
    """Remember a payee's group; ``None`` goes back to the rules."""
    key = payee_key(name)
    if not key or (group is not None and group not in GROUPS):
        raise ValueError("a payee name and a known group are needed")
    answers = {k: v for k, v in load_groups().items() if k != key}
    if group is not None:
        answers[key] = {"name": " ".join(name.split()), "group": group}
    write_private(_file("categories.json"), {"version": 1, "payees": answers})


def sort_transactions(transactions: Iterable[Transaction], answers: dict[str, dict[str, str]],
                      batches: Sequence[int] = ()) -> tuple[tuple[Transaction, ...], bool]:
    """Transactions with groups filled in, and whether this file is one the tool sorts.

    ``batches`` are the row counts of files loaded together; each is judged by itself.
    """
    rows: Sequence[Transaction] = tuple(transactions)
    if len(batches) > 1:
        parts, start = [], 0
        for size in batches:
            parts.append(sort_transactions(rows[start:start + size], answers))
            start += size
        return tuple(t for part, _ in parts for t in part), any(sorts for _, sorts in parts)
    if any(t.category for t in rows):
        return tuple(rows), False
    result = []
    for t in rows:
        if t.direction is Direction.EXPENSE:
            answer = answers.get(payee_key(payee_name(t)))
            group = answer["group"] if answer else group_for(t)
            if group:
                t = replace(t, category=group, category_origin=CategoryOrigin.DERIVED)
        result.append(t)
    return tuple(result), True
