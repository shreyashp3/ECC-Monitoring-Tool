from flask import Flask
from app import app
from monitor import WebsiteMonitor
from db_setup import create_tables
import logging

def setup_logging():
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s - %(levelname)s - %(message)s')

def main():
    setup_logging()
    
    # Create database tables
    create_tables()
    
    monitor = WebsiteMonitor()
    
    # Start the monitoring in a separate thread
    monitor.start_monitoring()

    # Make the WebsiteMonitor instance available to the Flask app
    app.config['WEBSITE_MONITOR'] = monitor

    # Start the Flask app
    app.run(host='0.0.0.0', port=5000, debug=False)

if __name__ == "__main__":
    main()