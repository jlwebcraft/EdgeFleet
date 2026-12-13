"""EdgeFleet: Decentralized AMR fleet coordination and warehouse simulation."""

from edgefleet.config import ConfigurationError, EdgeFleetSettings, load_settings

__version__ = "0.1.0"
__all__ = [
    "ConfigurationError",
    "EdgeFleetSettings",
    "__version__",
    "load_settings",
]
