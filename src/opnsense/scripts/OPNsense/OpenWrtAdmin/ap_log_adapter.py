"""Bounded native syslog JSON adapter; no listener, file tailer or activation.

Only feed records from the restricted syslog-ng destination, never HTTP input.
The transport peer must match the inventory owner of the destination file.
The caller must provide durable cursor/transaction handling before scheduling.
"""
import datetime
import ipaddress
import json

MAX_RECORD_BYTES = 16384


def import_batch(store, router_uuid, records, max_records=500, *, ingest=None):
    """Import at most max_records lines from an iterator; return payload-free counts.

    No messages/hostnames are returned in errors. Syslog receipt timestamps are
    used for retention so historical files cannot look like fresh delivery.
    Calling twice duplicates records: durable checkpointing is NOT implemented.
    """
    if type(max_records) is not int or not 1 <= max_records <= 500:
        raise ValueError('batch limit must be 1–500')
    if router_uuid not in store.sources.values():
        raise ValueError('unknown router')
    ingest = store.ingest if ingest is None else ingest
    counts = {'accepted': 0, 'rejected': 0, 'expired': 0}
    # Do not consume an extra iterator entry while checking the budget.
    iterator = iter(records)
    for _ in range(max_records):
        try:
            line = next(iterator)
        except StopIteration:
            break
        try:
            if not isinstance(line, (str, bytes)) or len(line) > MAX_RECORD_BYTES:
                raise ValueError('oversized record')
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError('object required')
            peer = str(ipaddress.ip_address(row['peer']))
            if store.sources.get(peer) != router_uuid:
                raise ValueError('destination and peer disagree')
            receipt = row['receipt']
            if not isinstance(receipt, str) or len(receipt) > 64:
                raise ValueError('invalid receipt')
            stamp = datetime.datetime.fromisoformat(receipt.replace('Z', '+00:00'))
            if stamp.utcoffset() is None:
                raise ValueError('receipt timezone required')
            received_at = stamp.timestamp()
            now = store.clock()
            if received_at > now:
                raise ValueError('future receipt')
            if received_at < now - store.retention_seconds:
                counts['expired'] += 1
                continue
            message = row['message']
            if not isinstance(message, str):
                raise ValueError('message required')
            program = row.get('program', '')
            if not isinstance(program, str):
                raise ValueError('invalid program')
            level = row.get('severity')
            if level is not None:
                if isinstance(level,str) and level in tuple(map(str,range(8))): level=int(level)
                if type(level) is not int or not 0 <= level <= 7: raise ValueError('invalid severity')
            transport=row.get('transport')
            if transport not in (None,'udp','ssh'):raise ValueError('invalid transport')
            hostname = row.get('hostname')
            if hostname is not None and (not isinstance(hostname,str) or len(hostname)>255):
                raise ValueError('invalid hostname')
            if program:
                message = program[:128] + ': ' + message
        except (ValueError, TypeError, KeyError, OverflowError, UnicodeError):
            counts['rejected'] += 1
            continue
        # Storage failures must propagate; never advance a future cursor on I/O failure.
        if ingest(peer, message, received_at=received_at, severity=level, hostname=hostname, transport=transport):
            counts['accepted'] += 1
        else:
            counts['rejected'] += 1
    return counts
