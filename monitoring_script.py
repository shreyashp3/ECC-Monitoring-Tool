import os
from dotenv import load_dotenv
import requests
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
import logging
from flask import Flask, render_template_string, request, redirect, url_for
import threading
import time
import ssl
import socket
from urllib.parse import urlparse

# Load environment variables from .env file
load_dotenv()

# Configuration
WEBSITES = [
    "https://smartdevops.ai/",
    "https://abhiyantapmc.com/",
    "https://expertcloudconsulting.com/"
]
EMAIL_SENDER = os.getenv("EMAIL_USER")
EMAIL_PASSWORD = os.getenv("EMAIL_PASS")
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", 587))

# Global variables
EMAIL_RECEIVER = "valoronin47@gmail.com"  # Default value
WEBSITE_STATUS = []  # List to store website status data
MAX_STATUS_ENTRIES = 100  # Maximum number of status entries to keep

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def check_ssl_certificate(hostname):
    try:
        context = ssl.create_default_context()
        with socket.create_connection((hostname, 443)) as sock:
            with context.wrap_socket(sock, server_hostname=hostname) as secure_sock:
                cert = secure_sock.getpeercert()
                expiry_date = datetime.strptime(cert['notAfter'], '%b %d %H:%M:%S %Y %Z')
                days_until_expiry = (expiry_date - datetime.now()).days
                return True, days_until_expiry
    except Exception as e:
        logging.error(f"SSL certificate check failed for {hostname}: {e}")
        return False, 0

def check_website(url):
    try:
        start_time = time.time()
        response = requests.get(url, timeout=10)
        response_time = time.time() - start_time
        
        parsed_url = urlparse(url)
        ssl_valid, days_until_expiry = check_ssl_certificate(parsed_url.netloc)
        
        return {
            'status': 'Up' if response.status_code == 200 else 'Down',
            'response_time': round(response_time, 2),
            'status_code': response.status_code,
            'ssl_valid': ssl_valid,
            'ssl_days_remaining': days_until_expiry
        }
    except requests.RequestException as e:
        logging.error(f"Error checking website {url}: {e}")
        return {
            'status': 'Down',
            'response_time': None,
            'status_code': None,
            'ssl_valid': False,
            'ssl_days_remaining': 0
        }

def send_email_alert(subject, body):
    global EMAIL_RECEIVER
    msg = MIMEMultipart()
    msg['From'] = EMAIL_SENDER
    msg['To'] = EMAIL_RECEIVER
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'plain'))

    try:
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)
            server.send_message(msg)
            logging.info(f"Alert email sent to {EMAIL_RECEIVER}: {subject}")
    except Exception as e:
        logging.error(f"Error sending email: {e}")

def update_status(data):
    global WEBSITE_STATUS
    WEBSITE_STATUS.extend(data)
    if len(WEBSITE_STATUS) > MAX_STATUS_ENTRIES:
        WEBSITE_STATUS = WEBSITE_STATUS[-MAX_STATUS_ENTRIES:]

def monitor_websites():
    logging.info("Starting website monitoring cycle")
    website_data = []
    for website in WEBSITES:
        status = check_website(website)
        timestamp = datetime.now().isoformat()
        website_data.append((timestamp, website, status))
        
        if status['status'] == 'Down' or not status['ssl_valid'] or status['ssl_days_remaining'] < 30:
            alert_message = f"Website: {website}\n"
            alert_message += f"Status: {status['status']}\n"
            alert_message += f"Response Time: {status['response_time']} seconds\n"
            alert_message += f"Status Code: {status['status_code']}\n"
            alert_message += f"SSL Valid: {'Yes' if status['ssl_valid'] else 'No'}\n"
            alert_message += f"SSL Days Remaining: {status['ssl_days_remaining']}\n"
            
            send_email_alert(
                f"Website Alert: {website}",
                alert_message
            )
    
    update_status(website_data)
    logging.info("Finished website monitoring cycle")

# Flask app for dashboard
app = Flask(__name__)

@app.route('/', methods=['GET', 'POST'])
def dashboard():
    global EMAIL_RECEIVER
    if request.method == 'POST':
        new_email = request.form.get('email')
        if new_email:
            EMAIL_RECEIVER = new_email
            logging.info(f"Email receiver updated to: {new_email}")
        return redirect(url_for('dashboard'))

    return render_template_string('''
    <html>
        <head>
            <title>Website Health Monitoring Dashboard</title>
            <style>
                body { font-family: Arial, sans-serif; margin: 0; padding: 20px; }
                h1 { color: #333; }
                table { border-collapse: collapse; width: 100%; margin-top: 20px; }
                th, td { border: 1px solid #ddd; padding: 8px; text-align: left; }
                th { background-color: #f2f2f2; }
                form { margin-top: 20px; }
                input[type="email"] { padding: 5px; width: 300px; }
                input[type="submit"] { padding: 5px 10px; background-color: #4CAF50; color: white; border: none; cursor: pointer; }
                .status-up { color: green; }
                .status-down { color: red; }
            </style>
        </head>
        <body>
            <h1>Website Health Monitoring Dashboard</h1>
            <form method="post">
                <label for="email">Alert Email Receiver:</label>
                <input type="email" id="email" name="email" value="{{ email_receiver }}" required>
                <input type="submit" value="Update">
            </form>
            <table>
                <tr>
                    <th>Timestamp</th>
                    <th>Website</th>
                    <th>Status</th>
                    <th>Response Time</th>
                    <th>Status Code</th>
                    <th>SSL Valid</th>
                    <th>SSL Days Remaining</th>
                </tr>
                {% for row in data %}
                <tr>
                    <td>{{ row[0] }}</td>
                    <td>{{ row[1] }}</td>
                    <td class="status-{{ row[2]['status'].lower() }}">{{ row[2]['status'] }}</td>
                    <td>{{ row[2]['response_time'] }} s</td>
                    <td>{{ row[2]['status_code'] }}</td>
                    <td>{{ 'Yes' if row[2]['ssl_valid'] else 'No' }}</td>
                    <td>{{ row[2]['ssl_days_remaining'] }}</td>
                </tr>
                {% endfor %}
            </table>
        </body>
    </html>
    ''', data=WEBSITE_STATUS, email_receiver=EMAIL_RECEIVER)

def run_flask_app():
    app.run(host='0.0.0.0', port=5000)

if __name__ == "__main__":
    logging.info(f"Email sender: {EMAIL_SENDER}")
    logging.info(f"SMTP server: {SMTP_SERVER}:{SMTP_PORT}")
    
    # Start the Flask app in a separate thread
    threading.Thread(target=run_flask_app, daemon=True).start()
    
    # Run the monitoring in the main thread
    while True:
        monitor_websites()
        time.sleep(300)  # Check every 5 minutes