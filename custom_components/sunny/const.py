"""Constantes pour l'intégration Sunny."""

DOMAIN = "sunny"

CONF_WEATHER_ENTITY = "weather_entity"
CONF_CLOUD_FACTOR = "cloud_factor"
CONF_WINDOWS = "windows"

CONF_WINDOW_NAME = "name"
CONF_WINDOW_ID = "id"
CONF_COVER_ENTITY = "cover_entity"
CONF_ORIENTATION = "orientation"
CONF_WIDTH = "width"
CONF_HEIGHT = "height"
CONF_WALL_THICKNESS = "wall_thickness"
CONF_OBSTACLES = "obstacles"

# Clés canoniques : identiques aux clés stockées dans les options.
# Les anciennes clés "ox1"… sont migrées au démarrage (__init__.py).
CONF_OBSTACLE_X1 = "x1"
CONF_OBSTACLE_Y1 = "y1"
CONF_OBSTACLE_Z1 = "z1"
CONF_OBSTACLE_X2 = "x2"
CONF_OBSTACLE_Y2 = "y2"
CONF_OBSTACLE_Z2 = "z2"
CONF_TILT_THRESHOLD = "tilt_threshold"
CONF_SLAT_TRANSMISSION = "slat_transmission"
CONF_RELIEF_ANGLE = "relief_angle"
CONF_ALTITUDE = "altitude"
CONF_GROUND_ALTITUDE = "ground_altitude"
CONF_ZONE_ENTITY = "zone_entity"
CONF_STRATEGY = "strategy"
CONF_POSITION_THRESHOLD = "position_threshold"
CONF_STRATEGY_HIGH = "strategy_high"
CONF_STRATEGY_LOW = "strategy_low"
CONF_TEMP_THRESHOLD = "temp_threshold"
CONF_LIT_THRESHOLD = "lit_threshold"
CONF_TARGET_ILLUMINATION = "target_illumination"
CONF_MAX_ILLUMINATION = "max_illumination"
CONF_MIN_POSITION = "min_position"
CONF_MAX_POSITION = "max_position"
CONF_LUX_SENSORS = "lux_sensors"
CONF_LUX_AREA_ID = "lux_area_id"
CONF_LUX_HIGH = "lux_high"
CONF_LUX_LOW = "lux_low"
CONF_LUX_STEP = "lux_step"
CONF_STAGGER_DELAY = "stagger_delay"

DEFAULT_NAME = "Fenêtre"
DEFAULT_CLOUD_FACTOR = 0.0
DEFAULT_ORIENTATION = 180
DEFAULT_WIDTH = 1.2
DEFAULT_HEIGHT = 1.4
DEFAULT_WALL_THICKNESS = 0.25
DEFAULT_OBSTACLES: list = []
DEFAULT_OBSTACLE_X1 = 0.0
DEFAULT_OBSTACLE_Y1 = 0.0
DEFAULT_OBSTACLE_Z1 = 0.0
DEFAULT_OBSTACLE_X2 = 1.0
DEFAULT_OBSTACLE_Y2 = 1.0
DEFAULT_OBSTACLE_Z2 = 1.0
DEFAULT_TILT_THRESHOLD = 5.0
DEFAULT_SLAT_TRANSMISSION = 5.0
DEFAULT_RELIEF_ANGLE = 3.0
DEFAULT_ALTITUDE = 10
DEFAULT_GROUND_ALTITUDE = 208
DEFAULT_STRATEGY = "block_all"
DEFAULT_POSITION_THRESHOLD = 3
DEFAULT_COMMAND_TIMEOUT = 120
DEFAULT_STRATEGY_HIGH = 50.0
DEFAULT_STRATEGY_LOW = 20.0
DEFAULT_TEMP_THRESHOLD = 28.0
DEFAULT_LIT_THRESHOLD = 20.0
DEFAULT_MIN_POSITION = 0
DEFAULT_MAX_POSITION = 100
DEFAULT_TARGET_ILLUMINATION = 30.0
DEFAULT_MAX_ILLUMINATION = 30.0
DEFAULT_LUX_HIGH = 5000.0
DEFAULT_LUX_LOW = 3000.0
DEFAULT_LUX_STEP = 10
DEFAULT_STAGGER_DELAY = 1

# Après un mouvement du volet, les capteurs lux sont considérés périmés
# pendant cette pause (s) : la valeur mesurée ne reflète plus l'état
# lumineux courant de la pièce.
LUX_GRACE_SECONDS = 60
