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
check(D::keaLeaseHints('not json')['by_mac'] === []);
check(D::keaLeaseHints('{"records":null}')['by_mac'] === []);
foreach ([
    ['state'=>1], ['expire'=>999], ['expire'=>1000], ['expire'=>'2000'],
    ['hwaddr'=>'nope'], ['address'=>'::1'], ['address'=>'bad'], ['state'=>null]
] as $patch) { check($parse([array_replace($lease,$patch)])['by_mac'] === []); }
$r=$parse([$lease,array_replace($lease,['expire'=>3000,'hostname'=>'new'])]);
check($r['by_mac']['aa:bb:cc:dd:ee:ff']['hostname'] === 'new');
$r=$parse([array_replace($lease,['hostname'=>"abc\n<script>"])]);
check($r['by_mac']['aa:bb:cc:dd:ee:ff']['hostname'] === 'abc<script>');
check(D::normalizeMac('invalid') === '');
check(D::normalizeMac(' AA:BB:CC:DD:EE:FF ') === 'aa:bb:cc:dd:ee:ff');
echo "DHCP parser checks passed\n";
