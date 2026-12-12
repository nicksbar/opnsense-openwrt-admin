<?php
/* Synthetic controller tests: no real configd or filesystem operations. */
namespace OPNsense\Base {
    class ApiControllerBase { public $request; }
}
namespace OPNsense\Core {
    class Backend {
        public static string $reply = '';
        public static int $calls = 0;
        public function configdRun($command) {
            if ($command !== 'openwrtadmin logging-preview') { throw new \Exception('unexpected command'); }
            self::$calls++;
            return self::$reply;
        }
    }
}
namespace {
    require $argv[1];
    class PreviewRequest {
        public bool $post = true;
        public function isPost() { return $this->post; }
    }
    function check($condition, $message) {
        if (!$condition) { throw new \RuntimeException($message); }
    }
    $controller = new \OPNsense\OpenWrtAdmin\Api\LoggingController();
    $controller->request = new PreviewRequest();
    $controller->request->post = false;
    check($controller->previewAction()['status'] === 'error', 'GET refused');
    check(\OPNsense\Core\Backend::$calls === 0, 'GET must not execute configd');
    $controller->request->post = true;
    foreach (['not json SECRET', '{}', str_repeat('x', 1048577)] as $reply) {
        \OPNsense\Core\Backend::$reply = $reply;
        $result = $controller->previewAction();
        check($result['status'] === 'error', 'bad backend response refused');
        check(strpos(json_encode($result), 'SECRET') === false, 'no raw output leak');
    }
    \OPNsense\Core\Backend::$reply = json_encode([
        'schema_version' => 1, 'preview_only' => true, 'routers' => [],
        'activation_available' => true, 'forwarding_available' => true,
        'delivery_test_available' => true
    ]);
    $result = $controller->previewAction();
    check($result['status'] === 'ok', 'valid preview accepted');
    foreach (['activation_available', 'forwarding_available', 'delivery_test_available'] as $key) {
        check($result['plan'][$key] === false, 'mutation capability must remain disabled');
    }
    echo "PASS: controller method gate, fixed command, invalid/oversized JSON, secret-safe errors and capability guards\n";
}
