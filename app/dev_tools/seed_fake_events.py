import random
from datetime import datetime, timedelta

from app.db.session import get_db_session
from app.db.models import (
    Venue,
    Area,
    Camera,
    OccupancyEvent,
    VenueCount,
    AreaCount,
)


EVENT_TYPES = [
    "enter",
    "exit",
    "area_transition",
]


NOTES = [
    "",
    "",
    "",
    "busy rush",
    "large group",
    "security note",
]


def seed_fake_events(num_events: int = 50) -> None:
    session = get_db_session()

    try:
        venue = session.query(Venue).first()
        if not venue:
            print("No venue found. Run seed_initial_data first.")
            return

        areas = session.query(Area).all()
        cameras = session.query(Camera).all()

        if not areas or not cameras:
            print("No areas or cameras found. Seed config first.")
            return

        venue_count = session.query(VenueCount).first()

        if not venue_count:
            print("VenueCount missing.")
            return

        current_count = venue_count.current_count

        print(f"Starting venue count: {current_count}")

        now = datetime.utcnow()

        for i in range(num_events):

            event_type = random.choice(EVENT_TYPES)

            area = random.choice(areas)
            camera = random.choice(cameras)

            delta_minutes = random.randint(1, 120)
            event_time = now - timedelta(minutes=delta_minutes)

            if event_type == "enter":
                change = random.randint(1, 3)
                current_count += change

            elif event_type == "exit":
                change = random.randint(1, 3)
                current_count = max(0, current_count - change)

            else:
                change = 0

            event = OccupancyEvent(
                venue_id=venue.id,
                business_day=event_time.strftime("%Y-%m-%d"),
                event_date=event_time.strftime("%Y-%m-%d"),
                event_hour=event_time.hour,
                event_time=event_time.strftime("%H:%M:%S"),
                camera_id=camera.id,
                area_id=area.id,
                source_area_id=None,
                destination_area_id=None,
                event_type=event_type,
                direction_label=random.choice(["in", "out", "left", "right"]),
                occupancy_count_after=current_count,
                track_id=random.randint(1000, 9999),
                notes=random.choice(NOTES),
                created_by_employee_id=None,
            )

            session.add(event)

        venue_count.current_count = current_count

        session.commit()

        print(f"Inserted {num_events} fake events.")
        print(f"Final venue count: {current_count}")

    finally:
        session.close()


if __name__ == "__main__":
    seed_fake_events(100)