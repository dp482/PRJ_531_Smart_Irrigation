import sqlite3
import os

basedir = os.path.abspath(os.path.dirname(__file__))

def migrate():
    db_paths = [
        os.path.join(basedir, 'prj531.db'),
        os.path.join(basedir, 'instance', 'prj531.db')
    ]
    for db_path in db_paths:
        if not os.path.exists(db_path):
            continue
        print(f"Migrating {db_path}...")
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(irrigation_log)")
        existing_cols = [row[1] for row in cursor.fetchall()]

        new_cols = [
            ("soil_moisture", "FLOAT"),
            ("soil_source", "VARCHAR(50)"),
            ("weather_conditions", "VARCHAR(200)"),
            ("rainfall", "FLOAT"),
            ("et0", "FLOAT"),
            ("kc", "FLOAT"),
            ("etc", "FLOAT"),
            ("peff", "FLOAT"),
            ("nir", "FLOAT"),
            ("water_req_liters", "FLOAT"),
            ("status", "VARCHAR(30) DEFAULT 'Pending'"),
            ("actual_amount", "FLOAT"),
            ("actual_unit", "VARCHAR(30) DEFAULT 'litres/acre'")
        ]

        for col_name, col_type in new_cols:
            if col_name not in existing_cols:
                cursor.execute(f"ALTER TABLE irrigation_log ADD COLUMN {col_name} {col_type}")
                print(f"Added column: {col_name}")

        cursor.execute("UPDATE irrigation_log SET status = 'Pending' WHERE status IS NULL")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=54.0, soil_source='sensor', weather_conditions='Clear Sky', rainfall=0.0,
            et0=4.8, kc=1.20, etc=5.76, peff=0.0, nir=5.76, water_req_liters=23310, status='Pending'
            WHERE id=1""")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=42.0, soil_source='sensor', weather_conditions='Partly Cloudy', rainfall=0.0,
            et0=4.5, kc=1.00, etc=4.50, peff=0.0, nir=4.50, water_req_liters=18211, status='Completed',
            actual_amount=18000.0, actual_unit='litres/acre'
            WHERE id=2""")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=38.0, soil_source='lab', weather_conditions='Sunny', rainfall=0.0,
            et0=5.1, kc=1.05, etc=5.35, peff=0.0, nir=5.35, water_req_liters=21651, status='Completed',
            actual_amount=21500.0, actual_unit='litres/acre'
            WHERE id=3""")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=65.0, soil_source='sensor', weather_conditions='Light Rain', rainfall=4.5,
            et0=3.8, kc=0.95, etc=3.61, peff=3.6, nir=0.01, water_req_liters=40, status='Skipped',
            actual_amount=0.0, actual_unit='litres/acre'
            WHERE id=4""")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=48.0, soil_source='lab', weather_conditions='Clear Sky', rainfall=0.0,
            et0=4.9, kc=1.05, etc=5.14, peff=0.0, nir=5.14, water_req_liters=20801, status='Pending'
            WHERE id=5""")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=52.0, soil_source='lab', weather_conditions='Partly Cloudy', rainfall=0.0,
            et0=4.7, kc=1.20, etc=5.64, peff=0.0, nir=5.64, water_req_liters=22825, status='Pending'
            WHERE id=6""")

        cursor.execute("""UPDATE irrigation_log SET 
            soil_moisture=45.0, soil_source='sensor', weather_conditions='Clear Sky', rainfall=0.0,
            et0=4.2, kc=1.00, etc=4.20, peff=0.0, nir=2.80, water_req_liters=11331, status='Completed',
            actual_amount=11000.0, actual_unit='litres/acre'
            WHERE id=7""")

        conn.commit()
        cursor.execute("PRAGMA table_info(irrigation_log)")
        cols = [r[1] for r in cursor.fetchall()]
        print(f"Final columns in {db_path}: {cols}")
        conn.close()

if __name__ == '__main__':
    migrate()
