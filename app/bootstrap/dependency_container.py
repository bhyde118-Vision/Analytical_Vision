from app.runtime.pipeline_manager import PipelineManager
from app.runtime.health_monitor import HealthMonitor

from app.services.alert_service import AlertService
from app.services.area_service import AreaService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.backup_service import BackupService
from app.services.camera_service import CameraService
from app.services.employee_service import EmployeeService
from app.services.export_service import ExportService
from app.services.floor_service import FloorService
from app.services.hotlist_service import HotlistService
from app.services.incident_service import IncidentService
from app.services.map_service import MapService
from app.services.notification_service import NotificationService
from app.services.occupancy_service import OccupancyService
from app.services.public_status_service import PublicStatusService
from app.services.restore_service import RestoreService
from app.services.retention_service import RetentionService
from app.services.settings_service import SettingsService
from app.services.transition_service import TransitionService
from app.services.venue_service import VenueService


def build_dependency_container(config: dict | None = None) -> dict:
    settings_service = SettingsService()

    if config is None:
        config = settings_service.get_all()

    camera_service = CameraService()
    occupancy_service = OccupancyService()

    pipeline_manager = PipelineManager(
        config=config,
        camera_service=camera_service,
        occupancy_service=occupancy_service,
    )
    pipeline_manager.build_camera_workers()

    registry = pipeline_manager.get_registry()
    health_monitor = HealthMonitor(registry)

    return {
        "settings_service": settings_service,
        "venue_service": VenueService(),
        "area_service": AreaService(),
        "camera_service": camera_service,
        "transition_service": TransitionService(),
        "occupancy_service": occupancy_service,
        "employee_service": EmployeeService(),
        "auth_service": AuthService(),
        "incident_service": IncidentService(),
        "hotlist_service": HotlistService(),
        "alert_service": AlertService(),
        "audit_service": AuditService(),
        "backup_service": BackupService(),
        "restore_service": RestoreService(),
        "export_service": ExportService(),
        "public_status_service": PublicStatusService(),
        "map_service": MapService(),
        "floor_service": FloorService(),
        "notification_service": NotificationService(),
        "retention_service": RetentionService(),
        "pipeline_manager": pipeline_manager,
        "worker_registry": registry,
        "health_monitor": health_monitor,
    }