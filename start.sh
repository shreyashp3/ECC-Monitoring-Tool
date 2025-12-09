#!/bin/bash
set -e  # Exit immediately if a command exits with a non-zero status.

# Create virtual environment if it doesn't exist
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Then install psutil
pip install psutil

# Install or update requirements
echo "Installing/updating requirements..."
pip install -r requirements.txt

# Run database setup script
echo "Setting up database..."
python db_setup.py

# Run the application
echo "Starting the application..."
python main.py

# Deactivate virtual environment
deactivate

echo "Script finished."
