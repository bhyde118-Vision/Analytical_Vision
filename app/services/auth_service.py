from __future__ import annotations

from datetime import datetime

from app.core.security import hash_password, hash_pin
from app.db.models import Employee, EmployeeAccessLog, EmployeePin, EmployeeUsername
from app.db.session import get_db_session


class AuthService:
    def verify_pin(self, full_name: str, pin: str) -> bool:
        session = get_db_session()
        try:
            employee = session.query(Employee).filter(Employee.full_name == full_name).first()
            if employee is None:
                return False

            pin_row = session.query(EmployeePin).filter(EmployeePin.employee_id == employee.id).first()
            if pin_row is None or not pin_row.pin_enabled:
                return False

            is_valid = pin_row.pin_hash == hash_pin(pin)
            if is_valid:
                pin_row.last_used_at = datetime.utcnow()
                session.commit()
            return is_valid
        finally:
            session.close()

    def verify_username_password(self, username: str, password: str) -> bool:
        session = get_db_session()
        try:
            row = session.query(EmployeeUsername).filter(EmployeeUsername.username == username).first()
            if row is None:
                return False
            return row.password_hash == hash_password(password)
        finally:
            session.close()

    def login_employee_by_pin(self, full_name: str, pin: str) -> dict | None:
        session = get_db_session()
        try:
            employee = session.query(Employee).filter(Employee.full_name == full_name).first()
            if employee is None or not employee.is_active:
                return None

            pin_row = session.query(EmployeePin).filter(EmployeePin.employee_id == employee.id).first()
            if pin_row is None or not pin_row.pin_enabled:
                return None

            if pin_row.pin_hash != hash_pin(pin):
                return None

            pin_row.last_used_at = datetime.utcnow()
            session.commit()

            return {
                'employee_id': employee.id,
                'full_name': employee.full_name,
                'role': employee.role,
                'is_active': bool(employee.is_active),
            }
        finally:
            session.close()

    def log_access_attempt(
        self,
        *,
        employee_id: int | None,
        access_type: str,
        target_app: str,
        success: bool,
        ip_address: str | None = None,
        notes: str | None = None,
    ) -> None:
        session = get_db_session()
        try:
            session.add(
                EmployeeAccessLog(
                    employee_id=employee_id,
                    access_type=access_type,
                    target_app=target_app,
                    success=bool(success),
                    ip_address=ip_address,
                    notes=notes,
                )
            )
            session.commit()
        finally:
            session.close()
