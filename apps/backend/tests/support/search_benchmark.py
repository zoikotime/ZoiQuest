"""Benchmarks for Search Intelligence limits, on synthetic keywords (not product data).

Run from apps/backend:  .venv\\Scripts\\python -m tests.support.search_benchmark [sizes...]

For each size it times TF-IDF vectors, the exact neighbour search and the lead grouping, and reports
the process's peak memory, so the clustering limit and the size done during a request can be set from
measurements on this computer. It does not touch any database.
"""

import random
import sys
import time

import psutil

from app.search.clustering import group

HEADS = [
    "running shoes",
    "trail shoes",
    "hiking boots",
    "rain jacket",
    "yoga mat",
    "protein powder",
    "coffee grinder",
    "espresso machine",
    "standing desk",
    "office chair",
    "gaming laptop",
    "mechanical keyboard",
    "noise cancelling headphones",
    "electric bike",
    "road bike",
    "tennis racket",
    "golf clubs",
    "camping tent",
    "sleeping bag",
    "water bottle",
    "crm software",
    "accounting software",
    "project management tool",
    "email marketing platform",
    "website builder",
    "web hosting",
    "vpn service",
    "password manager",
    "photo editor",
    "video editing software",
    "dog food",
    "cat litter",
    "baby stroller",
    "car seat",
    "air purifier",
    "robot vacuum",
    "smart thermostat",
    "solar panels",
    "heat pump",
    "kitchen knife",
    "cast iron pan",
    "air fryer",
    "blender",
    "electric toothbrush",
    "face moisturizer",
    "sunscreen",
    "hair dryer",
    "wedding dress",
    "engagement ring",
    "running watch",
]
QUALIFIERS = [
    "for women",
    "for men",
    "for kids",
    "for beginners",
    "for flat feet",
    "for small business",
    "for students",
    "for seniors",
    "for travel",
    "for home",
    "waterproof",
    "lightweight",
    "wireless",
    "portable",
    "organic",
    "vegan",
    "budget",
    "premium",
    "used",
    "refurbished",
    "2026",
    "uk",
    "india",
    "near me",
    "online",
]
MODIFIERS = [
    "best",
    "top",
    "cheap",
    "affordable",
    "buy",
    "review",
    "reviews",
    "price",
    "vs",
    "alternatives",
    "deals",
    "discount",
    "comparison",
    "how to choose",
    "how to clean",
    "what is the best",
    "where to buy",
    "brands",
]


def keywords(n: int, seed: int = 7) -> list[str]:
    rng = random.Random(seed)  # noqa: S311 - synthetic test keywords, not security
    found: set[str] = set()
    while len(found) < n:
        head = rng.choice(HEADS)
        parts = [head]
        if rng.random() < 0.7:
            parts.append(rng.choice(QUALIFIERS))
        modifier = rng.choice(MODIFIERS) if rng.random() < 0.8 else None
        if modifier:
            text = f"{modifier} {' '.join(parts)}" if rng.random() < 0.6 else f"{' '.join(parts)} {modifier}"
        else:
            text = " ".join(parts)
        found.add(text)
    return sorted(found)


def run(size: int, threshold: float = 0.45) -> dict:
    texts = keywords(size)
    process = psutil.Process()
    before = process.memory_info().rss
    started = time.perf_counter()
    groups, _ = group(texts, "en", threshold, [0] * len(texts))
    seconds = time.perf_counter() - started
    info = process.memory_info()
    peak = getattr(info, "peak_wset", info.rss)
    clustered = sum(len(m) for _, m in groups)
    return {
        "keywords": size,
        "seconds": round(seconds, 2),
        "clusters": len(groups),
        "clustered": clustered,
        "rss_before_mb": round(before / 2**20),
        "peak_mb": round(peak / 2**20),
    }


if __name__ == "__main__":
    sizes = [int(s) for s in sys.argv[1:]] or [1000, 2000, 5000, 10000]
    for size in sizes:
        print(run(size), flush=True)
