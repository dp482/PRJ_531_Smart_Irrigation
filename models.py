from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime, timezone

db = SQLAlchemy()

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    farms = db.relationship('Farm', backref='owner', lazy=True, cascade='all, delete-orphan')
    soil_records = db.relationship('SoilRecord', backref='owner', lazy=True, cascade='all, delete-orphan')

class Farm(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    crop = db.Column(db.String(100), default='')
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    boundary = db.Column(db.Text, nullable=True)  # JSON string of polygon coordinates
    is_active = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    satellite_observations = db.relationship('SatelliteObservation', backref='farm', lazy=True, cascade='all, delete-orphan')
    irrigation_logs = db.relationship('IrrigationLog', backref='farm', lazy=True, cascade='all, delete-orphan')
    weather_snapshots = db.relationship('WeatherSnapshot', backref='farm', lazy=True, cascade='all, delete-orphan')

class SoilRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    farm_id = db.Column(db.Integer, db.ForeignKey('farm.id'), nullable=True)
    nitrogen = db.Column(db.Float, nullable=True)
    phosphorus = db.Column(db.Float, nullable=True)
    potassium = db.Column(db.Float, nullable=True)
    ph = db.Column(db.Float, nullable=True)
    moisture = db.Column(db.Float, nullable=True)
    soil_type = db.Column(db.String(100), nullable=True)
    source = db.Column(db.String(50), default='manual')  # 'manual', 'lab', 'sensor', 'demo'
    measurement_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    farm = db.relationship('Farm', foreign_keys=[farm_id], lazy=True)

class SatelliteObservation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    farm_id = db.Column(db.Integer, db.ForeignKey('farm.id'), nullable=False)
    observation_date = db.Column(db.DateTime, nullable=False)
    ndvi = db.Column(db.Float, nullable=True)
    cloud_cover = db.Column(db.Float, nullable=True)
    source = db.Column(db.String(100), default='demo')
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

class IrrigationLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    farm_id = db.Column(db.Integer, db.ForeignKey('farm.id'), nullable=False)
    recommendation = db.Column(db.Text, nullable=False)
    reason = db.Column(db.Text, nullable=True)
    weather_info = db.Column(db.Text, nullable=True)
    crop = db.Column(db.String(100), nullable=True)
    source = db.Column(db.String(50), default='system')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    # Extended FAO-56 and actual tracking fields
    soil_moisture = db.Column(db.Float, nullable=True)
    soil_source = db.Column(db.String(50), nullable=True)
    weather_conditions = db.Column(db.String(200), nullable=True)
    rainfall = db.Column(db.Float, nullable=True)
    et0 = db.Column(db.Float, nullable=True)
    kc = db.Column(db.Float, nullable=True)
    etc = db.Column(db.Float, nullable=True)
    peff = db.Column(db.Float, nullable=True)
    nir = db.Column(db.Float, nullable=True)
    water_req_liters = db.Column(db.Float, nullable=True)
    status = db.Column(db.String(30), default='Pending')  # 'Pending', 'Completed', 'Skipped'
    actual_amount = db.Column(db.Float, nullable=True)
    actual_unit = db.Column(db.String(30), default='litres/acre')

    def to_dict(self):
        farm_name = self.farm.name if self.farm else 'Unknown Farm'
        crop_name = self.crop or (self.farm.crop if self.farm else 'Not available')
        return {
            'id': self.id,
            'farm_id': self.farm_id,
            'farm_name': farm_name,
            'crop': crop_name,
            'created_at': self.created_at.strftime('%d %b %Y, %H:%M') if self.created_at else 'Not available',
            'created_at_date': self.created_at.strftime('%Y-%m-%d') if self.created_at else '',
            'recommendation': self.recommendation,
            'reason': self.reason or 'Not available',
            'soil_moisture': f"{self.soil_moisture}%" if self.soil_moisture is not None else 'Not available',
            'soil_moisture_val': self.soil_moisture,
            'soil_source': self.soil_source or 'Not available',
            'weather_conditions': self.weather_conditions or 'Not available',
            'rainfall': f"{self.rainfall} mm" if self.rainfall is not None else 'Not available',
            'rainfall_val': self.rainfall,
            'et0': f"{self.et0} mm/day" if self.et0 is not None else 'Not available',
            'et0_val': self.et0,
            'kc': str(self.kc) if self.kc is not None else 'Not available',
            'kc_val': self.kc,
            'etc': f"{self.etc} mm/day" if self.etc is not None else 'Not available',
            'etc_val': self.etc,
            'peff': f"{self.peff} mm" if self.peff is not None else 'Not available',
            'peff_val': self.peff,
            'nir': f"{self.nir} mm" if self.nir is not None else 'Not available',
            'nir_val': self.nir,
            'water_req_liters': f"{int(self.water_req_liters):,} litres/acre/day" if self.water_req_liters is not None else 'Not available',
            'water_req_val': self.water_req_liters,
            'status': self.status or 'Pending',
            'actual_amount': self.actual_amount,
            'actual_amount_display': f"{int(self.actual_amount):,} {self.actual_unit or 'litres/acre'}" if self.actual_amount is not None else 'Not recorded',
            'actual_unit': self.actual_unit or 'litres/acre',
            'source': self.source or 'system'
        }

class WeatherSnapshot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    farm_id = db.Column(db.Integer, db.ForeignKey('farm.id'), nullable=False)
    temperature = db.Column(db.Float, nullable=True)
    humidity = db.Column(db.Float, nullable=True)
    rainfall = db.Column(db.Float, nullable=True)
    conditions = db.Column(db.String(200), nullable=True)
    alerts = db.Column(db.Text, nullable=True)
    source = db.Column(db.String(50), default='api')
    fetched_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
