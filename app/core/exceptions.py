class AnalyticalVisionError(Exception):
    """Base application exception."""


class ConfigValidationError(AnalyticalVisionError):
    """Raised when configuration is invalid."""


class ProtectedSettingError(AnalyticalVisionError):
    """Raised when attempting to edit a protected setting."""