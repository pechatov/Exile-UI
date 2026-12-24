"""Compatibility entry point for the installed systemd user timer."""
from poe2_market.inventory_market import sync


if __name__ == "__main__":
    sync()
