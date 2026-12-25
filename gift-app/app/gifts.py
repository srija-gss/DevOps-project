"""Gift catalogue: load config/gifts.yaml and pick gifts.

Shared by the click handler (Lambda) and the gift wall updater (GitHub Actions),
so both always agree on which gifts exist.
"""

import random
import secrets
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "gifts.yaml"


def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def gifts_by_id(config):
    return {g["id"]: g for g in config["gifts"]}


def random_gift(config):
    """Unpredictable choice, for a visitor's click."""
    return secrets.choice(config["gifts"])


def resolve_gift(config, requested_id, seed):
    """Use the requested gift if it exists; otherwise pick one repeatably from seed.

    The requested id arrives from outside (an API payload), so it's never trusted:
    anything not in the catalogue is ignored.
    """
    catalogue = gifts_by_id(config)
    if requested_id in catalogue:
        return catalogue[requested_id]
    return random.Random(seed).choice(config["gifts"])
