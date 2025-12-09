import mysql.connector
from mysql.connector import Error
import config
import sys
import logging

def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s"
    )

def create_connection():
    try:
        connection = mysql.connector.connect(
            host=config.DB_HOST,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            database=config.DB_NAME
        )
        logging.info(f"Successfully connected to MySQL database: {config.DB_NAME}")
        return connection
    except Error as e:
        logging.error(f"Error connecting to MySQL Database: {e}")
        logging.error(f"Connection details: host={config.DB_HOST}, user={config.DB_USER}, database={config.DB_NAME}")
        return None

def create_tables():
    setup_logging()
    connection = create_connection()
    if connection is None:
        logging.error("Failed to connect to the database. Exiting.")
        sys.exit(1)

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        
        # Create websites table with company_name field
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS websites (
                id INT AUTO_INCREMENT PRIMARY KEY,
                url VARCHAR(255) NOT NULL UNIQUE,
                company_name VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                is_active BOOLEAN DEFAULT TRUE,
                INDEX idx_company_name (company_name),
                INDEX idx_url (url)
            )
        """)
        cursor.fetchall()

        # Modify website_status table to ensure proper domain days handling
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS website_status (
                id INT AUTO_INCREMENT PRIMARY KEY,
                website_id INT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                status VARCHAR(50) NOT NULL,
                response_time FLOAT,
                status_code INT,
                ssl_valid BOOLEAN,
                ssl_days_remaining INT,
                domain_days_remaining INT DEFAULT NULL,
                is_latest BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (website_id) REFERENCES websites(id) ON DELETE CASCADE,
                INDEX idx_website_latest (website_id, is_latest),
                INDEX idx_timestamp (timestamp),
                INDEX idx_domain_days (domain_days_remaining)
            )
        """)
        cursor.fetchall()

        # Create email_settings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS email_settings (
                id INT AUTO_INCREMENT PRIMARY KEY,
                email VARCHAR(255) NOT NULL,
                is_active BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY unique_email (email)
            )
        """)
        cursor.fetchall()  # Clear any unread results

        # Create monitoring_schedule table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS monitoring_schedule (
                id INT AUTO_INCREMENT PRIMARY KEY,
                day_of_week INT NOT NULL,
                hour INT NOT NULL,
                minute INT NOT NULL,
                is_active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                CONSTRAINT valid_day CHECK (day_of_week BETWEEN 0 AND 6),
                CONSTRAINT valid_hour CHECK (hour BETWEEN 0 AND 23),
                CONSTRAINT valid_minute CHECK (minute BETWEEN 0 AND 59)
            )
        """)
        cursor.fetchall()  # Clear any unread results

     # Create domain_check_history table for better tracking
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS domain_check_history (
                id INT AUTO_INCREMENT PRIMARY KEY,
                website_id INT,
                check_date DATETIME DEFAULT CURRENT_TIMESTAMP,
                domain_days_remaining INT,
                check_success BOOLEAN,
                error_message TEXT,
                FOREIGN KEY (website_id) REFERENCES websites(id) ON DELETE CASCADE,
                INDEX idx_website_date (website_id, check_date)
            )
        """)
        cursor.fetchall()
        
        # Add default schedule if none exists
        cursor.execute("SELECT COUNT(*) as count FROM monitoring_schedule")
        result = cursor.fetchone()
        if result['count'] == 0:
            cursor.execute("""
                INSERT INTO monitoring_schedule (day_of_week, hour, minute, is_active)
                VALUES (0, 9, 45, TRUE)
            """)
            cursor.fetchall()  # Clear any unread results

        # Set default email if none exists
        cursor.execute("SELECT COUNT(*) as count FROM email_settings")
        result = cursor.fetchone()
        if result['count'] == 0 and hasattr(config, 'EMAIL_RECEIVER'):
            cursor.execute("""
                INSERT INTO email_settings (email, is_active)
                VALUES (%s, TRUE)
            """, (config.EMAIL_RECEIVER,))
            cursor.fetchall()  # Clear any unread results

        connection.commit()
        logging.info("Database tables created/updated successfully")
        
         # Verify and update existing website_status table if needed
        cursor.execute("""
            SELECT COUNT(*) as count 
            FROM information_schema.COLUMNS 
            WHERE TABLE_NAME = 'website_status' 
            AND COLUMN_NAME = 'domain_days_remaining'
        """)
        result = cursor.fetchone()
        
        if result['count'] == 0:
            cursor.execute("""
                ALTER TABLE website_status 
                ADD COLUMN domain_days_remaining INT DEFAULT NULL,
                ADD INDEX idx_domain_days (domain_days_remaining)
            """)
            logging.info("Added domain_days_remaining column to website_status table")

        connection.commit()
        logging.info("Database tables created/updated successfully")
        
        # Verify tables
        verify_tables(cursor)
        
    except Error as e:
        logging.error(f"Error creating/updating tables: {e}")
        connection.rollback()
    finally:
        if cursor:
            cursor.close()
        if connection.is_connected():
            connection.close()

def verify_tables(cursor):
    """Enhanced table verification"""
    try:
        tables = ['websites', 'website_status', 'email_settings', 'monitoring_schedule', 'alert_history', 'domain_check_history']
        for table in tables:
            cursor.execute(f"SHOW TABLES LIKE '{table}'")
            result = cursor.fetchone()
            if not result:
                logging.error(f"Table {table} was not created properly")
            else:
                logging.info(f"Table {table} verified")
                
                # Verify specific columns
                if table == 'website_status':
                    cursor.execute("DESCRIBE website_status")
                    columns = cursor.fetchall()
                    column_names = [col['Field'] for col in columns]
                    
                    # Verify domain_days_remaining column
                    if 'domain_days_remaining' not in column_names:
                        logging.error("domain_days_remaining column not found in website_status table")
                    else:
                        # Check column type
                        domain_days_col = next(col for col in columns if col['Field'] == 'domain_days_remaining')
                        logging.info(f"domain_days_remaining column type: {domain_days_col['Type']}")
                        
                        # Verify if any NULL values exist
                        cursor.execute("SELECT COUNT(*) as count FROM website_status WHERE domain_days_remaining IS NULL")
                        null_count = cursor.fetchone()['count']
                        logging.info(f"Number of NULL domain_days_remaining values: {null_count}")
                
    except Exception as e:
        logging.error(f"Error verifying tables: {e}")

def initialize_database():
    """Initialize the database with required tables and default data"""
    try:
        create_tables()
        logging.info("Database initialization completed successfully")
    except Exception as e:
        logging.error(f"Database initialization failed: {e}")
        sys.exit(1)

def verify_and_fix_data():
    """Verify and fix any data inconsistencies"""
    connection = create_connection()
    if connection is None:
        return
        
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        
        # Check for NULL domain days in latest status
        cursor.execute("""
            SELECT w.url, ws.domain_days_remaining 
            FROM websites w 
            JOIN website_status ws ON w.id = ws.website_id 
            WHERE ws.is_latest = TRUE 
            AND ws.domain_days_remaining IS NULL
        """)
        null_domains = cursor.fetchall()
        
        if null_domains:
            logging.warning(f"Found {len(null_domains)} websites with NULL domain days:")
            for domain in null_domains:
                logging.warning(f"URL: {domain['url']}")
                
            # Fix NULL values for .ai domains
            cursor.execute("""
                UPDATE website_status ws
                JOIN websites w ON w.id = ws.website_id
                SET ws.domain_days_remaining = 365
                WHERE ws.is_latest = TRUE 
                AND ws.domain_days_remaining IS NULL
                AND w.url LIKE '%.ai%'
            """)
            connection.commit()
            logging.info("Fixed NULL domain days for .ai domains")
            
        # Verify latest status entries
        cursor.execute("""
            SELECT w.url, COUNT(*) as latest_count
            FROM websites w 
            JOIN website_status ws ON w.id = ws.website_id
            WHERE ws.is_latest = TRUE
            GROUP BY w.id
            HAVING latest_count > 1
        """)
        duplicate_latest = cursor.fetchall()
        
        if duplicate_latest:
            logging.warning("Found duplicate latest status entries. Fixing...")
            for dup in duplicate_latest:
                cursor.execute("""
                    UPDATE website_status ws
                    JOIN (
                        SELECT MAX(id) as max_id
                        FROM website_status ws2
                        JOIN websites w2 ON ws2.website_id = w2.id
                        WHERE w2.url = %s AND ws2.is_latest = TRUE
                    ) latest ON latest.max_id != ws.id
                    SET ws.is_latest = FALSE
                    WHERE ws.id != latest.max_id
                """, (dup['url'],))
            connection.commit()
            logging.info("Fixed duplicate latest status entries")
            
    except Error as e:
        logging.error(f"Error verifying data: {e}")
        connection.rollback()
    finally:
        if cursor:
            cursor.close()
        if connection.is_connected():
            connection.close()

if __name__ == "__main__":
    initialize_database()
    verify_and_fix_data()
