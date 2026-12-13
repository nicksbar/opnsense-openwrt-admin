<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin\Api;

use OPNsense\Base\ApiMutableModelControllerBase;
use OPNsense\Core\Config;
use OPNsense\OpenWrtAdmin\Logger;
use OPNsense\OpenWrtAdmin\RuntimeConfig;
use OPNsense\OpenWrtAdmin\OpenWrtAdmin;
use OPNsense\OpenWrtAdmin\SshKeyStore;

class GeneralController extends ApiMutableModelControllerBase
{
    protected static $internalModelName = 'openwrtadmin';
    protected static $internalModelClass = 'OPNsense\OpenWrtAdmin\OpenWrtAdmin';

    public function getAction()
    {
        $settings = $this->getModel()->settings->getNodes();
        // Server-owned credential: never serialize it into browser/API responses.
        unset($settings['managed_private_key']);
        return ['settings' => $settings];
    }

    public function revealManagedPrivateKeyAction()
    {
        $this->response->setHeader('Cache-Control', 'no-store');
        $this->response->setHeader('Pragma', 'no-cache');
        if (!$this->request->isPost()) {
            return ['result' => 'failed', 'message' => 'POST required'];
        }
        // Explicit authenticated reveal only; ordinary getAction never returns it.
        $key = (string)$this->getModel()->settings->managed_private_key;
        if (trim($key) === '') {
            return ['result' => 'failed', 'message' => 'No managed private key configured.'];
        }
        return ['result' => 'ok', 'private_key' => $key];
    }

    public function setAction()
    {
        $result = ['result' => 'failed'];
        if ($this->request->isPost() && $this->request->hasPost('settings')) {
            $settings = $this->editableSettings($this->request->getPost('settings'));
            if ($settings === null) {
                return ['result' => 'failed', 'message' => 'Settings object required.'];
            }
            Config::getInstance()->lock();
            $mdl = $this->getModel();
            $healthError = $this->healthSettingsError($settings);
            if ($healthError !== null) { return ['result'=>'failed', 'message'=>$healthError]; }
            $mdl->settings->setNodes($settings);
            $result = $this->validate($mdl->settings, 'settings');
            if (empty($result['result'])) {
                $saveResult = $this->save(false, true);
                Logger::info('ui.settings.save', [
                    'result' => $saveResult['result'] ?? null,
                ]);
                return RuntimeConfig::afterSave($saveResult);
            }
        }
        Logger::warning('ui.settings.save_failed', [
            'result' => $result['result'] ?? null,
        ]);
        return $result;
    }

    private function editableSettings($settings): ?array
    {
        if (!is_array($settings)) {
            return null;
        }
        // The explicit generation action owns replacement; blank/stale forms must
        // not clear keys or replace a keypair while other settings are saved.
        unset($settings['managed_private_key'], $settings['managed_public_key']);
        return $settings;
    }

    private function healthSettingsError(array $posted): ?string
    {
        $defaults = ['health_memory_warning'=>20, 'health_memory_critical'=>10, 'health_disk_warning'=>85, 'health_disk_critical'=>95, 'health_load_warning'=>2, 'health_load_critical'=>4, 'health_stale_polls'=>3];
        $values = array_replace($defaults, $this->getModel()->settings->getNodes(), $posted);
        foreach ($defaults as $key=>$default) {
            if ($values[$key] === '') { $values[$key] = $default; }
            if (filter_var($values[$key], FILTER_VALIDATE_INT) === false) {
                return 'Health thresholds must be whole numbers.';
            }
        }
        foreach (['memory','disk','load'] as $metric) {
            $warn=(int)$values['health_'.$metric.'_warning'];
            $crit=(int)$values['health_'.$metric.'_critical'];
            if ($metric === 'memory' ? $crit >= $warn : $crit <= $warn) {
                return $metric === 'memory' ? 'Memory critical must be below warning.' : ucfirst($metric).' critical must exceed warning.';
            }
        }
        return null;
    }

    public function generateManagedKeypairAction()
    {
        if (!$this->request->isPost()) {
            return ['result' => 'failed', 'message' => 'POST required'];
        }

        Config::getInstance()->lock();
        $mdl = $this->getModel();

        $postedSettings = $this->request->getPost('settings');
        if (is_array($postedSettings)) {
            $editable = $this->editableSettings($postedSettings);
            $healthError = $this->healthSettingsError($editable);
            if ($healthError !== null) { return ['result'=>'failed', 'message'=>$healthError]; }
            $mdl->settings->setNodes($editable);
        }

        $comment = trim((string)$mdl->settings->managed_key_comment);
        if ($comment === '') {
            $comment = 'openwrt-admin@OPNsense';
            $mdl->settings->managed_key_comment = $comment;
        }

        $base = tempnam('/tmp', 'openwrtadmin_key_');
        if ($base === false) {
            Logger::error('ui.keypair.generate_failed', ['reason' => 'tempnam_failed']);
            return ['result' => 'failed', 'message' => 'Unable to allocate temporary key path.'];
        }
        @unlink($base);

        $cmd = sprintf(
            'ssh-keygen -q -t ed25519 -N %s -C %s -f %s 2>/dev/null',
            escapeshellarg(''),
            escapeshellarg($comment),
            escapeshellarg($base)
        );

        exec($cmd, $output, $returnCode);
        if ($returnCode !== 0 || !is_file($base) || !is_file($base . '.pub')) {
            @unlink($base);
            @unlink($base . '.pub');
            Logger::error('ui.keypair.generate_failed', ['reason' => 'ssh_keygen_failed', 'return_code' => $returnCode]);
            return ['result' => 'failed', 'message' => 'Failed to generate SSH keypair.'];
        }

        $privateKey = trim((string)file_get_contents($base));
        $publicKey = trim((string)file_get_contents($base . '.pub'));
        @unlink($base);
        @unlink($base . '.pub');

        $mdl->settings->managed_private_key = $privateKey;
        $mdl->settings->managed_public_key = $publicKey;

        $result = $this->validate($mdl->settings, 'settings');
        if (!empty($result['result'])) {
            Logger::warning('ui.keypair.generate_failed', ['reason' => 'validation_failed', 'result' => $result['result'] ?? null]);
            return $result;
        }

        $saveResult = $this->save(false, true);
        $saveResult['ssh_key_ref'] = SshKeyStore::MANAGED_KEY_REF;
        $saveResult['public_key'] = $publicKey;
        Logger::info('ui.keypair.generated', [
            'result' => $saveResult['result'] ?? null,
            'ssh_key_ref' => SshKeyStore::MANAGED_KEY_REF,
            'comment' => $comment,
        ]);
        return RuntimeConfig::afterSave($saveResult);
    }
}
