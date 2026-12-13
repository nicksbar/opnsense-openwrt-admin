#!/bin/sh
set -eu
case "${1:-}" in
    poll-now) exec /usr/local/bin/python3 /usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/worker_management.py --poll ;;
    start) exec /usr/local/etc/rc.d/openwrtadmin onestart ;;
    stop) exec /usr/local/etc/rc.d/openwrtadmin onestop ;;
    restart) exec /usr/local/etc/rc.d/openwrtadmin onerestart ;;
    status) exec /usr/local/etc/rc.d/openwrtadmin status ;;
    *) echo "usage: $0 {start|stop|restart|status|poll-now}" >&2; exit 1 ;;
esac
