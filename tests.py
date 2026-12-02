import unittest
import json
import os
import sys

backend_dir = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, backend_dir)

from app import app, db
from models import User, Farm, SoilRecord, SatelliteObservation, IrrigationLog, WeatherSnapshot

class PRJ531TestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.test_client()

        with app.app_context():
            db.create_all()

    def tearDown(self):
        with app.app_context():
            try:
                # Clean up only test accounts and their associated test data
                default_user = User.query.filter_by(email='farmer@karnataka.gov.in').first()
                default_uid = default_user.id if default_user else 0
                default_farms = [f.id for f in Farm.query.filter_by(user_id=default_uid).all()]

                SoilRecord.query.filter(SoilRecord.user_id != default_uid).delete()
                if default_farms:
                    IrrigationLog.query.filter(~IrrigationLog.farm_id.in_(default_farms)).delete()
                    SatelliteObservation.query.filter(~SatelliteObservation.farm_id.in_(default_farms)).delete()
                    WeatherSnapshot.query.filter(~WeatherSnapshot.farm_id.in_(default_farms)).delete()
                Farm.query.filter(Farm.user_id != default_uid).delete()
                User.query.filter(User.email != 'farmer@karnataka.gov.in').delete()
                db.session.commit()
            except Exception:
                db.session.rollback()
            db.session.remove()

    def register(self, name="Test Farmer", email="farmer@example.com", password="password123", confirm="password123"):
        return self.client.post('/register', data={
            'full_name': name,
            'email': email,
            'password': password,
            'confirm_password': confirm
        }, follow_redirects=True)

    def login(self, email="farmer@example.com", password="password123"):
        return self.client.post('/login', data={
            'email': email,
            'password': password
        }, follow_redirects=True)

    def logout(self):
        return self.client.get('/logout', follow_redirects=True)

    def test_01_protected_pages_require_auth(self):
        pages = ['/dashboard', '/farms', '/satellite', '/irrigation', '/soil', '/weather', '/history', '/settings']
        for page in pages:
            res = self.client.get(page)
            self.assertEqual(res.status_code, 302, f"{page} should redirect unauthenticated users")
            self.assertIn('/login', res.headers['Location'])

    def test_02_registration_and_validation(self):
        # Successful registration
        res = self.register("Deeksha P", "deeksha@test.com", "secret123", "secret123")
        self.assertIn(b'Registration successful', res.data)

        # Duplicate email registration rejected
        res = self.register("Another Person", "deeksha@test.com", "secret123", "secret123")
        self.assertIn(b'already exists', res.data)

        # Password mismatch rejected
        res = self.register("Mismatch User", "mismatch@test.com", "secret123", "different123")
        self.assertIn(b'do not match', res.data)

    def test_03_login_and_invalid_credentials(self):
        self.register("Keerthana M N", "keerthana@test.com", "secure456", "secure456")

        # Wrong password
        res = self.login("keerthana@test.com", "wrongpass")
        self.assertIn(b'Invalid email or password', res.data)

        # Nonexistent user
        res = self.login("nobody@test.com", "secure456")
        self.assertIn(b'Invalid email or password', res.data)

        # Valid login
        res = self.login("keerthana@test.com", "secure456")
        self.assertIn(b'Farm Dashboard', res.data)
        self.assertIn(b'Keerthana', res.data)

    def test_04_logout(self):
        self.register()
        self.login()
        res = self.logout()
        self.assertIn(b'You have been logged out', res.data)
        # Should be protected again
        res = self.client.get('/dashboard')
        self.assertEqual(res.status_code, 302)

    def test_05_all_eight_navigation_sections_render(self):
        self.register()
        self.login()

        endpoints = [
            ('/dashboard', b'Home / Dashboard'),
            ('/farms', b'Farm Management'),
            ('/satellite', b'Satellite Monitoring'),
            ('/irrigation', b'Smart Irrigation'),
            ('/soil', b'Soil Nutrient Management'),
            ('/weather', b'Weather Conditions'),
            ('/history', b'Historical Logs'),
            ('/settings', b'Settings &amp; Project Information')
        ]
        for url, expected_text in endpoints:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, f"Endpoint {url} failed to load")
            self.assertIn(expected_text, res.data)

    def test_06_farm_lifecycle_and_karnataka_boundary(self):
        self.register()
        self.login()

        # Add farm with Karnataka coordinates (e.g. Mandya lat: 12.52, lng: 76.89)
        res = self.client.post('/farms/add', data={
            'name': 'Mandya Sugarcane Plot',
            'crop': 'Sugarcane',
            'latitude': '12.52',
            'longitude': '76.89'
        }, follow_redirects=True)
        self.assertIn(b'added successfully', res.data)

        with app.app_context():
            u = User.query.filter_by(email="farmer@example.com").first()
            farm = Farm.query.filter_by(user_id=u.id, name='Mandya Sugarcane Plot').first()
            self.assertIsNotNone(farm)
            farm_id = farm.id

        # Activate farm
        res = self.client.post(f'/farms/{farm_id}/activate', follow_redirects=True)
        self.assertIn(b'active farm', res.data)

        # Save valid Karnataka boundary via JSON API (3 points minimum)
        boundary_pts = [
            {'lat': 12.521, 'lng': 76.891},
            {'lat': 12.525, 'lng': 76.891},
            {'lat': 12.523, 'lng': 76.895}
        ]
        res = self.client.post(f'/api/farms/{farm_id}/boundary',
                               data=json.dumps({'boundary': boundary_pts}),
                               content_type='application/json')
        data = json.loads(res.data)
        self.assertTrue(data.get('success'))

        # Save boundary with points outside Karnataka (e.g. lat: 25.0) rejected
        bad_boundary = [
            {'lat': 25.0, 'lng': 80.0},
            {'lat': 25.1, 'lng': 80.0},
            {'lat': 25.0, 'lng': 80.1}
        ]
        res = self.client.post(f'/api/farms/{farm_id}/boundary',
                               data=json.dumps({'boundary': bad_boundary}),
                               content_type='application/json')
        self.assertEqual(res.status_code, 400)

    def test_07_soil_records_crud(self):
        self.register()
        self.login()

        # Add soil record
        res = self.client.post('/soil/add', data={
            'nitrogen': '55.5',
            'phosphorus': '28.0',
            'potassium': '145.0',
            'ph': '6.8',
            'moisture': '42.0',
            'soil_type': 'Red Sandy Loam',
            'source': 'lab'
        }, follow_redirects=True)
        self.assertIn(b'added successfully', res.data)

        with app.app_context():
            u = User.query.filter_by(email="farmer@example.com").first()
            rec = SoilRecord.query.filter_by(user_id=u.id).first()
            self.assertIsNotNone(rec)
            self.assertEqual(rec.nitrogen, 55.5)
            rec_id = rec.id

        # Edit soil record
        res = self.client.post(f'/soil/{rec_id}/edit', data={
            'nitrogen': '60.0',
            'phosphorus': '30.0',
            'potassium': '150.0',
            'ph': '7.0',
            'moisture': '45.0',
            'soil_type': 'Red Sandy Loam',
            'source': 'sensor'
        }, follow_redirects=True)
        self.assertIn(b'updated', res.data)

        with app.app_context():
            updated = SoilRecord.query.get(rec_id)
            self.assertEqual(updated.nitrogen, 60.0)
            self.assertEqual(updated.source, 'sensor')

        # Delete soil record
        res = self.client.post(f'/soil/{rec_id}/delete', follow_redirects=True)
        self.assertIn(b'deleted', res.data)
        with app.app_context():
            self.assertIsNone(SoilRecord.query.get(rec_id))

    def test_08_satellite_and_irrigation_with_demo_labels(self):
        self.register()
        self.login()

        # Add & activate farm with boundary
        self.client.post('/farms/add', data={'name': 'Dharwad Cotton Field', 'crop': 'Cotton', 'latitude': '15.45', 'longitude': '75.00'})
        with app.app_context():
            u = User.query.filter_by(email="farmer@example.com").first()
            farm = Farm.query.filter_by(user_id=u.id, name='Dharwad Cotton Field').first()
            farm.is_active = True
            farm.boundary = json.dumps([{'lat': 15.45, 'lng': 75.00}, {'lat': 15.46, 'lng': 75.00}, {'lat': 15.45, 'lng': 75.01}])
            db.session.commit()

        # Satellite fetch calculates Sentinel-2 spectral observations
        res = self.client.post('/api/satellite/fetch')
        data = json.loads(res.data)
        self.assertTrue(data.get('success'))

        # Irrigation recommendation generation
        res = self.client.post('/api/irrigation/generate')
        data = json.loads(res.data)
        self.assertTrue(data.get('success'))
        self.assertIn('recommendation', data)
        data = json.loads(res.data)
        self.assertTrue(data.get('success'))
        self.assertIn('recommendation', data)

    def test_09_settings_and_team_members(self):
        self.register()
        self.login()

        res = self.client.get('/settings')
        self.assertEqual(res.status_code, 200)
        self.assertIn(b'PRJ_531', res.data)
        self.assertIn(b'Deeksha P', res.data)
        self.assertIn(b'20231CSE0298', res.data)
        self.assertIn(b'Keerthana M N', res.data)
        self.assertIn(b'20231CSE0265', res.data)
        self.assertIn(b'Arthika Anand Shetty', res.data)
        self.assertIn(b'20231CSE0312', res.data)

    def test_10_irrigation_history_fao56_and_status_tracking(self):
        self.register("Test Farmer", "farmer_test@test.com", "secret123", "secret123")
        self.login("farmer_test@test.com", "secret123")

        # Create active farm in Karnataka
        self.client.post('/farms/add', data={
            'name': 'Mysuru Test Farm',
            'crop': 'Ragi',
            'latitude': '12.30',
            'longitude': '76.65'
        })
        with app.app_context():
            u = User.query.filter_by(email="farmer_test@test.com").first()
            f = Farm.query.filter_by(user_id=u.id, name='Mysuru Test Farm').first()
            f.is_active = True
            db.session.commit()
            farm_id = f.id

        # Add soil and weather telemetry for the farm so FAO-56 calculates
        self.client.post('/soil/add', data={
            'farm_id': str(farm_id),
            'nitrogen': '50.0',
            'phosphorus': '25.0',
            'potassium': '160.0',
            'ph': '6.8',
            'moisture': '42.0',
            'soil_type': 'Red Loam',
            'source': 'sensor'
        })

        # Generate recommendation
        res = self.client.post('/api/irrigation/generate')
        self.assertEqual(res.status_code, 200)

        # Check IrrigationLog stored with FAO-56 metrics
        with app.app_context():
            log = IrrigationLog.query.filter_by(farm_id=farm_id).first()
            self.assertIsNotNone(log)
            self.assertEqual(log.status, 'Pending')
            self.assertIsNotNone(log.et0)
            self.assertIsNotNone(log.kc)
            self.assertIsNotNone(log.etc)
            self.assertIsNotNone(log.nir)
            self.assertIsNotNone(log.water_req_liters)
            log_id = log.id

        # Test details endpoint
        res = self.client.get(f'/api/irrigation/{log_id}/details')
        self.assertEqual(res.status_code, 200)
        details = json.loads(res.data)
        self.assertTrue(details.get('success'))
        self.assertEqual(details['record']['id'], log_id)
        self.assertEqual(details['record']['status'], 'Pending')

        # Test updating status to 'Completed' with actual irrigation amount
        res = self.client.post(f'/api/irrigation/{log_id}/status',
                               data=json.dumps({
                                   'status': 'Completed',
                                   'actual_amount': 18500.0,
                                   'actual_unit': 'litres/acre'
                               }),
                               content_type='application/json')
        self.assertEqual(res.status_code, 200)
        update_res = json.loads(res.data)
        self.assertTrue(update_res.get('success'))
        self.assertEqual(update_res['log']['status'], 'Completed')
        self.assertEqual(update_res['log']['actual_amount'], 18500.0)

        # Verify database record updated
        with app.app_context():
            updated_log = IrrigationLog.query.get(log_id)
            self.assertEqual(updated_log.status, 'Completed')
            self.assertEqual(updated_log.actual_amount, 18500.0)

        # Test analytics endpoint
        res = self.client.get('/api/irrigation/analytics')
        self.assertEqual(res.status_code, 200)
        analytics = json.loads(res.data)
        self.assertTrue(analytics.get('success'))
        self.assertIn('graph1', analytics)
        self.assertIn('graph2', analytics)
        self.assertIn('graph3', analytics)
        self.assertTrue(len(analytics['graph2']) > 0)
        self.assertEqual(analytics['graph2'][0]['actual'], 18500.0)

        # Test cross-user security: another user cannot access or update this log
        self.logout()
        self.register("Attacker", "attacker@test.com", "secret123", "secret123")
        self.login("attacker@test.com", "secret123")

        # Try to view details of user 1's log
        res = self.client.get(f'/api/irrigation/{log_id}/details')
        self.assertEqual(res.status_code, 403)

        # Try to update status of user 1's log
        res = self.client.post(f'/api/irrigation/{log_id}/status',
                               data=json.dumps({'status': 'Skipped'}),
                               content_type='application/json')
        self.assertEqual(res.status_code, 403)


if __name__ == '__main__':
    unittest.main()
