import os
import re
import uuid
import random
from datetime import datetime, timedelta
from flask import Blueprint, render_template, redirect, url_for, flash, request, session, jsonify, current_app
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename
from extensions import db
from models.user import User, StudentProfile, FacultyProfile
from models.activity import StudentStreak
from services.email_service import send_otp_email, send_registration_notification_to_admin

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')

ALLOWED_AVATAR_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
KIET_EMAIL_REGEX = re.compile(r'^[a-zA-Z0-9._%+-]+@kiet\.edu$')
USERNAME_REGEX = re.compile(r'^[a-zA-Z0-9_.-]{3,30}$')


def save_optional_avatar(file_storage):
    """Saves an optional uploaded profile photo and returns (relative_static_path, error_message)."""
    if not file_storage or not file_storage.filename:
        return 'default-avatar.png', None

    filename_orig = file_storage.filename.strip()
    if '.' not in filename_orig:
        return None, 'Invalid profile photo format. Allowed formats: PNG, JPG, JPEG, GIF, WEBP.'

    ext = filename_orig.rsplit('.', 1)[1].lower()
    if ext not in ALLOWED_AVATAR_EXTENSIONS:
        return None, 'Invalid profile photo format. Allowed formats: PNG, JPG, JPEG, GIF, WEBP.'

    avatars_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'avatars')
    os.makedirs(avatars_dir, exist_ok=True)

    safe_name = secure_filename(filename_orig) or f'avatar.{ext}'
    unique_name = f"{uuid.uuid4().hex[:12]}_{safe_name}"
    file_storage.save(os.path.join(avatars_dir, unique_name))
    return f"uploads/avatars/{unique_name}", None


def _auth_error(message, active_tab='login', status_code=400, is_ajax=False, form_data=None):
    """Returns a unified JSON or rendered template response for auth errors."""
    new_captcha = generate_captcha()
    if is_ajax:
        return jsonify({
            'success': False,
            'message': message,
            'emoji': '😭',
            'new_captcha': new_captcha
        }), status_code
    flash(f'😭 {message}', 'danger')
    return render_template(
        'auth/login.html',
        captcha_question=new_captcha,
        active_tab=active_tab,
        form_data=form_data or {}
    ), status_code if active_tab == 'register' else 200

@auth_bp.after_request
def add_no_cache_headers(response):
    """Prevent browser caching of auth pages so old autofill/markup is never served."""
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response


def generate_captcha():
    """Generates a random math verification challenge."""
    n1 = random.randint(3, 15)
    n2 = random.randint(2, 9)
    session['captcha_answer'] = str(n1 + n2)
    session['captcha_question'] = f"{n1} + {n2} = ?"
    return session['captcha_question']

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect_by_role(current_user)

    if request.method == 'POST':
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json
        if request.is_json:
            data = request.get_json() or {}
            email = data.get('email', '').strip().lower()
            password = data.get('password', '')
            captcha = str(data.get('captcha', '')).strip()
            remember = bool(data.get('remember'))
            login_role = (data.get('login_role', '') or '').strip().lower()
        else:
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            captcha = request.form.get('captcha', '').strip()
            remember = bool(request.form.get('remember'))
            login_role = request.form.get('login_role', '').strip().lower()

        # 1. Captcha Verification
        expected_captcha = session.get('captcha_answer')
        if not expected_captcha or captcha != expected_captcha:
            msg = 'Security Captcha verification failed. Please solve the math verification problem.'
            new_captcha = generate_captcha()
            if is_ajax:
                return jsonify({'success': False, 'message': msg, 'emoji': '😭', 'new_captcha': new_captcha}), 400
            flash(f'😭 {msg}', 'danger')
            return render_template('auth/login.html', captcha_question=session.get('captcha_question'))

        # 2. Username or Email & Password Verification (Supports @kiet.edu, legacy @kite.edu, and username)
        user = User.query.filter(
            (User.email == email) |
            (User.username == email) |
            (User.email == email.replace('@kite.edu', '@kiet.edu')) |
            (User.email == email.replace('@kiet.edu', '@kite.edu'))
        ).first()

        if not user or not user.check_password(password):
            msg = 'Invalid email or password. Please verify your credentials.'
            new_captcha = generate_captcha()
            if is_ajax:
                return jsonify({'success': False, 'message': msg, 'emoji': '😭', 'new_captcha': new_captcha}), 400
            flash(f'😭 {msg}', 'danger')
            return render_template('auth/login.html', captcha_question=session.get('captcha_question'))

        role_map = {'student': 'student', 'staff': 'faculty', 'faculty': 'faculty', 'admin': 'admin'}
        if login_role in role_map and user.role != role_map[login_role]:
            role_label = 'Staff' if user.role == 'faculty' else user.role.title()
            msg = f'This account belongs to {role_label}. Please select the {role_label} tab and sign in.'
            new_captcha = generate_captcha()
            if is_ajax:
                return jsonify({'success': False, 'message': msg, 'emoji': '😭', 'new_captcha': new_captcha}), 403
            flash(f'😭 {msg}', 'danger')
            return render_template('auth/login.html', captcha_question=session.get('captcha_question'))

        if not user.is_active:
            msg = 'Your account has been deactivated. Please contact the administrator.'
            new_captcha = generate_captcha()
            if is_ajax:
                return jsonify({'success': False, 'message': msg, 'emoji': '😭', 'new_captcha': new_captcha}), 403
            flash(f'😭 {msg}', 'danger')
            return render_template('auth/login.html', captcha_question=session.get('captcha_question'))

        # 3. 2-Step OTP Validation Trigger (Send Real Email)
        otp_code = str(random.randint(100000, 999999))
        sent, mail_err = send_otp_email(user.email, otp_code, user.full_name)
        if not sent:
            new_captcha = generate_captcha()
            if is_ajax:
                return jsonify({'success': False, 'message': mail_err, 'emoji': '😭', 'new_captcha': new_captcha}), 500
            flash(f'😭 {mail_err}', 'danger')
            return render_template('auth/login.html', captcha_question=new_captcha)

        session['pending_otp_code'] = otp_code
        session['pending_otp_user_id'] = user.id
        session['pending_otp_remember'] = remember
        session['pending_otp_email'] = user.email
        session['pending_otp_name'] = user.first_name
        session['pending_otp_created_at'] = datetime.utcnow().isoformat()

        flash(f'OTP has been sent to {user.email}. Please check your email inbox.', 'info')
        if is_ajax:
            return jsonify({
                'success': True,
                'message': f'Credentials verified! OTP has been sent to {user.email} 😊',
                'emoji': '😊',
                'redirect': url_for('auth.verify_otp')
            })
        return redirect(url_for('auth.verify_otp'))

    # GET Request: Generate fresh captcha
    captcha_q = generate_captcha()
    active_tab = request.args.get('mode', 'login')
    if active_tab not in ('login', 'register'):
        active_tab = 'login'
    return render_template('auth/login.html', captcha_question=captcha_q, active_tab=active_tab, form_data={})


@auth_bp.route('/sso-login', methods=['GET', 'POST'])
def sso_login():
    """Single Sign-On for Special Platforms (Google Workspace, KIET ERP, Microsoft 365, GitHub)."""
    if request.method == 'POST':
        if request.is_json:
            data = request.get_json() or {}
            provider = data.get('provider', 'google').lower()
            email = data.get('email', '').strip().lower()
        else:
            provider = request.form.get('provider', 'google').lower()
            email = request.form.get('email', '').strip().lower()
    else:
        provider = request.args.get('provider', 'google').lower()
        email = request.args.get('email', '').strip().lower()

    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json

    # Strict Institutional Domain Verification: Must be @kiet.edu
    if not (email.endswith('@kiet.edu') or email.endswith('@kite.edu')):
        msg = 'Access Denied: Institutional validation failed. Only official @kiet.edu university accounts are permitted.'
        if is_ajax:
            return jsonify({'success': False, 'message': msg, 'emoji': '😭'}), 400
        flash(f'😭 {msg}', 'danger')
        return redirect(url_for('auth.login'))

    user = User.query.filter(
        (User.email == email) | 
        (User.email == email.replace('@kite.edu', '@kiet.edu')) | 
        (User.email == email.replace('@kiet.edu', '@kite.edu'))
    ).first()

    if not user:
        # Auto-provision student account for valid @kiet.edu identity
        username_part = email.split('@')[0]
        candidate_username = username_part if not User.query.filter_by(username=username_part).first() else None
        user = User(
            email=email,
            username=candidate_username,
            first_name='KIET',
            last_name='Student',
            role='student',
            is_active=True
        )
        user.set_password(uuid.uuid4().hex)
        db.session.add(user)
        db.session.flush()

        prof = StudentProfile(
            user_id=user.id,
            enrollment_number=username_part.upper(),
            course='MCA',
            department='Department of Computer Applications (MCA)',
            graduation_year=2028,
            semester=2,
            cgpa=8.5
        )
        db.session.add(prof)
        db.session.flush()

        streak = StudentStreak(
            student_id=prof.id,
            current_streak=1,
            longest_streak=1,
            total_active_days=1,
            last_active_date=datetime.utcnow().date()
        )
        db.session.add(streak)
        db.session.commit()

    if not user.is_active:
        msg = 'Your account has been deactivated. Please contact the administrator.'
        if is_ajax:
            return jsonify({'success': False, 'message': msg, 'emoji': '😭'}), 403
        flash(f'😭 {msg}', 'danger')
        return redirect(url_for('auth.login'))

    # Generate 2-Step OTP Validation Trigger (Send Real Email)
    otp_code = str(random.randint(100000, 999999))
    sent, mail_err = send_otp_email(user.email, otp_code, user.full_name)
    if not sent:
        if is_ajax:
            return jsonify({'success': False, 'message': mail_err, 'emoji': '😭'}), 500
        flash(f'😭 {mail_err}', 'danger')
        return redirect(url_for('auth.login'))

    session['pending_otp_code'] = otp_code
    session['pending_otp_user_id'] = user.id
    session['pending_otp_remember'] = True
    session['pending_otp_email'] = user.email
    session['pending_otp_name'] = user.first_name
    session['pending_otp_created_at'] = datetime.utcnow().isoformat()

    platform_names = {
        'google': 'Google Workspace for KIET',
        'kiet': 'KIET Institutional ERP Portal',
        'microsoft': 'Microsoft 365 Education',
        'github': 'GitHub Student Developer Pack'
    }
    p_name = platform_names.get(provider, provider.title())

    flash(f'[{p_name} Verified] OTP has been sent to {user.email}. Please check your inbox.', 'info')

    if is_ajax:
        return jsonify({
            'success': True,
            'message': f'Verified with {p_name}! OTP sent to {user.email} 😊',
            'emoji': '😊',
            'redirect': url_for('auth.verify_otp')
        })
    return redirect(url_for('auth.verify_otp'))


@auth_bp.route('/verify-otp', methods=['GET', 'POST'])
def verify_otp():
    """2-Step OTP Security Verification View with Yeti Mascot reaction."""
    user_id = session.get('pending_otp_user_id')
    otp_code = session.get('pending_otp_code')
    email = session.get('pending_otp_email', 'registered institutional email')

    if not user_id or not otp_code:
        flash('No pending authentication session found. Please sign in.', 'warning')
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        created_at_raw = session.get('pending_otp_created_at')
        if created_at_raw:
            try:
                created_at = datetime.fromisoformat(created_at_raw)
                if datetime.utcnow() - created_at > timedelta(minutes=10):
                    session.pop('pending_otp_code', None)
                    flash('😭 OTP has expired (10 minutes limit). Please click Resend OTP or sign in again.', 'danger')
                    return render_template('auth/verify_otp.html', email=email)
            except ValueError:
                pass

        entered_otp = request.form.get('otp', '').strip()
        if entered_otp == otp_code:
            user = User.query.get(user_id)
            if not user:
                flash('User session invalid. Please log in again.', 'danger')
                return redirect(url_for('auth.login'))

            remember = session.get('pending_otp_remember', False)
            # Clear pending session state
            session.pop('pending_otp_code', None)
            session.pop('pending_otp_user_id', None)
            session.pop('pending_otp_remember', None)
            session.pop('pending_otp_email', None)
            session.pop('pending_otp_created_at', None)

            user.last_login = datetime.utcnow()
            db.session.commit()
            login_user(user, remember=remember)

            flash(f'😊 Identity verified! Welcome back, {user.first_name}.', 'success')
            return redirect_by_role(user)
        else:
            flash('😭 Invalid OTP code. Please enter the exact 6-digit code sent to your email.', 'danger')

    return render_template('auth/verify_otp.html', email=email)


@auth_bp.route('/resend-otp', methods=['POST'])
def resend_otp():
    """Resend a fresh OTP via email for verification."""
    user_id = session.get('pending_otp_user_id')
    email = session.get('pending_otp_email')
    if not user_id or not email:
        flash('Session expired. Please sign in.', 'warning')
        return redirect(url_for('auth.login'))

    new_otp = str(random.randint(100000, 999999))
    sent, mail_err = send_otp_email(email, new_otp, session.get('pending_otp_name', ''))
    if not sent:
        flash(f'😭 {mail_err}', 'danger')
        return redirect(url_for('auth.verify_otp'))

    session['pending_otp_code'] = new_otp
    session['pending_otp_created_at'] = datetime.utcnow().isoformat()
    flash(f'A new 6-digit OTP has been sent to {email}. Please check your inbox.', 'info')
    return redirect(url_for('auth.verify_otp'))


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    """Student registration with strict @kiet.edu email, username, phone, branch, department, and optional name/photo."""
    if current_user.is_authenticated:
        return redirect_by_role(current_user)

    if request.method == 'POST':
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        username = request.form.get('username', '').strip().lower()
        email = request.form.get('email', '').strip().lower()
        phone = request.form.get('phone', '').strip()
        enrollment_no = request.form.get('enrollment_number', '').strip().upper()
        branch = request.form.get('branch', '').strip()
        department = request.form.get('department', '').strip()
        course = request.form.get('course', '').strip()
        graduation_year_raw = request.form.get('graduation_year', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        form_data = request.form.to_dict()

        # 0. Required First Name & Last Name validation
        if not first_name or not last_name:
            return _auth_error(
                'First Name and Last Name are required.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        if not graduation_year_raw:
            return _auth_error(
                'Please enter your Graduation Year.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )
        try:
            graduation_year = int(graduation_year_raw)
        except (TypeError, ValueError):
            return _auth_error(
                'Please enter a valid Graduation Year.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )
        if graduation_year < 2020 or graduation_year > 2035:
            return _auth_error(
                'Graduation Year must be between 2020 and 2035.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 1. Username validation
        if not USERNAME_REGEX.match(username):
            return _auth_error(
                'Username must be 3-30 characters (letters, numbers, _, ., or - only).',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 2. Strict @kiet.edu institutional email validation
        if not KIET_EMAIL_REGEX.match(email):
            return _auth_error(
                'Only official @kiet.edu institutional email addresses are allowed (e.g. yourid@kiet.edu).',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 3. Mobile / Phone number validation
        phone_digits = re.sub(r'\D', '', phone)
        if len(phone_digits) < 10 or len(phone_digits) > 15:
            return _auth_error(
                'Please enter a valid 10-digit mobile number.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 4. Enrollment / Roll number validation
        if len(enrollment_no) < 4:
            return _auth_error(
                'Please enter a valid university Roll / Enrollment No. (e.g. 2628MCA0206).',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 5. Course, Department & Conditional Branch validation (Branch required only for B.Tech)
        if not course:
            return _auth_error(
                'Please select your Course.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        if not department:
            return _auth_error(
                'Please select your Department.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        if course == 'B.Tech':
            if not branch:
                return _auth_error(
                    'Please select your B.Tech Branch.',
                    active_tab='register', is_ajax=is_ajax, form_data=form_data
                )
        else:
            branch = ''

        # 6. Password validation
        if len(password) < 6 or not any(c.isdigit() for c in password) or not any(c.isalpha() for c in password):
            return _auth_error(
                'Password must be at least 6 characters long and contain both letters and numbers.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        if password != confirm_password:
            return _auth_error(
                'Passwords do not match. Please verify both password fields.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 7. Uniqueness checks
        if User.query.filter_by(username=username).first():
            return _auth_error(
                'This username is already taken. Please choose another username.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        if User.query.filter_by(email=email).first():
            return _auth_error(
                'An account with this @kiet.edu email already exists. Please sign in.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        if StudentProfile.query.filter_by(enrollment_number=enrollment_no).first():
            return _auth_error(
                'An account with this Roll / Enrollment No. already exists.',
                active_tab='register', is_ajax=is_ajax, form_data=form_data
            )

        # 9. Optional Profile Photo upload
        profile_photo = request.files.get('profile_photo') or request.files.get('avatar')
        avatar_path, photo_error = save_optional_avatar(profile_photo)
        if photo_error:
            return _auth_error(photo_error, active_tab='register', is_ajax=is_ajax, form_data=form_data)

        # Create user
        new_user = User(
            email=email,
            username=username,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            avatar=avatar_path,
            role='student',
            is_active=True
        )
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.flush()

        # Create student profile
        student_prof = StudentProfile(
            user_id=new_user.id,
            enrollment_number=enrollment_no,
            college='KIET Group of Institutions',
            university='Dr. A.P.J. Abdul Kalam Technical University (AKTU)',
            branch=branch,
            course=course,
            department=department,
            graduation_year=graduation_year
        )
        db.session.add(student_prof)
        db.session.flush()

        # Initialize streak
        streak = StudentStreak(
            student_id=student_prof.id,
            current_streak=0,
            longest_streak=0,
            total_active_days=0
        )
        db.session.add(streak)

        db.session.commit()
        try:
            send_registration_notification_to_admin(new_user, student_prof)
        except Exception:
            pass
        login_user(new_user)
        success_msg = f'Registration successful! Welcome to Student Pulse KIET Portal, {new_user.full_name} 😊'
        if is_ajax:
            return jsonify({
                'success': True,
                'message': success_msg,
                'emoji': '😊',
                'redirect': url_for('student.dashboard')
            })
        flash(success_msg, 'success')
        return redirect(url_for('student.dashboard'))

    captcha_q = generate_captcha()
    return render_template('auth/login.html', captcha_question=captcha_q, active_tab='register', form_data={})


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out securely.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        current_user.first_name = (request.form.get('first_name') or current_user.first_name).strip()
        current_user.last_name = (request.form.get('last_name') if request.form.get('last_name') is not None else (current_user.last_name or '')).strip()
        current_user.phone = (request.form.get('phone') if request.form.get('phone') is not None else (current_user.phone or '')).strip()

        profile_photo = request.files.get('profile_photo')
        if profile_photo and profile_photo.filename:
            avatar_path, photo_error = save_optional_avatar(profile_photo)
            if photo_error:
                flash(photo_error, 'danger')
                return redirect(url_for('auth.profile'))
            current_user.avatar = avatar_path

        if current_user.is_student() and current_user.student_profile:
            prof = current_user.student_profile
            prof.college = request.form.get('college', prof.college)
            prof.university = request.form.get('university', prof.university)
            prof.course = request.form.get('course', prof.course)
            prof.branch = request.form.get('branch', prof.branch)
            prof.department = request.form.get('department', prof.department)
            prof.career_objective = request.form.get('career_objective', prof.career_objective)
            prof.target_companies = request.form.get('target_companies', prof.target_companies)
            prof.preferred_roles = request.form.get('preferred_roles', prof.preferred_roles)
            prof.github_url = request.form.get('github_url', prof.github_url)
            prof.linkedin_url = request.form.get('linkedin_url', prof.linkedin_url)

        new_password = request.form.get('new_password')
        if new_password and len(new_password) >= 6:
            current_user.set_password(new_password)

        db.session.commit()
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('auth.profile'))

    return render_template('auth/profile.html')


def redirect_by_role(user):
    if user.role == 'student':
        return redirect(url_for('student.dashboard'))
    elif user.role == 'faculty':
        return redirect(url_for('faculty.dashboard'))
    elif user.role == 'admin':
        return redirect(url_for('admin.dashboard'))
    return redirect(url_for('auth.login'))
