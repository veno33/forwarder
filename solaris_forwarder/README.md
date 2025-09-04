# Solaris 10 Log Forwarder for Splunk

## Overview

This is a lightweight, robust log forwarding service designed specifically for Solaris 10. It uses a Python script to monitor specified log files in real-time and forwards new log entries to a Splunk server via the HTTP Event Collector (HEC).

The service is managed by the Solaris Service Management Facility (SMF), ensuring it starts automatically on boot and is properly monitored by the operating system.

## Features

-   **Real-time Monitoring**: Continuously watches log files for new entries.
-   **Persistent State**: Remembers the last-read position in each log file, preventing log duplication after a restart.
-   **SMF Integration**: Runs as a proper, stable Solaris 10 service (`application/forwarder`).
-   **Flexible Configuration**: Easily configure the Splunk HEC endpoint, token, and the specific log files to monitor via a simple `.conf` file.
-   **Comprehensive Logging**: Works with a detailed `syslog.conf` to capture granular system events.

---

## Installation and Configuration Guide

Follow these steps to deploy and run the forwarder service. All commands should be run as the `root` user.

### Step 1: Place the Service Files

1.  Create the application directory:
    ```bash
    mkdir -p /opt/forwarder
    ```

2.  Copy the following files into `/opt/forwarder/`:
    -   `forwarder.py` (The main Python script)
    -   `forwarder.sh` (The SMF start/stop wrapper script)
    -   `forwarder.conf` (The configuration file)

3.  Make the wrapper script executable:
    ```bash
    chmod +x /opt/forwarder/forwarder.sh
    ```

### Step 2: Configure System Logging (`syslog.conf`)

To ensure your system generates detailed logs for monitoring, you need to update the system's logging configuration.

1.  **Backup the original `syslog.conf`**:
    ```bash
    cp /etc/syslog.conf /etc/syslog.conf.backup
    ```

2.  **Add new rules to `/etc/syslog.conf`**. This tells the system where to write specific logs. Add these lines:
    ```
    # Forwarder-specific log files
    auth.info                                       /var/log/authlog
    kern.info                                       /var/log/kernel
    daemon.info                                     /var/log/daemon
    mail.info                                       /var/log/maillog
    cron.info                                       /var/log/cron.log
    ```

3.  **Create the new log files manually**, as `syslogd` will not do it for you:
    ```bash
    touch /var/log/authlog /var/log/kernel /var/log/daemon /var/log/maillog /var/log/cron.log
    ```

4.  **Restart the system logging service** to apply the changes:
    ```bash
    svcadm restart system-log
    ```

### Step 3: Install the SMF Service

Now, import the service manifest into SMF to make it a recognized system service.

1.  Copy the `forwarder.xml` manifest file to the SMF repository:
    ```bash
    cp forwarder.xml /var/svc/manifest/application/
    ```

2.  Import the manifest into the SMF framework:
    ```bash
    svccfg import /var/svc/manifest/application/forwarder.xml
    ```

### Step 4: Verify the Service

Check that the service is running correctly.

1.  **Check the service status**:
    ```bash
    svcs -l application/forwarder
    ```
    You should see `state   online`. If it is in `maintenance`, check the service log for errors.

2.  **View the application log**:
    ```bash
    tail -f /var/log/forwarder.log
    ```

3.  **Send a test log message**:
    ```bash
    logger "This is a test message to confirm the Splunk forwarder is working"
    ```
    This message will be written to a system log file monitored by the forwarder. Within a few seconds, it should appear in your Splunk instance.

---

## Managing the Service

Use the standard `svcadm` commands to manage the forwarder service:

-   **Enable (and start):** `svcadm enable application/forwarder`
-   **Disable (and stop):** `svcadm disable application/forwarder`
-   **Restart:** `svcadm restart application/forwarder`
-   **View Status:** `svcs application/forwarder`

---

## Configuration File Explained (`forwarder.conf`)

The behavior of the forwarder is controlled by `/opt/forwarder/forwarder.conf`.

```ini
[main]
# Splunk HEC server details
# The IP address or hostname of your Splunk HEC endpoint.
splunk_host = your-splunk-server.example.com
# The port number for your Splunk HEC endpoint. Default is 8088.
splunk_hec_port = 8088
# CRITICAL: The token for your Splunk HEC input.
splunk_hec_token = <your-splunk-token>

# Set to 'yes' to use HTTPS (SSL) for the HEC endpoint.
use_ssl = yes

# Optional: Set a default sourcetype for the logs in Splunk.
splunk_sourcetype = solaris:log:forwarder

# Determines if existing logs should be sent when a new file is added to monitoring.
process_existing_logs = yes

# How often (in seconds) the script checks log files for new lines.
polling_interval_seconds = 5

# Location for the script's own operational log file (for debugging).
script_log_file = /var/log/forwarder.log

# Location for the Process ID (PID) file. Used by the start/stop script.
pid_file = /var/run/forwarder.pid

# Location for the state file, which tracks the last read position for each log file.
state_file = /var/run/forwarder_state.dat

# Optional: Override the system's hostname in the logs sent to Splunk.
# override_hostname = solaris-server-01

[logs]
# A comma-separated list of the full paths to the log files you want to monitor.
paths = /var/adm/messages,/var/log/authlog,/var/log/kernel,/var/log/daemon,/var/log/maillog,/var/log/cron.log