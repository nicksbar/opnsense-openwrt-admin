<?php
/* SPDX-License-Identifier: BSD-2-Clause */
// Native-only acceptance. No action is dispatched and no backend is invoked.
// All accounts, sessions, models, caches and backups are synthetic / temporary.
$root = $argv[1] ?? '';
if (!preg_match('#^/tmp/owa-boundary-[a-zA-Z0-9_-]+$#D', $root) || !is_dir($root)) {
    throw new RuntimeException('An existing private /tmp/owa-boundary-* directory is required');
}
if (is_link($root) || (fileperms($root) & 077) !== 0 || fileowner($root) !== posix_geteuid()) {
    throw new RuntimeException('Native fixture directory must be private and owned by the caller');
}
$config = require '/usr/local/opnsense/mvc/app/config/config.php';
require '/usr/local/opnsense/mvc/app/config/loader.php';
foreach (['configDir', 'tempDir', 'cacheDir'] as $field) {
    $config->update('application.' . $field, $root);
}
$config->update('globals.simulate_mode', true);
ini_set('session.save_path', $root);
session_start();
$xml = '<opnsense><system><webgui><protocol>https</protocol></webgui>'
    . '<user><name>fixture-denied</name><uid>50001</uid></user>'
    . '<user><name>fixture-operator</name><uid>50002</uid><priv>page-services-openwrtadmin</priv></user>'
    . '</system><OPNsense><OpenWrtAdmin><settings><poll_interval_seconds>60</poll_interval_seconds>'
    . '</settings></OpenWrtAdmin></OPNsense></opnsense>';
file_put_contents($root . '/config.xml', $xml);
chmod($root . '/config.xml', 0600);
$cnf = \OPNsense\Core\Config::getInstance();
$cases = 0;
$controllers = ['General' => 'get', 'Settings' => 'searchRouter', 'Service' => 'status',
    'Policy' => 'request', 'Logging' => 'status'];
foreach ($controllers as $family => $action) {
    foreach (['anonymous', 'restricted', 'missing-csrf', 'invalid-csrf', 'operator'] as $scenario) {
        $_SESSION = [];
        $_SERVER['REQUEST_URI'] = '/api/openwrtadmin/' . strtolower($family) . '/' . $action;
        $_SERVER['REMOTE_ADDR'] = '127.0.0.1';
        $_SERVER['REQUEST_METHOD'] = 'POST';
        $_SERVER['HTTP_X_CSRFTOKEN'] = $scenario === 'missing-csrf' ? '' :
            ($scenario === 'invalid-csrf' ? 'wrong-token' : 'fixture-token');
        $_POST = [];
        if ($scenario !== 'anonymous') {
            $_SESSION['Username'] = $scenario === 'restricted' ? 'fixture-denied' : 'fixture-operator';
            $_SESSION['last_access'] = time();
            $_SESSION['$PHALCON/CSRF$'] = 'fixture-token';
            $_SESSION['$PHALCON/CSRF/KEY$'] = 'fixture-key';
        }
        $class = '\\OPNsense\\OpenWrtAdmin\\Api\\' . $family . 'Controller';
        $controller = new $class();
        $controller->session = new \OPNsense\Mvc\Session();
        $controller->request = new \OPNsense\Mvc\Request();
        $controller->response = new \OPNsense\Mvc\Response();
        $controller->security = new \OPNsense\Mvc\Security($controller->session, $controller->request);
        $result = $controller->beforeExecuteRoute(null);
        $expected = $scenario === 'anonymous' ? 401 : 403;
        if ($scenario === 'operator') {
            if ($result === false || ($controller->response->getStatusCode() ?? 200) >= 400) {
                throw new RuntimeException($family . ': authorized control rejected');
            }
        } elseif ($result !== false || $controller->response->getStatusCode() !== $expected) {
            throw new RuntimeException($family . ': denial failed for ' . $scenario);
        }
        ++$cases;
    }
}
// Real model serialization and native save/restore against ONLY the temporary file.
$model = new \OPNsense\OpenWrtAdmin\OpenWrtAdmin();
$model->settings->poll_interval_seconds = '61';
if (!$model->serializeToConfig()) {
    throw new RuntimeException('Native model serialization failed');
}
$cnf->save(null, false);
$saved = simplexml_load_file($root . '/config.xml');
if ((string)$saved->OPNsense->OpenWrtAdmin->settings->poll_interval_seconds !== '61') {
    throw new RuntimeException('Model save did not persist');
}
copy($root . '/config.xml', $root . '/saved.xml');
file_put_contents($root . '/restore.xml', $xml);
$cnf->restoreBackup($root . '/restore.xml');
$cnf->forceReload($root . '/config.xml');
$model = new \OPNsense\OpenWrtAdmin\OpenWrtAdmin();
if ((string)$model->settings->poll_interval_seconds !== '60') {
    throw new RuntimeException('Restored model not reloaded');
}
session_abort();
echo json_encode(['native_framework_cases' => $cases, 'synthetic_model_save_restore' => 'passed',
    'live_accounts_or_config_modified' => false, 'backend_actions_dispatched' => false]) . "\n";
