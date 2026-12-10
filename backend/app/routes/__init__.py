from app.routes.analytics import analytics_bp
from app.routes.auth import auth_bp
from app.routes.damages import damages_bp
from app.routes.detections import detections_bp
from app.routes.geo import geo_bp
from app.routes.notifications import notifications_bp
from app.routes.repairs import repairs_bp
from app.routes.reports import reports_bp
from app.routes.settings import settings_bp
from app.routes.uploads import uploads_bp
from app.routes.users import users_bp
from app.routes.videos import videos_bp

ALL_BLUEPRINTS = [
    auth_bp,
    users_bp,
    detections_bp,
    damages_bp,
    geo_bp,
    repairs_bp,
    notifications_bp,
    analytics_bp,
    reports_bp,
    settings_bp,
    uploads_bp,
    videos_bp,
]
