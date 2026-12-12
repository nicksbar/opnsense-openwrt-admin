# AP logging prototype

The prototype receiver example and file importer are development utilities, not
the active managed collector. The managed path uses a bounded native program
pipe without a raw spool; see [AP_LOGGING.md](AP_LOGGING.md).

[The receiver example](../examples/ap-logging/openwrt-ap-receiver.conf) uses
RFC 5737 documentation addresses and synthetic AP subjects. Replace addresses
only after reviewing the target's native syslog configuration and ingress rules.
It is outside `src/` so installing the plugin cannot silently expose a listener.

The example binds a dedicated address/port, maps transport peers independently
of payload hostname and uses private receipt-date JSON paths compatible with
native log_archive. UDP is lossy, unencrypted and spoofable; filters are not
cryptographic authentication or firewall rules. Raw spool data is not redacted.

Before isolated testing or explicitly approved use:

1. Preserve existing syslog sources/destinations and syntax-check assembled config.
2. Bound spool size, rotation, retention and import work.
3. Verify accepted/rejected transport sources and restricted file permissions.
4. Verify restart/rotation recovery with synthetic messages.
5. Keep raw records, mappings and live acceptance evidence private.

`scripts/check_ap_syslog.py` runs a separate loopback syslog instance on an
isolated native host. It never reloads the installed logging service.
