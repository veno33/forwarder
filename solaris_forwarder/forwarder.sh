#!/bin/sh
#
# /opt/forwarder/forwarder.sh
#
# Start/stop script for the Log Forwarder daemon.
# This script is managed by the SMF service on Solaris 10.

# Path to the Python executable
PYTHON_EXEC=/usr/bin/python

# Path to your forwarder Python script
SCRIPT_PATH="/opt/forwarder/forwarder.py"

# Path to the PID file (must match the one in the Python script)
PID_FILE="/var/run/forwarder.pid"

case "$1" in
    start)
        echo "Starting Log Forwarder..."
	    if test -f "$PID_FILE"; then
            PID=$(cat "$PID_FILE")
            if kill -0 "$PID" 2>/dev/null; then
                echo "Error: Log Forwarder already running with PID $PID."
                exit 1 
	        else
	            echo "Warning: Stale PID file found. Removing $PID_FILE."
           	    rm -f "$PID_FILE"
            fi
        fi
        nohup "$PYTHON_EXEC" "$SCRIPT_PATH" > /dev/null 2>&1 &
	    echo "Waiting for the daemon to start..."
        sleep 3
        if test -f "$PID_FILE"; then
            echo "Log Forwarder started with PID $(cat $PID_FILE)."
        else
           echo "Error: Log Forwarder failed to start." >&2
        fi  
        ;;
    stop)
        echo "Stopping Log Forwarder..."
        if test -f "$PID_FILE"; then
            PID=$(cat "$PID_FILE")
            if kill -0 "$PID" 2>/dev/null; then
                kill "$PID"
                sleep 2
		for i in $(seq 1 10); do
		    if ! kill -0 "$PID" 2>/dev/null; then
			echo "Process $PID terminated."
			break;
		    fi
		    sleep 1
		done
                if kill -0 "$PID" 2>/dev/null; then
                    echo "Process $PID still exists. Sending SIGKILL."
                    kill -9 "$PID"
                fi
		rm -f "$PID_FILE"
                echo "Log Forwarder (PID $PID) stopped."
            else
                echo "PID file $PID_FILE exists, but process $PID is not running. Cleaning up."
                rm -f "$PID_FILE"
            fi
        else
            echo "PID file $PID_FILE not found. Is the script running?"
        fi
        ;;
    restart)
        "$0" stop
        sleep 5
        "$0" start
        ;;
    status)
        if test -f "$PID_FILE"; then
            PID=$(cat "$PID_FILE")
            if kill -0 "$PID" >/dev/null 2>&1; then
                echo "Log Forwarder is running with PID $PID."
            else
                echo "Log Forwarder PID file $PID_FILE exists, but process $PID is not running."
            fi
        else
            echo "Log Forwarder is not running (PID file $PID_FILE not found)."
        fi
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac

exit 0
