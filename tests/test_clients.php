<?php
namespace OPNsense\Base { class ApiControllerBase {} }
namespace OPNsense\Core {
    class Backend {
        public static bool $fail = false;
        public function configdpRun($action) {
            if ($action !== 'kea list leases4') { throw new \Exception('Unexpected backend action'); }
            if (self::$fail) { throw new \Exception('Kea unavailable'); }
            return json_encode(['records'=>[
                ['hwaddr'=>'aa:bb:cc:dd:ee:ff','address'=>'192.0.2.7','hostname'=>'example',
                 'state'=>0,'expire'=>time()+3600],
                ['hwaddr'=>'aa:bb:cc:dd:ee:01','address'=>'192.0.2.8','hostname'=>'not-associated',
                 'state'=>0,'expire'=>time()+3600]
            ]]);
        }
    }
}
namespace OPNsense\OpenWrtAdmin {
    class Logger { public static function warning($event, $data) {} }
    class BrokerClient {
        public function clients() {
            return ['body'=>['clients'=>[
                ['client_mac'=>'AA-BB-CC-DD-EE-FF','router_uuid'=>'ap1','network_name'=>'test'],
                ['client_mac'=>'aa:bb:cc:dd:ee:02','router_uuid'=>'ap2','ip_address'=>'192.0.2.8']
            ]]];
        }
    }
}
namespace {
    require $argv[1] . '/DhcpHelper.php';
    require $argv[1] . '/ServiceController.php';
    $c = new \OPNsense\OpenWrtAdmin\Api\ServiceController();
    $r = $c->clientsAction();
    if ($r['status'] !== 'ok' || count($r['clients']) !== 2) { throw new \Exception('Invented or lost associations'); }
    $byMac = array_column($r['clients'], null, 'mac');
    $known = $byMac['aa:bb:cc:dd:ee:ff'];
    if ($known['hostname'] !== 'example' || $known['identity_source'] !== 'kea'
        || $known['ip_address'] !== '192.0.2.7' || !$known['lease_expires_at']) {
        throw new \Exception('Kea enrichment lost');
    }
    if ($byMac['aa:bb:cc:dd:ee:02']['hostname'] !== '') { throw new \Exception('IP reuse misidentified client'); }
    \OPNsense\Core\Backend::$fail = true;
    $r = (new \OPNsense\OpenWrtAdmin\Api\ServiceController())->clientsAction();
    if ($r['status'] !== 'ok' || count($r['clients']) !== 2) { throw new \Exception('Kea failure hid clients'); }
    echo "Client controller checks passed\n";
}
