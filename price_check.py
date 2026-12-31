"""
Price check (Actions > Price check).

Searches current eBay listings from ALL sellers with eBay's Browse API and saves
title, price, shipping and link to price_check.csv on the 'price-results' branch.
Read-only: nothing on eBay changes. Only that one results branch is written.

Asking prices, not sold prices. This repository is public, so searches and
results are public too: never put names or private details in a search.
"""
import csv
import io
import os
import statistics
import subprocess
import urllib.parse

import post

BRANCH = "price-results"
FILE = "price_check.csv"
MAX_QUERIES = 40      # per run
MAX_LEN = 100         # characters per search
COLS = ["query", "title", "price", "shipping", "condition", "best_offer", "link"]


def parse_queries(text):
    """Semicolon-separated searches -> clean list, no blanks or repeats."""
    out = []
    for q in text.replace("\n", ";").split(";"):
        q = " ".join(q.split())[:MAX_LEN]
        if q and q.lower() not in [x.lower() for x in out]:
            out.append(q)
    if not out:
        raise SystemExit("No searches given.")
    if len(out) > MAX_QUERIES:
        raise SystemExit(f"Too many searches ({len(out)}); the limit is {MAX_QUERIES} per run.")
    return out


def parse_limit(text):
    try:
        return max(1, min(50, int(text)))
    except ValueError:
        return 20


def safe(text):
    """Stop a listing title from acting as a formula if the file is opened in Excel."""
    text = " ".join(str(text or "").split())
    return "'" + text if text[:1] in "=+-@" and text else text


def search(token, q, limit):
    """Buy It Now listings only: an auction's current bid is not an asking price."""
    params = {"q": q, "limit": str(limit),
              "filter": "buyingOptions:{FIXED_PRICE},priceCurrency:USD"}
    r = post.http("GET", "https://api.ebay.com/buy/browse/v1/item_summary/search?"
                  + urllib.parse.urlencode(params), headers=post.ebay_headers(token))
    return r.get("itemSummaries") or []


def to_rows(q, items):
    rows = []
    for it in items:
        price = it.get("price") or {}
        if price.get("currency") != "USD" or price.get("value") is None:
            continue
        if ((it.get("seller") or {}).get("username") or "").lower() == post.SELLER.lower():
            continue  # our own listings must not set our own prices
        ship = ((it.get("shippingOptions") or [{}])[0].get("shippingCost") or {}).get("value")
        rows.append({
            "query": safe(q), "title": safe(it.get("title")),
            "price": f"{float(price['value']):.2f}",
            "shipping": f"{float(ship):.2f}" if ship is not None else "",
            "condition": safe(it.get("condition")),
            "best_offer": "yes" if "BEST_OFFER" in (it.get("buyingOptions") or []) else "no",
            "link": (it.get("itemWebUrl") or "").split("?")[0],
        })
    return rows


def save(rows, run_id):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    subprocess.run(["git", "checkout", "-q", "--orphan", BRANCH], check=True)
    subprocess.run(["git", "rm", "-rq", "--cached", "."], check=True)
    with open(FILE, "w", encoding="utf-8") as f:
        f.write(buf.getvalue())
    subprocess.run(["git", "add", FILE], check=True)
    subprocess.run(["git", "commit", "-qm", f"Price check run {run_id}"], check=True)
    # force-push replaces the previous results on this branch only
    subprocess.run(["git", "push", "-qf", "origin", f"{BRANCH}:{BRANCH}"], check=True)


def main():
    queries = parse_queries(os.environ.get("QUERIES", ""))
    limit = parse_limit(os.environ.get("LIMIT", "20"))
    token = post.ebay_token()
    rows, failed = [], 0
    for q in queries:
        try:
            found = to_rows(q, search(token, q, limit))
        except RuntimeError as e:
            failed += 1
            found = [{"query": safe(q), "title": "(search failed)"}]
            print(f"{q}: FAILED {e}")
        else:
            prices = [float(r["price"]) for r in found]
            print(f"{q}: {len(found)} listings"
                  + (f", median ${statistics.median(prices):.2f}" if prices else ""))
            if not found:
                found = [{"query": safe(q), "title": "(no listings found)"}]
        rows += found
    save(rows, os.environ.get("GITHUB_RUN_ID", "local"))
    if failed:
        raise SystemExit(f"{failed} of {len(queries)} searches failed; see price_check.csv.")


if __name__ == "__main__":
    main()
