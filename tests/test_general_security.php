<?php
namespace OPNsense\Base {
    class ApiMutableModelControllerBase {
        public $request;
        public $response;
        public $model;
        protected function getModel() { return $this->model; }
        protected function validate($node, $name) { return []; }
        protected function save($a, $b) { return ['result'=>'saved']; }
    }
}
namespace OPNsense\Core {
    class Config {
        public static function getInstance() { return new self(); }
        public function lock() {}
    }
}
namespace OPNsense\OpenWrtAdmin {
    class RuntimeConfig {
        public static function afterSave(array $result): array { return $result; }
    }
    class Logger {
        public static function info($a, $b) {}
        public static function warning($a, $b) {}
    }
}
namespace {
    require $argv[1];
    class SettingsNode {
        public $data = ['managed_private_key'=>'SYNTHETIC-PRIVATE-KEY',
                        'managed_public_key'=>'SYNTHETIC-PUBLIC-KEY', 'poll_interval_seconds'=>'60'];
        public function __get($name) { return $this->data[$name] ?? ''; }
        public function getNodes() { return $this->data; }
        public function setNodes($data) { $this->data = array_replace($this->data, $data); }
    }
    class Response {
        public $headers = [];
        public function setHeader($name, $value) { $this->headers[$name] = $value; }
    }
    class Request {
        public $posted;
        public $post = true;
        public function isPost() { return $this->post; }
        public function hasPost($name) { return true; }
        public function getPost($name) { return $this->posted; }
    }
    function check($ok) { if (!$ok) { throw new \Exception('General settings security regression'); } }
    $c = new \OPNsense\OpenWrtAdmin\Api\GeneralController();
    $c->model = (object)['settings'=>new SettingsNode()];
    $c->request = new Request();
    $c->response = new Response();
    $result = $c->getAction();
    check(!array_key_exists('managed_private_key', $result['settings']));
    check(strpos(json_encode($result), 'SYNTHETIC-PRIVATE') === false);
    check($result['settings']['managed_public_key'] === 'SYNTHETIC-PUBLIC-KEY');
    foreach (['', 'overwrite', null, ['bad']] as $value) {
        $c->request->posted = ['managed_private_key'=>$value, 'managed_public_key'=>'overwrite',
                              'poll_interval_seconds'=>'120'];
        check($c->setAction()['result'] === 'saved');
        check($c->model->settings->data['managed_private_key'] === 'SYNTHETIC-PRIVATE-KEY');
        check($c->model->settings->data['managed_public_key'] === 'SYNTHETIC-PUBLIC-KEY');
        check($c->model->settings->data['poll_interval_seconds'] === '120');
    }
    foreach ([null, 'bad', 1] as $value) {
        $c->request->posted = $value;
        check($c->setAction()['result'] === 'failed');
    }
    foreach ([['health_memory_warning'=>'10','health_memory_critical'=>'20'],
              ['health_disk_warning'=>'95','health_disk_critical'=>'85'],
              ['health_load_warning'=>'4','health_load_critical'=>'4'],
              ['health_stale_polls'=>'bad']] as $invalid) {
        $before=$c->model->settings->data;
        $c->request->posted=$invalid;
        check($c->setAction()['result']==='failed');
        check($c->model->settings->data===$before);
    }
    $c->request->posted=['health_memory_warning'=>'12','health_memory_critical'=>'5'];
    check($c->setAction()['result']==='saved');
    $revealed = $c->revealManagedPrivateKeyAction();
    check($revealed['result'] === 'ok');
    check($revealed['private_key'] === 'SYNTHETIC-PRIVATE-KEY');
    check($c->response->headers['Cache-Control'] === 'no-store');
    $c->model->settings->data['managed_private_key'] = '';
    check($c->revealManagedPrivateKeyAction()['result'] === 'failed');
    $c->request->post = false;
    check($c->revealManagedPrivateKeyAction()['result'] === 'failed');
    check($c->setAction()['result'] === 'failed');
    check($c->generateManagedKeypairAction()['result'] === 'failed');
    echo "General settings key-readback and preservation checks passed\n";
}
