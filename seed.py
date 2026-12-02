import os
import sys
import json
from datetime import datetime, timezone

backend_dir = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, backend_dir)

from app import app, db
import bcrypt
from models import User, Farm, SoilRecord, SatelliteObservation, IrrigationLog, WeatherSnapshot

def seed():
    with app.app_context():
        db.create_all()

        # Check if default user exists
        user = User.query.filter_by(email="farmer@karnataka.gov.in").first()
        if not user:
            pw_hash = bcrypt.hashpw("farmer123".encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            user = User(
                full_name="Ramesh Gowda",
                email="farmer@karnataka.gov.in",
                password_hash=pw_hash
            )
            db.session.add(user)
            db.session.commit()
            print("Created default user: farmer@karnataka.gov.in (password: farmer123)")

        # Check if default farm exists
        farm = Farm.query.filter_by(user_id=user.id, name="Mandya Sugarcane Plot").first()
        if not farm:
            # Farm boundary near Mandya, Karnataka
            boundary = [
                {"lat": 12.5220, "lng": 76.8950},
                {"lat": 12.5280, "lng": 76.8960},
                {"lat": 12.5270, "lng": 76.9030},
                {"lat": 12.5210, "lng": 76.9010}
            ]
            farm = Farm(
                user_id=user.id,
                name="Mandya Sugarcane Plot",
                crop="Sugarcane",
                latitude=12.5245,
                longitude=76.8987,
                boundary=json.dumps(boundary),
                is_active=True
            )
            db.session.add(farm)
            db.session.commit()
            print("Created active farm: Mandya Sugarcane Plot")

            # Add demo soil record
            soil = SoilRecord(
                user_id=user.id,
                farm_id=farm.id,
                nitrogen=48.5,
                phosphorus=26.0,
                potassium=165.0,
                ph=6.7,
                moisture=52.0,
                soil_type="Red Sandy Loam",
                source="lab",
                measurement_date=datetime.now(timezone.utc)
            )
            db.session.add(soil)

            # Add demo satellite observation
            sat = SatelliteObservation(
                farm_id=farm.id,
                observation_date=datetime.now(timezone.utc),
                ndvi=0.68,
                cloud_cover=12.0,
                source="demo",
                notes="DEMO DATA — Field canopy healthy. Copernicus Sentinel-2 MSI simulation."
            )
            db.session.add(sat)

            # Add weather snapshot
            weather = WeatherSnapshot(
                farm_id=farm.id,
                temperature=28.5,
                humidity=68.0,
                rainfall=0.0,
                conditions="Partly Cloudy",
                source="cached-demo",
                fetched_at=datetime.now(timezone.utc)
            )
            db.session.add(weather)

            # Add irrigation log
            irr = IrrigationLog(
                farm_id=farm.id,
                recommendation="Check soil moisture before irrigating",
                reason="Soil moisture is at moderate level (52%). Weather forecast indicates low evaporation demand.",
                crop="Sugarcane",
                source="system"
            )
            db.session.add(irr)

            db.session.commit()
            print("Seeded baseline field data (Soil, Satellite demo, Weather, Irrigation advisory)")
        else:
            print("Default farm already exists.")

if __name__ == '__main__':
    seed()
