from app.db.models import Camera, Tripwire
from app.db.session import get_db_session


class CameraService:
    def get_all_cameras(self) -> list[Camera]:
        session = get_db_session()
        try:
            return session.query(Camera).order_by(Camera.id.asc()).all()
        finally:
            session.close()

    def get_enabled_cameras(self) -> list[Camera]:
        session = get_db_session()
        try:
            return session.query(Camera).filter(Camera.is_enabled.is_(True)).order_by(Camera.id.asc()).all()
        finally:
            session.close()

    def get_camera_health_summary(self) -> str:
        enabled = self.get_enabled_cameras()
        total = len(enabled)
        if total == 0:
            return "No Cameras"
        return f"{total} Enabled"

    def get_camera_by_code(self, camera_code: str) -> Camera | None:
        session = get_db_session()
        try:
            return session.query(Camera).filter(Camera.camera_code == camera_code).first()
        finally:
            session.close()

    def get_tripwire_for_camera_code(self, camera_code: str) -> Tripwire | None:
        session = get_db_session()
        try:
            camera = session.query(Camera).filter(Camera.camera_code == camera_code).first()
            if camera is None:
                return None

            return session.query(Tripwire).filter(Tripwire.camera_id == camera.id).first()
        finally:
            session.close()

    def save_tripwire_for_camera_code(
        self,
        camera_code: str,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
    ) -> bool:
        session = get_db_session()
        try:
            camera = session.query(Camera).filter(Camera.camera_code == camera_code).first()
            if camera is None:
                return False

            tripwire = session.query(Tripwire).filter(Tripwire.camera_id == camera.id).first()
            if tripwire is None:
                return False

            tripwire.start_x = float(start_x)
            tripwire.start_y = float(start_y)
            tripwire.end_x = float(end_x)
            tripwire.end_y = float(end_y)

            session.commit()
            return True
        finally:
            session.close()