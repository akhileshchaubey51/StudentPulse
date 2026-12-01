import gzip
import os
from flask import Flask, render_template, request
from config import Config
from extensions import db, login_manager

def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.config['TEMPLATES_AUTO_RELOAD'] = os.getenv('FLASK_ENV', 'development') != 'production'

    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)

    # Register Blueprints
    from modules.auth.routes import auth_bp
    from modules.dashboard.routes import dashboard_bp
    from modules.student.routes import student_bp
    from modules.skills.routes import skills_bp
    from modules.companies.routes import companies_bp
    from modules.skill_gap.routes import skill_gap_bp
    from modules.study_planner.routes import study_planner_bp
    from modules.projects.routes import projects_bp
    from modules.coding.routes import coding_bp
    from modules.interviews.routes import interviews_bp
    from modules.resume.routes import resume_bp
    from modules.analytics.routes import analytics_bp
    from modules.notifications.routes import notifications_bp
    from modules.faculty.routes import faculty_bp
    from modules.admin.routes import admin_bp
    from modules.drives.routes import drives_bp
    from modules.games.routes import games_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(skills_bp)
    app.register_blueprint(companies_bp)
    app.register_blueprint(skill_gap_bp)
    app.register_blueprint(study_planner_bp)
    app.register_blueprint(projects_bp)
    app.register_blueprint(coding_bp)
    app.register_blueprint(interviews_bp)
    app.register_blueprint(resume_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(faculty_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(drives_bp)
    app.register_blueprint(games_bp)

    # Fast health-check endpoint (no DB call) for uptime monitoring & keep-alive
    @app.route('/health')
    def health_check():
        return {'status': 'ok'}, 200

    # Lightweight gzip compression for HTML/CSS/JS/JSON responses
    @app.after_request
    def compress_response(response):
        if (
            response.status_code < 200
            or response.status_code >= 300
            or response.direct_passthrough
            or 'Content-Encoding' in response.headers
            or 'gzip' not in request.headers.get('Accept-Encoding', '').lower()
        ):
            return response
        ctype = (response.content_type or '').lower()
        if not any(t in ctype for t in ('text/', 'application/json', 'application/javascript', 'image/svg+xml')):
            return response
        data = response.get_data()
        if len(data) < 512:
            return response
        compressed = gzip.compress(data, compresslevel=6)
        response.set_data(compressed)
        response.headers['Content-Encoding'] = 'gzip'
        response.headers['Content-Length'] = str(len(compressed))
        vary = response.headers.get('Vary')
        if vary and 'Accept-Encoding' not in vary:
            response.headers['Vary'] = f'{vary}, Accept-Encoding'
        elif not vary:
            response.headers['Vary'] = 'Accept-Encoding'
        return response

    # Context processors for navbar & active badges
    @app.context_processor
    def inject_global_data():
        from flask_login import current_user
        from models.notification import Notification
        unread_count = 0
        if current_user.is_authenticated:
            unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        return dict(unread_notifications_count=unread_count)

    # Error handlers
    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template('components/error.html', code=403, title="Access Forbidden", message="You do not have permission to access this resource or assigned portal."), 403

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template('components/error.html', code=404, title="Page Not Found", message="The requested page could not be located on Student Pulse."), 404

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        return render_template('components/error.html', code=500, title="Server Error", message="An unexpected error occurred. Please try again later."), 500

    return app

# Expose WSGI application for production web servers (e.g. Gunicorn on Render)
app = create_app()

with app.app_context():
    # Fast-path check: avoid ~25 Neon schema/bootstrap roundtrips when already initialized
    needs_setup = False
    try:
        from sqlalchemy import text
        admin_exists = db.session.execute(text("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1")).first()
        db.session.execute(text("SELECT username FROM users LIMIT 1"))
        if admin_exists is None:
            needs_setup = True
    except Exception:
        db.session.rollback()
        needs_setup = True

    if needs_setup:
        db.create_all()
        try:
            from sqlalchemy import inspect, text
            inspector = inspect(db.engine)
            if 'users' in inspector.get_table_names():
                user_cols = {col['name'] for col in inspector.get_columns('users')}
                if 'username' not in user_cols:
                    db.session.execute(text('ALTER TABLE users ADD COLUMN username VARCHAR(60)'))
                    db.session.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)'))
                    db.session.commit()
        except Exception as e:
            db.session.rollback()
            print("Schema migration notice:", e)

        try:
            from models.user import User, FacultyProfile, AdminProfile
            from models.academic import Department

            if Department.query.count() == 0:
                db.session.add_all([
                    Department(name='Computer Science & Engineering', code='CSE'),
                    Department(name='Department of Computer Applications (MCA)', code='MCA'),
                    Department(name='Department of Computer Applications (BCA)', code='BCA'),
                    Department(name='Department of Business Administration (BBA)', code='BBA'),
                    Department(name='Department of Management Studies (MBA)', code='MBA'),
                    Department(name='Information Technology', code='IT'),
                ])
                db.session.flush()

            if not User.query.filter_by(role='admin').first():
                admin_email = os.getenv('BOOTSTRAP_ADMIN_EMAIL', 'admin@kiet.edu').strip().lower()
                admin_pass = os.getenv('BOOTSTRAP_ADMIN_PASSWORD', 'admin@123')
                adm = User(
                    email=admin_email,
                    username='admin',
                    first_name='KIET',
                    last_name='Admin',
                    role='admin',
                    is_active=True
                )
                adm.set_password(admin_pass)
                db.session.add(adm)
                db.session.flush()
                db.session.add(AdminProfile(user_id=adm.id, admin_code='ADM-KIET-01', super_admin=True))

            if not User.query.filter_by(role='faculty').first():
                staff_email = os.getenv('BOOTSTRAP_STAFF_EMAIL', 'staff@kiet.edu').strip().lower()
                staff_pass = os.getenv('BOOTSTRAP_STAFF_PASSWORD', 'staff@123')
                fac_u = User(
                    email=staff_email,
                    username='staff',
                    first_name='KIET',
                    last_name='Staff',
                    role='faculty',
                    is_active=True
                )
                fac_u.set_password(staff_pass)
                db.session.add(fac_u)
                db.session.flush()
                db.session.add(FacultyProfile(user_id=fac_u.id, faculty_id='FAC-KIET-01', department='Computer Science & Engineering'))

            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print("Bootstrap notice:", e)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print(f"Starting Student Pulse on http://127.0.0.1:{port}")
    app.run(host='0.0.0.0', port=port, debug=False)
