"""Constants for Pixel Studio (pixel_studio)."""

DOMAIN = "pixel_studio"

CONF_ADDRESS = "address"
CONF_DRIVER = "driver"  # device family id (drivers.DRIVERS); missing = ipixel
CONF_WIDTH = "width"
CONF_HEIGHT = "height"

# Wi-Fi (Tuya local protocol) devices.
CONF_HOST = "host"
CONF_DEVICE_ID = "device_id"
CONF_LOCAL_KEY = "local_key"
CONF_PROTOCOL = "protocol"
CONF_LAYOUT = "layout"
CONF_PRODUCT = "product"
CONF_SEGMENTS = "segments"

# Until the panel has told us its size (and for previews with no panel at all).
DEFAULT_SIZE = (32, 32)

PANEL_URL = "pixel-studio"
PANEL_COMPONENT = "pixel-studio-panel"
STATIC_URL = "/pixel_studio_static"

SIGNAL_STATUS = "pixel_studio_status_{}"

# Streaming: never ask for more than this many frames per second, whatever an effect wants.
MAX_FPS = 12.0

# Native GIF slots on the panel (the iPixel app offers 1-30 on most models).
MAX_SLOT = 30

ORIENTATIONS = {"0": 0, "90": 1, "180": 2, "270": 3}
# How the device hangs, kept in the config entry's options (see PanelEngine).
CONF_ORIENTATION = "orientation"
CONF_MIRROR = "mirror"

# The panel's own clock faces (style byte 0-8).
NATIVE_CLOCK_STYLES = 9
