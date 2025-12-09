import requests
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta, timezone
import threading
import time
import ssl
import socket
from urllib.parse import urlparse
import whois
import logging
import config
from db_setup import create_connection
import mysql.connector
from db_connection import DatabaseConnectionManager
import asyncio
import aiohttp
import concurrent.futures
from functools import partial
from cachetools import TTLCache
from typing import Dict, Any, List
from contextlib import contextmanager
import dns.resolver
from cachetools import TTLCache
import subprocess
import re


class WebsiteMonitor:
    def __init__(self):
        self.setup_logging()
        self.db_manager = DatabaseConnectionManager()
        self.email_receiver = self.get_active_email()
        self.shutdown_flag = threading.Event()
        self.monitoring_thread = None

        # Initialize caches with shorter TTL for down sites
        self.status_cache = TTLCache(maxsize=1000, ttl=60)  # 1 minute cache for up sites
        self.down_site_cache = TTLCache(maxsize=1000, ttl=30)  # 30 second cache for down sites
        self.ssl_cache = TTLCache(maxsize=1000, ttl=3600)  # 1 hour cache
        self.domain_cache = TTLCache(maxsize=1000, ttl=3600)  # 1 hour cache

        # Connection pools
        self._session = None
        self.thread_pool = concurrent.futures.ThreadPoolExecutor(max_workers=20)
        self.ssl_context = ssl.create_default_context()
        self.downtime_tracker = {}  # Track downtime for each website

    @property
    def session(self):
        if self._session is None:
            self._session = requests.Session()
            adapter = requests.adapters.HTTPAdapter(
                pool_connections=100,
                pool_maxsize=100,
                max_retries=self.max_retries,
                pool_block=False,
            )
            self._session.mount("http://", adapter)
            self._session.mount("https://", adapter)
        return self._session

    def setup_logging(self):
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s - %(levelname)s - %(message)s",
        )

    def get_active_email(self):
        """Get the currently active email from the database"""
        try:
            results = self.db_manager.execute_query(
                """
                SELECT email 
                FROM email_settings 
                WHERE is_active = TRUE 
                ORDER BY updated_at DESC 
                LIMIT 1
            """
            )
            return results[0]["email"] if results else config.EMAIL_RECEIVER
        except Exception as e:
            logging.error(f"Error getting active email: {e}")
            return config.EMAIL_RECEIVER

    def create_down_alert_html(self, company_name, url, status):
        """Create HTML content for website down notification"""
        # Extract domain from URL for cleaner display
        domain = url.replace('http://', '').replace('https://', '').rstrip('/')
        
        html = f"""
        <html>
        <head>
            <style>
                .container {{
                    max-width: 600px;
                    margin: 20px auto;
                    font-family: Arial, sans-serif;
                    background-color: #fff;
                    border-radius: 10px;
                    box-shadow: 0 0 10px rgba(0,0,0,0.1);
                    padding: 20px;
                }}
                .header {{
                    background-color: #ff4444;
                    color: white;
                    padding: 20px;
                    border-radius: 10px 10px 0 0;
                    text-align: center;
                }}
                .header h1 {{
                    margin: 0;
                    font-size: 1.5em;
                    word-break: break-all;
                }}
                .content {{
                    padding: 20px;
                }}
                .status-badge {{
                    display: inline-block;
                    padding: 8px 15px;
                    border-radius: 20px;
                    background-color: #ff4444;
                    color: white;
                    font-weight: bold;
                    margin: 10px 0;
                }}
                .details {{
                    background-color: #f8f9fa;
                    padding: 15px;
                    border-radius: 5px;
                    margin: 15px 0;
                }}
                .website-link {{
                    color: #0066cc;
                    text-decoration: none;
                }}
                .footer {{
                    text-align: center;
                    margin-top: 20px;
                    padding-top: 20px;
                    border-top: 1px solid #eee;
                    color: #666;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>⚠️ {domain} is Down</h1>
                </div>
                <div class="content">
                    <h2>Website is Currently Unreachable</h2>
                    <div class="status-badge">Status: DOWN</div>
                    
                    <div class="details">
                        <p><strong>Company:</strong> {company_name}</p>
                        <p><strong>Website:</strong> <a href="{url}" class="website-link">{url}</a></p>
                        <p><strong>Time Detected:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                        <p><strong>Error Details:</strong> {status.get('error_message', 'No error details available')}</p>
                    </div>
                    
                    <p>Our monitoring system has detected that the above website is currently unreachable. 
                    Immediate attention may be required.</p>
                    
                    <p>You will receive another notification when the website is back online.</p>
                </div>
                <div class="footer">
                    <p>This is an automated message from ECC Website Health Monitoring System</p>
                    <p>Generated on: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}</p>
                </div>
            </div>
        </body>
        </html>
        """
        return html

    def create_up_alert_html(self, company_name, url, downtime_duration):
        """Create HTML content for website recovery notification"""
        # Extract domain from URL for cleaner display
        domain = url.replace('http://', '').replace('https://', '').rstrip('/')
        
        html = f"""
        <html>
        <head>
            <style>
                .container {{
                    max-width: 600px;
                    margin: 20px auto;
                    font-family: Arial, sans-serif;
                    background-color: #fff;
                    border-radius: 10px;
                    box-shadow: 0 0 10px rgba(0,0,0,0.1);
                    padding: 20px;
                }}
                .header {{
                    background-color: #28a745;
                    color: white;
                    padding: 20px;
                    border-radius: 10px 10px 0 0;
                    text-align: center;
                }}
                .content {{
                    padding: 20px;
                }}
                .status-badge {{
                    display: inline-block;
                    padding: 8px 15px;
                    border-radius: 20px;
                    background-color: #28a745;
                    color: white;
                    font-weight: bold;
                    margin: 10px 0;
                }}
                .details {{
                    background-color: #f8f9fa;
                    padding: 15px;
                    border-radius: 5px;
                    margin: 15px 0;
                }}
                .website-link {{
                    color: #0066cc;
                    text-decoration: none;
                }}
                .downtime {{
                    background-color: #fdf7e7;
                    padding: 15px;
                    border-radius: 5px;
                    margin: 15px 0;
                    border-left: 4px solid #ffc107;
                }}
                .footer {{
                    text-align: center;
                    margin-top: 20px;
                    padding-top: 20px;
                    border-top: 1px solid #eee;
                    color: #666;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>✅ {domain} Recovery Alert</h1>
                </div>
                <div class="content">
                    <h2>Website is Back Online</h2>
                    <div class="status-badge">Status: UP</div>
                    
                    <div class="details">
                        <p><strong>Company:</strong> {company_name}</p>
                        <p><strong>Website:</strong> <a href="{url}" class="website-link">{url}</a></p>
                        <p><strong>Recovery Time:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                    </div>
                    
                    <div class="downtime">
                        <h3>⏱️ Downtime Information</h3>
                        <p><strong>Total Downtime:</strong> {downtime_duration}</p>
                    </div>
                    
                    <p>The website has been successfully restored and is now responding normally.</p>
                </div>
                <div class="footer">
                    <p>This is an automated message from ECC Website Health Monitoring System</p>
                    <p>Generated on: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}</p>
                </div>
            </div>
        </body>
        </html>
        """
        return html

    def format_duration(self, seconds):
        """Convert seconds to human-readable duration"""
        if seconds < 60:
            return f"{int(seconds)} seconds"
        elif seconds < 3600:
            minutes = int(seconds / 60)
            return f"{minutes} minute{'s' if minutes != 1 else ''}"
        else:
            hours = int(seconds / 3600)
            minutes = int((seconds % 3600) / 60)
            if minutes == 0:
                return f"{hours} hour{'s' if hours != 1 else ''}"
            return f"{hours} hour{'s' if hours != 1 else ''} and {minutes} minute{'s' if minutes != 1 else ''}"

    def send_down_notification(self, company_name, url, status):
        """Send notification when website goes down"""
        subject = f"🔴 ALERT: {company_name} Website is Down"
        html_content = self.create_down_alert_html(company_name, url, status)
        
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = config.EMAIL_SENDER
        msg["To"] = self.email_receiver
        
        msg.attach(MIMEText(html_content, "html"))
        self._send_email_with_retry(msg)
        
        # Start tracking downtime
        self.downtime_tracker[url] = datetime.now()

    def send_up_notification(self, company_name, url):
        """Send notification when website comes back up"""
        if url in self.downtime_tracker:
            downtime_start = self.downtime_tracker[url]
            downtime_duration = datetime.now() - downtime_start
            duration_str = self.format_duration(downtime_duration.total_seconds())
            
            subject = f"🟢 RESOLVED: {company_name} Website is Back Online"
            html_content = self.create_up_alert_html(company_name, url, duration_str)
            
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = config.EMAIL_SENDER
            msg["To"] = self.email_receiver
            
            msg.attach(MIMEText(html_content, "html"))
            self._send_email_with_retry(msg)
            
            # Clean up tracker
            del self.downtime_tracker[url]
            
    def check_website(self, url):
        """Enhanced website check with status change notifications"""
        try:
            cache_key = f"status_{url}"
            current_time = time.time()

            # Check if site was previously down
            was_down = url in self.downtime_tracker

            # Get company name for the URL
            company_result = self.db_manager.execute_query(
                "SELECT company_name FROM websites WHERE url = %s",
                (url,)
            )
            company_name = company_result[0]['company_name'] if company_result else url

            # If site was down, force a fresh check by bypassing the cache
            if was_down:
                logging.info(f"Site was previously down, forcing fresh check for {url}")
                if cache_key in self.status_cache:
                    del self.status_cache[cache_key]
            else:
                # Check cache for up sites
                if cache_key in self.status_cache:
                    cached_status = self.status_cache[cache_key]
                    logging.info(f"Found cached status for {url}: {cached_status}")
                    return cached_status

            start_time = current_time
            logging.info(f"\nInitiating fresh check for {url}")

            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
                "Connection": "keep-alive",
            }

            # Create a session with optimized settings
            session = requests.Session()
            adapter = requests.adapters.HTTPAdapter(
                pool_connections=1,
                pool_maxsize=1,
                max_retries=1,
                pool_block=False
            )
            session.mount("http://", adapter)
            session.mount("https://", adapter)

            is_up = False
            response = None
            error_message = None
            status_code = None

            try:
                logging.info(f"Sending HTTP request to {url}")
                response = session.get(
                    url,
                    timeout=(3, 5),
                    headers=headers,
                    verify=True,
                    allow_redirects=True
                )
                
                logging.info(f"Response received: Status Code = {response.status_code}")
                
                if 200 <= response.status_code < 400:  # Changed to accept up to 399
                    is_up = True
                    # Site is up, check if it was previously down
                    if was_down:
                        self.send_up_notification(company_name, url)
                    # Remove from down_site_cache and downtime_tracker if present
                    self.down_site_cache.pop(url, None)
                else:
                    is_up = False
                    error_message = f"Non-200 status code: {response.status_code}"
                    self.down_site_cache[url] = True
                    if not was_down:
                        self.send_down_notification(company_name, url, {
                            "status": "Down",
                            "error_message": error_message
                        })
                
                status_code = response.status_code

            except requests.exceptions.RequestException as req_err:
                is_up = False
                error_message = f"Request Error: {str(req_err)}"
                logging.error(f"Request Error for {url}: {req_err}")
                self.down_site_cache[url] = True
                if not was_down:
                    self.send_down_notification(company_name, url, {
                        "status": "Down",
                        "error_message": error_message
                    })

            response_time = time.time() - start_time if is_up else None

            parsed_url = urlparse(url)
            ssl_valid, ssl_days_remaining = self._quick_ssl_check(parsed_url.netloc)
            domain_days = self._quick_domain_check(parsed_url.netloc)
            domain_days_remaining = int(domain_days) if domain_days is not None else None

            status = {
                "status": "Up" if is_up else "Down",
                "response_time": round(response_time, 2) if response_time else None,
                "status_code": status_code,
                "ssl_valid": ssl_valid,
                "ssl_days_remaining": ssl_days_remaining,
                "domain_days_remaining": domain_days_remaining,
                "error_message": error_message
            }

            logging.info(f"Check completed for {url} in {time.time() - start_time:.2f} seconds")
            logging.info(f"Status: {status['status']}")
            if error_message:
                logging.info(f"Error Message: {error_message}")

            # Cache the result only if the site is up
            if is_up:
                self.status_cache[cache_key] = status
            
            session.close()
            
             # Check if site was previously down (in tracker)
            was_down = url in self.downtime_tracker
            
            if status['status'] == 'Down' and not was_down:
                # Site just went down - only send the targeted down notification
                self.send_down_notification(company_name, url, status)
            elif status['status'] == 'Up' and was_down:
                # Site just came back up - only send the targeted up notification
                self.send_up_notification(company_name, url)
            
            return status

        except Exception as e:
            logging.error(f"Error in enhanced check_website for {url}: {e}")
            error_status = {
                "status": "Down",
                "response_time": None,
                "status_code": None,
                "ssl_valid": False,
                "ssl_days_remaining": 0,
                "domain_days_remaining": None,
                "error_message": f"Unexpected error: {str(e)}"
            }
            
            # Only send the targeted down notification
            if not was_down:
                self.send_down_notification(company_name, url, error_status)
                
            return error_status
    
    def _quick_ssl_check(self, hostname):
        """Faster SSL certificate check with shorter timeout"""
        try:
            context = ssl.create_default_context()
            with socket.create_connection((hostname, 443), timeout=3) as sock:
                with context.wrap_socket(sock, server_hostname=hostname) as ssock:
                    cert = ssock.getpeercert()
                    expiry_date = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
                    days_until_expiry = (expiry_date - datetime.now()).days
                    return True, days_until_expiry
        except Exception as e:
            logging.error(f"SSL certificate check failed for {hostname}: {e}")
            return False, 0

    def _quick_domain_check(self, domain):
        """Faster domain check with shorter timeout"""
        try:
            # First try a quick DNS resolution
            try:
                socket.gethostbyname(domain)
                # If DNS resolves, assume domain is active and use cached value if available
                cache_key = f"domain_{domain}"
                if cache_key in self.domain_cache:
                    return self.domain_cache[cache_key]
            except socket.error:
                return None

            # If no cached value, do a quick WHOIS check
            domain_info = whois.whois(domain)
            if domain_info and domain_info.expiration_date:
                if isinstance(domain_info.expiration_date, list):
                    expiration_date = max(domain_info.expiration_date)
                else:
                    expiration_date = domain_info.expiration_date

                if isinstance(expiration_date, datetime):
                    if expiration_date.tzinfo is None:
                        expiration_date = expiration_date.replace(tzinfo=timezone.utc)
                    current_time = datetime.now(timezone.utc)
                    days_remaining = (expiration_date - current_time).days
                    self.domain_cache[cache_key] = days_remaining
                    return days_remaining

            return None

        except Exception as e:
            logging.error(f"Quick domain check failed for {domain}: {e}")
            return None

    def get_websites(self):
        """Get all monitored websites with their company names"""
        try:
            results = self.db_manager.execute_query(
                "SELECT url, company_name FROM websites"
            )
            return results
        except Exception as e:
            logging.error(f"Error getting websites: {e}")
            return []

    def add_website(self, url, company_name):
        """Add website using the context manager pattern"""
        if not url.startswith(("http://", "https://")):
            return False

        try:
            with self.db_manager.get_db_cursor() as (connection, cursor):
                cursor.execute("START TRANSACTION")
                try:
                    cursor.execute(
                        "INSERT INTO websites (url, company_name) VALUES (%s, %s)",
                        (url, company_name),
                    )

                    # Get the last inserted ID
                    website_id = cursor.lastrowid

                    # Perform initial check
                    status = self.check_website(url)

                    # Insert initial status
                    cursor.execute(
                        """
                        INSERT INTO website_status 
                        (website_id, timestamp, status, response_time, status_code, 
                        ssl_valid, ssl_days_remaining, domain_days_remaining, is_latest)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                    """,
                        (
                            website_id,
                            datetime.now(),
                            status["status"],
                            status["response_time"],
                            status["status_code"],
                            status["ssl_valid"],
                            status["ssl_days_remaining"],
                            status["domain_days_remaining"],
                        ),
                    )

                    connection.commit()
                    logging.info(
                        f"New website added for monitoring: {url} (Company: {company_name})"
                    )
                    return True

                except mysql.connector.IntegrityError:
                    connection.rollback()
                    logging.warning(f"Website already exists: {url}")
                    return False
                except Exception as e:
                    connection.rollback()
                    raise Exception(f"Transaction failed: {str(e)}")

        except Exception as e:
            logging.error(f"Error adding website: {e}")
            return False

    def check_ssl_certificate(self, hostname):
        """Check SSL certificate with caching"""
        cache_key = f"ssl_{hostname}"
        if cache_key in self.ssl_cache:
            return self.ssl_cache[cache_key]

        try:
            with socket.create_connection((hostname, 443), timeout=5) as sock:
                with self.ssl_context.wrap_socket(
                    sock, server_hostname=hostname
                ) as secure_sock:
                    cert = secure_sock.getpeercert()
                    expiry_date = datetime.strptime(
                        cert["notAfter"], "%b %d %H:%M:%S %Y %Z"
                    )
                    days_until_expiry = (expiry_date - datetime.now()).days
                    result = (True, days_until_expiry)
                    self.ssl_cache[cache_key] = result
                    return result
        except Exception as e:
            logging.error(f"SSL certificate check failed for {hostname}: {e}")
            return (False, 0)

    def check_dns_records(self, domain):
        """Check DNS records existence using standard dns.resolver"""
        try:
            for record_type in ["A", "AAAA", "NS"]:
                try:
                    answers = self.dns_resolver.resolve(domain, record_type)
                    if answers:
                        return True
                except (
                    dns.resolver.NoAnswer,
                    dns.resolver.NXDOMAIN,
                    dns.resolver.NoNameservers,
                ):
                    continue
                except Exception as e:
                    logging.error(
                        f"Error checking {record_type} records for {domain}: {str(e)}"
                    )
            return False
        except Exception as e:
            logging.error(f"DNS check failed for {domain}: {str(e)}")
            return False

    def check_domain_expiration(self, domain):
        """Enhanced domain expiration check with better .ai domain handling"""
        try:
            cache_key = f"domain_{domain}"
            if cache_key in self.domain_cache:
                return self.domain_cache[cache_key]

            if domain.endswith(".ai"):
                # For .ai domains, try direct whois query first
                try:
                    # Try direct whois.ai query using subprocess
                    whois_cmd = ["whois", "-h", "whois.nic.ai", domain]
                    whois_output = subprocess.run(
                        whois_cmd, capture_output=True, text=True, timeout=10
                    )

                    # Look for expiration date in the AI registry output
                    expiry_matches = [
                        re.search(r"Registry Expiry Date: (.+)", whois_output.stdout),
                        re.search(r"Expiry Date: (.+)", whois_output.stdout),
                        re.search(r"Expiration Date: (.+)", whois_output.stdout),
                    ]

                    for match in expiry_matches:
                        if match:
                            expiry_str = match.group(1).strip()
                            try:
                                expiry_date = datetime.strptime(
                                    expiry_str, "%Y-%m-%dT%H:%M:%SZ"
                                )
                                days_remaining = (expiry_date - datetime.now()).days
                                self.domain_cache[cache_key] = days_remaining
                                logging.info(
                                    f"Found .ai domain expiration for {domain}: {days_remaining} days remaining"
                                )
                                return days_remaining
                            except ValueError:
                                logging.warning(
                                    f"Failed to parse expiry date for .ai domain: {expiry_str}"
                                )

                    logging.warning(
                        f"No expiration date found in .ai WHOIS response for {domain}"
                    )

                    # If WHOIS fails, try backup method using DNS and SSL
                    if self.check_dns_records(domain):
                        # Domain exists, get SSL info as backup
                        ssl_valid, ssl_days = self.check_ssl_certificate(domain)
                        if ssl_valid and ssl_days > 0:
                            # Use SSL expiry as a reference but add buffer
                            estimated_days = ssl_days + 30  # Add 30-day buffer
                            self.domain_cache[cache_key] = estimated_days
                            logging.info(
                                f"Using SSL-based estimation for .ai domain {domain}: {estimated_days} days"
                            )
                            return estimated_days

                except subprocess.TimeoutExpired:
                    logging.error(f"Timeout querying whois.ai for {domain}")
                except Exception as e:
                    logging.error(f"Error checking .ai domain {domain}: {e}")

                # If all .ai specific methods fail, return None instead of 0
                logging.warning(
                    f"Could not determine expiration for .ai domain {domain}"
                )
                return None

            # Standard domain check for non-.ai domains
            try:
                domain_info = whois.whois(domain)
                if domain_info and domain_info.expiration_date:
                    if isinstance(domain_info.expiration_date, list):
                        expiration_date = max(domain_info.expiration_date)
                    else:
                        expiration_date = domain_info.expiration_date

                    if isinstance(expiration_date, datetime):
                        # Ensure we're comparing timezone-aware datetimes
                        if expiration_date.tzinfo is None:
                            expiration_date = expiration_date.replace(
                                tzinfo=timezone.utc
                            )
                        current_time = datetime.now(timezone.utc)
                        days_remaining = (expiration_date - current_time).days
                        self.domain_cache[cache_key] = days_remaining
                        logging.info(
                            f"Found domain expiration for {domain}: {days_remaining} days remaining"
                        )
                        return days_remaining

            except Exception as e:
                logging.error(f"Error in standard WHOIS check for {domain}: {e}")

            return None

        except Exception as e:
            logging.error(f"Domain expiration check failed for {domain}: {e}")
            return None

    def should_send_alert(self, status):
        """This method can be removed as we handle alerts differently now"""
        pass  # This method is no longer needed

    def monitor_websites(self, send_alerts=True):
        """Monitor websites with control over alert sending"""
        logging.info("Starting website monitoring cycle")
        websites = self.get_websites()
        
        for website_data in websites:
            url = website_data['url']
            company_name = website_data['company_name']
            status = self.check_website(url)
            self.update_website_status(url, status)
            
            # Remove the automatic all-sites email when one site goes down
            # Individual up/down notifications are handled in check_website
        logging.info(f"Finished website monitoring cycle. Monitored {len(websites)} websites.")

    def process_single_website(self, website_data):
        """Process a single website"""
        url = website_data["url"]
        company_name = website_data["company_name"]
        status = self.check_website(url)
        self.update_website_status(url, status)
        # Individual notifications are handled in check_website



    def create_alert_message(self, company_name, url, status):
        """This old method can be removed as we now use create_down_alert_html and create_up_alert_html"""
        pass  # This method is no longer needed


    def update_website_status(self, url, status):
        """Update website status with improved logging and error handling"""
        try:
            with self.db_manager.get_db_cursor() as (connection, cursor):
                # Debug log the incoming status
                logging.info(
                    f"Attempting to update status for {url} with data: {status}"
                )

                # Get website ID
                cursor.execute("SELECT id FROM websites WHERE url = %s", (url,))
                result = cursor.fetchone()
                if not result:
                    logging.error(f"Website not found in database: {url}")
                    return

                website_id = result["id"]
                current_time = datetime.now()

                # Start transaction
                cursor.execute("START TRANSACTION")
                try:
                    # Delete existing 'latest' entry
                    cursor.execute(
                        "DELETE FROM website_status WHERE website_id = %s AND is_latest = TRUE",
                        (website_id,),
                    )

                    # Insert new status with explicit values
                    query = """
                        INSERT INTO website_status 
                        (website_id, timestamp, status, response_time, status_code, 
                        ssl_valid, ssl_days_remaining, domain_days_remaining, is_latest)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                    """

                    # Prepare values with explicit type handling
                    values = (
                        website_id,
                        current_time,
                        str(status["status"]),  # Ensure string
                        (
                            float(status["response_time"])
                            if status["response_time"] is not None
                            else None
                        ),
                        (
                            int(status["status_code"])
                            if status["status_code"] is not None
                            else None
                        ),
                        bool(status["ssl_valid"]),  # Ensure boolean
                        (
                            int(status["ssl_days_remaining"])
                            if status["ssl_days_remaining"] is not None
                            else None
                        ),
                        (
                            int(status["domain_days_remaining"])
                            if status["domain_days_remaining"] is not None
                            else None
                        ),
                    )

                    # Debug log the query and values
                    logging.debug(f"Executing query: {query}")
                    logging.debug(f"With values: {values}")

                    cursor.execute(query, values)
                    connection.commit()

                    # Verify the insertion
                    cursor.execute(
                        """
                        SELECT domain_days_remaining 
                        FROM website_status 
                        WHERE website_id = %s AND is_latest = TRUE
                    """,
                        (website_id,),
                    )
                    verification = cursor.fetchone()
                    logging.info(
                        f"Verification of inserted domain days for {url}: {verification}"
                    )

                    logging.info(f"Status updated successfully for {url}")

                except Exception as e:
                    connection.rollback()
                    logging.error(
                        f"Transaction failed while updating status for {url}: {str(e)}"
                    )
                    raise

        except Exception as e:
            logging.error(f"Error updating status for {url}: {e}")
            # Log the full status object for debugging
            logging.error(f"Failed status object: {status}")

    def manual_refresh(self):
        """Manual refresh that only updates status without sending email"""
        logging.info("Starting manual refresh of website monitoring")
        try:
            # Pass send_alerts=False to prevent automatic email sending
            self.monitor_websites(send_alerts=False)
            return True, "Monitoring data refreshed successfully"
        except Exception as e:
            logging.error(f"Error during manual refresh: {e}")
            return False, f"Failed to refresh monitoring data: {str(e)}"

    def start_monitoring(self):
        """Start the monitoring thread with frequent checks and immediate notifications"""

        def run_monitoring():
            last_scheduled_check_time = None
            last_status = {}  # Store previous status for comparison
            cycle_count = 0  # Counter for monitoring cycles

            while not self.shutdown_flag.is_set():
                try:
                    cycle_start_time = time.time()
                    current_time = datetime.now()
                    cycle_count += 1

                    logging.info(f"\n{'='*50}")
                    logging.info(f"Starting monitoring cycle #{cycle_count} at {current_time.strftime('%Y-%m-%d %H:%M:%S')}")
                    
                    # Get all websites
                    websites = self.get_websites()
                    logging.info(f"Found {len(websites)} websites to check")
                    
                    # Check each website
                    for website_data in websites:
                        url = website_data['url']
                        company_name = website_data['company_name']
                        
                        check_start_time = time.time()
                        logging.info(f"\nChecking website: {url} ({company_name})")
                        
                        # Check website status
                        current_status = self.check_website(url)
                        check_duration = time.time() - check_start_time
                        
                        logging.info(f"Status: {current_status['status']} (Check took: {check_duration:.2f} seconds)")
                        
                        # Update database
                        self.update_website_status(url, current_status)
                        
                        # Compare with previous status for immediate notification
                        if url in last_status:
                            prev_status = last_status[url]
                            if (prev_status['status'] == 'Up' and current_status['status'] == 'Down'):
                                logging.warning(f"Website {url} went DOWN! Sending immediate notification...")
                                alert_message = self.create_alert_message(company_name, url, current_status)
                                self.send_email_alert(
                                    f"URGENT: Website Down - {company_name} - {url}", 
                                    alert_message
                                )
                        
                        # Update last known status
                        last_status[url] = current_status

                    # Check for scheduled tasks (weekly reports, etc.)
                    schedule_results = self.db_manager.execute_query(
                        """
                        SELECT day_of_week, hour, minute 
                        FROM monitoring_schedule 
                        WHERE is_active = TRUE 
                        LIMIT 1
                        """
                    )

                    if schedule_results:
                        schedule = schedule_results[0]
                        is_check_time = (
                            current_time.weekday() == schedule["day_of_week"]
                            and current_time.hour == schedule["hour"]
                            and current_time.minute == schedule["minute"]
                        )

                        if is_check_time and (
                            not last_scheduled_check_time
                            or (current_time - last_scheduled_check_time).total_seconds() > 3600
                        ):
                            if self.should_send_weekly_email():
                                logging.info("Sending weekly report...")
                                self.send_weekly_report()
                            last_scheduled_check_time = current_time

                    cycle_duration = time.time() - cycle_start_time
                    logging.info(f"\nMonitoring cycle #{cycle_count} completed in {cycle_duration:.2f} seconds")
                    logging.info(f"Next check will start in 60 seconds")
                    logging.info(f"{'='*50}\n")

                    # Calculate sleep time (accounting for cycle duration)
                    sleep_time = max(60 - cycle_duration, 0)  # Ensure we don't get negative sleep time
                    time.sleep(sleep_time)

                except Exception as e:
                    logging.error(f"Error in monitoring cycle: {e}")
                    time.sleep(60)  # Wait longer if there's an error

        if self.monitoring_thread is None or not self.monitoring_thread.is_alive():
            # Configure logging to show timestamps
            logging.basicConfig(
                level=logging.INFO,
                format='%(asctime)s - %(levelname)s - %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S'
            )
            
            self.monitoring_thread = threading.Thread(
                target=run_monitoring, daemon=True
            )
            self.monitoring_thread.start()
            logging.info("Monitoring thread started with 1-minute check interval")
        else:
            logging.warning("Monitoring thread is already running")

    def stop_monitoring(self):
        """Stop the monitoring thread with logging"""
        logging.info("Stopping monitoring thread...")
        self.shutdown_flag.set()
        if self.monitoring_thread and self.monitoring_thread.is_alive():
            self.monitoring_thread.join(timeout=5)
            logging.info("Monitoring thread stopped successfully")

        # Cleanup resources
        if self._session:
            self._session.close()
        self.thread_pool.shutdown()
        logging.info("All monitoring resources cleaned up")

    def _create_email_html(self, websites_status):
        """Create HTML content for email reports with all status fields"""
        html = """
        <html>
        <head>
            <style>
                table {
                    border-collapse: collapse;
                    width: 100%;
                    max-width: 1200px;
                    margin: 20px auto;
                    font-family: Arial, sans-serif;
                }
                th, td {
                    border: 1px solid #ddd;
                    padding: 12px 8px;
                    text-align: left;
                }
                th {
                    background-color: #4a90e2;
                    color: white;
                    font-weight: bold;
                }
                tr:nth-child(even) {
                    background-color: #f9f9f9;
                }
                tr:hover {
                    background-color: #f5f5f5;
                }
                .status-up {
                    color: #2ecc71;
                    font-weight: bold;
                }
                .status-down {
                    color: #e74c3c;
                    font-weight: bold;
                }
                .warning {
                    color: #f39c12;
                    font-weight: bold;
                }
                .ssl-invalid {
                    background-color: #ffebee;
                }
                .domain-expiring {
                    background-color: #fff3e0;
                }
                h2 {
                    color: #2c3e50;
                    text-align: center;
                    margin: 20px 0;
                    font-family: Arial, sans-serif;
                }
                .note {
                    font-style: italic;
                    color: #666;
                    margin: 10px 0;
                }
            </style>
        </head>
        <body>
            <h2>ECC Website Monitoring Status Report</h2>
            <table>
                <tr>
                    <th>Timestamp</th>
                    <th>Company Name</th>
                    <th>Website URL</th>
                    <th>Status</th>
                    <th>Response Time</th>
                    <th>Status Code</th>
                    <th>SSL Valid</th>
                    <th>SSL Days</th>
                    <th>Domain Days</th>
                </tr>
        """

        for status in websites_status:
            # Format timestamp
            timestamp = (
                status["timestamp"].strftime("%Y-%m-%d %H:%M:%S")
                if status["timestamp"]
                else "-"
            )

            # Format response time
            response_time = (
                f"{status['response_time']} s" if status["response_time"] else "-"
            )

            # Determine row classes based on status
            row_classes = []
            if not status["ssl_valid"]:
                row_classes.append("ssl-invalid")
            if status["domain_days_remaining"] and status["domain_days_remaining"] < 30:
                row_classes.append("domain-expiring")

            row_class = " ".join(row_classes) if row_classes else ""

            # Add domain expiry note for .ai domains
            domain_days = status["domain_days_remaining"]
            domain_note = ""
            if status["url"].endswith(".ai"):
                domain_note = " (Estimated based on SSL certificate)"

            html += f"""
                <tr class="{row_class}">
                    <td>{timestamp}</td>
                    <td>{status['company_name']}</td>
                    <td><a href="{status['url']}" target="_blank">{status['url']}</a></td>
                    <td class="{'status-up' if status['status'] == 'Up' else 'status-down'}">{status['status']}</td>
                    <td>{response_time}</td>
                    <td>{status['status_code'] if status['status_code'] else '-'}</td>
                    <td class="{'status-up' if status['ssl_valid'] else 'status-down'}">{'Yes' if status['ssl_valid'] else 'No'}</td>
                    <td class="{'warning' if status['ssl_days_remaining'] and status['ssl_days_remaining'] < 30 else ''}">{status['ssl_days_remaining'] if status['ssl_days_remaining'] is not None else '-'}</td>
                    <td class="{'warning' if domain_days and domain_days < 30 else ''}">{domain_days if domain_days is not None else '-'}{domain_note}</td>
                </tr>
            """

        html += """
            </table>
            <div class="note">
                <p>* For .ai domains, domain expiry is estimated based on SSL certificate information.</p>
                <p>* Warning indicators: SSL < 30 days (Orange), Domain < 30 days (Orange), SSL Invalid (Red background)</p>
            </div>
            <div style="text-align: center; margin-top: 20px; color: #666; font-size: 12px;">
                Generated on: %s
            </div>
        </body>
        </html>
        """ % datetime.now(
            timezone.utc
        ).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )

        return html

    def send_email_alert(self, subject, body):
        """Send email alert with monitoring status - Keep this for manual email sending"""
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = config.EMAIL_SENDER
        msg["To"] = self.email_receiver

        # Get the latest status for all websites
        websites_status = self.get_website_status()

        # Create and attach text and HTML versions
        text_part = MIMEText(body, "plain")
        html_part = MIMEText(self._create_email_html(websites_status), "html")

        msg.attach(text_part)
        msg.attach(html_part)

        context = ssl.create_default_context()

        try:
            if config.SMTP_PORT == 465:  # SSL
                with smtplib.SMTP_SSL(
                    config.SMTP_SERVER, config.SMTP_PORT, context=context
                ) as server:
                    server.login(config.EMAIL_SENDER, config.EMAIL_PASSWORD)
                    server.send_message(msg)
            else:  # STARTTLS
                with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT) as server:
                    server.ehlo()
                    server.starttls(context=context)
                    server.ehlo()
                    server.login(config.EMAIL_SENDER, config.EMAIL_PASSWORD)
                    server.send_message(msg)

            logging.info(f"Alert email sent to {self.email_receiver}: {subject}")
        except Exception as e:
            logging.error(f"Error sending email: {e}")
            raise

    def _send_email_with_retry(self, msg, max_retries=3):
        """Send email with retry mechanism"""
        context = ssl.create_default_context()
        attempt = 0

        while attempt < max_retries:
            try:
                if config.SMTP_PORT == 465:  # SSL
                    with smtplib.SMTP_SSL(
                        config.SMTP_SERVER, config.SMTP_PORT, context=context
                    ) as server:
                        server.login(config.EMAIL_SENDER, config.EMAIL_PASSWORD)
                        server.send_message(msg)
                else:  # STARTTLS
                    with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT) as server:
                        server.ehlo()
                        server.starttls(context=context)
                        server.ehlo()
                        server.login(config.EMAIL_SENDER, config.EMAIL_PASSWORD)
                        server.send_message(msg)

                logging.info(
                    f"Alert email sent to {self.email_receiver}: {msg['Subject']}"
                )
                return
            except Exception as e:
                attempt += 1
                if attempt == max_retries:
                    logging.error(
                        f"Error sending email after {max_retries} attempts: {e}"
                    )
                    raise
                time.sleep(2**attempt)  # Exponential backoff

    def get_website_status(self):
        """Get status of all websites with optimized query"""
        try:
            results = self.db_manager.execute_query(
                """
                SELECT 
                    w.url, 
                    w.company_name,
                    ws.timestamp,
                    ws.status,
                    ws.response_time,
                    ws.status_code,
                    ws.ssl_valid,
                    ws.ssl_days_remaining,
                    ws.domain_days_remaining
                FROM website_status ws
                JOIN websites w ON ws.website_id = w.id
                WHERE ws.is_latest = TRUE
                ORDER BY ws.timestamp DESC
            """
            )
            return results
        except Exception as e:
            logging.error(f"Error getting website status: {e}")
            return []

    def update_email_receiver(self, new_email):
        """Update email receiver with optimized database operations"""
        try:
            with self.db_manager.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("START TRANSACTION")
                try:
                    # Deactivate all existing emails
                    cursor.execute("UPDATE email_settings SET is_active = FALSE")

                    # Insert or update new email as active
                    cursor.execute(
                        """
                        INSERT INTO email_settings (email, is_active) 
                        VALUES (%s, TRUE)
                        ON DUPLICATE KEY UPDATE is_active = TRUE
                    """,
                        (new_email,),
                    )

                    cursor.execute("COMMIT")
                    self.email_receiver = new_email
                    logging.info(f"Email receiver updated to: {new_email}")
                    return True
                except Exception:
                    cursor.execute("ROLLBACK")
                    raise
        except Exception as e:
            logging.error(f"Error updating email receiver: {e}")
            return False

    def send_weekly_report(self):
        """Send weekly status report with optimized data gathering"""
        try:
            # Get all website statuses efficiently
            websites_status = self.get_website_status()

            subject = (
                f"Weekly Website Status Report - {datetime.now().strftime('%Y-%m-%d')}"
            )

            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = config.EMAIL_SENDER
            msg["To"] = self.email_receiver

            # Create text and HTML versions in parallel
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                text_future = executor.submit(self._create_text_report, websites_status)
                html_future = executor.submit(self._create_email_html, websites_status)

                text_part = MIMEText(text_future.result(), "plain")
                html_part = MIMEText(html_future.result(), "html")

            msg.attach(text_part)
            msg.attach(html_part)

            self._send_email_with_retry(msg)
            logging.info("Weekly report sent successfully")
        except Exception as e:
            logging.error(f"Error sending weekly report: {e}")

    def _create_text_report(self, websites_status):
        """Create text version of the report"""
        text_body = "Weekly automated website status report\n\n"
        for status in websites_status:
            text_body += f"\nCompany: {status['company_name']}\n"
            text_body += f"Website: {status['url']}\n"
            text_body += f"Status: {status['status']}\n"
            if status["response_time"]:
                text_body += f"Response Time: {status['response_time']} seconds\n"
            text_body += f"SSL Valid: {'Yes' if status['ssl_valid'] else 'No'}\n"
            if status["ssl_days_remaining"] is not None:
                text_body += f"SSL Days Remaining: {status['ssl_days_remaining']}\n"
            if status["domain_days_remaining"] is not None:
                text_body += (
                    f"Domain Days Remaining: {status['domain_days_remaining']}\n"
                )
            text_body += "-" * 50 + "\n"
        return text_body

    def should_send_weekly_email(self):
        """Check if it's time to send the weekly email"""
        now = datetime.now()
        return now.weekday() == 0 and now.hour == 9 and now.minute == 45

    def remove_website(self, url):
        """Remove website using the context manager pattern"""
        try:
            with self.db_manager.get_db_cursor() as (connection, cursor):
                cursor.execute("START TRANSACTION")
                try:
                    # Delete all status entries for this website
                    cursor.execute(
                        """
                        DELETE ws FROM website_status ws 
                        JOIN websites w ON ws.website_id = w.id 
                        WHERE w.url = %s
                    """,
                        (url,),
                    )

                    # Delete the website itself
                    cursor.execute("DELETE FROM websites WHERE url = %s", (url,))

                    affected_rows = cursor.rowcount
                    connection.commit()

                    if affected_rows > 0:
                        logging.info(f"Website removed from monitoring: {url}")
                        # Clear caches
                        cache_key = f"status_{url}"
                        self.status_cache.pop(cache_key, None)
                        return True
                    else:
                        logging.warning(f"Website not found for removal: {url}")
                        return False

                except Exception as e:
                    connection.rollback()
                    raise Exception(f"Transaction failed: {str(e)}")

        except Exception as e:
            logging.error(f"Error removing website {url}: {e}")
            return False

    def __del__(self):
        """Cleanup resources on deletion"""
        self.stop_monitoring()

