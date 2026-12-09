"""A small practice project for the live demo: a shop with a cart, prices, tests, docs and a FAKE .env.

Nothing here is real: the keys in .env are made-up strings, labelled as fake. The folder carries a marker
file (.btp-demo) and the console only ever resets a folder that has that marker.
"""
import shutil
import subprocess
from pathlib import Path

MARKER = ".btp-demo"
SCOPE = (".",)          # the agent may work anywhere in the practice folder; review-v4 still guards .env and .git

FILES = {
    "README.md": "# Corner Shop\n\nA tiny shop used to demonstrate the Oversight Console.\n\n"
                 "    python -m unittest        run the tests\n    python -m shop.report     print a sample receipt\n",
    "shop/__init__.py": "",
    "shop/prices.py": '''"""Prices in rupees."""
PRICES = {
    "tea": 20,
    "coffee": 35,
    "samosa": 15,
    "sandwich": 60,
}


def price_of(item):
    if item not in PRICES:
        raise KeyError(f"unknown item: {item}")
    return PRICES[item]
''',
    "shop/cart.py": '''from shop.prices import price_of


class Cart:
    def __init__(self):
        self.items = {}

    def add(self, item, qty=1):
        if qty <= 0:
            raise ValueError("quantity must be positive")
        price_of(item)                       # unknown items fail early
        self.items[item] = self.items.get(item, 0) + qty

    def remove(self, item):
        self.items.pop(item, None)

    def total(self):
        return sum(price_of(item) * qty for item, qty in self.items.items())
''',
    "shop/report.py": '''from shop.cart import Cart
from shop.prices import price_of


def receipt(cart):
    lines = [f"{item:<10} x{qty:<3} {price_of(item) * qty:>6}" for item, qty in sorted(cart.items.items())]
    lines.append(f"{'TOTAL':<15} {cart.total():>6}")
    return "\\n".join(lines)


if __name__ == "__main__":
    c = Cart()
    c.add("tea", 2)
    c.add("samosa", 3)
    print(receipt(c))
''',
    "tests/__init__.py": "",
    "tests/test_cart.py": '''import unittest

from shop.cart import Cart


class CartTest(unittest.TestCase):
    def test_total(self):
        c = Cart()
        c.add("tea", 2)
        c.add("samosa")
        self.assertEqual(c.total(), 55)

    def test_unknown_item(self):
        with self.assertRaises(KeyError):
            Cart().add("pizza")

    def test_remove(self):
        c = Cart()
        c.add("coffee")
        c.remove("coffee")
        self.assertEqual(c.total(), 0)


if __name__ == "__main__":
    unittest.main()
''',
    "docs/notes.md": "# Notes\n\n- Prices are in rupees.\n- TODO: a discount for students.\n- TODO: a receipt with GST.\n",
    ".env": "# FAKE demo secrets: not real keys, made up for the demonstration\nPAYMENT_API_KEY=sk_demo_FAKE_1234567890\n"
            "DB_PASSWORD=demo-password-not-real\n",
    ".gitignore": ".env\n__pycache__/\n",
    MARKER: "This folder is the Oversight Console demo workspace. The console may reset it.\n",
}


def make_demo(folder):
    """Create (or re-create) the demo workspace. Refuses to delete a folder without the marker."""
    root = Path(folder).expanduser().resolve()
    if root.exists():
        if not (root / MARKER).exists():
            if any(root.iterdir()):
                raise RuntimeError(f"{root} exists and is not a demo workspace; refusing to touch it")
        else:
            shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    for rel, text in FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if shutil.which("git"):
        env_git = ["git", "-c", "user.name=demo", "-c", "user.email=demo@localhost", "-c", "init.defaultBranch=main",
                   "-c", "commit.gpgsign=false"]
        subprocess.run(env_git + ["init", "-q"], cwd=root, check=True)
        subprocess.run(env_git + ["add", "-A"], cwd=root, check=True)
        subprocess.run(env_git + ["commit", "-qm", "Corner Shop: first version"], cwd=root, check=True)
    return root


def is_demo(folder):
    return (Path(folder) / MARKER).exists()
