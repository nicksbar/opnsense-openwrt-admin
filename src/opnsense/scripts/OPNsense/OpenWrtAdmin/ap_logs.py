"""Offline AP log ingestion foundation. Does not open listeners or change syslog.

The adapter must supply the transport peer IP, never a hostname from the payload.
Syslog UDP peers are not authenticated; an IP allowlist is not cryptographic trust.
"""
import ipaddress
import math
import re
import sqlite3
import time
from contextlib import closing

MAX_MESSAGE_BYTES = 4096
SEVERITIES = ('Emergency', 'Alert', 'Critical', 'Error', 'Warning', 'Notice', 'Informational', 'Debug')
CATEGORIES = {
    'wifi_driver': re.compile(r'ath11k|firmware.*(?:crash|failed)|key addition failed', re.I),
    'memory': re.compile(r'out of memory|oom-kill|killed process', re.I),
    'dfs': re.compile(r'DFS-|radar detected|radar detection', re.I),
    'uplink': re.compile(r'link is (?:up|down)|link becomes ready|carrier (?:lost|acquired)', re.I),
    'authentication': re.compile(r'hostapd|dropbear|wpa_supplicant|AP-STA-|EAPOL|authentication|deauth|disassoc|handshake', re.I),
    'boot': re.compile(r'Linux version|system boot|reboot: restarting', re.I),
}
SECRET = re.compile(
    r'(?i)((?:["\']?\b(?:password|passwd|passphrase|psk|sae_password|wpa_passphrase|token|secret|private_key|public_key|key|key_data|key_material|auth_secret|acct_secret|authorization|cookie|sessionid|ubus_rpc_session)\b["\']?)\s*[=:]\s*)'
    r'(?:"[^"\r\n]*"|\'[^\'\r\n]*\'|[^\s,;}]+)'
)
PRIVATE_KEY = re.compile(r'-----\s*(?:BEGIN|END) [^-\r\n]*(?:KEY|CERTIFICATE)-----', re.I)
SSH_PUBLIC = re.compile(r'(?i)\b(?:ssh-(?:rsa|ed25519|dss)|ecdsa-sha2-nistp\d+|sk-(?:ssh-ed25519|ecdsa-sha2-nistp\d+)@openssh\.com)\s+[A-Za-z0-9+/]{16,}={0,2}')
FINGERPRINT = re.compile(r'(?i)\bSHA256:[A-Za-z0-9+/]{16,}={0,2}|\bMD5:(?:[a-f0-9]{2}:){15}[a-f0-9]{2}|(?<![a-f0-9:])(?:[a-f0-9]{2}:){15}[a-f0-9]{2}(?![a-f0-9:])')
# PEM/public-key continuation records may arrive without their header. Prefer a
# false-positive redaction of opaque long tokens to retaining key fragments.
OPAQUE_KEY_FRAGMENT = re.compile(r'(?<![A-Za-z0-9_+/=-])[A-Za-z0-9_+/-]{64,}={0,2}(?![A-Za-z0-9_+/=-])')


def normalize_ip(value):
    return str(ipaddress.ip_address(value))


def sanitize(payload):
    text = payload.decode('utf-8', errors='replace') if isinstance(payload, bytes) else str(payload)
    # Refuse whole key-bearing records, including multiline PEM payloads.
    if PRIVATE_KEY.search(text):
        return '[private key record omitted]'
    text = SSH_PUBLIC.sub('[public key omitted]', text)
    text = FINGERPRINT.sub('[key fingerprint omitted]', text)
    text = SECRET.sub(r'\1[redacted]', text)
    text = OPAQUE_KEY_FRAGMENT.sub('[opaque key material omitted]', text)
    text = ''.join(c if c.isprintable() else ' ' for c in text)
    return text.encode('utf-8')[:MAX_MESSAGE_BYTES].decode('utf-8', errors='ignore')


def classify(message):
    return next((name for name, pattern in CATEGORIES.items() if pattern.search(message)), 'other')


def public_row(row):
    # Defense in depth for historical records written before a redaction update.
    row['message']=sanitize(row['message'])
    if row.get('hostname'):row['hostname']=sanitize(row['hostname'])
    return row


class APLogStore:
    """Dedicated bounded SQLite store, separate from the broker's telemetry DB.

    `sources` maps transport IPs to stable router UUIDs. Storage path and its
    directory must be provisioned with restricted permissions by the caller.
    Received times are authoritative for retention; device clocks are untrusted.
    """
    def __init__(self, path, sources, max_rows=10000, retention_seconds=7 * 86400, clock=time.time):
        if type(max_rows) is not int or not 1 <= max_rows <= 100000:
            raise ValueError('max_rows must be between 1 and 100000')
        if not 1 <= retention_seconds <= 31 * 86400:
            raise ValueError('retention must be between 1 second and 31 days')
        self.path = path
        self.sources = {normalize_ip(ip): str(uuid) for ip, uuid in sources.items()}
        if any(not uuid or len(uuid) > 128 for uuid in self.sources.values()):
            raise ValueError('router identifier required (max 128 characters)')
        self.max_rows, self.retention_seconds, self.clock = max_rows, retention_seconds, clock
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('''CREATE TABLE IF NOT EXISTS ap_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, received_at REAL NOT NULL,
                router_uuid TEXT NOT NULL, peer_ip TEXT NOT NULL,
                category TEXT NOT NULL, message TEXT NOT NULL)''')
            # Additive/idempotent migration: old writers omit these nullable columns.
            columns = {row['name'] for row in db.execute('PRAGMA table_info(ap_logs)')}
            if not {'severity', 'hostname','transport'} <= columns:
                for name, kind in [('severity', 'INTEGER'), ('hostname', 'TEXT'),('transport','TEXT')]:
                    if name not in columns:
                        db.execute('ALTER TABLE ap_logs ADD COLUMN ' + name + ' ' + kind)
            schema = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='ap_logs'").fetchone()[0]
            if 'AUTOINCREMENT' not in schema.upper():
                # Preserve IDs and seed sqlite_sequence before retention can empty
                # the legacy table. Future inserts, including old writers, cannot
                # reuse IDs belonging to pinned snapshots or cursors.
                db.execute('''CREATE TABLE ap_logs_monotonic (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, received_at REAL NOT NULL,
                    router_uuid TEXT NOT NULL, peer_ip TEXT NOT NULL,
                    category TEXT NOT NULL, message TEXT NOT NULL,
                    severity INTEGER, hostname TEXT, transport TEXT)''')
                db.execute('''INSERT INTO ap_logs_monotonic
                    (id,received_at,router_uuid,peer_ip,category,message,severity,hostname,transport)
                    SELECT id,received_at,router_uuid,peer_ip,category,message,severity,hostname,transport
                    FROM ap_logs ORDER BY id''')
                db.execute('DROP TABLE ap_logs')
                db.execute('ALTER TABLE ap_logs_monotonic RENAME TO ap_logs')
            db.execute('CREATE INDEX IF NOT EXISTS ap_logs_router_time ON ap_logs(router_uuid, received_at)')


    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def prune(self, db, now):
        db.execute('DELETE FROM ap_logs WHERE received_at < ?', (now - self.retention_seconds,))
        db.execute('''DELETE FROM ap_logs WHERE id IN
            (SELECT id FROM ap_logs ORDER BY id DESC LIMIT -1 OFFSET ?)''', (self.max_rows,))

    def ingest(self, peer_ip, payload, received_at=None, *, severity=None, hostname=None, transport=None):
        with closing(self.connect()) as db, db:
            return self._ingest(db, peer_ip, payload, received_at, severity=severity, hostname=hostname, transport=transport)

    def _ingest(self, db, peer_ip, payload, received_at=None, *, severity=None, hostname=None, transport=None):
        """Trusted importer hook: caller owns the surrounding transaction."""
        try:
            peer_ip = normalize_ip(peer_ip)
        except ValueError:
            return False
        router_uuid = self.sources.get(peer_ip)
        if router_uuid is None:
            return False
        # Bound work before regex/decoding; don't accept arbitrary-size datagrams.
        if not isinstance(payload, (str, bytes)) or len(payload) > MAX_MESSAGE_BYTES * 2:
            return False
        message = sanitize(payload)
        if not message.strip():
            return False
        now = self.clock()
        stamp = now if received_at is None else received_at
        if (isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or
                not math.isfinite(stamp) or stamp > now or stamp < now - self.retention_seconds):
            return False
        if severity is not None and (type(severity) is not int or not 0 <= severity <= 7):
            return False
        if hostname is not None and (not isinstance(hostname, str) or len(hostname) > 255):
            return False
        if transport not in (None,'udp','ssh'):return False
        hostname = sanitize(hostname) if hostname else None
        db.execute('INSERT INTO ap_logs(received_at, router_uuid, peer_ip, category, message, severity, hostname, transport) VALUES(?,?,?,?,?,?,?,?)',
                   (stamp, router_uuid, peer_ip, classify(message), message, severity, hostname, transport))
        self.prune(db, now)
        return True

    def scrub_history(self):
        """Rewrite retained key-bearing messages in place, preserving receipt/IDs.

        Operator invokes after restricted backup; no vacuum, replay or invented
        timestamps. Physical old pages/backups are not claimed securely erased.
        """
        changed=0
        with closing(self.connect()) as db, db:
            for row in db.execute('SELECT id,message,hostname FROM ap_logs').fetchall():
                message=sanitize(row['message']);hostname=sanitize(row['hostname']) if row['hostname'] else row['hostname']
                if message!=row['message'] or hostname!=row['hostname']:
                    db.execute('UPDATE ap_logs SET message=?,hostname=? WHERE id=?',(message,hostname,row['id']));changed+=1
        return changed

    def query(self, router_uuid=None, category=None, limit=100, before_id=None):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('limit must be between 1 and 500')
        if category is not None and category not in {*CATEGORIES, 'other'}:
            raise ValueError('unknown category')
        if before_id is not None and (type(before_id) is not int or before_id < 1):
            raise ValueError('invalid cursor')
        terms, params = [], []
        for column, value in [('router_uuid', router_uuid), ('category', category)]:
            if value is not None:
                terms.append(column + ' = ?')
                params.append(value)
        if before_id is not None:
            terms.append('id < ?')
            params.append(before_id)
        where = ' WHERE ' + ' AND '.join(terms) if terms else ''
        with closing(self.connect()) as db, db:
            self.prune(db, self.clock())
            return [public_row(dict(row)) for row in db.execute(
                'SELECT * FROM ap_logs' + where + ' ORDER BY id DESC LIMIT ?', (*params, limit))]


    def search(self, *, current=1, row_count=50, router_uuid=None, category=None,
               severity='all', valid_from=0, valid_to=0, search_phrase='', snapshot=0):
        """Native UIBootgrid response; bounded SQL filters and a pinned ID ceiling.

        Receipt time is authoritative. Hostname/severity are untrusted AP claims.
        No global log files or live network calls. Retention can shrink a snapshot.
        """
        for value, low, high in [(current,1,100000), (row_count,1,200),
                                 (valid_from,0,99999999999), (valid_to,0,99999999999),
                                 (snapshot,0,9223372036854775807)]:
            if type(value) is not int or not low <= value <= high:
                raise ValueError('invalid pagination or time filter')
        if row_count not in (25,50,100,200): raise ValueError('invalid page size')
        if valid_to and valid_from > valid_to: raise ValueError('invalid time range')
        if category is not None and category not in {*CATEGORIES,'other'}:
            raise ValueError('unknown category')
        if not isinstance(severity,str) or severity not in {'all','unknown', *map(str,range(8))}:
            raise ValueError('invalid severity')
        if not isinstance(search_phrase,str) or len(search_phrase.encode('utf-8')) > 256:
            raise ValueError('invalid search')
        if router_uuid is not None and (not isinstance(router_uuid,str) or len(router_uuid)>128):
            raise ValueError('invalid AP filter')
        with closing(self.connect()) as db, db:
            # Pruning starts a write transaction: count and rows share one DB snapshot.
            self.prune(db,self.clock())
            ceiling = snapshot or db.execute('SELECT COALESCE(MAX(id),0) FROM ap_logs').fetchone()[0]
            terms, params = ['id <= ?'], [ceiling]
            for col,value in [('router_uuid',router_uuid),('category',category)]:
                if value is not None: terms.append(col+' = ?'); params.append(value)
            if severity=='unknown': terms.append('severity IS NULL')
            elif severity!='all': terms.append('severity = ?'); params.append(int(severity))
            if valid_from: terms.append('received_at >= ?'); params.append(valid_from)
            if valid_to: terms.append('received_at <= ?'); params.append(valid_to)
            if search_phrase:
                literal=search_phrase.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
                terms.append("(message LIKE ? ESCAPE '\\' OR hostname LIKE ? ESCAPE '\\' OR peer_ip LIKE ? ESCAPE '\\')")
                params.extend(['%'+literal+'%']*3)
            where=' WHERE '+' AND '.join(terms)
            total=db.execute('SELECT COUNT(*) FROM ap_logs'+where,params).fetchone()[0]
            # If retention expired a page, land on the last available page, not a blank trap.
            current=min(current,max(1,(total+row_count-1)//row_count))
            rows=[public_row(dict(row)) for row in db.execute('SELECT * FROM ap_logs'+where+' ORDER BY id DESC LIMIT ? OFFSET ?',
                  [*params,row_count,(current-1)*row_count])]
            for row in rows:
                row['severity_label'] = SEVERITIES[row['severity']] if row['severity'] is not None else 'Unknown'
            return dict(rows=rows,total=total,current=current,rowCount=row_count,snapshot=ceiling)
