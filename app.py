from flask import Flask, render_template, request, redirect, url_for, flash
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
import psycopg2
import psycopg2.extras
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get("SECRET_KEY", "dev-secret-key")

# ================================
# DATABASE CONNECTION (POSTGRESQL)
# ================================
def get_db_connection():
    DATABASE_URL = os.environ.get("DATABASE_URL")

    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

    return psycopg2.connect(
        DATABASE_URL,
        cursor_factory=psycopg2.extras.RealDictCursor
    )

# ================================
# LOGIN MANAGER
# ================================
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# ================================
# CONTEXT PROCESSORS
# ================================
@app.context_processor
def inject_now():
    return {'now': datetime.now()}

@app.context_processor
def inject_vehicles():
    if current_user.is_authenticated:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT id, make, model, year, license_plate FROM vehicles WHERE user_id = %s',
            (current_user.id,)
        )
        vehicles = cursor.fetchall()
        cursor.close()
        conn.close()
        return {'vehicles': vehicles}
    return {'vehicles': []}

# ================================
# USER MODEL
# ================================
class User(UserMixin):
    def __init__(self, id, username, email, password_hash):
        self.id = id
        self.username = username
        self.email = email
        self.password_hash = password_hash

@login_manager.user_loader
def load_user(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))
    user = cursor.fetchone()
    cursor.close()
    conn.close()

    if user:
        return User(user['id'], user['username'], user['email'], user['password_hash'])
    return None

# ================================
# ROUTES
# ================================
@app.route('/')
def index():
    return render_template('index.html')

# ---------- LOGIN ----------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM users WHERE username = %s', (request.form['username'],))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user and check_password_hash(user['password_hash'], request.form['password']):
            login_user(User(user['id'], user['username'], user['email'], user['password_hash']))
            return redirect(url_for('dashboard'))

        flash('Invalid username or password', 'error')
    return render_template('auth/login.html')

# ---------- SIGNUP ----------
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute('SELECT id FROM users WHERE username=%s OR email=%s',
                       (request.form['username'], request.form['email']))
        if cursor.fetchone():
            flash('Username or Email already exists', 'error')
            return redirect(url_for('signup'))

        password_hash = generate_password_hash(request.form['password'])
        cursor.execute(
            'INSERT INTO users (username, email, password_hash) VALUES (%s,%s,%s)',
            (request.form['username'], request.form['email'], password_hash)
        )
        conn.commit()

        cursor.execute('SELECT id FROM users WHERE username=%s', (request.form['username'],))
        user_id = cursor.fetchone()['id']

        cursor.close()
        conn.close()

        login_user(User(user_id, request.form['username'], request.form['email'], password_hash))
        return redirect(url_for('dashboard'))

    return render_template('auth/signup.html')

# ---------- DASHBOARD ----------
@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute('SELECT * FROM vehicles WHERE user_id = %s', (current_user.id,))
    vehicles = cursor.fetchall()

    cursor.execute("""
        SELECT mr.*, v.make, v.model, v.license_plate, st.name AS service_type_name
        FROM maintenance_records mr
        JOIN vehicles v ON mr.vehicle_id = v.id
        JOIN service_types st ON mr.service_type_id = st.id
        WHERE v.user_id = %s AND mr.next_service_date >= CURRENT_DATE
        ORDER BY mr.next_service_date
    """, (current_user.id,))

    records = cursor.fetchall()
    cursor.close()
    conn.close()

    maintenance = {'due_soon': [], 'upcoming': []}
    for r in records:
        days = (r['next_service_date'] - datetime.now().date()).days
        (maintenance['due_soon'] if days <= 7 else maintenance['upcoming']).append(r)

    return render_template('dashboard/index.html', vehicles=vehicles, maintenance=maintenance)

# ---------- ADD VEHICLE ----------
@app.route('/vehicles/add', methods=['GET', 'POST'])
@login_required
def add_vehicle():
    if request.method == 'POST':
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO vehicles (user_id, make, model, year, license_plate)
                VALUES (%s,%s,%s,%s,%s)
            """, (
                current_user.id,
                request.form['make'],
                request.form['model'],
                request.form['year'],
                request.form['license_plate'].upper()
            ))
            conn.commit()
            flash('Vehicle added successfully', 'success')
        except Exception:
            flash('Vehicle already exists', 'error')
        finally:
            cursor.close()
            conn.close()
        return redirect(url_for('dashboard'))

    return render_template('vehicles/add.html')

# ---------- LOGOUT ----------
@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))
@app.route('/history')
@login_required
def maintenance_history():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT mr.*, v.make, v.model, v.license_plate, st.name AS service_type_name
        FROM maintenance_records mr
        JOIN vehicles v ON mr.vehicle_id = v.id
        JOIN service_types st ON mr.service_type_id = st.id
        WHERE v.user_id = %s
        ORDER BY mr.service_date DESC
    """, (current_user.id,))

    records = cursor.fetchall()
    cursor.close()
    conn.close()

    return render_template(
        'maintenance/history.html',
        maintenance_records=records
    )


# ================================
# APP START
# ================================
if __name__ == "__main__":
    app.run()
