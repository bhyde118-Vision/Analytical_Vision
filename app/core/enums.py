from enum import Enum


class Role(str, Enum):
    ADMIN = "Admin"
    MANAGER = "Manager"
    SECURITY = "Security"
    READ_ONLY = "ReadOnly"


class AreaType(str, Enum):
    ENTRY = "entry"
    BAR = "bar"
    DANCE_FLOOR = "dance_floor"
    HALLWAY = "hallway"
    STAIRS = "stairs"
    PATIO = "patio"
    PRIVATE_ROOM = "private_room"
    GENERAL = "general"


class EventType(str, Enum):
    ENTRY = "entry"
    EXIT = "exit"
    AREA_TRANSITION = "area_transition"
    MANUAL_INCREMENT = "manual_increment"
    MANUAL_DECREMENT = "manual_decrement"
    MANUAL_SET = "manual_set"
    COUNT_RESET = "count_reset"


class IncidentSeverity(str, Enum):
    INFO = "info"
    MINOR = "minor"
    MAJOR = "major"


class IncidentStatus(str, Enum):
    OPEN = "open"
    MONITORING = "monitoring"
    RESOLVED = "resolved"
    ESCALATED = "escalated"


class RiskColor(str, Enum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


class SystemState(str, Enum):
    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"
    DORMANT = "dormant"


class CameraState(str, Enum):
    ONLINE = "online"
    RECONNECTING = "reconnecting"
    OFFLINE = "offline"
    DORMANT = "dormant"


class CrowdState(str, Enum):
    SLOW = "slow"
    MODERATE = "moderate"
    BUSY = "busy"
    AT_CAPACITY = "at_capacity"