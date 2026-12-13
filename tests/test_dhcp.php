<?php
require $argv[1] . '/DhcpHelper.php';
use OPNsense\OpenWrtAdmin\DhcpHelper as D;
function check($condition) { if (!$condition) { throw new Exception('DHCP regression failed'); } }
$lease = ['hwaddr'=>'AA-BB-CC-DD-EE-FF','address'=>'192.0.2.7','hostname'=>'example',
          'state'=>0,'expire'=>2000];
$parse = fn($rows) => D::keaLeaseHints(json_encode(['records'=>$rows]), 1000);
$r = $parse([$lease]);
check($r['by_mac']['aa:bb:cc:dd:ee:ff']['hostname'] === 'example');
check($r['by_mac']['aa:bb:cc:dd:ee:ff']['source'] === 'kea');
foreach (['not json', '{"records":null}', '{}', '{"records":{"row":{}}}'] as $invalid) {
    try { D::keaLeaseHints($invalid); throw new Exception('Malformed leases accepted'); }
    catch (InvalidArgumentException $expected) {}
}
foreach ([
    ['state'=>1], ['expire'=>999], ['expire'=>1000], ['expire'=>'2000'],
    ['hwaddr'=>'nope'], ['address'=>'::1'], ['address'=>'bad'], ['state'=>null]
] as $patch) { check($parse([array_replace($lease,$patch)])['by_mac'] === []); }
$r=$parse([$lease,array_replace($lease,['expire'=>3000,'hostname'=>'new'])]);
check($r['by_mac']['aa:bb:cc:dd:ee:ff']['hostname'] === 'new');
$first = array_replace($lease,['hostname'=>'first']);
$second = array_replace($lease,['hostname'=>'second']);
check($parse([$first,$second])['by_mac'] === $parse([$second,$first])['by_mac']);
$r=$parse([array_replace($lease,['hostname'=>"abc\n<script>"])]);
check($r['by_mac']['aa:bb:cc:dd:ee:ff']['hostname'] === 'abc<script>');
check(D::normalizeMac('invalid') === '');
check(D::normalizeMac(' AA:BB:CC:DD:EE:FF ') === 'aa:bb:cc:dd:ee:ff');
check($parse([array_replace($lease, ['state'=>null])])['rejected_records'] === 1);
$dns = D::dnsmasqLeaseHints(json_encode(['records'=>[
    array_diff_key(array_replace($lease, ['expire'=>0,'hostname'=>'*']), ['state'=>true]),
    ['expire'=>3000,'hwaddr'=>'aa:bb:cc:dd:ee:01','address'=>'2001:db8::7','hostname'=>'v6'],
]]), 1000);
check($dns['by_mac']['aa:bb:cc:dd:ee:ff']['source'] === 'dnsmasq');
check($dns['by_mac']['aa:bb:cc:dd:ee:ff']['hostname'] === '');
check($dns['by_mac']['aa:bb:cc:dd:ee:ff']['lease_expires_at'] === null);
check(count($dns['by_mac']) === 1);
check(D::dnsmasqLeaseHints(json_encode(['records'=>[array_replace($lease,['expire'=>1000])]]),1000)['by_mac'] === []);
check(strlen(D::displayText(str_repeat('x',300))) === 253);
check(D::displayText(["not a name"]) === '');
check(D::displayText("\xff") === '');
check(D::displayText(str_repeat("\u{00e9}",300)) === str_repeat("\u{00e9}",253));
check($parse([array_replace($lease,['hwaddr'=>['invalid']])])['rejected_records'] === 1);

$empty = new SimpleXMLElement('<opnsense/>');
check(D::configuredSources($empty) === []);
$config = new SimpleXMLElement('<opnsense><OPNsense><Kea><dhcp4><general><enabled>1</enabled></general></dhcp4></Kea></OPNsense><dhcpd><lan><enable/></lan><opt1><enable>0</enable></opt1></dhcpd><dnsmasq><enable>1</enable><dhcp_ranges><start_addr>192.0.2.10</start_addr></dhcp_ranges></dnsmasq></opnsense>');
check(D::configuredSources($config) === ['kea','isc','dnsmasq']);
check(D::configuredSources(new SimpleXMLElement('<opnsense><dnsmasq><enable>1</enable></dnsmasq><dhcpd><lan><enable>0</enable></lan></dhcpd></opnsense>')) === []);
check(D::configuredSources(new SimpleXMLElement('<opnsense><dnsmasq><enable>1</enable><dhcp_ranges><start_addr>2001:db8::1</start_addr></dhcp_ranges></dnsmasq></opnsense>')) === []);

$static = new SimpleXMLElement('<opnsense><dhcpd><lan><staticmap><mac>AA-BB-CC-DD-EE-FF</mac><hostname>example</hostname><ipaddr>192.0.2.7</ipaddr><descr>desk</descr></staticmap></lan></dhcpd></opnsense>');
check(D::staticHints($static)['by_mac']['aa:bb:cc:dd:ee:ff']['source'] === 'static_map');
$static->dhcpd->lan->addChild('staticmap');
$static->dhcpd->lan->staticmap[1]->addChild('mac','aa:bb:cc:dd:ee:ff');
$static->dhcpd->lan->staticmap[1]->addChild('hostname','different');
$static->dhcpd->lan->staticmap[1]->addChild('ipaddr','192.0.2.8');
check(D::staticHints($static)['by_mac'] === []);
check(D::staticHints($static)['rejected_records'] === 1);
$reservations = new SimpleXMLElement('<opnsense><OPNsense><Kea><dhcp4><general><enabled>1</enabled></general><reservations><reservation><hw_address>aa:bb:cc:dd:ee:ff</hw_address><hostname>reserved</hostname><ip_address>192.0.2.7</ip_address></reservation></reservations></dhcp4></Kea></OPNsense><dnsmasq><enable>1</enable><hosts><hwaddr>aa:bb:cc:dd:ee:01</hwaddr><host>dns-static</host><ip>192.0.2.8</ip></hosts></dnsmasq></opnsense>');
check(D::staticHints($reservations)['by_mac']['aa:bb:cc:dd:ee:ff']['source'] === 'kea_reservation');
check(D::staticHints($reservations)['by_mac']['aa:bb:cc:dd:ee:01']['source'] === 'dnsmasq_reservation');

$block = 'lease 192.0.2.7 { binding state active; ends 4 1970/01/01 00:33:20; hardware ethernet AA:BB:CC:DD:EE:FF; client-hostname "example"; }';
check(D::iscLeaseHints($block,1000)['by_mac']['aa:bb:cc:dd:ee:ff']['lease_expires_at'] === 2000);
check(D::iscLeaseHints($block,2000)['by_mac'] === []);
check(D::iscLeaseHints($block."\nlease 192.0.2.7 { binding state free; }",1000)['by_mac'] === []);
check(D::iscLeaseHints($block."\n".str_replace('AA:BB:CC:DD:EE:FF','aa:bb:cc:dd:ee:01',$block),1000)['by_mac']['aa:bb:cc:dd:ee:01']['hostname'] === 'example');
check(D::iscLeaseHints(str_replace('1970/01/01 00:33:20','1970/02/30 00:33:20',$block),1000)['rejected_records'] === 1);
check(D::iscLeaseHints(str_replace('ends 4 1970/01/01 00:33:20','ends never',$block),1000)['by_mac']['aa:bb:cc:dd:ee:ff']['lease_expires_at'] === null);
check(D::iscLeaseHints(str_replace('ends 4 1970/01/01 00:33:20','ends epoch 2000',$block),1000)['by_mac']['aa:bb:cc:dd:ee:ff']['lease_expires_at'] === 2000);
check(D::iscLeaseHints("# Synthetic header\nserver-duid \"synthetic\";\nauthoring-byte-order little-endian;\n".$block,1000)['rejected_records'] === 0);
foreach ([str_repeat('x',4*1024*1024+1), 'lease incomplete {', 'not a lease file',
          $block."\nlease incomplete {"] as $invalid) {
    try { D::iscLeaseHints($invalid); throw new Exception('Invalid ISC source accepted'); }
    catch (InvalidArgumentException $expected) {}
}
try { D::keaLeaseHints(json_encode(['records'=>array_fill(0,10001,$lease)])); throw new Exception('Lease row cap ignored'); }
catch (InvalidArgumentException $expected) {}
echo "DHCP parser checks passed\n";
