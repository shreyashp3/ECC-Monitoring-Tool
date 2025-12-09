# db_connection.py

from contextlib import contextmanager
import mysql.connector
from mysql.connector import pooling
import logging
import config

class DatabaseConnectionManager:
    def __init__(self, pool_name="mypool", pool_size=5):
        self.pool_name = pool_name
        self.pool_size = pool_size
        self.pool = None
        self.initialize_pool()

    def initialize_pool(self):
        try:
            dbconfig = {
                'host': config.DB_HOST,
                'user': config.DB_USER,
                'password': config.DB_PASSWORD,
                'database': config.DB_NAME,
                'raise_on_warnings': True
            }
            
            self.pool = mysql.connector.pooling.MySQLConnectionPool(
                pool_name=self.pool_name,
                pool_size=self.pool_size,
                **dbconfig
            )
            logging.info("Connection pool initialized successfully")
        except Exception as e:
            logging.error(f"Error initializing connection pool: {e}")
            raise

    @contextmanager
    def get_db_cursor(self):
        """Context manager that provides both connection and cursor"""
        connection = None
        cursor = None
        try:
            connection = self.pool.get_connection()
            cursor = connection.cursor(dictionary=True)
            yield connection, cursor
        except Exception as e:
            logging.error(f"Database error: {e}")
            raise
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()

    def execute_query(self, query, params=None, commit=False):
        """Execute a query and optionally commit changes"""
        with self.get_db_cursor() as (connection, cursor):
            cursor.execute(query, params or ())
            if commit:
                connection.commit()
                return cursor.rowcount
            return cursor.fetchall()