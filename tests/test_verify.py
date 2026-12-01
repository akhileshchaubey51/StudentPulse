import sys
import os
import tempfile

os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from app import create_app
from config import Config
from extensions import db
from models.user import User, StudentProfile, FacultyProfile, AdminProfile
from models.activity import StudentStreak


class VerifyConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    UPLOAD_FOLDER = tempfile.mkdtemp()


app = create_app(VerifyConfig)
with app.app_context():
    db.create_all()

    stu = User(email='student.test@kiet.edu', username='stu_test', first_name='Test', last_name='Student', role='student', is_active=True)
    stu.set_password('TestPass1')
    fac = User(email='staff.test@kiet.edu', username='staff_test', first_name='Test', last_name='Staff', role='faculty', is_active=True)
    fac.set_password('StaffPass1')
    adm = User(email='admin.test@kiet.edu', username='admin_test', first_name='Test', last_name='Admin', role='admin', is_active=True)
    adm.set_password('AdminPass1')
    db.session.add_all([stu, fac, adm])
    db.session.flush()

    sp = StudentProfile(user_id=stu.id, enrollment_number='TEST001', course='MCA', department='Department of Computer Applications (MCA)')
    db.session.add(sp)
    db.session.flush()
    db.session.add(StudentStreak(student_id=sp.id))
    db.session.add(FacultyProfile(user_id=fac.id, faculty_id='FAC-TEST-01'))
    db.session.add(AdminProfile(user_id=adm.id, admin_code='ADM-TEST-01'))
    db.session.commit()

    with app.test_client() as client:
        # 1. Test Login Page
        res = client.get('/auth/login')
        assert res.status_code == 200, f"Expected 200, got {res.status_code}"
        html = res.get_data(as_text=True)
        assert 'Hello, Welcome' in html
        assert 'form-box' in html
        assert 'yetiContainer' in html
        print("PASS: /auth/login page renders cleanly!")

        # 2. Test Register Page
        res = client.get('/auth/register')
        assert res.status_code == 200, f"Expected 200, got {res.status_code}"
        assert 'KIET' in res.get_data(as_text=True)
        print("PASS: /auth/register page renders cleanly!")

        # 3. Test Direct Login with Captcha (No OTP)
        client.get('/auth/login')
        with client.session_transaction() as sess:
            captcha_ans = sess.get('captcha_answer')

        res_post_login = client.post('/auth/login', data={
            'email': 'student.test@kiet.edu',
            'password': 'TestPass1',
            'captcha': str(captcha_ans),
            'login_role': 'student'
        })
        assert res_post_login.status_code == 302, f"Expected 302 to student dashboard, got {res_post_login.status_code}"
        assert '/student/dashboard' in res_post_login.headers.get('Location')
        print("PASS: Student direct login after Captcha verified!")

        # 4. Test Practice & Games routes
        assert client.get('/coding/practice').status_code == 200
        assert client.get('/games/').status_code == 200
        client.get('/auth/logout')

        # 5. Test SSO Direct Login (@kiet.edu only)
        res_sso_valid = client.post('/auth/sso-login', json={'provider': 'google', 'email': 'student.test@kiet.edu'})
        assert res_sso_valid.status_code == 200
        assert res_sso_valid.get_json()['success'] is True
        assert '/student/dashboard' in res_sso_valid.get_json()['redirect']
        print("PASS: /auth/sso-login verified directly without OTP!")

        res_sso_invalid = client.post('/auth/sso-login', json={'provider': 'google', 'email': 'user@gmail.com'})
        assert res_sso_invalid.status_code == 400
        assert res_sso_invalid.get_json()['success'] is False
        print("PASS: /auth/sso-login rejected non-@kiet.edu domain!")
        client.get('/auth/logout')

        # 6. Test Staff & Admin Direct Logins
        client.get('/auth/login')
        with client.session_transaction() as sess:
            captcha_ans = sess.get('captcha_answer')
        res_staff = client.post('/auth/login', data={'email': 'staff.test@kiet.edu', 'password': 'StaffPass1', 'captcha': str(captcha_ans), 'login_role': 'staff'})
        assert res_staff.status_code == 302 and '/faculty/dashboard' in res_staff.headers.get('Location')
        print("PASS: Staff direct login verified!")
        client.get('/auth/logout')

        client.get('/auth/login')
        with client.session_transaction() as sess:
            captcha_ans = sess.get('captcha_answer')
        res_admin = client.post('/auth/login', data={'email': 'admin.test@kiet.edu', 'password': 'AdminPass1', 'captcha': str(captcha_ans), 'login_role': 'admin'})
        assert res_admin.status_code == 302 and '/admin/dashboard' in res_admin.headers.get('Location')
        print("PASS: Admin direct login verified!")

print("\nALL VERIFICATIONS PASSED SUCCESSFULLY!")
