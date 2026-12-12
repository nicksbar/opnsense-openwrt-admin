"""Allowlisted, bounded observation report. No SSH, raw config or log collection.

Counter changes are evidence, not causal attribution. Input is already collected
observations; this module never contacts an AP or changes its configuration.
"""
import math
import re


def safe_firmware(value):
    value = value if isinstance(value, dict) else {}
    return {key: item if isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9,._+~/\-]{1,128}", item) else None
            for key in ("board", "kernel", "release", "revision") for item in [value.get(key)]}


MAX_SAMPLES = 120
MAX_APS = 32
COUNTERS = ('rx_errors', 'tx_errors', 'rx_dropped', 'tx_dropped')


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and 0 <= value <= 2**63 - 1 else None


def build_report(samples, *, max_aps=MAX_APS):
    if type(max_aps) is not int or not 1 <= max_aps <= MAX_SAMPLES * MAX_APS:
        raise ValueError('Invalid report AP limit')
    if not isinstance(samples, list) or len(samples) > MAX_SAMPLES:
        raise ValueError('Expected at most 120 observation batches')
    aliases, previous, timeline = {}, {}, []
    for batch in samples:
        if not isinstance(batch, list) or len(batch) > MAX_APS:
            raise ValueError('Expected at most 32 APs per batch')
        seen = set()
        for raw in batch:
            if not isinstance(raw, dict):
                raise ValueError('Invalid observation')
            identity = raw.get('AP')
            if not isinstance(identity, str) or not identity or len(identity) > 128 or identity in seen:
                raise ValueError('Invalid or duplicate AP identity')
            seen.add(identity)
            if identity not in aliases:
                if len(aliases) >= max_aps:
                    raise ValueError('Too many APs')
                aliases[identity] = 'ap-' + str(len(aliases) + 1)
            timestamp, uptime = number(raw.get('observed_at')), number(raw.get('uptime'))
            if timestamp is None or uptime is None:
                raise ValueError('Missing observation time or uptime')
            prior = previous.get(identity)
            if prior and timestamp <= prior['observed_at']:
                raise ValueError('Observations must increase in time per AP')
            memory = raw.get('memory') if isinstance(raw.get('memory'), dict) else {}
            total, available = number(memory.get('total')), number(memory.get('available'))
            pct = round(100 * available / total, 1) if total and available is not None and available <= total else None
            link = raw.get('uplink') if isinstance(raw.get('uplink'), dict) else {}
            counters = {key: number(link.get(key)) for key in COUNTERS}
            reset = bool(prior and uptime < prior['uptime'])
            deltas = {}
            for key, value in counters.items():
                old = prior['counters'][key] if prior else None
                deltas[key] = value - old if not reset and old is not None and value is not None and value >= old else None
            radios = raw.get('radios')
            if not isinstance(radios, list) or len(radios) > 16:
                raise ValueError('Expected bounded radio state')
            states = []
            for radio in radios:
                if not isinstance(radio, dict):
                    raise ValueError('Invalid radio state')
                states.append({key: radio.get(key) if isinstance(radio.get(key), bool) else None
                               for key in ('up', 'pending', 'disabled', 'retry_setup_failed')})
                states[-1]['BSS_count'] = number(radio.get('BSS_count'))
            timeline.append({'ap': aliases[identity], 'observed_at': timestamp, 'uptime': uptime,
                             'uptime_decreased': reset, 'available_memory_pct': pct,
                             'uplink_delta': deltas, 'radios': states,
                             'firmware': safe_firmware(raw.get('firmware')),
                             'boot_slot': raw.get('boot_slot') if raw.get('boot_slot') in ('1', '2') else None})
            previous[identity] = {'observed_at': timestamp, 'uptime': uptime, 'counters': counters}
    return {'schema_version': 1, 'timeline': timeline,
            'limits': {'samples': MAX_SAMPLES, 'aps': max_aps},
            'scope': 'Observation evidence only; not proof of roaming, connectivity or crash cause.'}
