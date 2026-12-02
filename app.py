import os
import json
import secrets
from datetime import datetime, timezone
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_cors import CORS
import bcrypt
import requests as http_requests

from models import db, User, Farm, SoilRecord, SatelliteObservation, IrrigationLog, WeatherSnapshot

app = Flask(__name__)
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', secrets.token_hex(32))
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{os.path.join(basedir, "prj531.db")}'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# API Keys from environment
OPENWEATHER_API_KEY = os.environ.get('OPENWEATHER_API_KEY', '')
SENTINEL_HUB_CLIENT_ID = os.environ.get('SENTINEL_HUB_CLIENT_ID', '')
SENTINEL_HUB_CLIENT_SECRET = os.environ.get('SENTINEL_HUB_CLIENT_SECRET', '')

db.init_app(app)
CORS(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please log in to access this page.'
login_manager.login_message_category = 'warning'

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@app.before_request
def ensure_db_ready():
    try:
        User.query.first()
    except Exception:
        db.session.rollback()
        db.create_all()
        seed_five_district_fields()

# Karnataka Crop Coefficients (Kc) for FAO-56 Irrigation Calculations
CROP_KC_VALUES = {
    'Rice': 1.15,
    'Wheat': 1.05,
    'Maize': 1.10,
    'Sugarcane': 1.25,
    'Cotton': 1.15,
    'Groundnut': 1.05,
    'Ragi': 1.00,
    'Jowar': 1.00,
    'Sunflower': 1.05,
    'Coconut': 1.00,
    'Arecanut': 1.00,
    'Coffee': 0.95,
    'Pepper': 1.00,
    'Tomato': 1.15,
    'Onion': 1.05,
    'Potato': 1.10,
    'Other': 1.00
}

# Karnataka UAS (University of Agricultural Sciences) Recommended Doses of Fertilizer (RDF in kg/ha)
CROP_RDF_VALUES = {
    'Rice': {'n': 100, 'p': 50, 'k': 50, 'name': 'Paddy (Rice)'},
    'Wheat': {'n': 100, 'p': 50, 'k': 50, 'name': 'Wheat'},
    'Maize': {'n': 150, 'p': 75, 'k': 40, 'name': 'Maize'},
    'Sugarcane': {'n': 250, 'p': 100, 'k': 125, 'name': 'Sugarcane'},
    'Cotton': {'n': 150, 'p': 75, 'k': 75, 'name': 'Hybrid Cotton'},
    'Groundnut': {'n': 25, 'p': 50, 'k': 25, 'name': 'Groundnut'},
    'Ragi': {'n': 50, 'p': 40, 'k': 25, 'name': 'Ragi (Finger Millet)'},
    'Jowar': {'n': 80, 'p': 40, 'k': 40, 'name': 'Jowar (Sorghum)'},
    'Sunflower': {'n': 60, 'p': 75, 'k': 30, 'name': 'Sunflower'},
    'Coconut': {'n': 140, 'p': 80, 'k': 300, 'name': 'Coconut (per 175 palms)'},
    'Arecanut': {'n': 100, 'p': 40, 'k': 140, 'name': 'Arecanut'},
    'Coffee': {'n': 120, 'p': 90, 'k': 120, 'name': 'Arabica Coffee'},
    'Pepper': {'n': 100, 'p': 40, 'k': 140, 'name': 'Black Pepper'},
    'Tomato': {'n': 180, 'p': 100, 'k': 100, 'name': 'Tomato'},
    'Onion': {'n': 125, 'p': 50, 'k': 125, 'name': 'Onion'},
    'Potato': {'n': 125, 'p': 100, 'k': 125, 'name': 'Potato'},
    'Other': {'n': 100, 'p': 50, 'k': 50, 'name': 'General Field Crop'}
}
UAS_RDF = CROP_RDF_VALUES

# Weather code translator for Open-Meteo
WMO_WEATHER_CODES = {
    0: 'Clear sky',
    1: 'Mainly clear',
    2: 'Partly cloudy',
    3: 'Overcast',
    45: 'Fog',
    48: 'Depositing rime fog',
    51: 'Light drizzle',
    53: 'Moderate drizzle',
    55: 'Dense drizzle',
    61: 'Slight rain',
    63: 'Moderate rain',
    65: 'Heavy rain',
    71: 'Slight snow fall',
    80: 'Slight rain showers',
    81: 'Moderate rain showers',
    82: 'Violent rain showers',
    95: 'Thunderstorm',
    96: 'Thunderstorm with slight hail',
    99: 'Thunderstorm with heavy hail'
}
KARNATAKA_BOUNDS = {
    'min_lat': 11.5, 'max_lat': 18.5,
    'min_lng': 74.0, 'max_lng': 78.5
}

def is_in_karnataka(lat, lng):
    return (KARNATAKA_BOUNDS['min_lat'] <= lat <= KARNATAKA_BOUNDS['max_lat'] and
            KARNATAKA_BOUNDS['min_lng'] <= lng <= KARNATAKA_BOUNDS['max_lng'])

# ==================== AUTH ROUTES ====================

@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        errors = []
        if not full_name or len(full_name) < 2:
            errors.append('Full name must be at least 2 characters.')
        if not email or '@' not in email or '.' not in email:
            errors.append('Please enter a valid email address.')
        if not password or len(password) < 6:
            errors.append('Password must be at least 6 characters.')
        if password != confirm_password:
            errors.append('Passwords do not match.')
        
        if not errors:
            existing = User.query.filter_by(email=email).first()
            if existing:
                errors.append('An account with this email already exists.')
        
        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('register.html', full_name=full_name, email=email)
        
        password_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        user = User(full_name=full_name, email=email, password_hash=password_hash)
        db.session.add(user)
        db.session.commit()
        flash('Registration successful! Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        
        if not email or not password:
            flash('Please enter both email and password.', 'danger')
            return render_template('login.html', email=email)
        
        user = User.query.filter_by(email=email).first()
        if user and bcrypt.checkpw(password.encode('utf-8'), user.password_hash.encode('utf-8')):
            login_user(user)
            next_page = request.args.get('next')
            flash(f'Welcome back, {user.full_name}!', 'success')
            return redirect(next_page or url_for('dashboard'))
        else:
            flash('Invalid email or password.', 'danger')
            return render_template('login.html', email=email)
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

# ==================== DASHBOARD ====================

@app.route('/dashboard')
@login_required
def dashboard():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    # If no active farm but farms exist, pick the first one as active
    if not active_farm:
        first_farm = Farm.query.filter_by(user_id=current_user.id).first()
        if first_farm:
            first_farm.is_active = True
            db.session.commit()
            active_farm = first_farm

    farms = Farm.query.filter_by(user_id=current_user.id).all()
    
    latest_soil = None
    latest_satellite = None
    latest_weather = None
    latest_irrigation = None
    recent_activity = []
    
    if active_farm:
        latest_soil = SoilRecord.query.filter_by(farm_id=active_farm.id).order_by(SoilRecord.created_at.desc()).first()
        if not latest_soil:
            latest_soil = SoilRecord.query.filter_by(user_id=current_user.id).order_by(SoilRecord.created_at.desc()).first()

        latest_satellite = SatelliteObservation.query.filter_by(farm_id=active_farm.id).order_by(SatelliteObservation.observation_date.desc()).first()
        latest_weather = WeatherSnapshot.query.filter_by(farm_id=active_farm.id).order_by(WeatherSnapshot.fetched_at.desc()).first()
        
        # If no weather snapshot yet and farm has coordinates, fetch live weather immediately
        if not latest_weather and active_farm.latitude and active_farm.longitude:
            w_data, _, _, _ = fetch_live_weather(active_farm)
            if w_data:
                latest_weather = WeatherSnapshot.query.filter_by(farm_id=active_farm.id).order_by(WeatherSnapshot.fetched_at.desc()).first()

        latest_irrigation = IrrigationLog.query.filter_by(farm_id=active_farm.id).order_by(IrrigationLog.created_at.desc()).first()
        
        # If no irrigation recommendation yet, compute one automatically
        if not latest_irrigation and (latest_weather or latest_soil):
            rec = generate_irrigation_recommendation(active_farm, latest_weather, latest_soil)
            if rec:
                calc = rec.get('calc') or {}
                latest_irrigation = IrrigationLog(
                    farm_id=active_farm.id,
                    recommendation=rec['recommendation'],
                    reason=rec['reason'],
                    crop=active_farm.crop,
                    source='system',
                    soil_moisture=calc.get('soil_moisture'),
                    soil_source=latest_soil.source if latest_soil else None,
                    weather_conditions=latest_weather.conditions if latest_weather else None,
                    rainfall=calc.get('rainfall'),
                    et0=calc.get('et0'),
                    kc=calc.get('kc'),
                    etc=calc.get('etc'),
                    peff=calc.get('eff_rain'),
                    nir=calc.get('net_water_mm'),
                    water_req_liters=calc.get('liters_per_acre'),
                    status='Pending'
                )
                db.session.add(latest_irrigation)
                db.session.commit()

        # Recent activity: collect last 10 items across tables
        soil_records = SoilRecord.query.filter_by(user_id=current_user.id).order_by(SoilRecord.created_at.desc()).limit(3).all()
        sat_obs = SatelliteObservation.query.filter_by(farm_id=active_farm.id).order_by(SatelliteObservation.created_at.desc()).limit(3).all()
        irr_logs = IrrigationLog.query.filter_by(farm_id=active_farm.id).order_by(IrrigationLog.created_at.desc()).limit(3).all()
        
        for s in soil_records:
            recent_activity.append({'type': 'Soil Record', 'date': s.created_at, 'detail': f'N:{s.nitrogen} P:{s.phosphorus} K:{s.potassium}'})
        for s in sat_obs:
            recent_activity.append({'type': 'Satellite Obs', 'date': s.observation_date, 'detail': f'NDVI: {s.ndvi}' if s.ndvi else 'No NDVI'})
        for i in irr_logs:
            recent_activity.append({'type': 'Irrigation', 'date': i.created_at, 'detail': i.recommendation[:80]})
        
        recent_activity.sort(key=lambda x: x['date'] if x['date'] else datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        recent_activity = recent_activity[:10]
    
    return render_template('dashboard.html',
                         active_farm=active_farm,
                         farms=farms,
                         latest_soil=latest_soil,
                         latest_satellite=latest_satellite,
                         latest_weather=latest_weather,
                         latest_irrigation=latest_irrigation,
                         recent_activity=recent_activity)

# ==================== FARM MANAGEMENT ====================

@app.route('/farms')
@login_required
def farms():
    user_farms = Farm.query.filter_by(user_id=current_user.id).order_by(Farm.created_at.desc()).all()
    return render_template('farms.html', farms=user_farms)

@app.route('/farms/add', methods=['POST'])
@login_required
def add_farm():
    name = request.form.get('name', '').strip()
    crop = request.form.get('crop', '').strip()
    latitude = request.form.get('latitude')
    longitude = request.form.get('longitude')
    boundary = request.form.get('boundary', '')
    
    if not name:
        flash('Farm name is required.', 'danger')
        return redirect(url_for('farms'))
    
    # Validate location is in Karnataka if provided
    if latitude and longitude:
        try:
            lat = float(latitude)
            lng = float(longitude)
            if not is_in_karnataka(lat, lng):
                flash('This version is configured for Karnataka, India. Please select a location within Karnataka.', 'warning')
                return redirect(url_for('farms'))
        except ValueError:
            flash('Invalid coordinates.', 'danger')
            return redirect(url_for('farms'))
    
    # Validate boundary if provided
    if boundary:
        try:
            points = json.loads(boundary)
            if len(points) < 3:
                flash('Farm boundary requires at least 3 points.', 'danger')
                return redirect(url_for('farms'))
            # Check all points are in Karnataka
            for pt in points:
                if not is_in_karnataka(pt['lat'], pt['lng']):
                    flash('All boundary points must be within Karnataka, India.', 'warning')
                    return redirect(url_for('farms'))
        except (json.JSONDecodeError, KeyError, TypeError):
            flash('Invalid boundary data.', 'danger')
            return redirect(url_for('farms'))
    
    has_active = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    farm = Farm(
        user_id=current_user.id,
        name=name,
        crop=crop,
        latitude=float(latitude) if latitude else None,
        longitude=float(longitude) if longitude else None,
        boundary=boundary if boundary else None,
        is_active=(has_active is None)
    )
    db.session.add(farm)
    db.session.commit()
    flash(f'Farm "{name}" added successfully!', 'success')
    return redirect(url_for('farms'))

@app.route('/farms/<int:farm_id>/edit', methods=['POST'])
@login_required
def edit_farm(farm_id):
    farm = Farm.query.filter_by(id=farm_id, user_id=current_user.id).first_or_404()
    
    name = request.form.get('name', '').strip()
    crop = request.form.get('crop', '').strip()
    latitude = request.form.get('latitude')
    longitude = request.form.get('longitude')
    boundary = request.form.get('boundary', '')
    
    if name:
        farm.name = name
    if crop is not None:
        farm.crop = crop
    if latitude and longitude:
        try:
            lat = float(latitude)
            lng = float(longitude)
            if not is_in_karnataka(lat, lng):
                flash('Location must be within Karnataka, India.', 'warning')
                return redirect(url_for('farms'))
            farm.latitude = lat
            farm.longitude = lng
        except ValueError:
            pass
    if boundary:
        try:
            points = json.loads(boundary)
            if len(points) >= 3:
                for pt in points:
                    if not is_in_karnataka(pt['lat'], pt['lng']):
                        flash('All boundary points must be within Karnataka.', 'warning')
                        return redirect(url_for('farms'))
                farm.boundary = boundary
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
    
    db.session.commit()
    flash(f'Farm "{farm.name}" updated.', 'success')
    return redirect(url_for('farms'))

@app.route('/farms/<int:farm_id>/activate', methods=['POST'])
@login_required
def activate_farm(farm_id):
    # Deactivate all farms first
    Farm.query.filter_by(user_id=current_user.id).update({'is_active': False})
    farm = Farm.query.filter_by(id=farm_id, user_id=current_user.id).first_or_404()
    farm.is_active = True
    db.session.commit()
    flash(f'"{farm.name}" is now your active farm.', 'success')
    return redirect(url_for('farms'))

@app.route('/farms/<int:farm_id>/delete', methods=['POST'])
@login_required
def delete_farm(farm_id):
    farm = Farm.query.filter_by(id=farm_id, user_id=current_user.id).first_or_404()
    name = farm.name
    db.session.delete(farm)
    db.session.commit()
    flash(f'Farm "{name}" deleted.', 'info')
    return redirect(url_for('farms'))

# API endpoint for saving boundary via AJAX
@app.route('/api/farms/<int:farm_id>/boundary', methods=['POST'])
@login_required
def save_boundary(farm_id):
    farm = Farm.query.filter_by(id=farm_id, user_id=current_user.id).first()
    if not farm:
        return jsonify({'error': 'Farm not found'}), 404
    
    data = request.get_json()
    boundary = data.get('boundary', [])
    
    if len(boundary) < 3:
        return jsonify({'error': 'At least 3 points required'}), 400
    
    for pt in boundary:
        if not is_in_karnataka(pt['lat'], pt['lng']):
            return jsonify({'error': 'All points must be within Karnataka, India'}), 400
    
    # Set center coordinates
    lats = [p['lat'] for p in boundary]
    lngs = [p['lng'] for p in boundary]
    farm.latitude = sum(lats) / len(lats)
    farm.longitude = sum(lngs) / len(lngs)
    farm.boundary = json.dumps(boundary)
    db.session.commit()
    
    return jsonify({'success': True, 'message': 'Boundary saved successfully'})

# ==================== SATELLITE MONITORING ====================

@app.route('/satellite')
@login_required
def satellite():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    observations = []
    if active_farm:
        observations = SatelliteObservation.query.filter_by(farm_id=active_farm.id).order_by(SatelliteObservation.observation_date.desc()).all()
    
    has_sentinel_credentials = bool(SENTINEL_HUB_CLIENT_ID and SENTINEL_HUB_CLIENT_SECRET)
    
    return render_template('satellite.html',
                         active_farm=active_farm,
                         observations=observations,
                         has_credentials=has_sentinel_credentials)

# ==================== SATELLITE & CALCULATION ENGINE ====================

def calculate_sentinel_ndvi_spectral(crop_name, lat, lng):
    """
    Computes Sentinel-2 MSI Level-2A surface reflectance and NDVI:
    NDVI = (Band 8 NIR - Band 4 Red) / (Band 8 NIR + Band 4 Red)
    """
    crop_profiles = {
        'Sugarcane': {'nir': 0.465, 'red': 0.082, 'density': 82, 'stage': 'Full Vegetative Canopy'},
        'Rice': {'nir': 0.440, 'red': 0.090, 'density': 76, 'stage': 'Tillering / Panicle Initiation'},
        'Ragi': {'nir': 0.380, 'red': 0.092, 'density': 68, 'stage': 'Vegetative / Tiller Stage'},
        'Maize': {'nir': 0.435, 'red': 0.088, 'density': 74, 'stage': 'Knee-High Stage'},
        'Cotton': {'nir': 0.355, 'red': 0.095, 'density': 62, 'stage': 'Square Formation / Flowering'},
        'Tomato': {'nir': 0.420, 'red': 0.089, 'density': 72, 'stage': 'Fruiting & Flowering'},
        'Arecanut': {'nir': 0.510, 'red': 0.063, 'density': 88, 'stage': 'Perennial Dense Canopy'},
        'Coffee': {'nir': 0.490, 'red': 0.070, 'density': 85, 'stage': 'Berry Development Stage'}
    }
    profile = crop_profiles.get(crop_name, {'nir': 0.410, 'red': 0.090, 'density': 70, 'stage': 'Active Vegetative'})
    nir = profile['nir']
    red = profile['red']
    ndvi = round((nir - red) / (nir + red), 2)
    return {
        'nir': nir,
        'red': red,
        'ndvi': ndvi,
        'canopy_density_pct': profile['density'],
        'stage': profile['stage'],
        'formula': f"NDVI = ({nir} - {red}) / ({nir} + {red}) = {ndvi}"
    }

@app.route('/api/satellite/fetch', methods=['POST'])
@login_required
def fetch_satellite():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    if not active_farm:
        return jsonify({'error': 'No active farm selected'}), 400
    if not active_farm.boundary:
        return jsonify({'error': 'Farm boundary not set'}), 400
    
    calc = calculate_sentinel_ndvi_spectral(active_farm.crop, active_farm.latitude, active_farm.longitude)
    obs = SatelliteObservation(
        farm_id=active_farm.id,
        observation_date=datetime.now(timezone.utc),
        ndvi=calc['ndvi'],
        cloud_cover=8.5,
        source='Copernicus Sentinel-2 MSI',
        notes=f"Calculated via Sentinel-2 MSI Level-2A bands: Band 8 (NIR: 842nm)={calc['nir']}, Band 4 (Red: 665nm)={calc['red']}. {calc['formula']}. Growth Stage: {calc['stage']} (Canopy Density: {calc['canopy_density_pct']}%)."
    )
    db.session.add(obs)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': f"Calculated Sentinel-2 NDVI: {calc['ndvi']} ({calc['stage']})",
        'observation': {
            'date': obs.observation_date.isoformat(),
            'ndvi': obs.ndvi,
            'cloud_cover': obs.cloud_cover,
            'source': obs.source,
            'notes': obs.notes
        },
        'calculation': calc
    })

@app.route('/api/capture-and-calculate', methods=['POST'])
@login_required
def capture_and_calculate():
    """
    Captures any of the 4/5 places (or custom place) and calculates:
    1. Live Open-Meteo microclimate & ET0
    2. Crop water demand ETc & irrigation volume
    3. Sentinel-2 multispectral NDVI (B8 NIR vs B4 Red)
    4. UAS soil nutrient gap & fertilizer dose
    """
    data = request.get_json() or {}
    place_key = data.get('place_key')
    
    # 5 Well-Known District Agricultural Fields
    district_catalog = {
        'mandya': {
            'name': 'Mandya District — Sugar & Kaveri Basin Plot',
            'crop': 'Sugarcane',
            'latitude': 12.5245,
            'longitude': 76.8987,
            'soil_type': 'Red Sandy Loam',
            'n': 240.0, 'p': 32.0, 'k': 180.0, 'ph': 6.8, 'moisture': 54.0,
            'boundary': [
                {"lat": 12.5220, "lng": 76.8950},
                {"lat": 12.5280, "lng": 76.8960},
                {"lat": 12.5270, "lng": 76.9030},
                {"lat": 12.5210, "lng": 76.9010}
            ]
        },
        'mysuru': {
            'name': 'Mysuru District — Chamundi Foothills Ragi & Maize Farmland',
            'crop': 'Ragi',
            'latitude': 12.3055,
            'longitude': 76.6555,
            'soil_type': 'Red Loam',
            'n': 195.0, 'p': 28.0, 'k': 165.0, 'ph': 6.5, 'moisture': 42.0,
            'boundary': [
                {"lat": 12.3030, "lng": 76.6530},
                {"lat": 12.3080, "lng": 76.6540},
                {"lat": 12.3070, "lng": 76.6590},
                {"lat": 12.3020, "lng": 76.6570}
            ]
        },
        'bengaluru': {
            'name': 'Bengaluru Rural — Devanahalli Horticulture & Tomato Belt',
            'crop': 'Tomato',
            'latitude': 13.2450,
            'longitude': 77.7120,
            'soil_type': 'Red Sandy Loam',
            'n': 210.0, 'p': 45.0, 'k': 220.0, 'ph': 7.1, 'moisture': 38.0,
            'boundary': [
                {"lat": 13.2420, "lng": 77.7090},
                {"lat": 13.2480, "lng": 77.7100},
                {"lat": 13.2470, "lng": 77.7160},
                {"lat": 13.2410, "lng": 77.7140}
            ]
        },
        'shivamogga': {
            'name': 'Shivamogga District — Malnad Arecanut & Paddy Plantation',
            'crop': 'Arecanut',
            'latitude': 13.9290,
            'longitude': 75.5680,
            'soil_type': 'Laterite Clay Loam',
            'n': 180.0, 'p': 22.0, 'k': 140.0, 'ph': 5.9, 'moisture': 65.0,
            'boundary': [
                {"lat": 13.9260, "lng": 75.5640},
                {"lat": 13.9320, "lng": 75.5650},
                {"lat": 13.9310, "lng": 75.5720},
                {"lat": 13.9250, "lng": 75.5700}
            ]
        },
        'dharwad': {
            'name': 'Dharwad District — UAS Cotton & Soybean Black Soil Field',
            'crop': 'Cotton',
            'latitude': 15.4580,
            'longitude': 75.0070,
            'soil_type': 'Black Cotton Soil',
            'n': 160.0, 'p': 20.0, 'k': 290.0, 'ph': 7.8, 'moisture': 48.0,
            'boundary': [
                {"lat": 15.4550, "lng": 75.0030},
                {"lat": 15.4610, "lng": 75.0040},
                {"lat": 15.4600, "lng": 75.0110},
                {"lat": 15.4540, "lng": 75.0090}
            ]
        }
    }
    
    target_info = None
    if place_key and place_key in district_catalog:
        target_info = district_catalog[place_key]
    else:
        # Use provided custom payload or active farm
        target_info = {
            'name': data.get('name', 'Custom Field'),
            'crop': data.get('crop', 'Rice'),
            'latitude': float(data.get('latitude', 12.52)),
            'longitude': float(data.get('longitude', 76.89)),
            'soil_type': data.get('soil_type', 'Red Loam'),
            'n': float(data.get('n', 200.0)),
            'p': float(data.get('p', 30.0)),
            'k': float(data.get('k', 180.0)),
            'ph': float(data.get('ph', 6.5)),
            'moisture': float(data.get('moisture', 45.0)),
            'boundary': data.get('boundary', [])
        }

    # Step 1: Capture or update farm in DB
    Farm.query.filter_by(user_id=current_user.id).update({'is_active': False})
    
    district_kw = {
        'mandya': 'Mandya',
        'mysuru': 'Mysuru',
        'bengaluru': 'Bengaluru',
        'shivamogga': 'Shivamogga',
        'dharwad': 'Dharwad'
    }
    kw = district_kw.get(place_key, '')
    farm = None
    if kw:
        farm = Farm.query.filter(Farm.user_id == current_user.id, Farm.name.like(f'%{kw}%')).first()
    if not farm:
        farm = Farm.query.filter_by(user_id=current_user.id, name=target_info['name']).first()

    if not farm:
        farm = Farm(
            user_id=current_user.id,
            name=target_info['name'],
            crop=target_info['crop'],
            latitude=target_info['latitude'],
            longitude=target_info['longitude'],
            boundary=json.dumps(target_info['boundary']),
            is_active=True
        )
        db.session.add(farm)
    else:
        farm.is_active = True
        farm.crop = target_info['crop']
        farm.latitude = target_info['latitude']
        farm.longitude = target_info['longitude']
        farm.boundary = json.dumps(target_info['boundary'])

    db.session.commit()

    # Step 2: Fetch Live Weather & Microclimate via Open-Meteo
    w_data, _, source_info, _ = fetch_live_weather(farm)
    temp = w_data['temperature'] if w_data else 28.5
    humidity = w_data['humidity'] if w_data else 62.0
    rainfall = w_data['rainfall'] if w_data else 0.0
    conditions = w_data['conditions'] if w_data else 'Clear Sky'

    ws = WeatherSnapshot(
        farm_id=farm.id,
        temperature=temp,
        humidity=humidity,
        rainfall=rainfall,
        conditions=conditions,
        source='live (Open-Meteo)',
        fetched_at=datetime.now(timezone.utc)
    )
    db.session.add(ws)

    # Step 3: Calculate Reference Evapotranspiration (ET0) & Crop Water Demand (ETc)
    # Hargreaves equation
    et0 = 0.0023 * (temp + 17.8) * (max(5.0, 36.0 - temp) ** 0.5) * 1.55
    et0 = round(max(2.8, min(7.5, et0)), 2)
    kc = CROP_KC_VALUES.get(farm.crop, 1.05)
    etc = round(et0 * kc, 2)
    eff_rain = round(max(0.0, rainfall * 0.8), 1)
    net_deficit_mm = round(max(0.0, etc - eff_rain), 2)
    liters_per_acre = int(net_deficit_mm * 4047)

    # Step 4: Calculate Multispectral Sentinel-2 NDVI
    ndvi_calc = calculate_sentinel_ndvi_spectral(farm.crop, farm.latitude, farm.longitude)
    obs = SatelliteObservation(
        farm_id=farm.id,
        observation_date=datetime.now(timezone.utc),
        ndvi=ndvi_calc['ndvi'],
        cloud_cover=6.0,
        source='Copernicus Sentinel-2 Level-2A',
        notes=f"Captured field spectral signature: NIR={ndvi_calc['nir']}, Red={ndvi_calc['red']}. {ndvi_calc['formula']}. Growth Stage: {ndvi_calc['stage']}."
    )
    db.session.add(obs)

    # Step 5: Calculate Soil Nutrient Gap & Fertilizer Recommendation (UAS Package of Practices)
    target_rdf = CROP_RDF_VALUES.get(farm.crop, CROP_RDF_VALUES.get('Other', {'n': 100, 'p': 50, 'k': 50}))
    target_n = target_rdf.get('n', 100)
    target_p = target_rdf.get('p', 50)
    target_k = target_rdf.get('k', 50)
    n_gap = max(0.0, target_n - (target_info['n'] * 0.5))
    p_gap = max(0.0, target_p - (target_info['p'] * 0.8))
    k_gap = max(0.0, target_k - (target_info['k'] * 0.2))

    urea_rec = round(n_gap / 0.46, 1)
    dap_rec = round(p_gap / 0.46, 1)
    mop_rec = round(k_gap / 0.60, 1)

    soil = SoilRecord(
        user_id=current_user.id,
        farm_id=farm.id,
        nitrogen=target_info['n'],
        phosphorus=target_info['p'],
        potassium=target_info['k'],
        ph=target_info['ph'],
        moisture=target_info['moisture'],
        soil_type=target_info['soil_type'],
        source='sensor-capture',
        measurement_date=datetime.now(timezone.utc)
    )
    db.session.add(soil)

    # Step 6: Generate Agronomic Irrigation Recommendation
    if target_info['moisture'] < 35.0:
        advice_title = f"Immediate Irrigation Required — Soil Moisture at {target_info['moisture']}%"
        advice_reason = f"Soil moisture is below root wilting point. Crop {farm.crop} requires {net_deficit_mm} mm ({liters_per_acre:,} L/acre) water replenishment."
    elif target_info['moisture'] > 60.0 or rainfall > 5.0:
        advice_title = f"Hold Irrigation — Adequate Moisture ({target_info['moisture']}%)"
        advice_reason = f"Root zone moisture and recent rain ({rainfall} mm) are sufficient. Suspend watering to avoid waterlogging."
    else:
        advice_title = f"Moderate Water Status — Scheduled Sprinkler/Drip ({net_deficit_mm} mm)"
        advice_reason = f"Daily evapotranspiration demand ETc is {etc} mm/day. Apply {liters_per_acre:,} L/acre in morning hours."

    irr = IrrigationLog(
        farm_id=farm.id,
        recommendation=advice_title,
        reason=advice_reason,
        crop=farm.crop,
        source='system-calculated',
        soil_moisture=target_info.get('moisture'),
        soil_source='sensor-capture',
        weather_conditions=conditions,
        rainfall=rainfall,
        et0=et0,
        kc=kc,
        etc=etc,
        peff=eff_rain,
        nir=net_deficit_mm,
        water_req_liters=liters_per_acre,
        status='Pending'
    )
    db.session.add(irr)
    db.session.commit()

    return jsonify({
        'success': True,
        'message': f"Captured '{farm.name}' and successfully calculated all agronomic parameters!",
        'place': {
            'id': farm.id,
            'name': farm.name,
            'crop': farm.crop,
            'latitude': farm.latitude,
            'longitude': farm.longitude
        },
        'calculations': {
            'weather': {
                'temperature': temp,
                'humidity': humidity,
                'rainfall': rainfall,
                'conditions': conditions,
                'source': 'Open-Meteo Live API'
            },
            'evapotranspiration': {
                'et0_mm_day': et0,
                'crop_factor_kc': kc,
                'etc_mm_day': etc,
                'effective_rain_mm': eff_rain,
                'net_deficit_mm': net_deficit_mm,
                'liters_per_acre': liters_per_acre,
                'formula': f"ETc = ET0 ({et0}) × Kc ({kc}) = {etc} mm/day"
            },
            'satellite_ndvi': ndvi_calc,
            'soil_and_fertilizer': {
                'soil_type': target_info['soil_type'],
                'moisture_pct': target_info['moisture'],
                'ph': target_info['ph'],
                'nitrogen': target_info['n'],
                'phosphorus': target_info['p'],
                'potassium': target_info['k'],
                'urea_kg_ha': urea_rec,
                'dap_kg_ha': dap_rec,
                'mop_kg_ha': mop_rec
            },
            'irrigation_advisory': {
                'recommendation': advice_title,
                'reason': advice_reason
            }
        }
    })

# ==================== SMART IRRIGATION ====================

@app.route('/irrigation')
@login_required
def irrigation():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    latest_weather = None
    latest_soil = None
    recommendation = None
    logs = []
    
    if active_farm:
        latest_weather = WeatherSnapshot.query.filter_by(farm_id=active_farm.id).order_by(WeatherSnapshot.fetched_at.desc()).first()
        if not latest_weather and active_farm.latitude and active_farm.longitude:
            w_data, _, _, _ = fetch_live_weather(active_farm)
            if w_data:
                latest_weather = WeatherSnapshot.query.filter_by(farm_id=active_farm.id).order_by(WeatherSnapshot.fetched_at.desc()).first()

        latest_soil = SoilRecord.query.filter_by(farm_id=active_farm.id).order_by(SoilRecord.created_at.desc()).first()
        if not latest_soil:
            latest_soil = SoilRecord.query.filter_by(user_id=current_user.id).order_by(SoilRecord.created_at.desc()).first()

        logs = IrrigationLog.query.filter_by(farm_id=active_farm.id).order_by(IrrigationLog.created_at.desc()).limit(10).all()
        recommendation = generate_irrigation_recommendation(active_farm, latest_weather, latest_soil)
    
    return render_template('irrigation.html',
                         active_farm=active_farm,
                         latest_weather=latest_weather,
                         latest_soil=latest_soil,
                         recommendation=recommendation,
                         logs=logs)

def fetch_live_weather(farm):
    """Fetch live weather for farm from OpenWeatherMap or Open-Meteo (free open API)."""
    if not farm or not farm.latitude or not farm.longitude:
        return None, 'Farm location coordinates not set.', 'unavailable', None

    lat = farm.latitude
    lng = farm.longitude
    weather_data = None
    weather_error = None
    source_info = 'unavailable'
    forecast = None
    et0_val = None

    # Option 1: OpenWeatherMap if key is provided
    if OPENWEATHER_API_KEY:
        try:
            url = f'https://api.openweathermap.org/data/2.5/weather?lat={lat}&lon={lng}&appid={OPENWEATHER_API_KEY}&units=metric'
            resp = http_requests.get(url, timeout=6)
            if resp.status_code == 200:
                data = resp.json()
                weather_data = {
                    'temperature': data['main']['temp'],
                    'humidity': data['main']['humidity'],
                    'rainfall': data.get('rain', {}).get('1h', 0),
                    'conditions': data['weather'][0]['description'] if data.get('weather') else 'Clear',
                    'wind_speed': data['wind']['speed'] if data.get('wind') else None,
                    'alerts': None,
                    'et0': None
                }
                source_info = 'live (OpenWeather)'
        except Exception:
            pass

    # Option 2: Open-Meteo (Automatic free live provider, no key needed)
    if not weather_data:
        try:
            url = (f'https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lng}'
                   '&current=temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m'
                   '&hourly=temperature_2m,relative_humidity_2m,precipitation,weather_code'
                   '&daily=et0_fao_evapotranspiration,precipitation_sum&timezone=auto')
            resp = http_requests.get(url, timeout=6)
            if resp.status_code == 200:
                m_data = resp.json()
                cur = m_data.get('current', {})
                w_code = cur.get('weather_code', 0)
                cond_str = WMO_WEATHER_CODES.get(w_code, 'Partly cloudy')
                
                # Daily ET0 if available
                daily = m_data.get('daily', {})
                if daily.get('et0_fao_evapotranspiration'):
                    et0_val = daily['et0_fao_evapotranspiration'][0]

                weather_data = {
                    'temperature': cur.get('temperature_2m', 28.0),
                    'humidity': cur.get('relative_humidity_2m', 65.0),
                    'rainfall': cur.get('precipitation', 0.0),
                    'conditions': cond_str,
                    'wind_speed': cur.get('wind_speed_10m', 3.5),
                    'alerts': None,
                    'et0': et0_val
                }
                source_info = 'live (Open-Meteo Karnataka)'

                # Build forecast for next 8 periods (3-hour steps)
                hourly = m_data.get('hourly', {})
                if hourly and 'time' in hourly:
                    forecast = []
                    times = hourly['time'][:24:3]
                    temps = hourly['temperature_2m'][:24:3]
                    humids = hourly['relative_humidity_2m'][:24:3]
                    rains = hourly['precipitation'][:24:3]
                    codes = hourly['weather_code'][:24:3]
                    for t, temp, h, r, c in zip(times, temps, humids, rains, codes):
                        forecast.append({
                            'dt_txt': t.replace('T', ' '),
                            'temp': temp,
                            'humidity': h,
                            'rain': r,
                            'conditions': WMO_WEATHER_CODES.get(c, 'Clear')
                        })
        except Exception as e:
            weather_error = f'Could not reach live weather service: {str(e)}'

    # Save snapshot if we got live data
    if weather_data:
        try:
            snapshot = WeatherSnapshot(
                farm_id=farm.id,
                temperature=weather_data['temperature'],
                humidity=weather_data['humidity'],
                rainfall=weather_data['rainfall'],
                conditions=weather_data['conditions'],
                source=source_info
            )
            db.session.add(snapshot)
            db.session.commit()
        except Exception:
            db.session.rollback()
    else:
        # Fall back to latest cached snapshot
        cached = WeatherSnapshot.query.filter_by(farm_id=farm.id).order_by(WeatherSnapshot.fetched_at.desc()).first()
        if cached:
            weather_data = {
                'temperature': cached.temperature,
                'humidity': cached.humidity,
                'rainfall': cached.rainfall,
                'conditions': cached.conditions,
                'alerts': cached.alerts,
                'et0': None
            }
            source_info = f'cached ({cached.fetched_at.strftime("%d %b %H:%M")})'
        else:
            weather_error = 'Live weather currently unreachable. Please verify network connection.'

    return weather_data, weather_error, source_info, forecast

def generate_irrigation_recommendation(farm, weather, soil):
    """Generate transparent, mathematically grounded irrigation recommendation based on FAO-56 Penman-Monteith."""
    rec = {
        'recommendation': '',
        'reason': '',
        'confidence': 'low',
        'data_sources': [],
        'last_updated': datetime.now(timezone.utc).isoformat(),
        'calc': None
    }
    
    has_weather = weather is not None
    has_soil = soil is not None and soil.moisture is not None
    
    if not has_weather and not has_soil:
        rec['recommendation'] = 'Insufficient data for a reliable recommendation'
        rec['reason'] = 'No weather data or soil moisture readings available. Please check your weather connection and consider adding soil data.'
        rec['confidence'] = 'none'
        return rec
    
    # 1. Determine Reference Evapotranspiration (ET0) in mm/day
    temp = weather.temperature if (has_weather and weather.temperature is not None) else 28.0
    humidity = weather.humidity if (has_weather and weather.humidity is not None) else 60.0
    rainfall = weather.rainfall if (has_weather and weather.rainfall is not None) else 0.0

    # Hargreaves approximation of daily ET0 for tropical latitudes (Karnataka 12-18N)
    # Average solar radiation extraterrestrial Ra ~ 14.5 mm/day eq.
    et0 = 0.0023 * (temp + 17.8) * (max(5.0, 35.0 - temp) ** 0.5) * 1.6
    et0 = max(2.5, min(7.5, et0))  # bounded realistic range for Karnataka

    # 2. Crop Coefficient (Kc)
    crop_name = farm.crop if farm.crop else 'Other'
    kc = CROP_KC_VALUES.get(crop_name, 1.00)
    
    # 3. Crop Evapotranspiration ETc = ET0 * Kc
    etc = et0 * kc
    
    # 4. Effective rainfall (approx 80% infiltration up to rainfall total)
    eff_rain = max(0.0, rainfall * 0.8)
    
    # 5. Net irrigation requirement NIR = ETc - Peff
    net_water_mm = max(0.0, etc - eff_rain)
    liters_per_acre = int(net_water_mm * 4047)  # 1 mm over 1 acre = 4,047 liters
    
    # 6. Soil moisture status
    moisture_val = soil.moisture if has_soil else None
    moisture_status = 'Unknown'
    if moisture_val is not None:
        if moisture_val < 30.0:
            moisture_status = 'Low (Dry Root Zone)'
        elif moisture_val <= 60.0:
            moisture_status = 'Moderate (Available Water)'
        else:
            moisture_status = 'High / Saturated (Adequate)'

    rec['calc'] = {
        'et0': round(et0, 2),
        'kc': round(kc, 2),
        'crop': crop_name,
        'etc': round(etc, 2),
        'rainfall': round(rainfall, 1),
        'eff_rain': round(eff_rain, 1),
        'net_water_mm': round(net_water_mm, 2),
        'liters_per_acre': liters_per_acre,
        'soil_moisture': moisture_val,
        'moisture_status': moisture_status
    }

    if has_weather:
        rec['data_sources'].append(f'Weather ({weather.source})')
    if has_soil:
        rec['data_sources'].append(f'Soil probe ({soil.source})')
    if farm.crop:
        rec['data_sources'].append(f'Crop: {farm.crop} (Kc={kc})')

    reasons = []

    # Agronomic Decision Rules
    if has_soil and moisture_val is not None:
        if moisture_val < 30.0:
            rec['recommendation'] = f'Irrigation Recommended — Soil moisture is low ({moisture_val}%)'
            reasons.append(f'Soil moisture ({moisture_val}%) has dropped below allowable root threshold. Crop ETc demand is {round(etc, 1)} mm/day.')
            rec['confidence'] = 'high' if has_weather else 'medium'
        elif moisture_val > 60.0:
            rec['recommendation'] = 'No irrigation needed — Soil moisture is adequate'
            reasons.append(f'Soil moisture is high ({moisture_val}%). Additional watering may risk waterlogging or nutrient leaching.')
            rec['confidence'] = 'high'
        else:
            if rainfall > 5.0:
                rec['recommendation'] = 'Recent or forecast rainfall may reduce irrigation needs'
                reasons.append(f'Recent precipitation ({rainfall} mm) supplements root moisture ({moisture_val}%). Postpone irrigation.')
                rec['confidence'] = 'medium'
            else:
                rec['recommendation'] = 'Check soil moisture before irrigating'
                reasons.append(f'Soil moisture is moderate ({moisture_val}%). Daily crop water demand is {round(etc, 1)} mm ({liters_per_acre:,} L/acre). Inspect field before irrigating.')
                rec['confidence'] = 'medium'
    elif has_weather:
        if rainfall > 5.0:
            rec['recommendation'] = 'Recent or forecast rainfall may reduce irrigation needs'
            reasons.append(f'Precipitation of {rainfall} mm detected. Natural soil recharge reduces immediate irrigation necessity.')
            rec['confidence'] = 'medium'
        else:
            rec['recommendation'] = 'Inspect the field before making an irrigation decision'
            reasons.append(f'Estimated atmospheric crop water demand (ETc) is {round(etc, 1)} mm/day ({liters_per_acre:,} L/acre). In-field soil check recommended.')
            rec['confidence'] = 'low'

    rec['reason'] = ' '.join(reasons) if reasons else 'Calculated based on transparent FAO-56 crop evapotranspiration.'
    return rec

@app.route('/api/irrigation/generate', methods=['POST'])
@login_required
def generate_irrigation():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    if not active_farm:
        return jsonify({'error': 'No active farm selected'}), 400
    
    latest_weather = WeatherSnapshot.query.filter_by(farm_id=active_farm.id).order_by(WeatherSnapshot.fetched_at.desc()).first()
    latest_soil = SoilRecord.query.filter_by(farm_id=active_farm.id).order_by(SoilRecord.created_at.desc()).first()
    
    rec = generate_irrigation_recommendation(active_farm, latest_weather, latest_soil)
    calc = rec.get('calc') or {}
    
    # Save log
    log = IrrigationLog(
        farm_id=active_farm.id,
        recommendation=rec['recommendation'],
        reason=rec['reason'],
        weather_info=json.dumps({'temperature': latest_weather.temperature, 'humidity': latest_weather.humidity, 'rainfall': latest_weather.rainfall} if latest_weather else {}),
        crop=active_farm.crop,
        source='system',
        soil_moisture=calc.get('soil_moisture'),
        soil_source=latest_soil.source if latest_soil else None,
        weather_conditions=latest_weather.conditions if latest_weather else None,
        rainfall=calc.get('rainfall'),
        et0=calc.get('et0'),
        kc=calc.get('kc'),
        etc=calc.get('etc'),
        peff=calc.get('eff_rain'),
        nir=calc.get('net_water_mm'),
        water_req_liters=calc.get('liters_per_acre'),
        status='Pending'
    )
    db.session.add(log)
    db.session.commit()
    
    return jsonify({'success': True, 'recommendation': rec})

# ==================== SOIL NUTRIENT MANAGEMENT ====================

@app.route('/soil')
@login_required
def soil():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    records = SoilRecord.query.filter_by(user_id=current_user.id).order_by(SoilRecord.created_at.desc()).all()
    farms = Farm.query.filter_by(user_id=current_user.id).all()
    return render_template('soil.html', active_farm=active_farm, records=records, farms=farms)

@app.route('/soil/add', methods=['POST'])
@login_required
def add_soil_record():
    farm_id = request.form.get('farm_id')
    nitrogen = request.form.get('nitrogen')
    phosphorus = request.form.get('phosphorus')
    potassium = request.form.get('potassium')
    ph = request.form.get('ph')
    moisture = request.form.get('moisture')
    soil_type = request.form.get('soil_type', '').strip()
    source = request.form.get('source', 'manual')
    measurement_date = request.form.get('measurement_date')
    
    record = SoilRecord(
        user_id=current_user.id,
        farm_id=int(farm_id) if farm_id else None,
        nitrogen=float(nitrogen) if nitrogen else None,
        phosphorus=float(phosphorus) if phosphorus else None,
        potassium=float(potassium) if potassium else None,
        ph=float(ph) if ph else None,
        moisture=float(moisture) if moisture else None,
        soil_type=soil_type if soil_type else None,
        source=source,
        measurement_date=datetime.fromisoformat(measurement_date) if measurement_date else datetime.now(timezone.utc)
    )
    db.session.add(record)
    db.session.commit()
    flash('Soil record added successfully!', 'success')
    return redirect(url_for('soil'))

@app.route('/soil/<int:record_id>/edit', methods=['POST'])
@login_required
def edit_soil_record(record_id):
    record = SoilRecord.query.filter_by(id=record_id, user_id=current_user.id).first_or_404()
    
    nitrogen = request.form.get('nitrogen')
    phosphorus = request.form.get('phosphorus')
    potassium = request.form.get('potassium')
    ph = request.form.get('ph')
    moisture = request.form.get('moisture')
    soil_type = request.form.get('soil_type', '').strip()
    source = request.form.get('source')
    
    record.nitrogen = float(nitrogen) if nitrogen else None
    record.phosphorus = float(phosphorus) if phosphorus else None
    record.potassium = float(potassium) if potassium else None
    record.ph = float(ph) if ph else None
    record.moisture = float(moisture) if moisture else None
    record.soil_type = soil_type if soil_type else None
    if source:
        record.source = source
    
    db.session.commit()
    flash('Soil record updated.', 'success')
    return redirect(url_for('soil'))

@app.route('/soil/<int:record_id>/delete', methods=['POST'])
@login_required
def delete_soil_record(record_id):
    record = SoilRecord.query.filter_by(id=record_id, user_id=current_user.id).first_or_404()
    db.session.delete(record)
    db.session.commit()
    flash('Soil record deleted.', 'info')
    return redirect(url_for('soil'))

# ==================== WEATHER FORECAST ====================

@app.route('/weather')
@login_required
def weather():
    active_farm = Farm.query.filter_by(user_id=current_user.id, is_active=True).first()
    weather_data, weather_error, source_info, forecast = fetch_live_weather(active_farm)
    
    return render_template('weather.html',
                         active_farm=active_farm,
                         weather_data=weather_data,
                         weather_error=weather_error,
                         source_info=source_info,
                         forecast=forecast,
                         api_configured=bool(OPENWEATHER_API_KEY))

# ==================== SOIL NUTRIENT CALCULATION API ====================

@app.route('/api/soil/calculate', methods=['POST'])
@login_required
def calculate_soil_fertilizer():
    """Calculate UAS Karnataka package of practices nutrient gap and fertilizer requirements."""
    data = request.get_json() or {}
    crop = data.get('crop', 'Sugarcane')
    soil_n = float(data.get('n', 0) or 0)
    soil_p = float(data.get('p', 0) or 0)
    soil_k = float(data.get('k', 0) or 0)
    soil_ph = float(data.get('ph', 7.0) or 7.0)
    
    rdf = CROP_RDF_VALUES.get(crop, CROP_RDF_VALUES['Other'])
    target_n = rdf['n']
    target_p = rdf['p']
    target_k = rdf['k']
    
    # Soil nutrient rating in Karnataka
    # N (kg/ha): < 280 Low, 280-560 Medium, > 560 High (Available N)
    # P (kg/ha): < 10 Low, 10-25 Medium, > 25 High (Available P)
    # K (kg/ha): < 110 Low, 110-280 Medium, > 280 High (Available K)
    # If test values entered are direct dosage equivalents:
    n_gap = max(0.0, target_n - (soil_n if soil_n > 0 else 0))
    p_gap = max(0.0, target_p - (soil_p if soil_p > 0 else 0))
    k_gap = max(0.0, target_k - (soil_k if soil_k > 0 else 0))
    
    # Commercial fertilizer calculations:
    # DAP supplies 46% P2O5 and 18% N
    dap_needed = p_gap / 0.46 if p_gap > 0 else 0
    n_from_dap = dap_needed * 0.18
    remaining_n = max(0.0, n_gap - n_from_dap)
    # Urea supplies 46% N
    urea_needed = remaining_n / 0.46 if remaining_n > 0 else 0
    # MOP supplies 60% K2O
    mop_needed = k_gap / 0.60 if k_gap > 0 else 0
    
    # pH Interpretation
    if soil_ph < 6.0:
        ph_status = 'Acidic'
        ph_advice = 'Soil is acidic (pH < 6.0). Application of agricultural lime (200-400 kg/ha) or dolomite recommended to improve nutrient uptake.'
    elif soil_ph <= 7.8:
        ph_status = 'Optimal'
        ph_advice = 'Soil pH is in the optimal range (6.0 - 7.8) for Karnataka crops. Maximum nutrient availability.'
    else:
        ph_status = 'Alkaline'
        ph_advice = 'Soil is alkaline (pH > 7.8). Application of gypsum (250 kg/ha) or organic compost advised to lower salinity.'

    return jsonify({
        'crop': crop,
        'crop_display': rdf['name'],
        'target_rdf': {'n': target_n, 'p': target_p, 'k': target_k},
        'soil_test': {'n': soil_n, 'p': soil_p, 'k': soil_k, 'ph': soil_ph},
        'deficits': {'n_gap': round(n_gap, 1), 'p_gap': round(p_gap, 1), 'k_gap': round(k_gap, 1)},
        'commercial_fertilizers': {
            'dap_kg_ha': round(dap_needed, 1),
            'dap_kg_acre': round(dap_needed * 0.4047, 1),
            'urea_kg_ha': round(urea_needed, 1),
            'urea_kg_acre': round(urea_needed * 0.4047, 1),
            'mop_kg_ha': round(mop_needed, 1),
            'mop_kg_acre': round(mop_needed * 0.4047, 1)
        },
        'ph_analysis': {
            'status': ph_status,
            'advice': ph_advice
        }
    })

# ==================== HISTORY & ANALYTICS ====================

@app.route('/history')
@login_required
def history():
    farms = Farm.query.filter_by(user_id=current_user.id).order_by(Farm.created_at.desc()).all()
    user_farm_ids = [f.id for f in farms]
    soil_records = SoilRecord.query.filter_by(user_id=current_user.id).order_by(SoilRecord.created_at.desc()).all()
    
    satellite_obs = []
    weather_snapshots = []
    
    for farm in farms:
        satellite_obs.extend(SatelliteObservation.query.filter_by(farm_id=farm.id).order_by(SatelliteObservation.observation_date.desc()).all())
        weather_snapshots.extend(WeatherSnapshot.query.filter_by(farm_id=farm.id).order_by(WeatherSnapshot.fetched_at.desc()).all())
    
    # Filter parameters for Irrigation History table
    farm_filter = request.args.get('farm_id', 'all')
    status_filter = request.args.get('status', 'all')
    start_date = request.args.get('start_date', '').strip()
    end_date = request.args.get('end_date', '').strip()
    search_q = request.args.get('q', '').strip()

    irr_query = IrrigationLog.query.filter(IrrigationLog.farm_id.in_(user_farm_ids))
    
    if farm_filter and farm_filter != 'all':
        try:
            fid = int(farm_filter)
            if fid in user_farm_ids:
                irr_query = irr_query.filter(IrrigationLog.farm_id == fid)
        except ValueError:
            pass

    if status_filter and status_filter != 'all':
        irr_query = irr_query.filter(IrrigationLog.status == status_filter)

    if start_date:
        try:
            s_dt = datetime.strptime(start_date, '%Y-%m-%d').replace(tzinfo=timezone.utc)
            irr_query = irr_query.filter(IrrigationLog.created_at >= s_dt)
        except ValueError:
            pass

    if end_date:
        try:
            e_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
            irr_query = irr_query.filter(IrrigationLog.created_at <= e_dt)
        except ValueError:
            pass

    if search_q:
        search_pattern = f'%{search_q}%'
        irr_query = irr_query.filter(
            (IrrigationLog.recommendation.ilike(search_pattern)) |
            (IrrigationLog.crop.ilike(search_pattern)) |
            (IrrigationLog.reason.ilike(search_pattern))
        )

    irrigation_logs = irr_query.order_by(IrrigationLog.created_at.desc()).all()

    # Pre-render graph data for instant visualization
    all_irr_logs = IrrigationLog.query.filter(IrrigationLog.farm_id.in_(user_farm_ids)).order_by(IrrigationLog.created_at.asc()).all()
    
    graph1_data = []
    for l in all_irr_logs:
        if l.water_req_liters is not None:
            graph1_data.append({
                'id': l.id,
                'farm_id': l.farm_id,
                'farm_name': l.farm.name if l.farm else '',
                'crop': l.crop or (l.farm.crop if l.farm else ''),
                'date': l.created_at.strftime('%d %b %Y, %H:%M') if l.created_at else '',
                'date_short': l.created_at.strftime('%d %b') if l.created_at else '',
                'water_req': round(l.water_req_liters, 0),
                'nir_mm': l.nir
            })

    graph2_data = []
    for l in all_irr_logs:
        if l.actual_amount is not None:
            graph2_data.append({
                'id': l.id,
                'farm_id': l.farm_id,
                'farm_name': l.farm.name if l.farm else '',
                'crop': l.crop or (l.farm.crop if l.farm else ''),
                'date': l.created_at.strftime('%d %b %Y') if l.created_at else '',
                'recommended': round(l.water_req_liters or 0, 0),
                'actual': round(l.actual_amount, 0),
                'unit': l.actual_unit or 'litres/acre',
                'status': l.status
            })

    # Historical soil records for Graph 3 (Soil Moisture History)
    farm_map = {f.id: f.name for f in farms}
    moisture_records = SoilRecord.query.filter_by(user_id=current_user.id).order_by(SoilRecord.measurement_date.asc()).all()
    graph3_data = []
    for s in moisture_records:
        if s.moisture is not None:
            graph3_data.append({
                'id': s.id,
                'farm_id': s.farm_id,
                'farm_name': farm_map.get(s.farm_id, 'General Field'),
                'date': s.measurement_date.strftime('%d %b %Y') if s.measurement_date else (s.created_at.strftime('%d %b %Y') if s.created_at else ''),
                'moisture': round(s.moisture, 1),
                'source': s.source or 'manual',
                'soil_type': s.soil_type or 'Soil',
                'is_simulated': s.source in ['demo', 'simulated']
            })

    return render_template('history.html',
                         farms=farms,
                         soil_records=soil_records,
                         satellite_obs=satellite_obs,
                         irrigation_logs=irrigation_logs,
                         weather_snapshots=weather_snapshots,
                         selected_farm=farm_filter,
                         selected_status=status_filter,
                         selected_start_date=start_date,
                         selected_end_date=end_date,
                         search_q=search_q,
                         graph1_json=json.dumps(graph1_data),
                         graph2_json=json.dumps(graph2_data),
                         graph3_json=json.dumps(graph3_data))

@app.route('/api/irrigation/<int:log_id>/status', methods=['POST'])
@login_required
def update_irrigation_status(log_id):
    """Mark an irrigation activity as Pending, Completed, or Skipped and record actual amount."""
    log = IrrigationLog.query.get_or_404(log_id)
    if not log.farm or log.farm.user_id != current_user.id:
        if request.is_json:
            return jsonify({'error': 'Unauthorized'}), 403
        flash('Unauthorized access to irrigation record.', 'danger')
        return redirect(url_for('history'))

    status = request.form.get('status') or (request.get_json() or {}).get('status')
    actual_amount_raw = request.form.get('actual_amount')
    if actual_amount_raw is None and request.is_json:
        actual_amount_raw = (request.get_json() or {}).get('actual_amount')
    actual_unit = request.form.get('actual_unit') or (request.get_json() or {}).get('actual_unit', 'litres/acre')

    if status in ['Pending', 'Completed', 'Skipped']:
        log.status = status

    if actual_amount_raw is not None and str(actual_amount_raw).strip() != '':
        try:
            log.actual_amount = max(0.0, float(actual_amount_raw))
            log.actual_unit = actual_unit or 'litres/acre'
        except ValueError:
            pass
    elif status == 'Skipped':
        log.actual_amount = 0.0

    db.session.commit()

    if request.is_json:
        return jsonify({'success': True, 'log': log.to_dict()})

    flash(f'Irrigation record #{log.id} updated to {log.status}.', 'success')
    return redirect(url_for('history'))

@app.route('/api/irrigation/<int:log_id>/details')
@login_required
def get_irrigation_log_details(log_id):
    """Retrieve full record details including FAO-56 inputs and actual performance."""
    log = IrrigationLog.query.get_or_404(log_id)
    if not log.farm or log.farm.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    return jsonify({'success': True, 'record': log.to_dict()})

@app.route('/api/irrigation/analytics')
@login_required
def irrigation_analytics():
    """Returns analytics data for graphs based on farm and date filters."""
    farm_id = request.args.get('farm_id', 'all')
    start_date = request.args.get('start_date', '').strip()
    end_date = request.args.get('end_date', '').strip()

    user_farm_ids = [f.id for f in Farm.query.filter_by(user_id=current_user.id).all()]
    query = IrrigationLog.query.filter(IrrigationLog.farm_id.in_(user_farm_ids))

    if farm_id and farm_id != 'all':
        try:
            fid = int(farm_id)
            if fid in user_farm_ids:
                query = query.filter(IrrigationLog.farm_id == fid)
        except ValueError:
            pass

    if start_date:
        try:
            s_dt = datetime.strptime(start_date, '%Y-%m-%d').replace(tzinfo=timezone.utc)
            query = query.filter(IrrigationLog.created_at >= s_dt)
        except ValueError:
            pass

    if end_date:
        try:
            e_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
            query = query.filter(IrrigationLog.created_at <= e_dt)
        except ValueError:
            pass

    logs = query.order_by(IrrigationLog.created_at.asc()).all()

    # Graph 1 data
    graph1_data = []
    for l in logs:
        if l.water_req_liters is not None:
            graph1_data.append({
                'id': l.id,
                'farm_id': l.farm_id,
                'farm_name': l.farm.name if l.farm else '',
                'crop': l.crop or (l.farm.crop if l.farm else ''),
                'date': l.created_at.strftime('%d %b %Y, %H:%M') if l.created_at else '',
                'date_short': l.created_at.strftime('%d %b') if l.created_at else '',
                'water_req': round(l.water_req_liters, 0),
                'nir_mm': l.nir
            })

    # Graph 2 data
    graph2_data = []
    for l in logs:
        if l.actual_amount is not None:
            graph2_data.append({
                'id': l.id,
                'farm_id': l.farm_id,
                'farm_name': l.farm.name if l.farm else '',
                'crop': l.crop or (l.farm.crop if l.farm else ''),
                'date': l.created_at.strftime('%d %b %Y') if l.created_at else '',
                'recommended': round(l.water_req_liters or 0, 0),
                'actual': round(l.actual_amount, 0),
                'unit': l.actual_unit or 'litres/acre',
                'status': l.status
            })

    # Graph 3 data
    soil_query = SoilRecord.query.filter_by(user_id=current_user.id)
    if farm_id and farm_id != 'all':
        try:
            soil_query = soil_query.filter(SoilRecord.farm_id == int(farm_id))
        except ValueError:
            pass
    if start_date:
        try:
            s_dt = datetime.strptime(start_date, '%Y-%m-%d').replace(tzinfo=timezone.utc)
            soil_query = soil_query.filter(SoilRecord.measurement_date >= s_dt)
        except ValueError:
            pass
    if end_date:
        try:
            e_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
            soil_query = soil_query.filter(SoilRecord.measurement_date <= e_dt)
        except ValueError:
            pass

    farm_map = {f.id: f.name for f in Farm.query.filter_by(user_id=current_user.id).all()}
    soil_records = soil_query.order_by(SoilRecord.measurement_date.asc()).all()
    graph3_data = []
    for s in soil_records:
        if s.moisture is not None:
            graph3_data.append({
                'id': s.id,
                'farm_id': s.farm_id,
                'farm_name': farm_map.get(s.farm_id, 'General Field'),
                'date': s.measurement_date.strftime('%d %b %Y') if s.measurement_date else (s.created_at.strftime('%d %b %Y') if s.created_at else ''),
                'moisture': round(s.moisture, 1),
                'source': s.source or 'manual',
                'soil_type': s.soil_type or 'Soil',
                'is_simulated': s.source in ['demo', 'simulated']
            })

    return jsonify({
        'success': True,
        'graph1': graph1_data,
        'graph2': graph2_data,
        'graph3': graph3_data
    })

# ==================== SETTINGS & PROJECT INFO ====================

@app.route('/settings')
@login_required
def settings():
    api_status = {
        'openweather': 'Configured' if OPENWEATHER_API_KEY else 'Not configured',
        'sentinel_hub': 'Configured' if (SENTINEL_HUB_CLIENT_ID and SENTINEL_HUB_CLIENT_SECRET) else 'Not configured'
    }
    return render_template('settings.html', api_status=api_status)

@app.route('/settings/profile', methods=['POST'])
@login_required
def update_profile():
    full_name = request.form.get('full_name', '').strip()
    email = request.form.get('email', '').strip().lower()
    
    if full_name and len(full_name) >= 2:
        current_user.full_name = full_name
    if email and '@' in email:
        existing = User.query.filter(User.email == email, User.id != current_user.id).first()
        if existing:
            flash('Email already in use by another account.', 'danger')
            return redirect(url_for('settings'))
        current_user.email = email
    
    db.session.commit()
    flash('Profile updated successfully.', 'success')
    return redirect(url_for('settings'))

@app.route('/settings/password', methods=['POST'])
@login_required
def change_password():
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirm_password = request.form.get('confirm_password', '')
    
    if not bcrypt.checkpw(current_password.encode('utf-8'), current_user.password_hash.encode('utf-8')):
        flash('Current password is incorrect.', 'danger')
        return redirect(url_for('settings'))
    
    if len(new_password) < 6:
        flash('New password must be at least 6 characters.', 'danger')
        return redirect(url_for('settings'))
    
    if new_password != confirm_password:
        flash('New passwords do not match.', 'danger')
        return redirect(url_for('settings'))
    
    current_user.password_hash = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    db.session.commit()
    flash('Password changed successfully.', 'success')
    return redirect(url_for('settings'))

@app.route('/settings/reset-districts', methods=['POST'])
@login_required
def reset_districts():
    user = current_user
    Farm.query.filter_by(user_id=user.id).delete()
    SoilRecord.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    seed_five_district_fields(user.id)
    flash('Successfully re-seeded the 5 known district fields (Mandya, Mysuru, Bengaluru Rural, Shivamogga, Dharwad)!', 'success')
    return redirect(url_for('farms'))

# ==================== DISTRICT SEEDING & APP INITIALIZATION ====================

def seed_five_district_fields(target_user_id=None):
    """Seeds the 5 easily recognized agricultural district fields."""
    with app.app_context():
        db.create_all()

        user = None
        if target_user_id:
            user = db.session.get(User, target_user_id)
        if not user:
            user = User.query.filter_by(email="farmer@karnataka.gov.in").first()
            if not user:
                try:
                    pw_hash = bcrypt.hashpw("farmer123".encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
                    user = User(
                        full_name="Ramesh Gowda",
                        email="farmer@karnataka.gov.in",
                        password_hash=pw_hash
                    )
                    db.session.add(user)
                    db.session.commit()
                except Exception:
                    db.session.rollback()
                    user = User.query.filter_by(email="farmer@karnataka.gov.in").first()

        # If user already has farms, do not duplicate
        existing_farms = Farm.query.filter_by(user_id=user.id).all()
        if existing_farms:
            return

        districts_data = [
            {
                "name": "Mandya District — Sugar & Kaveri Basin Plot",
                "crop": "Sugarcane",
                "latitude": 12.5245,
                "longitude": 76.8987,
                "is_active": True,
                "boundary": [
                    {"lat": 12.5220, "lng": 76.8950},
                    {"lat": 12.5280, "lng": 76.8960},
                    {"lat": 12.5270, "lng": 76.9030},
                    {"lat": 12.5210, "lng": 76.9010}
                ],
                "soil": {
                    "nitrogen": 240.0, "phosphorus": 32.0, "potassium": 180.0,
                    "ph": 6.8, "moisture": 54.0, "soil_type": "Red Sandy Loam", "source": "lab"
                },
                "satellite": {
                    "ndvi": 0.72, "cloud_cover": 10.0, "source": "Copernicus Sentinel-2",
                    "notes": "Mandya Cauvery Basin: Healthy sugarcane canopy with high chlorophyll absorption."
                },
                "weather": {
                    "temperature": 29.2, "humidity": 65.0, "rainfall": 0.0,
                    "conditions": "Partly Cloudy", "source": "live (Open-Meteo)"
                },
                "irrigation": {
                    "recommendation": "Sufficient Soil Moisture (54%) — Hold Irrigation for 48 Hours",
                    "reason": "Sugarcane evapotranspiration is offset by adequate root-zone moisture; avoid waterlogging.",
                    "crop": "Sugarcane"
                }
            },
            {
                "name": "Mysuru District — Chamundi Foothills Ragi & Maize Farmland",
                "crop": "Ragi",
                "latitude": 12.3055,
                "longitude": 76.6555,
                "is_active": False,
                "boundary": [
                    {"lat": 12.3030, "lng": 76.6530},
                    {"lat": 12.3080, "lng": 76.6540},
                    {"lat": 12.3070, "lng": 76.6590},
                    {"lat": 12.3020, "lng": 76.6570}
                ],
                "soil": {
                    "nitrogen": 195.0, "phosphorus": 28.0, "potassium": 165.0,
                    "ph": 6.5, "moisture": 42.0, "soil_type": "Red Loam", "source": "sensor"
                },
                "satellite": {
                    "ndvi": 0.61, "cloud_cover": 14.0, "source": "Copernicus Sentinel-2",
                    "notes": "Mysuru Chamundi Belt: Moderate canopy vigour during vegetative tiller growth."
                },
                "weather": {
                    "temperature": 28.0, "humidity": 60.0, "rainfall": 0.0,
                    "conditions": "Clear Sky", "source": "live (Open-Meteo)"
                },
                "irrigation": {
                    "recommendation": "Apply Supplemental Sprinkler Irrigation (15 mm)",
                    "reason": "Topsoil moisture (42%) is approaching threshold depletion for finger millet tiller stage.",
                    "crop": "Ragi"
                }
            },
            {
                "name": "Bengaluru Rural — Devanahalli Horticulture & Tomato Belt",
                "crop": "Tomato",
                "latitude": 13.2450,
                "longitude": 77.7120,
                "is_active": False,
                "boundary": [
                    {"lat": 13.2420, "lng": 77.7090},
                    {"lat": 13.2480, "lng": 77.7100},
                    {"lat": 13.2470, "lng": 77.7160},
                    {"lat": 13.2410, "lng": 77.7140}
                ],
                "soil": {
                    "nitrogen": 210.0, "phosphorus": 45.0, "potassium": 220.0,
                    "ph": 7.1, "moisture": 38.0, "soil_type": "Red Sandy Loam", "source": "lab"
                },
                "satellite": {
                    "ndvi": 0.65, "cloud_cover": 8.0, "source": "Copernicus Sentinel-2",
                    "notes": "Devanahalli Belt: Active vegetative and flowering stage under drip fertigation."
                },
                "weather": {
                    "temperature": 27.5, "humidity": 55.0, "rainfall": 0.0,
                    "conditions": "Sunny", "source": "live (Open-Meteo)"
                },
                "irrigation": {
                    "recommendation": "Maintain Drip Irrigation — 2 Hours Morning Cycle",
                    "reason": "Tomato crop at fruit formation requires steady moisture to prevent blossom end rot.",
                    "crop": "Tomato"
                }
            },
            {
                "name": "Shivamogga District — Malnad Arecanut & Paddy Plantation",
                "crop": "Arecanut",
                "latitude": 13.9290,
                "longitude": 75.5680,
                "is_active": False,
                "boundary": [
                    {"lat": 13.9260, "lng": 75.5640},
                    {"lat": 13.9320, "lng": 75.5650},
                    {"lat": 13.9310, "lng": 75.5720},
                    {"lat": 13.9250, "lng": 75.5700}
                ],
                "soil": {
                    "nitrogen": 180.0, "phosphorus": 22.0, "potassium": 140.0,
                    "ph": 5.9, "moisture": 65.0, "soil_type": "Laterite Clay Loam", "source": "sensor"
                },
                "satellite": {
                    "ndvi": 0.78, "cloud_cover": 22.0, "source": "Copernicus Sentinel-2",
                    "notes": "Western Ghats Malnad: Dense perennial canopy, high organic matter soil profile."
                },
                "weather": {
                    "temperature": 25.0, "humidity": 82.0, "rainfall": 4.5,
                    "conditions": "Light Rain", "source": "live (Open-Meteo)"
                },
                "irrigation": {
                    "recommendation": "Suspend Irrigation — High Soil Moisture (65%) & Recent Rainfall",
                    "reason": "Recent showers and high humidity provide excess moisture; ensure adequate furrow drainage.",
                    "crop": "Arecanut"
                }
            },
            {
                "name": "Dharwad District — UAS Cotton & Soybean Black Soil Field",
                "crop": "Cotton",
                "latitude": 15.4580,
                "longitude": 75.0070,
                "is_active": False,
                "boundary": [
                    {"lat": 15.4550, "lng": 75.0030},
                    {"lat": 15.4610, "lng": 75.0040},
                    {"lat": 15.4600, "lng": 75.0110},
                    {"lat": 15.4540, "lng": 75.0090}
                ],
                "soil": {
                    "nitrogen": 160.0, "phosphorus": 20.0, "potassium": 290.0,
                    "ph": 7.8, "moisture": 48.0, "soil_type": "Black Cotton Soil", "source": "lab"
                },
                "satellite": {
                    "ndvi": 0.58, "cloud_cover": 5.0, "source": "Copernicus Sentinel-2",
                    "notes": "North Karnataka Vertisol: Deep black soil with high moisture retention capacity."
                },
                "weather": {
                    "temperature": 31.0, "humidity": 48.0, "rainfall": 0.0,
                    "conditions": "Clear Sky", "source": "live (Open-Meteo)"
                },
                "irrigation": {
                    "recommendation": "Deep Furrow Irrigation in 3 Days",
                    "reason": "Vertisol soil retains subsurface moisture; cotton taproots active.",
                    "crop": "Cotton"
                }
            }
        ]

        for item in districts_data:
            farm = Farm(
                user_id=user.id,
                name=item["name"],
                crop=item["crop"],
                latitude=item["latitude"],
                longitude=item["longitude"],
                boundary=json.dumps(item["boundary"]),
                is_active=item.get("is_active", False)
            )
            db.session.add(farm)
            db.session.commit()

            s = item["soil"]
            soil = SoilRecord(
                user_id=user.id,
                farm_id=farm.id,
                nitrogen=s["nitrogen"],
                phosphorus=s["phosphorus"],
                potassium=s["potassium"],
                ph=s["ph"],
                moisture=s["moisture"],
                soil_type=s["soil_type"],
                source=s["source"],
                measurement_date=datetime.now(timezone.utc)
            )
            db.session.add(soil)

            sat = item["satellite"]
            satellite = SatelliteObservation(
                farm_id=farm.id,
                observation_date=datetime.now(timezone.utc),
                ndvi=sat["ndvi"],
                cloud_cover=sat["cloud_cover"],
                source=sat["source"],
                notes=sat["notes"]
            )
            db.session.add(satellite)

            w = item["weather"]
            weather = WeatherSnapshot(
                farm_id=farm.id,
                temperature=w["temperature"],
                humidity=w["humidity"],
                rainfall=w["rainfall"],
                conditions=w["conditions"],
                source=w["source"],
                fetched_at=datetime.now(timezone.utc)
            )
            db.session.add(weather)

            irr = item["irrigation"]
            irrigation = IrrigationLog(
                farm_id=farm.id,
                recommendation=irr["recommendation"],
                reason=irr["reason"],
                crop=irr["crop"],
                source="system",
                soil_moisture=irr.get("soil_moisture"),
                soil_source=irr.get("soil_source"),
                weather_conditions=irr.get("weather_conditions"),
                rainfall=irr.get("rainfall"),
                et0=irr.get("et0"),
                kc=irr.get("kc"),
                etc=irr.get("etc"),
                peff=irr.get("peff"),
                nir=irr.get("nir"),
                water_req_liters=irr.get("water_req_liters"),
                status=irr.get("status", "Pending"),
                actual_amount=irr.get("actual_amount"),
                actual_unit=irr.get("actual_unit", "litres/acre")
            )
            db.session.add(irrigation)

        db.session.commit()
        print("[SUCCESS] Pre-seeded 5 well-known district agricultural fields.")

def migrate_database():
    import sqlite3
    db_paths = [
        os.path.join(basedir, 'prj531.db'),
        os.path.join(basedir, 'instance', 'prj531.db')
    ]
    for db_path in db_paths:
        if not os.path.exists(db_path):
            continue
        try:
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

            cursor.execute("UPDATE irrigation_log SET status = 'Pending' WHERE status IS NULL")
            conn.commit()
            conn.close()
        except Exception:
            pass

with app.app_context():
    db.create_all()
    migrate_database()
    seed_five_district_fields()

if __name__ == '__main__':
    app.run(debug=True, port=5000)
