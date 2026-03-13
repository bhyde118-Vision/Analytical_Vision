from __future__ import annotations

from datetime import datetime
from typing import Any
import random

from sqlalchemy import or_

from app.core.security import hash_password, hash_pin
from app.db.models import Employee, EmployeePin, EmployeeUsername, Venue
from app.db.session import get_db_session


class EmployeeService:
    ROLE_OPTIONS = [
        "Admin",
        "Manager",
        "Security",
        "Bartender",
        "Barback",
        "ReadOnly",
    ]

    def get_all_employees(
        self,
        *,
        search_text: str | None = None,
        role: str | None = None,
        active_only: bool | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        session = get_db_session()
        try:
            query = session.query(Employee)

            if role and role != "all":
                query = query.filter(Employee.role == role)

            if active_only is True:
                query = query.filter(Employee.is_active.is_(True))
            elif active_only is False:
                query = query.filter(Employee.is_active.is_(False))

            if search_text:
                text = f"%{search_text.strip()}%"
                username_employee_ids: list[int] = []

                username_rows = (
                    session.query(EmployeeUsername)
                    .filter(EmployeeUsername.username.ilike(text))
                    .all()
                )
                for row in username_rows:
                    if row.employee_id is not None:
                        username_employee_ids.append(int(row.employee_id))

                query = query.filter(
                    or_(
                        Employee.full_name.ilike(text),
                        Employee.id.in_(username_employee_ids) if username_employee_ids else False,
                    )
                )

            if hasattr(Employee, "updated_at"):
                query = query.order_by(Employee.updated_at.desc(), Employee.id.desc())
            elif hasattr(Employee, "created_at"):
                query = query.order_by(Employee.created_at.desc(), Employee.id.desc())
            else:
                query = query.order_by(Employee.id.desc())

            if limit:
                query = query.limit(limit)

            employees = query.all()
            return self._build_employee_rows(session, employees)
        finally:
            session.close()

    def get_active_employee_choices(self) -> list[dict[str, Any]]:
        rows = self.get_all_employees(active_only=True)
        return sorted(rows, key=lambda row: ((row.get("full_name") or "").lower(), row.get("id") or 0))

    def get_employee_by_id(self, employee_id: int) -> dict[str, Any] | None:
        session = get_db_session()
        try:
            employee = session.query(Employee).filter(Employee.id == employee_id).first()
            if employee is None:
                return None
            rows = self._build_employee_rows(session, [employee])
            return rows[0] if rows else None
        finally:
            session.close()

    def get_role_options(self) -> list[str]:
        return list(self.ROLE_OPTIONS)

    def create_employee(
        self,
        *,
        full_name: str,
        username: str | None = None,
        pin: str | None = None,
        role: str = "ReadOnly",
        is_active: bool = True,
    ) -> Employee:
        clean_full_name = (full_name or "").strip()
        clean_username = (username or "").strip()
        clean_pin = (pin or "").strip()
        clean_role = (role or "ReadOnly").strip()

        if not clean_full_name:
            raise ValueError("Employee full name is required.")

        if clean_role not in self.ROLE_OPTIONS:
            raise ValueError(f"Invalid role: {clean_role}")

        if clean_pin and (not clean_pin.isdigit() or len(clean_pin) < 4):
            raise ValueError("PIN must be numeric and at least 4 digits.")

        session = get_db_session()
        try:
            existing_employee = (
                session.query(Employee)
                .filter(Employee.full_name == clean_full_name)
                .first()
            )
            if existing_employee is not None:
                raise ValueError(f"Employee '{clean_full_name}' already exists.")

            if clean_username:
                existing_username = (
                    session.query(EmployeeUsername)
                    .filter(EmployeeUsername.username == clean_username)
                    .first()
                )
                if existing_username is not None:
                    raise ValueError(f"Username '{clean_username}' already exists.")

            venue = session.query(Venue).order_by(Venue.id.asc()).first()
            if venue is None:
                raise ValueError("No venue found. Seed the venue first.")

            employee = Employee(
                venue_id=venue.id,
                full_name=clean_full_name,
                role=clean_role,
                is_active=bool(is_active),
            )
            session.add(employee)
            session.commit()
            session.refresh(employee)

            if clean_pin:
                session.add(
                    EmployeePin(
                        employee_id=employee.id,
                        pin_hash=hash_pin(clean_pin),
                        pin_enabled=True,
                    )
                )

            if clean_username:
                session.add(
                    EmployeeUsername(
                        employee_id=employee.id,
                        username=clean_username,
                        password_hash=hash_password("CHANGE_ME"),
                    )
                )

            session.commit()
            session.refresh(employee)
            return employee
        finally:
            session.close()

    def update_employee(
        self,
        employee_id: int,
        *,
        full_name: str | None = None,
        username: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> bool:
        session = get_db_session()
        try:
            employee = session.query(Employee).filter(Employee.id == employee_id).first()
            if employee is None:
                return False

            if full_name is not None:
                clean_full_name = full_name.strip()
                if not clean_full_name:
                    raise ValueError("Employee full name cannot be empty.")

                existing_name = (
                    session.query(Employee)
                    .filter(Employee.full_name == clean_full_name, Employee.id != employee_id)
                    .first()
                )
                if existing_name is not None:
                    raise ValueError(f"Employee name '{clean_full_name}' already exists.")

                employee.full_name = clean_full_name

            if role is not None:
                clean_role = role.strip()
                if clean_role not in self.ROLE_OPTIONS:
                    raise ValueError(f"Invalid role: {clean_role}")
                employee.role = clean_role

            if is_active is not None:
                employee.is_active = bool(is_active)

            if username is not None:
                clean_username = username.strip()

                username_row = (
                    session.query(EmployeeUsername)
                    .filter(EmployeeUsername.employee_id == employee_id)
                    .first()
                )

                if clean_username:
                    existing_username = (
                        session.query(EmployeeUsername)
                        .filter(
                            EmployeeUsername.username == clean_username,
                            EmployeeUsername.employee_id != employee_id,
                        )
                        .first()
                    )
                    if existing_username is not None:
                        raise ValueError(f"Username '{clean_username}' already exists.")

                    if username_row is None:
                        session.add(
                            EmployeeUsername(
                                employee_id=employee_id,
                                username=clean_username,
                                password_hash=hash_password("CHANGE_ME"),
                            )
                        )
                    else:
                        username_row.username = clean_username
                else:
                    if username_row is not None:
                        session.delete(username_row)

            if hasattr(employee, "updated_at"):
                employee.updated_at = datetime.utcnow()

            session.commit()
            return True
        finally:
            session.close()

    def set_employee_active(self, employee_id: int, is_active: bool) -> bool:
        session = get_db_session()
        try:
            employee = session.query(Employee).filter(Employee.id == employee_id).first()
            if employee is None:
                return False

            employee.is_active = bool(is_active)
            if hasattr(employee, "updated_at"):
                employee.updated_at = datetime.utcnow()
            session.commit()
            return True
        finally:
            session.close()

    def reset_pin(self, employee_id: int, new_pin: str | None = None) -> str:
        clean_pin = (new_pin or "").strip() or f"{random.randint(1000, 9999)}"
        if not clean_pin.isdigit() or len(clean_pin) < 4:
            raise ValueError("PIN must be numeric and at least 4 digits.")

        session = get_db_session()
        try:
            employee = session.query(Employee).filter(Employee.id == employee_id).first()
            if employee is None:
                raise ValueError("Employee not found.")

            pin_row = session.query(EmployeePin).filter(EmployeePin.employee_id == employee_id).first()
            if pin_row is None:
                pin_row = EmployeePin(
                    employee_id=employee_id,
                    pin_hash=hash_pin(clean_pin),
                    pin_enabled=True,
                )
                session.add(pin_row)
            else:
                pin_row.pin_hash = hash_pin(clean_pin)
                pin_row.pin_enabled = True

            if hasattr(pin_row, "updated_at"):
                pin_row.updated_at = datetime.utcnow()

            session.commit()
            return clean_pin
        finally:
            session.close()

    def set_pin_enabled(self, employee_id: int, enabled: bool) -> bool:
        session = get_db_session()
        try:
            pin_row = session.query(EmployeePin).filter(EmployeePin.employee_id == employee_id).first()
            if pin_row is None:
                return False

            pin_row.pin_enabled = bool(enabled)
            if hasattr(pin_row, "updated_at"):
                pin_row.updated_at = datetime.utcnow()
            session.commit()
            return True
        finally:
            session.close()

    def _build_employee_rows(self, session, employees: list[Employee]) -> list[dict[str, Any]]:
        if not employees:
            return []

        employee_ids = [employee.id for employee in employees]
        pin_rows = {
            row.employee_id: row
            for row in session.query(EmployeePin).filter(EmployeePin.employee_id.in_(employee_ids)).all()
        }
        username_rows = {
            row.employee_id: row
            for row in session.query(EmployeeUsername).filter(EmployeeUsername.employee_id.in_(employee_ids)).all()
        }

        rows: list[dict[str, Any]] = []
        for employee in employees:
            pin_row = pin_rows.get(employee.id)
            username_row = username_rows.get(employee.id)
            rows.append(
                {
                    "id": employee.id,
                    "venue_id": employee.venue_id,
                    "full_name": employee.full_name,
                    "role": employee.role,
                    "is_active": bool(employee.is_active),
                    "username": getattr(username_row, "username", "") if username_row else "",
                    "has_username": username_row is not None,
                    "pin_enabled": bool(getattr(pin_row, "pin_enabled", False)) if pin_row else False,
                    "has_pin": pin_row is not None,
                    "created_at": getattr(employee, "created_at", None),
                    "updated_at": getattr(employee, "updated_at", None),
                }
            )
        return rows
