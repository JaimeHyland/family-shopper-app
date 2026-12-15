import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


SHOP_SEED_DIR = Path(__file__).resolve().parent / "seed_data"
SHOP_COLLECTIONS = {
    "central-cork": ("family-shopper-central-cork-shops.json", "Central Cork"),
    "berlin-kuckhoffstrasse": (
        "family-shopper-kuckhoffstrasse-shops.json", "Berlin Kuckhoffstraße",
    ),
}
SHOP_TYPES = {"Supermarket": 1, "DIY/Hardware store": 3}


@dataclass(frozen=True)
class ShopCandidate:
    key: str
    category: str
    chain: str
    name: str
    address: str
    shop_type: int


def load_shop_collections():
    collections = {}
    for collection_id, (filename, title) in SHOP_COLLECTIONS.items():
        try:
            data = json.loads((SHOP_SEED_DIR / filename).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ImproperlyConfigured(f"Cannot load shop collection {filename}.") from exc
        try:
            locations = data["locations"]
            if not isinstance(locations, list) or not locations:
                raise ValueError("Missing locations")
            candidates = []
            seen = set()
            for location in locations:
                categories = location["categories"]
                if not isinstance(categories, dict) or not categories:
                    raise ValueError("Missing shop categories")
                for category, chains in categories.items():
                    if category not in SHOP_TYPES or not isinstance(chains, dict) or not chains:
                        raise ValueError("Invalid shop category")
                    for chain, branches in chains.items():
                        if not isinstance(chain, str) or not chain.strip() or not isinstance(branches, list) or not branches:
                            raise ValueError("Invalid chain")
                        for branch in branches:
                            name, address = branch["shop_name"], branch["address"]
                            if not isinstance(name, str) or not 0 < len(name.strip()) <= 50 or name != name.strip():
                                raise ValueError("Invalid shop name")
                            if not isinstance(address, str) or not 0 < len(address.strip()) <= 255 or address != address.strip():
                                raise ValueError("Invalid shop address")
                            identity = json.dumps([name.casefold(), address.casefold()], ensure_ascii=False)
                            key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
                            if key in seen:
                                raise ValueError("Duplicate branch")
                            seen.add(key)
                            candidates.append(ShopCandidate(
                                key, category, chain, name, address, SHOP_TYPES[category],
                            ))
        except (KeyError, TypeError, ValueError) as exc:
            raise ImproperlyConfigured(f"Invalid shop collection {filename}.") from exc
        collections[collection_id] = {"title": title, "candidates": candidates}
    return collections
