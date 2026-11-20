"""Resolve extended business storage independently of shared account data."""
import os


def configure_extended_storage() -> None:
    """Apply the extended database override before importing main-project modules."""
    business_path = os.environ.get("V4_MAIN_DATABASE_PATH", "").strip()
    if business_path:
        os.environ["DATABASE_PATH"] = business_path
