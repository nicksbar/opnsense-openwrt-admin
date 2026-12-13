<?php
namespace OPNsense\Core {
    class Backend {
        public static $reply = '{"status":"ok"}';
        public static $calls = [];
        public function configdRun($action) {
            self::$calls[] = $action;
            if (self::$reply === null) { throw new \Exception('SYNTHETIC_SECRET'); }
            return self::$reply;
        }
    }
}
namespace {
    require $argv[1];
    use OPNsense\OpenWrtAdmin\RuntimeConfig;
    use OPNsense\Core\Backend;
    function check($ok) { if (!$ok) { throw new \Exception('Runtime configuration regression'); } }
    foreach (['saved', 'deleted'] as $status) {
        check(RuntimeConfig::afterSave(['result'=>$status])['runtime_config'] === 'ok');
    }
    check(Backend::$calls === ['openwrtadmin generate-config','openwrtadmin generate-config']);
    check(RuntimeConfig::afterSave(['result'=>'failed']) === ['result'=>'failed']);
    check(count(Backend::$calls) === 2);
    foreach ([null, 'SYNTHETIC_SECRET', '{}', '{"status":"error"}', '{"status":true}'] as $failure) {
        Backend::$reply = $failure;
        $result = RuntimeConfig::afterSave(['result'=>'saved', 'uuid'=>'synthetic']);
        check($result['result'] === 'failed' && $result['saved'] === true);
        check($result['uuid'] === 'synthetic');
        check(strpos(json_encode($result), 'SYNTHETIC_SECRET') === false);
    }
    echo "PASS: fixed runtime configuration action and saved-but-unavailable failures\n";
}
