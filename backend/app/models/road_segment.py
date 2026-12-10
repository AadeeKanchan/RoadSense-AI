from datetime import datetime, timezone
from app.extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class OsmRoadCache(db.Model):
    """Persistent cache of genuine OpenStreetMap road ways fetched via Overpass API."""

    __tablename__ = "osm_road_cache"

    id = db.Column(db.Integer, primary_key=True)
    cell_key = db.Column(db.String(48), nullable=False, index=True)
    osm_way_id = db.Column(db.BigInteger, nullable=False, index=True)
    road_name = db.Column(db.String(220), nullable=True)
    highway_type = db.Column(db.String(64), nullable=True)
    geometry_json = db.Column(db.Text, nullable=False)
    min_lat = db.Column(db.Float, nullable=False)
    max_lat = db.Column(db.Float, nullable=False)
    min_lon = db.Column(db.Float, nullable=False)
    max_lon = db.Column(db.Float, nullable=False)
    fetched_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
