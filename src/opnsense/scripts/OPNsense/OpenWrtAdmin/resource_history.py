"""Bounded AP resource aggregates inside the existing private telemetry database.

No SSH, new service, process scraper or metric inference. Values come from the
already collected native system-info reply; unavailable values remain absent.
"""
import json
import math
from datetime import datetime, timedelta, timezone

MAX_ROWS = 20000
MAX_BYTES = 16 * 1024 * 1024  # logical aggregate payload, not SQLite physical size
MAX_PAYLOAD = 4096
QUERY_LIMIT = 4000
METRICS = ('available_bytes', 'available_pct', 'total_bytes', 'free_bytes',
           'cached_bytes', 'buffered_bytes', 'slab_bytes', 'load_1m', 'root_used_pct')


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and 0 <= value <= 2**53 else None


def memory_metrics(info):
    memory = info.get('memory')
    memory = memory if isinstance(memory, dict) else {}
    total, available = number(memory.get('total')), number(memory.get('available'))
    metrics = {name + '_bytes': number(memory.get(source)) for name, source in
               [('total', 'total'), ('available', 'available'), ('free', 'free'),
                ('cached', 'cached'), ('buffered', 'buffered'), ('slab', 'slab')]}
    if not total or available is None or available > total:
        metrics['available_bytes'] = metrics['available_pct'] = None
    else:
        metrics['available_pct'] = 100.0 * available / total
    # Kernel categories overlap. They are context, never an additive usage pie.
    return metrics


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS router_resource_hourly (
        router_uuid TEXT NOT NULL, hour_bucket TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(router_uuid, hour_bucket))''')
    conn.execute('CREATE INDEX IF NOT EXISTS resource_hour ON router_resource_hourly(hour_bucket)')


def timestamp(value):
    parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def write(conn, item, warning=20, critical=10, interval_minutes=60):
    stamp = timestamp(item['updated_at'])
    if isinstance(interval_minutes, bool) or not isinstance(interval_minutes, int) or not 1 <= interval_minutes <= 60:
        raise ValueError('Resource interval must be 1–60 minutes')
    seconds = interval_minutes * 60
    bucket = datetime.fromtimestamp(int(stamp.timestamp()) // seconds * seconds, timezone.utc)
    hour = bucket.isoformat()
    router = item['router_uuid']
    previous = conn.execute('SELECT hour_bucket,payload FROM router_resource_hourly '
                            'WHERE router_uuid=? ORDER BY hour_bucket DESC LIMIT 1', (router,)).fetchone()
    old = json.loads(previous[1]) if previous else None
    if old and stamp <= timestamp(old['last_sample']):
        return False  # duplicate/out-of-order sample must not distort the series
    # Finish an existing bucket before changing resolution. Legacy rows are hourly.
    prior_end = (timestamp(previous[0]) + timedelta(seconds=old.get('resolution_seconds', 3600))) if old else None
    same_hour = old is not None and stamp < prior_end
    if same_hour:
        hour = previous[0]
        seconds = old.get('resolution_seconds', 3600)
    elif prior_end and bucket < prior_end:
        # First coarser bucket may be partial; never overlap retained observations.
        hour = prior_end.isoformat()
        seconds = int((bucket + timedelta(seconds=seconds) - prior_end).total_seconds())
    payload = old if same_hour else {'samples': 0, 'reachable_samples': 0, 'metrics': {},
        'warning_samples': 0, 'critical_samples': 0, 'uptime_resets': 0,
        'last_uptime': old.get('last_uptime') if old else None}
    payload['resolution_seconds'] = seconds
    payload['samples'] += 1
    payload['last_sample'] = stamp.isoformat()
    payload.setdefault('first_sample', stamp.isoformat())
    payload['last_warning_pct'], payload['last_critical_pct'] = warning, critical
    if item.get('reachable'):
        payload['reachable_samples'] += 1
        values = dict(item.get('resource_metrics') or {})
        values.update(load_1m=item.get('load_1m'), root_used_pct=item.get('root_used_pct'))
        for name in METRICS:
            value = number(values.get(name))
            if value is None or (name.endswith('_pct') and value > 100):
                continue
            metric = payload['metrics'].setdefault(name, dict(count=0, sum=0, min=value, max=value))
            metric['count'] += 1
            metric['sum'] += value
            metric['min'], metric['max'] = min(metric['min'], value), max(metric['max'], value)
        available = number(values.get('available_pct'))
        if available is not None and available <= 100:
            payload['critical_samples'] += int(available < critical)
            payload['warning_samples'] += int(available < warning)
        uptime = number(item.get('uptime_seconds'))
        if uptime is not None:
            prior = payload.get('last_uptime')
            payload['uptime_resets'] += int(prior is not None and uptime < prior)
            payload['last_uptime'] = uptime
    raw = json.dumps(payload, separators=(',', ':'), allow_nan=False)
    if len(raw.encode()) > MAX_PAYLOAD:
        raise ValueError('Resource aggregate exceeds bounded schema')
    conn.execute('INSERT OR REPLACE INTO router_resource_hourly VALUES(?,?,?)', (router, hour, raw))
    return True


def prune(conn, now, retention_days, max_rows=MAX_ROWS, max_bytes=MAX_BYTES):
    cutoff = (now - timedelta(days=retention_days)).replace(minute=0, second=0, microsecond=0).isoformat()
    conn.execute('DELETE FROM router_resource_hourly WHERE hour_bucket < ?', (cutoff,))
    # Deterministic newest-first caps; no vacuum, filesystem-byte-cap claim, or
    # modification of fleet/audit journals. Existing DB privacy applies unchanged.
    conn.execute('''DELETE FROM router_resource_hourly WHERE rowid IN (
        SELECT id FROM (SELECT rowid AS id,
            ROW_NUMBER() OVER (ORDER BY hour_bucket DESC, router_uuid) AS n,
            SUM(length(CAST(payload AS BLOB))) OVER (ORDER BY hour_bucket DESC, router_uuid) AS bytes
            FROM router_resource_hourly) WHERE n > ? OR bytes > ?)''', (max_rows, max_bytes))


def read(conn, start, end, routers):
    requested_start = timestamp(start)
    effective_start = max(requested_start, timestamp(end) - timedelta(days=31))
    start = effective_start.isoformat()
    sql = 'SELECT router_uuid,hour_bucket,payload FROM router_resource_hourly WHERE hour_bucket >= ? AND hour_bucket <= ?'
    params = [start, end]
    if routers:
        sql += ' AND router_uuid IN (' + ','.join('?' for _ in routers) + ')'
        params.extend(routers)
    sql += ' ORDER BY hour_bucket DESC, router_uuid LIMIT ?'
    rows = conn.execute(sql, [*params, QUERY_LIMIT + 1]).fetchall()
    truncated = len(rows) > QUERY_LIMIT
    result = []
    for router, hour, raw in reversed(rows[:QUERY_LIMIT]):
        payload = json.loads(raw)
        metrics = {name: dict(min=value['min'], max=value['max'],
                             mean=value['sum'] / value['count'], count=value['count'])
                   for name, value in payload['metrics'].items()}
        result.append(dict(router_uuid=router, hour_bucket=hour, metrics=metrics,
            **{key: value for key, value in payload.items() if key not in ('metrics', 'last_uptime')}))
    return {'rows': result, 'truncated': truncated, 'resolution_seconds': None,
            'start_at': start, 'end_at': end, 'range_clipped': effective_start > requested_start,
            'max_rows': MAX_ROWS, 'max_payload_bytes': MAX_BYTES, 'query_limit': QUERY_LIMIT,
            'scope': 'AP resources; network filters do not apply',
            'source': 'native system info from existing polls',
            'alarm_semantics': 'sample counts, not continuous duration or sustained alarms'}
