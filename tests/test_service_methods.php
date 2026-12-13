<?php
namespace OPNsense\Base { class ApiControllerBase { public $request; } }
namespace OPNsense\Core { class Backend { public function __construct() { throw new \Exception('Unexpected backend access'); } } }
namespace OPNsense\OpenWrtAdmin { class BrokerClient { public function __construct() { throw new \Exception('Unexpected worker access'); } } }
namespace {
    require $argv[1];
    $controller = new \OPNsense\OpenWrtAdmin\Api\ServiceController();
    $controller->request = new class { public function isPost() { return false; } };
    foreach (['start', 'stop', 'restart', 'pollNow'] as $action) {
        $result = $controller->{$action . 'Action'}();
        if ($result !== ['status'=>'error', 'message'=>'POST required']) { throw new \Exception('Service method guard regression'); }
    }
    echo "PASS: GET service effects denied before configd or worker access (framework stub only)\n";
}
