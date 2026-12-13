<?php
namespace OPNsense\Core {
    class Backend {
        public static $response;
        public static $calls = [];
        public function configdRun($action, $detach, $timeout, $connectTimeout) {
            if ($detach !== false || $timeout !== 5 || $connectTimeout !== 2) {
                throw new \RuntimeException('Unbounded configd timeout');
            }
            self::$calls[] = $action;
            if (self::$response instanceof \Throwable) {
                throw self::$response;
            }
            return self::$response;
        }
    }
}
namespace {
    require $argv[1];
    $client = new \OPNsense\OpenWrtAdmin\ConfigdWorkerClient();
    $valid = '{"version":1,"ok":true,"data":{"status":"ok","poll_running":false}}';
    $cases = [$valid, '', 'null', '[]', 'invalid', str_repeat('x', 4097),
        '{"version":true,"ok":true,"data":{"status":"ok","poll_running":false}}',
        '{"version":1,"ok":false,"error":"unavailable"}',
        '{"version":1,"ok":true,"data":{"status":"ok","poll_running":1}}',
        '{"version":1,"ok":true,"data":{"status":"ok","poll_running":false,"secret":"hidden"}}',
        new \RuntimeException('hidden-secret')];
    foreach ($cases as $i => $response) {
        \OPNsense\Core\Backend::$response = $response;
        $result = $client->status();
        if ($result['ok'] !== ($i === 0) || str_contains(json_encode($result), 'hidden-secret')) {
            throw new \RuntimeException('Unexpected status adapter result');
        }
    }
    if (count(\OPNsense\Core\Backend::$calls) !== count($cases) ||
        array_unique(\OPNsense\Core\Backend::$calls) !== ['openwrtadminipc status']) {
        throw new \RuntimeException('Unexpected configd action or retry');
    }
    echo "PASS: fixed configd status adapter and failure gates (framework stub only)\n";
}
