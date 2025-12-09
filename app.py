from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory
import config
from monitor import WebsiteMonitor
from db_setup import create_connection
import os

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

monitor = WebsiteMonitor()
# status = monitor.check_website("https://smartdevops.ai")
# print(monitor.create_alert_message("SmartDevOps", "https://smartdevops.ai", status))


# Define the static folder path - this should be an absolute path
STATIC_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')

# Ensure the static folder exists
os.makedirs(STATIC_FOLDER, exist_ok=True)

# Configure Flask to use the static folder
app.static_folder = STATIC_FOLDER
app.static_url_path = '/static'

# Add a route specifically for serving the logo
@app.route('/static/logo')
def serve_logo():
    try:
        # Try to serve the custom logo
        return send_from_directory(STATIC_FOLDER, 'expertcloudconsultinglogo.png')
    except Exception as e:
        # Log the error
        app.logger.error(f"Error serving logo: {str(e)}")
        # Return a default image or handle the error appropriately
        return '', 404

@app.route("/", methods=["GET", "POST"])
def dashboard():
    monitor = app.config["WEBSITE_MONITOR"]
    if request.method == "POST":
        if "email" in request.form:
            new_email = request.form.get("email")
            monitor.update_email_receiver(new_email)
            flash("Email receiver updated successfully!", "success")
        return redirect(url_for("dashboard"))

    website_status = monitor.get_website_status()
    return render_template(
        "index.html",
        data=website_status,
        email_receiver=monitor.email_receiver,
        websites=monitor.get_websites(),
    )


@app.route("/add_website", methods=["POST"])
def add_website():
    monitor = app.config["WEBSITE_MONITOR"]
    new_website = request.json.get("new_website")
    company_name = request.json.get("company_name")

    if not new_website or not company_name:
        return jsonify(
            {
                "success": False,
                "message": "Both website URL and company name are required!",
            }
        )

    if monitor.add_website(new_website, company_name):
        return jsonify(
            {"success": True, "message": "Website added and checked successfully!"}
        )
    else:
        return jsonify(
            {"success": False, "message": "Invalid website URL or already exists!"}
        )


@app.route("/get_updates", methods=["GET"])
def get_updates():
    monitor = app.config["WEBSITE_MONITOR"]
    try:
        websites = monitor.get_websites()
        # Convert the list of dictionaries to the expected format
        website_urls = [site["url"] for site in websites] if websites else []
        return jsonify({"data": monitor.get_website_status(), "websites": website_urls})
    except Exception as e:
        app.logger.error(f"Error getting updates: {e}")
        return jsonify({"error": "Database connection error"}), 500


@app.route("/remove_website", methods=["POST"])
def remove_website():
    monitor = app.config["WEBSITE_MONITOR"]
    url = request.json.get("url")
    if monitor.remove_website(url):
        return jsonify({"success": True, "message": "Website removed successfully!"})
    else:
        return jsonify(
            {"success": False, "message": "Failed to remove website. It may not exist."}
        )


@app.route("/update_website", methods=["POST"])
def update_website():
    monitor = app.config["WEBSITE_MONITOR"]
    old_url = request.json.get("old_url")
    new_url = request.json.get("new_url")
    new_company_name = request.json.get("company_name")  # Optional

    if not old_url or not new_url:
        return jsonify(
            {"success": False, "message": "Both old and new URLs are required."}
        )

    if monitor.update_website(old_url, new_url, new_company_name):
        return jsonify({"success": True, "message": "Website updated successfully!"})
    else:
        return jsonify(
            {
                "success": False,
                "message": "Failed to update website. The old URL may not exist or the new URL may be invalid.",
            }
        )


@app.route("/get_website_details", methods=["GET"])
def get_website_details():
    monitor = app.config["WEBSITE_MONITOR"]
    url = request.args.get("url")

    if not url:
        return jsonify({"success": False, "message": "URL parameter is required"}), 400

    details = monitor.get_website_details(url)
    if details:
        return jsonify({"success": True, "data": details})
    return jsonify({"success": False, "message": "Website not found"}), 404


@app.route("/refresh_monitoring", methods=["POST"])
def refresh_monitoring():
    monitor = app.config["WEBSITE_MONITOR"]
    try:
        # Call the modified manual_refresh that doesn't send emails
        success, message = monitor.manual_refresh()
        return jsonify({"success": success, "message": message}), (
            200 if success else 500
        )
    except Exception as e:
        app.logger.error(f"Error refreshing monitoring data: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


# Add a separate route for manual alert sending
@app.route("/send_status_email", methods=["POST"])
def send_status_email():
    """Separate endpoint for manual email sending"""
    monitor = app.config["WEBSITE_MONITOR"]
    try:
        subject = "Website Monitoring Status Report"
        body = "Please see the HTML version of this email for a detailed status report."
        monitor.send_email_alert(subject, body)
        return jsonify({"success": True, "message": "Status email sent successfully"})
    except Exception as e:
        app.logger.error(f"Error sending status email: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/send_alert_email", methods=["POST"])
def send_alert_email():
    monitor = app.config["WEBSITE_MONITOR"]
    try:
        subject = "Website Monitoring Status Alert"
        body = "Please see the HTML version of this email for a detailed status report."
        monitor.send_email_alert(subject, body)
        return (
            jsonify({"success": True, "message": "Alert email sent successfully"}),
            200,
        )
    except Exception as e:
        app.logger.error(f"Error sending alert email: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/get_emails", methods=["GET"])
def get_emails():
    monitor = app.config["WEBSITE_MONITOR"]
    try:
        emails = monitor.db_manager.execute_query(
            """
            SELECT email, is_active 
            FROM email_settings 
            ORDER BY updated_at DESC
            """
        )
        return jsonify({"success": True, "emails": [row["email"] for row in emails]})
    except Exception as e:
        app.logger.error(f"Error getting emails: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/add_email", methods=["POST"])
def add_email():
    monitor = app.config["WEBSITE_MONITOR"]
    data = request.get_json()
    email = data.get("email")

    if not email:
        return jsonify({"success": False, "error": "No email provided"}), 400

    try:
        # Check if email exists
        result = monitor.db_manager.execute_query(
            "SELECT COUNT(*) as count FROM email_settings WHERE email = %s", (email,)
        )
        if result[0]["count"] > 0:
            return jsonify({"success": False, "error": "Email already exists"})

        # Add new email
        monitor.db_manager.execute_query(
            "INSERT INTO email_settings (email, is_active) VALUES (%s, FALSE)",
            (email,),
            commit=True,
        )
        return jsonify({"success": True, "message": "Email added successfully"})
    except Exception as e:
        app.logger.error(f"Error adding email: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/set_active_email", methods=["POST"])
def set_active_email():
    monitor = app.config["WEBSITE_MONITOR"]
    data = request.get_json()
    email = data.get("email")

    if not email:
        return jsonify({"success": False, "error": "No email provided"}), 400

    try:
        # Deactivate all emails
        monitor.db_manager.execute_query(
            "UPDATE email_settings SET is_active = FALSE", commit=True
        )

        # Activate the selected email
        monitor.db_manager.execute_query(
            "UPDATE email_settings SET is_active = TRUE WHERE email = %s",
            (email,),
            commit=True,
        )

        # Update the monitor's email receiver
        monitor.email_receiver = email

        return jsonify(
            {"success": True, "message": "Active email updated successfully"}
        )
    except Exception as e:
        app.logger.error(f"Error setting active email: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/delete_email", methods=["POST"])
def delete_email():
    monitor = app.config["WEBSITE_MONITOR"]
    data = request.get_json()
    email = data.get("email")

    if not email:
        return jsonify({"success": False, "error": "No email provided"}), 400

    try:
        monitor.db_manager.execute_query(
            "DELETE FROM email_settings WHERE email = %s", (email,), commit=True
        )
        return jsonify({"success": True, "message": "Email deleted successfully"})
    except Exception as e:
        app.logger.error(f"Error deleting email: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/settings", methods=["GET", "POST"])
def settings():
    monitor = app.config["WEBSITE_MONITOR"]  # Get monitor instance from app config

    if request.method == "POST":
        new_email = request.form.get("email")
        if monitor.update_email_receiver(new_email):
            flash("Email updated successfully!", "success")
        else:
            flash("Failed to update email.", "error")
        return redirect(url_for("settings"))

    return render_template("settings.html", current_email=monitor.email_receiver)

