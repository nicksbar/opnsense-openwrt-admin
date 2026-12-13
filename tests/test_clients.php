<?php
namespace OPNsense\Base { class ApiControllerBase {} }
namespace OPNsense\Core {
    class Config {
        public static string $xml = '<opnsense/>';
        public static bool $fail = false;
        public static function getInstance() { return new self(); }
        public function object() {
            if (self::$fail) { throw new \RuntimeException('synthetic-private-value'); }
            return new \SimpleXMLElement(self::$xml);
        }
    }
    class Backend {
        public static bool $fail = false;
        public static array $calls = [];
        public static array $responses = [];
        public function configdpRun($action) {
            if (!in_array($action, ['kea list leases4','dnsmasq list leases'], true)) {
                throw new \Exception('Unexpected backend action');
            }
            self::$calls[] = $action;
            if (self::$fail) { throw new \Exception('synthetic-private-value'); }
            return self::$responses[$action] ?? '{"records":[]}';
        }
    }
}
namespace OPNsense\OpenWrtAdmin {
    class Logger {
        public static array $warnings = [];
        public static function warning($event, $data) { self::$warnings[] = [$event,$data]; }
    }
    class BrokerClient {
        public static bool $fail = false;
        public function clients() {
            if (self::$fail) { return ['body'=>['status'=>'error','clients'=>[]]]; }
            return ['body'=>['clients'=>[
                ['client_mac'=>'AA-BB-CC-DD-EE-FF','router_uuid'=>'ap1','network_name'=>'test'],
                ['client_mac'=>'aa:bb:cc:dd:ee:02','router_uuid'=>'ap2','ip_address'=>'192.0.2.8']
            ]]];
        }
    }
}
namespace {
    require $argv[1] . '/DhcpHelper.php';
    $iscPath = $argv[1] . '/synthetic.leases';
    $source = file_get_contents($argv[1] . '/ServiceController.php');
    if (substr_count($source, "'/var/dhcpd/var/db/dhcpd.leases'") !== 1) {
        throw new \Exception('ISC fixture path transformation changed');
    }
    file_put_contents($argv[1] . '/ServiceController.fixture.php',
        str_replace("'/var/dhcpd/var/db/dhcpd.leases'", var_export($iscPath,true), $source));
    require $argv[1] . '/ServiceController.fixture.php';
    function check($condition) { if (!$condition) { throw new \Exception('Client regression failed'); } }
    function clients($xml, $responses = []) {
        \OPNsense\Core\Config::$xml = $xml;
        \OPNsense\Core\Backend::$responses = $responses;
        \OPNsense\Core\Backend::$calls = [];
        $r = (new \OPNsense\OpenWrtAdmin\Api\ServiceController())->clientsAction();
        check($r['status'] === 'ok' && count($r['clients']) === 2);
        return $r;
    }
    $keaConfig = '<opnsense><OPNsense><Kea><dhcp4><general><enabled>1</enabled></general></dhcp4></Kea></OPNsense></opnsense>';
    $dnsConfig = '<opnsense><dnsmasq><enable>1</enable><dhcp_ranges><start_addr>192.0.2.10</start_addr></dhcp_ranges></dnsmasq></opnsense>';
    $lease = ['hwaddr'=>'aa:bb:cc:dd:ee:ff','address'=>'192.0.2.7','hostname'=>'example',
              'state'=>0,'expire'=>time()+3600];
    $kea = json_encode(['records'=>[$lease,array_replace($lease, [
        'hwaddr'=>'aa:bb:cc:dd:ee:01','address'=>'192.0.2.8','hostname'=>'not-associated'])]]);
    file_put_contents($iscPath, 'lease 192.0.2.7 { binding state active; ends never; hardware ethernet aa:bb:cc:dd:ee:ff; client-hostname "stale ISC"; }');
    $r = clients($keaConfig, ['kea list leases4'=>$kea]);
    check(\OPNsense\Core\Backend::$calls === ['kea list leases4']);
    $byMac = array_column($r['clients'], null, 'mac');
    $known = $byMac['aa:bb:cc:dd:ee:ff'];
    check($known['hostname'] === 'example' && $known['identity_source'] === 'kea'
        && $known['hostname_source'] === 'kea' && $known['ip_address_source'] === 'kea'
        && $known['ip_address'] === '192.0.2.7' && $known['lease_expires_at']
        && $known['identity_checked_at']);
    check($byMac['aa:bb:cc:dd:ee:02']['hostname'] === '');
    check($byMac['aa:bb:cc:dd:ee:02']['ip_address_source'] === 'ap_observation');
    check(array_column($r['identity_sources'], 'status','source')['kea'] === 'ok');

    $staticConfig = '<opnsense><dhcpd><lan><staticmap><mac>AA-BB-CC-DD-EE-FF</mac><hostname>static-name</hostname><descr>desk</descr><ipaddr>192.0.2.7</ipaddr></staticmap></lan></dhcpd></opnsense>';
    $r = clients($staticConfig);
    check(\OPNsense\Core\Backend::$calls === []);
    $known = array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff'];
    check($known['identity_source'] === 'static_map' && $known['lease_expires_at'] === null);
    $r = clients('<opnsense/>');
    check(\OPNsense\Core\Backend::$calls === []);
    check(array_column($r['clients'],'identity_source') === ['unknown','unknown']);

    $mixedStatic = str_replace('</opnsense>', substr($staticConfig,10,-11).'</opnsense>', $keaConfig);
    $r = clients($mixedStatic, ['kea list leases4'=>json_encode(['records'=>[array_replace($lease,['hostname'=>''])]])]);
    $known = array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff'];
    check($known['hostname'] === 'static-name' && $known['hostname_source'] === 'static_map'
        && $known['ip_address_source'] === 'kea' && $known['lease_expires_at']);
    $r = clients(str_replace('<ipaddr>192.0.2.7</ipaddr>','<ipaddr>192.0.2.99</ipaddr>',$mixedStatic),
        ['kea list leases4'=>json_encode(['records'=>[array_replace($lease,['hostname'=>''])]])]);
    check(array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff']['hostname'] === '');
    check(array_column($r['identity_sources'],'status','source')['static_configuration'] === 'partial');
    \OPNsense\Core\Backend::$fail = true;
    $r = clients($mixedStatic);
    check(array_column($r['identity_sources'],'status','source')['kea'] === 'error');
    check(array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff']['hostname'] === 'static-name');
    \OPNsense\Core\Backend::$fail = false;
    $r = clients($keaConfig, ['kea list leases4'=>'not JSON']);
    check(array_column($r['identity_sources'],'status','source')['kea'] === 'error');
    check(array_column($r['clients'],'hostname') === ['','']);
    $r = clients($keaConfig, ['kea list leases4'=>json_encode(['records'=>[
        $lease,array_replace($lease,['hwaddr'=>['invalid']])]])]);
    check(array_column($r['identity_sources'],'status','source')['kea'] === 'partial');
    check(array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff']['hostname'] === 'example');

    $r = clients($dnsConfig, ['dnsmasq list leases'=>json_encode(['records'=>[array_diff_key($lease,['state'=>true])]])]);
    check(\OPNsense\Core\Backend::$calls === ['dnsmasq list leases']);
    check(array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff']['identity_source'] === 'dnsmasq');
    $both = str_replace('</opnsense>',substr($dnsConfig,10,-11).'</opnsense>',$keaConfig);
    $r = clients($both, ['kea list leases4'=>$kea, 'dnsmasq list leases'=>json_encode(['records'=>[
        array_replace($lease,['address'=>'192.0.2.99','hostname'=>'conflict'])]])]);
    check(array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff']['hostname'] === '');
    check(array_column($r['identity_sources'],'status','source')['identity_merge'] === 'partial');

    file_put_contents($iscPath, 'lease 192.0.2.7 { binding state active; ends 4 '.gmdate('Y/m/d H:i:s',time()+3600).'; hardware ethernet aa:bb:cc:dd:ee:ff; client-hostname "isc-name"; }');
    $iscConfig = '<opnsense><dhcpd><lan><enable/></lan></dhcpd></opnsense>';
    $r = clients($iscConfig);
    check(\OPNsense\Core\Backend::$calls === []);
    check(array_column($r['clients'],null,'mac')['aa:bb:cc:dd:ee:ff']['identity_source'] === 'isc');
    unlink($iscPath);
    $r = clients($iscConfig);
    check(array_column($r['identity_sources'],'status','source')['isc'] === 'error');

    \OPNsense\Core\Config::$fail = true;
    $r = clients($keaConfig);
    check(\OPNsense\Core\Backend::$calls === []);
    check($r['identity_sources'][0]['reason'] === 'configuration_unavailable');
    check(strpos(json_encode(\OPNsense\OpenWrtAdmin\Logger::$warnings),'synthetic-private-value') === false);
    \OPNsense\OpenWrtAdmin\BrokerClient::$fail = true;
    $r = (new \OPNsense\OpenWrtAdmin\Api\ServiceController())->clientsAction();
    check($r['status'] === 'error' && !isset($r['clients']));
    echo "Client controller checks passed\n";
}
