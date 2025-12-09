#!/usr/bin/python3

import subprocess

import os

import time

import signal

import psutil

import argparse

from datetime import datetime



class ServiceManager:

    def __init__(self):

        self.pid_file = "monitor.pid"

        self.main_script = "main.py"

        self.venv_path = os.path.join(os.getcwd(), "venv")

        self.python_venv = os.path.join(self.venv_path, "bin", "python")

        self.log_file = "monitor.log"

        self.error_log = "monitor_error.log"



    def is_running(self):

        if os.path.exists(self.pid_file):

            with open(self.pid_file, 'r') as f:

                try:

                    pid = int(f.read().strip())

                    return psutil.pid_exists(pid)

                except (ValueError, psutil.NoSuchProcess):

                    return False

        return False



    def start(self):

        if self.is_running():

            print("Service is already running!")

            return



        print("\n=== Starting Website Monitoring Service ===")

        

        try:

            # Open log files for output

            log_file = open(self.log_file, 'w')

            error_file = open(self.error_log, 'w')

            

            # Use the virtual environment's Python directly

            process = subprocess.Popen(

                [self.python_venv, self.main_script],

                stdout=log_file,

                stderr=error_file,

                preexec_fn=os.setsid,

                cwd=os.getcwd(),

                env={

                    **os.environ,

                    'VIRTUAL_ENV': self.venv_path,

                    'PATH': f"{os.path.join(self.venv_path, 'bin')}:{os.environ.get('PATH', '')}"

                }

            )



            # Write PID to file

            with open(self.pid_file, 'w') as f:

                f.write(str(process.pid))



            time.sleep(3)  # Give it more time to start

            

            if process.poll() is None:  # Process is running

                print("\n✅ Service started successfully!")

                print(f"PID: {process.pid}")

                print(f"Log file: {self.log_file}")

                print(f"Error log: {self.error_log}")

                print("\nUse 'python3 ecc_monitoring_tool_script.py status' to check status")

                print("Use 'python3 ecc_monitoring_tool_script.py stop' to stop the service")

                print("Use 'python3 ecc_monitoring_tool_script.py logs' to view logs")

                

                # Check if it's listening on port 5000 after a moment

                time.sleep(2)

                port_check = os.popen("netstat -tulnp | grep :5000").read()

                if port_check:

                    print("✅ Service is listening on port 5000")

                    print("Access web interface at: http://103.26.206.15:5000")

                else:

                    print("⚠️  Service started but may not be listening on port 5000 yet")

                    print("Check logs for details")

                    

            else:

                print("❌ Failed to start service!")

                print("Check error log for details:")

                if os.path.exists(self.error_log):

                    with open(self.error_log, 'r') as f:

                        print(f.read())

                if os.path.exists(self.pid_file):

                    os.remove(self.pid_file)



        except Exception as e:

            print(f"Error starting service: {str(e)}")

            if os.path.exists(self.pid_file):

                os.remove(self.pid_file)



    def stop(self):

        if not self.is_running():

            print("Service is not running!")

            return



        print("\n=== Stopping Website Monitoring Service ===")

        try:

            with open(self.pid_file, 'r') as f:

                pid = int(f.read().strip())



            # Kill the entire process group

            os.killpg(os.getpgid(pid), signal.SIGTERM)



            # Wait for process to stop

            for _ in range(5):

                if not psutil.pid_exists(pid):

                    break

                time.sleep(1)

            else:

                # Force kill if still running

                os.killpg(os.getpgid(pid), signal.SIGKILL)



            os.remove(self.pid_file)

            print("✅ Service stopped successfully!")



        except (ProcessLookupError, psutil.NoSuchProcess):

            print("Process not found, cleaning up...")

            if os.path.exists(self.pid_file):

                os.remove(self.pid_file)

        except Exception as e:

            print(f"Error stopping service: {str(e)}")



    def status(self):

        if self.is_running():

            with open(self.pid_file, 'r') as f:

                pid = int(f.read().strip())

            process = psutil.Process(pid)

            

            cpu_percent = process.cpu_percent(interval=1)

            memory_info = process.memory_info()

            running_time = time.time() - process.create_time()

            

            print("\n=== Website Monitoring Service Status ===")

            print(f"Status: Running ")

            print(f"PID: {pid}")

            print(f"Running Time: {int(running_time/3600)}h {int((running_time%3600)/60)}m {int(running_time%60)}s")

            print(f"CPU Usage: {cpu_percent}%")

            print(f"Memory Usage: {memory_info.rss / 1024 / 1024:.2f} MB")

            

            # Check if listening on port 5000

            port_check = os.popen("netstat -tulnp | grep :5000").read()

            if port_check:

                print("✅ Listening on port 5000")

            else:

                print("⚠️  Not listening on port 5000")

            

            print("=======================================\n")

        else:

            print("\n=== Website Monitoring Service Status ===")

            print("Status: Stopped ")

            print("=======================================\n")



    def logs(self):

        """Show recent logs"""

        print("\n=== Recent Application Logs ===")

        if os.path.exists(self.log_file):

            # Show last 30 lines

            os.system(f"tail -30 {self.log_file}")

        else:

            print("No log file found")

        

        print("\n=== Error Logs ===")

        if os.path.exists(self.error_log):

            with open(self.error_log, 'r') as f:

                error_content = f.read().strip()

                if error_content:

                    print(error_content)

                else:

                    print("No errors found")

        else:

            print("No error log file found")



def main():

    parser = argparse.ArgumentParser(description='Website Monitoring Service Manager')

    parser.add_argument('action', choices=['start', 'stop', 'status', 'restart', 'logs'],

                      help='Action to perform: start, stop, status, restart, or logs')

    

    args = parser.parse_args()

    

    service = ServiceManager()

    

    if args.action == 'start':

        service.start()

    elif args.action == 'stop':

        service.stop()

    elif args.action == 'status':

        service.status()

    elif args.action == 'logs':

        service.logs()

    elif args.action == 'restart':

        service.stop()

        time.sleep(2)

        service.start()



if __name__ == "__main__":

    main()


