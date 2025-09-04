#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# forwarder.py: Forwards logs from specified files to a Splunk HEC endpoint.
#

import re
import socket
try:
    import cPickle as pickle
except ImportError:
    import pickle
import json
import time
import os
import sys
import threading
import atexit
import ConfigParser
import urllib2
import ssl

# --- Configuration File Path ---
CONFIG_FILE_PATH = '/opt/forwarder/forwarder.conf'

# --- Default Configuration Values ---
DEFAULT_SPLUNK_HOST = '127.0.0.1'
DEFAULT_SPLUNK_HEC_PORT = 8088
DEFAULT_SPLUNK_HEC_TOKEN = ''
DEFAULT_USE_SSL = True
DEFAULT_SPLUNK_SOURCETYPE = 'solaris:log:forwarder'
DEFAULT_PROCESS_EXISTING = True
DEFAULT_POLLING_INTERVAL = 5
DEFAULT_SCRIPT_LOG_FILE = '/var/log/forwarder.log'
DEFAULT_PID_FILE = '/var/run/forwarder.pid'
DEFAULT_STATE_FILE = '/var/run/forwarder_state.json'
DEFAULT_LOG_FILE_PATHS = []

# --- Global Configuration Variables ---
SPLUNK_HOST = DEFAULT_SPLUNK_HOST
SPLUNK_HEC_PORT = DEFAULT_SPLUNK_HEC_PORT
SPLUNK_HEC_TOKEN = DEFAULT_SPLUNK_HEC_TOKEN
USE_SSL = DEFAULT_USE_SSL
SPLUNK_SOURCETYPE = DEFAULT_SPLUNK_SOURCETYPE
PROCESS_EXISTING_LOGS = DEFAULT_PROCESS_EXISTING
POLLING_INTERVAL_SECONDS = DEFAULT_POLLING_INTERVAL
SCRIPT_LOG_FILE = DEFAULT_SCRIPT_LOG_FILE
PID_FILE = DEFAULT_PID_FILE
STATE_FILE = DEFAULT_STATE_FILE
LOG_FILE_PATHS = []
OVERRIDE_HOSTNAME = None

# --- Global State Variables ---
last_file_positions = {}
script_log_output = None
file_pos_lock = threading.Lock()
print_lock = threading.Lock()

def safe_print(message, is_error=False):
    """
    Thread-safe print function that writes to the configured log file.
    """
    global script_log_output
    try:
        with print_lock:
            if not script_log_output:
                target_stream = sys.stderr if is_error else sys.stdout
                target_stream.write("%s\n" % message)
                target_stream.flush()
                return
            log_entry = "%s - %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message)
            script_log_output.write(log_entry)
            script_log_output.flush()
    except Exception as e:
        sys.stderr.write("Critical logging failure: %s\n" % e)
        sys.stderr.flush()

def load_config():
    """
    Loads configuration from the .conf file.
    """
    global SPLUNK_HOST, SPLUNK_HEC_PORT, SPLUNK_HEC_TOKEN, USE_SSL, SPLUNK_SOURCETYPE
    global PROCESS_EXISTING_LOGS, POLLING_INTERVAL_SECONDS, SCRIPT_LOG_FILE, PID_FILE, STATE_FILE, LOG_FILE_PATHS, OVERRIDE_HOSTNAME

    if not os.path.exists(CONFIG_FILE_PATH):
        safe_print("Warning: Config file not found at %s. Using default values." % CONFIG_FILE_PATH, is_error=True)
        LOG_FILE_PATHS = DEFAULT_LOG_FILE_PATHS
        return

    config = ConfigParser.ConfigParser()
    try:
        config.read(CONFIG_FILE_PATH)

        # [main] section for Splunk
        SPLUNK_HOST = config.get('main', 'splunk_host').strip() if config.has_option('main', 'splunk_host') else DEFAULT_SPLUNK_HOST
        SPLUNK_HEC_PORT = config.getint('main', 'splunk_hec_port') if config.has_option('main', 'splunk_hec_port') else DEFAULT_SPLUNK_HEC_PORT
        SPLUNK_HEC_TOKEN = config.get('main', 'splunk_hec_token').strip() if config.has_option('main', 'splunk_hec_token') else DEFAULT_SPLUNK_HEC_TOKEN
        
        use_ssl_str = config.get('main', 'use_ssl').strip().lower() if config.has_option('main', 'use_ssl') else 'yes'
        USE_SSL = (use_ssl_str == 'yes' or use_ssl_str == 'true')
        
        SPLUNK_SOURCETYPE = config.get('main', 'splunk_sourcetype').strip() if config.has_option('main', 'splunk_sourcetype') else DEFAULT_SPLUNK_SOURCETYPE

        # General settings
        process_str = config.get('main', 'process_existing_logs').strip().lower() if config.has_option('main', 'process_existing_logs') else 'yes'
        PROCESS_EXISTING_LOGS = (process_str == 'yes' or process_str == 'true')
        POLLING_INTERVAL_SECONDS = config.getint('main', 'polling_interval_seconds') if config.has_option('main', 'polling_interval_seconds') else DEFAULT_POLLING_INTERVAL
        SCRIPT_LOG_FILE = config.get('main', 'script_log_file').strip() if config.has_option('main', 'script_log_file') else DEFAULT_SCRIPT_LOG_FILE
        PID_FILE = config.get('main', 'pid_file').strip() if config.has_option('main', 'pid_file') else DEFAULT_PID_FILE
        STATE_FILE = config.get('main', 'state_file').strip() if config.has_option('main', 'state_file') else DEFAULT_STATE_FILE
        OVERRIDE_HOSTNAME = config.get('main', 'override_hostname').strip() if config.has_option('main', 'override_hostname') else None

        # [logs] section
        if config.has_section('logs') and config.has_option('logs', 'paths'):
            log_paths_str = config.get('logs', 'paths').strip()
            LOG_FILE_PATHS = [p.strip() for p in log_paths_str.split(',') if p.strip()]
        else:
            LOG_FILE_PATHS = DEFAULT_LOG_FILE_PATHS
    
    except (ConfigParser.Error, ValueError) as e:
        safe_print("Error parsing config file %s: %s. Exiting." % (CONFIG_FILE_PATH, e), is_error=True)
        sys.exit(1)

def setup_logging():
    global script_log_output
    try:
        log_dir = os.path.dirname(SCRIPT_LOG_FILE)
        if not os.path.exists(log_dir):
            os.makedirs(log_dir, 0755)
        script_log_output = open(SCRIPT_LOG_FILE, 'a', 0)
    except Exception as e:
        safe_print("Fatal: Could not open log file %s: %s" % (SCRIPT_LOG_FILE, e), is_error=True)
        sys.exit(1)

def get_hostname():
    if OVERRIDE_HOSTNAME:
        return OVERRIDE_HOSTNAME
    return socket.gethostname()

def send_log_to_splunk_hec(json_payload):
    """
    Sends a single log entry to the configured Splunk HEC endpoint.
    """
    protocol = 'https' if USE_SSL else 'http'
    hec_url = '%s://%s:%d/services/collector' % (protocol, SPLUNK_HOST, SPLUNK_HEC_PORT)
    
    try:
        headers = {
            'Authorization': 'Splunk %s' % SPLUNK_HEC_TOKEN,
            'Content-Type': 'application/json'
        }
        
        # This context disables SSL certificate verification for compatibility
        # with older Python versions on Solaris or internal Splunk servers
        # with self-signed certificates.
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        
        request = urllib2.Request(hec_url, data=json_payload, headers=headers)
        
        if USE_SSL:
            response = urllib2.urlopen(request, context=ctx, timeout=10)
        else:
            response = urllib2.urlopen(request, timeout=10)

        response_code = response.getcode()
        if response_code != 200:
            safe_print("Error sending to Splunk HEC. Status Code: %d. Response: %s" % (response_code, response.read()), is_error=True)
            return False
        return True
    except urllib2.URLError as e:
        safe_print("URL error sending to %s: %s" % (hec_url, e), is_error=True)
        return False
    except Exception as e:
        safe_print("Unexpected error sending to Splunk HEC: %s" % e, is_error=True)
        return False

def process_log_line(line, hostname, log_file_path):
    """
    Formats a raw log line into a Splunk HEC JSON object,
    while keeping the original log structure in the 'event' field.
    """
    hec_data = {
        "host": hostname,
        "source": log_file_path,
        "sourcetype": SPLUNK_SOURCETYPE,
        "event": line.strip()
    }
    try:
        return json.dumps(hec_data)
    except Exception as e:
        safe_print("Error creating JSON for log line: %s" % e, is_error=True)
        return None
        
def monitor_log_file(log_file_path, hostname):
    global last_file_positions
    while True:
        try:
            with open(log_file_path, 'r') as f:
                with file_pos_lock:
                    last_pos = last_file_positions.get(log_file_path, 0)

                current_size = os.fstat(f.fileno()).st_size
                if current_size < last_pos:
                    safe_print("Log file %s appears to have been rotated. Resetting position to 0." % log_file_path)
                    last_pos = 0
                
                f.seek(last_pos)
                new_lines = f.readlines(1024*1024)
                
                if new_lines:
                    for line in new_lines:
                        json_log = process_log_line(line, hostname, log_file_path)
                        if json_log:
                            if not send_log_to_splunk_hec(json_log):
                                safe_print("Failed to send log from %s. Will retry." % log_file_path, is_error=True)
                                break
                    else:
                        with file_pos_lock:
                            last_file_positions[log_file_path] = f.tell()
        except IOError as e:
            safe_print("IOError reading %s: %s. Will retry." % (log_file_path, e), is_error=True)
        except Exception as e:
            safe_print("Unexpected error in thread for %s: %s. Will retry." % (log_file_path, e), is_error=True)
        time.sleep(POLLING_INTERVAL_SECONDS)

def save_state():
    with file_pos_lock:
        try:
            state_dir = os.path.dirname(STATE_FILE)
            if not os.path.exists(state_dir):
                os.makedirs(state_dir, 0755)
            with open(STATE_FILE, 'wb') as f:
                pickle.dump(last_file_positions, f)
        except Exception as e:
            safe_print("Error saving state to %s: %s" % (STATE_FILE, e), is_error=True)

def load_state():
    global last_file_positions
    if not os.path.exists(STATE_FILE):
        last_file_positions = {}
        return
    try:
        with open(STATE_FILE, 'rb') as f:
            data = pickle.load(f)
            if isinstance(data, dict):
                last_file_positions = data
    except Exception:
        last_file_positions = {}

def initialize_file_positions():
    global last_file_positions
    with file_pos_lock:
        for path in LOG_FILE_PATHS:
            if path in last_file_positions:
                continue
            try:
                if not os.path.exists(path):
                    last_file_positions[path] = 0
                    continue
                if PROCESS_EXISTING_LOGS:
                    last_file_positions[path] = 0
                else:
                    with open(path, 'r') as f:
                        f.seek(0, os.SEEK_END)
                        last_file_positions[path] = f.tell()
            except Exception as e:
                safe_print("Could not initialize position for %s: %s" % (path, e), is_error=True)

def create_pid_file():
    try:
        pid_dir = os.path.dirname(PID_FILE)
        if not os.path.exists(pid_dir):
            os.makedirs(pid_dir, 0755)
        with open(PID_FILE, 'w') as f:
            f.write(str(os.getpid()))
        atexit.register(remove_pid_file)
    except Exception as e:
        safe_print("Fatal: Could not create PID file %s: %s" % (PID_FILE, e), is_error=True)
        sys.exit(1)

def remove_pid_file():
    if os.path.exists(PID_FILE):
        try:
            os.remove(PID_FILE)
            safe_print("Removed PID file: %s" % PID_FILE)
        except Exception as e:
            safe_print("Error removing PID file %s: %s" % (PID_FILE, e), is_error=True)

def main():
    load_config()
    if not SPLUNK_HEC_TOKEN or SPLUNK_HEC_TOKEN == '<your-splunk-token>':
        safe_print("Fatal: splunk_hec_token is not set in %s. Please edit the configuration file." % CONFIG_FILE_PATH, is_error=True)
        sys.exit(1)

    create_pid_file()
    setup_logging()

    hostname = get_hostname()
    
    safe_print("--- Log Forwarder Service Starting ---")
    safe_print("PID: %s" % os.getpid())
    safe_print("Monitoring files: %s" % ", ".join(LOG_FILE_PATHS))
    safe_print("Forwarding to Splunk HEC: %s:%d" % (SPLUNK_HOST, SPLUNK_HEC_PORT))

    load_state()
    initialize_file_positions()
    save_state()

    threads = []
    for path in LOG_FILE_PATHS:
        if os.path.exists(path):
            thread = threading.Thread(target=monitor_log_file, args=(path, hostname))
            thread.daemon = True
            threads.append(thread)
            thread.start()
        else:
            safe_print("Warning: Log file not found, will be skipped: %s" % path, is_error=True)

    try:
        while True:
            time.sleep(60)
            save_state()
    except KeyboardInterrupt:
        safe_print("Shutdown signal received. Exiting.")
    finally:
        save_state()
        safe_print("--- Log Forwarder Service Stopped ---")

if __name__ == "__main__":
    main()
