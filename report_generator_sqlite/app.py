
from flask import Flask, request, render_template, send_file, redirect, url_for, flash, session
import os
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from datetime import datetime
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

# ---------- Paths & Folders ----------
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, 'users.db')

UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
REPORT_FOLDER = os.path.join(BASE_DIR, 'reports')
CHART_FOLDER  = os.path.join(BASE_DIR, 'static', 'charts')

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(REPORT_FOLDER, exist_ok=True)
os.makedirs(CHART_FOLDER,  exist_ok=True)

# ---------- Flask App ----------
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB

# ---------- Database Helpers ----------
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute(
        '''CREATE TABLE IF NOT EXISTS users (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               username TEXT UNIQUE NOT NULL,
               password_hash TEXT NOT NULL,
               created_at TEXT DEFAULT (datetime('now'))
           );'''
    )
    conn.commit()
    conn.close()

init_db()

# ---------- Business Logic ----------
def generate_report(df, base_name='report'):
    """Generate summary report and chart from DataFrame"""
    df = df.copy()
    if 'Date' in df.columns:
        df['Date'] = pd.to_datetime(df['Date'], errors='coerce')
    df = df.dropna(how='all')

    total_revenue = df['Revenue'].sum() if 'Revenue' in df.columns else None
    total_units   = df['Units Sold'].sum() if 'Units Sold' in df.columns else None
    top_product = df.groupby('Product')['Revenue'].sum().idxmax() if 'Product' in df.columns and 'Revenue' in df.columns else None
    top_region  = df.groupby('Region')['Revenue'].sum().idxmax()  if 'Region'  in df.columns and 'Revenue' in df.columns else None

    # Monthly revenue chart
    chart_path = None
    if 'Date' in df.columns and 'Revenue' in df.columns:
        monthly_revenue = df.groupby(df['Date'].dt.to_period('M'))['Revenue'].sum()
        plt.figure(figsize=(8,4))
        monthly_revenue.plot(kind='bar')
        plt.title('Monthly Revenue')
        plt.xlabel('Month')
        plt.ylabel('Revenue')
        plt.tight_layout()
        chart_path = os.path.join(CHART_FOLDER, f'{base_name}_monthly.png')
        plt.savefig(chart_path)
        plt.close()

    # Excel report
    excel_path = os.path.join(REPORT_FOLDER, f'{base_name}_report.xlsx')
    with pd.ExcelWriter(excel_path, engine='openpyxl') as writer:
        summary = {
            'Total Revenue': [total_revenue],
            'Total Units Sold': [total_units],
            'Top Product': [top_product],
            'Top Region':  [top_region]
        }
        pd.DataFrame(summary).to_excel(writer, sheet_name='Summary', index=False)
        df.to_excel(writer, sheet_name='Raw Data', index=False)

    return excel_path, chart_path, total_revenue, total_units, top_product, top_region

# ---------- Routes ----------
@app.route('/')
def home():
    return render_template('home.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        if not username or not password:
            flash('Username and password are required.', 'error')
            return redirect(url_for('signup'))
        try:
            conn = get_db()
            conn.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)',
                         (username, generate_password_hash(password)))
            conn.commit()
            conn.close()
            flash('Account created! Please log in.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Username already exists. Choose another.', 'error')
            return redirect(url_for('signup'))
    return render_template('signup.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        conn = get_db()
        cur = conn.execute('SELECT * FROM users WHERE username = ?', (username,))
        user = cur.fetchone()
        conn.close()
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Logged in successfully.', 'success')
            return redirect(url_for('index'))
        else:
            flash('Invalid username or password.', 'error')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('home'))

@app.route('/upload', methods=['GET', 'POST'])
def index():
    if not session.get('user_id'):
        return redirect(url_for('login'))

    if request.method == 'POST':
        if 'file' not in request.files:
            flash('No file part', 'error')
            return redirect(request.url)
        file = request.files['file']
        if file.filename == '':
            flash('No selected file', 'error')
            return redirect(request.url)

        filename = datetime.now().strftime('%Y%m%d%H%M%S_') + file.filename
        save_path = os.path.join(UPLOAD_FOLDER, filename)
        file.save(save_path)

        # Try CSV first, then Excel
        try:
            df = pd.read_csv(save_path)
        except Exception:
            try:
                df = pd.read_excel(save_path)
            except Exception:
                flash('Unable to read file. Upload a valid CSV or Excel.', 'error')
                return redirect(request.url)

        excel_path, chart_path, total_revenue, total_units, top_product, top_region = generate_report(
            df, base_name=datetime.now().strftime('%Y%m%d%H%M%S')
        )

        return render_template('result.html',
                               excel_path=os.path.basename(excel_path),
                               chart_path=os.path.basename(chart_path) if chart_path else None,
                               total_revenue=total_revenue,
                               total_units=total_units,
                               top_product=top_product,
                               top_region=top_region)
    return render_template('index.html')

@app.route('/download/<filename>')
def download(filename):
    path = os.path.join(REPORT_FOLDER, filename)
    if os.path.exists(path):
        return send_file(path, as_attachment=True)
    else:
        flash('File not found.', 'error')
        return redirect(url_for('index'))

# ---------- Main ----------
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('DEBUG', 'False').lower() in ('1', 'true')
    app.run(host='0.0.0.0', port=port, debug=debug)
