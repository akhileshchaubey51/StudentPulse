import smtplib
from email.message import EmailMessage
from flask import current_app


def _send_email(recipient_email, subject, plain_body, html_body):
    """Sends an email via the configured SMTP server.

    Returns (success: bool, error_message: str | None).
    """
    if current_app.config.get('TESTING') and not current_app.config.get('FORCE_SMTP_IN_TEST'):
        return True, None

    mail_server = current_app.config.get('MAIL_SERVER', 'smtp.gmail.com')
    mail_port = int(current_app.config.get('MAIL_PORT', 587))
    use_tls = bool(current_app.config.get('MAIL_USE_TLS', True))
    use_ssl = bool(current_app.config.get('MAIL_USE_SSL', False))
    username = (current_app.config.get('MAIL_USERNAME') or '').strip()
    password = (current_app.config.get('MAIL_PASSWORD') or '').strip()
    sender = (current_app.config.get('MAIL_FROM') or username).strip()

    if not username or not password:
        return False, 'SMTP email is not configured. Please set MAIL_USERNAME and MAIL_PASSWORD in .env to deliver real OTP emails.'

    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = f'Student Pulse KIET <{sender}>'
    msg['To'] = recipient_email
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype='html')

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(mail_server, mail_port, timeout=15) as server:
                server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(mail_server, mail_port, timeout=15) as server:
                server.ehlo()
                if use_tls:
                    server.starttls()
                    server.ehlo()
                server.login(username, password)
                server.send_message(msg)
        return True, None
    except Exception as exc:
        return False, f'Could not send email to {recipient_email}: {exc}'


def send_otp_email(recipient_email, otp_code, recipient_name=''):
    """Sends a 6-digit 2-Step Verification OTP email via configured SMTP server."""
    greeting_name = recipient_name.strip() or 'Student'

    plain_body = (
        f"Hello {greeting_name},\n\n"
        f"Your 6-digit verification OTP for Student Pulse KIET Portal is:\n\n"
        f"    {otp_code}\n\n"
        f"This OTP is valid for 10 minutes. Do not share this code with anyone.\n\n"
        f"Regards,\nStudent Pulse KIET Institutional Security"
    )

    html_body = f"""
    <div style="font-family: Inter, Arial, sans-serif; max-width: 520px; margin: 0 auto; padding: 24px; background: #F4F9FB; border-radius: 16px;">
        <div style="background: #FFFFFF; border-radius: 14px; padding: 28px; border: 1px solid #E2E8F0;">
            <h2 style="margin: 0 0 8px; color: #0F172A; font-size: 20px;">KIET Institutional Verification</h2>
            <p style="margin: 0 0 18px; color: #475569; font-size: 14px;">
                Hello <strong>{greeting_name}</strong>, use the 6-digit OTP below to complete your sign-in to Student Pulse:
            </p>
            <div style="background: linear-gradient(135deg, #00C0FF 0%, #00D2B4 100%); color: #FFFFFF; font-size: 30px; font-weight: 800; letter-spacing: 8px; text-align: center; padding: 16px 20px; border-radius: 12px; margin-bottom: 18px;">
                {otp_code}
            </div>
            <p style="margin: 0; color: #64748B; font-size: 12px; line-height: 1.5;">
                This code expires in <strong>10 minutes</strong>. If you did not request this login, please ignore this email.
            </p>
        </div>
    </div>
    """

    return _send_email(recipient_email, 'Your Student Pulse KIET Login Verification OTP', plain_body, html_body)


def send_registration_notification_to_admin(user, student_prof):
    """Notifies the configured ADMIN_NOTIFY_EMAIL when a new student registers (best-effort)."""
    admin_email = (current_app.config.get('ADMIN_NOTIFY_EMAIL') or '').strip()
    if not admin_email:
        return False, 'ADMIN_NOTIFY_EMAIL not set.'

    branch_line = f"Branch: {student_prof.branch}\n" if student_prof.branch else ""
    branch_html = f"<tr><td style='padding:6px 0;color:#64748B;'>Branch</td><td style='padding:6px 0;font-weight:600;'>{student_prof.branch}</td></tr>" if student_prof.branch else ""

    plain_body = (
        f"New Student Registration on Student Pulse KIET\n\n"
        f"Name: {user.full_name}\n"
        f"Username: {user.username or '-'}\n"
        f"Email: {user.email}\n"
        f"Mobile No: {user.phone or '-'}\n"
        f"Roll / Enrollment No: {student_prof.enrollment_number}\n"
        f"Course: {student_prof.course}\n"
        f"{branch_line}"
        f"Department: {student_prof.department}\n"
        f"Graduation Year: {student_prof.graduation_year}\n"
    )

    html_body = f"""
    <div style="font-family: Inter, Arial, sans-serif; max-width: 560px; margin: 0 auto; padding: 20px; background: #F4F9FB; border-radius: 14px;">
        <div style="background: #FFFFFF; border-radius: 12px; padding: 24px; border: 1px solid #E2E8F0;">
            <h3 style="margin:0 0 12px; color:#0F172A;">New Student Registered</h3>
            <table style="width:100%; border-collapse:collapse; font-size:14px;">
                <tr><td style="padding:6px 0;color:#64748B;">Name</td><td style="padding:6px 0;font-weight:600;">{user.full_name}</td></tr>
                <tr><td style="padding:6px 0;color:#64748B;">Username</td><td style="padding:6px 0;font-weight:600;">@{user.username or '-'}</td></tr>
                <tr><td style="padding:6px 0;color:#64748B;">Email</td><td style="padding:6px 0;font-weight:600;">{user.email}</td></tr>
                <tr><td style="padding:6px 0;color:#64748B;">Mobile No.</td><td style="padding:6px 0;font-weight:600;">{user.phone or '-'}</td></tr>
                <tr><td style="padding:6px 0;color:#64748B;">Roll / Enrollment</td><td style="padding:6px 0;font-weight:600;">{student_prof.enrollment_number}</td></tr>
                <tr><td style="padding:6px 0;color:#64748B;">Course</td><td style="padding:6px 0;font-weight:600;">{student_prof.course}</td></tr>
                {branch_html}
                <tr><td style="padding:6px 0;color:#64748B;">Department</td><td style="padding:6px 0;font-weight:600;">{student_prof.department}</td></tr>
                <tr><td style="padding:6px 0;color:#64748B;">Graduation Year</td><td style="padding:6px 0;font-weight:600;">{student_prof.graduation_year}</td></tr>
            </table>
        </div>
    </div>
    """

    return _send_email(admin_email, f'New Registration: {user.full_name} ({student_prof.enrollment_number})', plain_body, html_body)
