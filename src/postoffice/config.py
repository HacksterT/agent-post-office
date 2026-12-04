"""Configuration: where the post office keeps its data."""

import os
from pathlib import Path


def data_home() -> Path:
    """Return the data home: $POSTOFFICE_HOME if set, otherwise ~/PostOffice.

    Only computes the path; nothing is created.
    """
    home = os.environ.get("POSTOFFICE_HOME")
    if home:
        return Path(home)
    return Path.home() / "PostOffice"
