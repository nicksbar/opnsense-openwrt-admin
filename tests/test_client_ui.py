"""Execute client filtering and refresh behavior without a browser or devices."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

PAGE = Path(__file__).resolve().parents[1] / 'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/clientstats.volt'


@unittest.skipUnless(shutil.which('node'), 'Node required for client UI fixture')
class ClientUI(unittest.TestCase):
    def test_literal_filter_all_associations_and_refresh(self):
        script = re.search(r'<script>(.*?)</script>', PAGE.read_text(), re.S).group(1)
        script = re.sub(r'{{\s*lang\._\(\'(.*?)\'\)\s*}}', lambda m: m.group(1), script)
        code = r'''
const assert = require('assert');
class Element {
    constructor(options = {}) { this.children = []; this.value = ''; this.label = options.text || ''; this.events = {}; this.properties = {}; }
    empty() { this.children = []; this.label = ''; return this; }
    text(value) { if (value === undefined) return this.label; this.label = String(value); return this; }
    val(value) { if (value === undefined) return this.value; this.value = value; return this; }
    append(...children) { this.children.push(...children); return this; }
    on(event, callback) { this.events[event] = callback; return this; }
    prop(name, value) { this.properties[name] = value; return this; }
}
const elements = {}, requests = [], document = {};
function $(selector, options) {
    if (selector === document) return {ready: callback => callback()};
    if (selector.startsWith('<')) return new Element(options);
    return elements[selector] || (elements[selector] = new Element());
}
let refresh;
const window = {setInterval: callback => refresh = callback};
function openwrtAdminUpdateBrokerBanner() {}
function openwrtAdminFormatRate(value) { return String(value || 'n/a'); }
function ajaxCall(url, data, callback) { requests.push(callback); }
''' + script + r'''
const search = elements['#openwrtAdminClientStatsSearch'];
const rows = elements['#openwrtAdminClientStatsRows'];
const summary = elements['#openwrtAdminClientStatsSummary'];
const status = elements['#openwrtAdminClientStatsStatus'];
const identityStatus = elements['#openwrtAdminClientStatsIdentityStatus'];
const clients = [
    {mac: 'aa:bb:cc:dd:ee:01', hostname: 'Example Laptop <script>', ip_address: '192.0.2.7',
     description_guess: 'Research [desk]', identity_source: 'kea', associations: [
       {ap_hostname: 'Example A', ap_address: '192.0.2.4', network_name: 'Main'},
       {ap_hostname: 'Example B', network_name: 'Guest_100%', radio_name: 'radio2'}]},
    {mac: 'aa:bb:cc:dd:ee:02', hostname: '', associations: []}
];
assert(search.properties.disabled);
requests[0]({status: 'error'});
assert(search.properties.disabled);
assert.equal(rows.children.length, 0); // No successful snapshot yet.
requests[0]({status: 'ok', clients, identity_sources: [
    {source: 'kea', status: 'error', reason: 'lease_lookup_failed'},
    {source: 'isc', status: 'disabled', reason: 'not_configured'}]});
assert(identityStatus.text().includes('kea (lease_lookup_failed)'));
assert(!identityStatus.text().includes('isc'));
assert(!search.properties.disabled);
assert.equal(rows.children.length, 2);
assert.equal(rows.children[0].children[1].children[0].text(), 'Example Laptop <script>');
function filter(value) { search.val(value); search.events.input(); }
for (const value of [' LAPTOP ', '<script>', 'AA:BB:CC:DD:EE:01', '192.0.2.7', '[desk]', 'KEA',
                     'EXAMPLE B', '192.0.2.4', 'Guest_100%', 'radio2']) {
    filter(value); assert.equal(rows.children.length, 1, value);
    assert(summary.text().startsWith('1 of 2'), value);
}
filter('.*'); assert(summary.text().startsWith('0 of 2'));
assert.equal(rows.children[0].children[0].text(), 'No clients match the text filter.');
filter('laptop'); refresh();
requests[1]({status: 'ok', clients: [clients[1]]});
assert.equal(identityStatus.text(), '');
assert(summary.text().startsWith('0 of 1'));
assert.equal(search.val(), 'laptop');
refresh(); requests[2]({status: 'error'});
assert(status.text().includes('stale'));
assert(summary.text().startsWith('0 of 1'));
filter(''); assert.equal(rows.children.length, 1);
assert(rows.children[0].children.length === 6);
refresh(); requests[3]({status: 'ok', clients: []});
assert.equal(rows.children[0].children[0].text(), 'No Wi-Fi clients are currently connected.');
assert.equal(requests.length, 4); // Filtering itself makes no API request.
'''
        subprocess.run(['node', '-e', code], check=True, capture_output=True, text=True)
