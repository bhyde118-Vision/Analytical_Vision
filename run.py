from app.bootstrap.startup import bootstrap_application
from app.ui.manager_station.app import launch_manager_station
from app.db.session import get_db_session
from app.db.models import Camera
from sqlalchemy import text


GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"


def _print_status_row(name: str, status: str, detail: str, color: str) -> None:
    print(f"  {name:<22} {color}{status:<8}{RESET} ({detail})")


def _check_database(engine) -> tuple[str, str, str]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ONLINE", "SQLite", GREEN
    except Exception as exc:
        return "OFFLINE", f"DB error: {exc}", RED


def _check_camera_service(config: dict) -> tuple[str, str, str]:
    cameras = config.get("cameras", [])
    enabled_count = sum(1 for cam in cameras if cam.get("enabled", False))

    if enabled_count > 0:
        return "ONLINE", f"{enabled_count} cameras enabled", GREEN
    return "OFFLINE", "0 cameras enabled", RED


def _check_alert_service(config: dict) -> tuple[str, str, str]:
    notifications = config.get("notifications", {})
    email_enabled = notifications.get("email_enabled", False)
    sms_enabled = notifications.get("sms_enabled", False)

    if email_enabled and sms_enabled:
        return "ONLINE", "email + sms configured", GREEN
    if email_enabled:
        return "ONLINE", "email configured", GREEN
    if sms_enabled:
        return "ONLINE", "sms configured", GREEN
    return "OFFLINE", "no alert channels enabled", RED


def _check_occupancy_service(config: dict) -> tuple[str, str, str]:
    features = config.get("features", {})
    occupancy_enabled = features.get("occupancy_enabled", False)
    cameras = config.get("cameras", [])
    enabled_count = sum(1 for cam in cameras if cam.get("enabled", False))

    if not occupancy_enabled:
        return "OFFLINE", "occupancy feature disabled", RED

    if enabled_count == 0:
        return "OFFLINE", "no enabled cameras", RED

    tripwire_ready_count = 0
    for cam in cameras:
        if not cam.get("enabled", False):
            continue
        tripwire = cam.get("tripwire", {})
        start_point = tripwire.get("start_point")
        end_point = tripwire.get("end_point")
        if start_point and end_point:
            tripwire_ready_count += 1

    if tripwire_ready_count > 0:
        return "ONLINE", f"tripwire ready on {tripwire_ready_count} camera(s)", GREEN

    return "OFFLINE", "enabled cameras but no tripwire config", RED


def _generic_service_status(service) -> tuple[str, str, str]:
    if service is not None:
        return "ONLINE", "loaded", GREEN
    return "OFFLINE", "not loaded", RED


def main() -> None:
    context = bootstrap_application()
    config = context["config"]
    container = context["container"]
    engine = context["engine"]

    print("\nAnalytical Vision v2 bootstrapped successfully.")
    print(f"Environment: {config.get('app', {}).get('environment', 'unknown')}")
    print(f"Venue: {config.get('venue', {}).get('display_name', 'unknown')}")

    print("\nSystem Health:")

    status, detail, color = _check_database(engine)
    _print_status_row("database", status, detail, color)

    status, detail, color = _check_camera_service(config)
    _print_status_row("camera_service", status, detail, color)

    status, detail, color = _check_alert_service(config)
    _print_status_row("alert_service", status, detail, color)

    status, detail, color = _check_occupancy_service(config)
    _print_status_row("occupancy_service", status, detail, color)

    print("\nService Health:")

    special_services = {"camera_service", "alert_service", "occupancy_service"}
    for service_name in sorted(container.keys()):
        if service_name in special_services:
            continue
        status, detail, color = _generic_service_status(container[service_name])
        _print_status_row(service_name, status, detail, color)

    #######LAUNCH MANAGER STATION########
    launch_manager_station(container)


    print("")


if __name__ == "__main__":
    main()