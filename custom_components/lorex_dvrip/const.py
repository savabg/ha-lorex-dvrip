"""Constants for Lorex DVRIP cameras."""
from datetime import timedelta

DOMAIN = "lorex_dvrip"

CONF_STEP = "step"
DEFAULT_STEP = 0.05
DEFAULT_PORT = 35000
DEFAULT_USERNAME = "admin"

POLL_INTERVAL = timedelta(seconds=60)
KEEPALIVE_INTERVAL = timedelta(seconds=20)  # camera ends sessions 60 s after the last a1 keepalive
RECONNECT_BACKOFF = 30.0  # seconds between login attempts after a connection failure
RESYNC_DELAY = 6.0  # privacy on -> LastPosition is stored

HOME_ZONE = "Home"
POSITION_MATCH = 0.005
