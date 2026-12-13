<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin\Api;

use OPNsense\Base\ApiMutableModelControllerBase;
use OPNsense\Core\Backend;
use OPNsense\OpenWrtAdmin\BrokerClient;
use OPNsense\OpenWrtAdmin\DhcpHelper;
use OPNsense\OpenWrtAdmin\Logger;
use OPNsense\OpenWrtAdmin\RuntimeConfig;
use OPNsense\OpenWrtAdmin\SshKeyStore;

class SettingsController extends ApiMutableModelControllerBase
{
    protected static $internalModelName = 'openwrtadmin';
    protected static $internalModelClass = 'OPNsense\OpenWrtAdmin\OpenWrtAdmin';
    private function formatGridStatus(?string $status): string
    {
        $status = trim((string)$status);
        if ($status === '') {
            return 'Unknown';
        }

        if (stripos($status, 'Healthy') === 0) {
            return 'ok';
        }
        if (stripos($status, 'Warning') === 0) {
            return 'warning';
        }
        if (stripos($status, 'Critical') === 0) {
            return 'critical';
        }

        return $status;
    }

    private function formatGridVersion(?string $version): string
    {
        $version = trim((string)$version);
        if ($version === '') {
            return 'N/A';
        }

        return preg_replace('/^OpenWrt\s+/i', '', $version) ?? $version;
    }

    private function formatGridHardware(?string $hardware): string
    {
        $hardware = trim((string)$hardware);
        return $hardware === '' ? 'Unknown' : $hardware;
    }

    public function searchRouterAction()
    {
        $result = $this->searchBase('routers.router', null, 'address');
        $groups=[];
        try {
            $catalog=(new BrokerClient())->policy('catalog')['body'] ?? [];
            foreach (($catalog['inventory'] ?? []) as $ap) { $groups[$ap['router_uuid']]=$ap['group']['name'] ?? ''; }
        } catch (\Throwable $error) { /* Inventory still loads while a broker restarts. */ }
        $runtimeRowsByUuid = [];
        $runtimeRowsByAddress = [];
        $rowsByUuid = [];
        $dhcpDescriptionsByAddress = DhcpHelper::descriptionsByAddress();
        $runtime = (new BrokerClient())->routers();
        if (!empty($runtime['ok']) && !empty($runtime['body']['routers']) && is_array($runtime['body']['routers'])) {
            foreach ($runtime['body']['routers'] as $row) {
                if (!empty($row['router_uuid'])) {
                    $runtimeRowsByUuid[$row['router_uuid']] = $row;
                }
                if (!empty($row['address'])) {
                    $runtimeRowsByAddress[strtolower((string)$row['address'])] = $row;
                }
            }
        }

        if (!empty($result['rows']) && is_array($result['rows'])) {
            foreach ($result['rows'] as $row) {
                $uuid = $row['uuid'] ?? $row['rowid'] ?? null;
                if ($uuid !== null) {
                    $rowsByUuid[$uuid] = $row;
                }
            }
            foreach ($result['rows'] as &$row) {
                $runtimeRow = null;
                $uuid = $row['uuid'] ?? $row['rowid'] ?? null;
                if ($uuid !== null && isset($runtimeRowsByUuid[$uuid])) {
                    $runtimeRow = $runtimeRowsByUuid[$uuid];
                } elseif (!empty($row['address'])) {
                    $addressKey = strtolower((string)$row['address']);
                    if (isset($runtimeRowsByAddress[$addressKey])) {
                        $runtimeRow = $runtimeRowsByAddress[$addressKey];
                    }
                }

                if (empty(trim((string)($row['description'] ?? ''))) && !empty($row['address'])) {
                    $addressKey = strtolower((string)$row['address']);
                    if (!empty($dhcpDescriptionsByAddress[$addressKey])) {
                        $row['description'] = $dhcpDescriptionsByAddress[$addressKey];
                    }
                }

                if ($runtimeRow !== null) {
                    $row['status'] = $this->formatGridStatus($runtimeRow['status_text'] ?? $row['status'] ?? '');
                    $row['version'] = $this->formatGridVersion($runtimeRow['version'] ?? $row['version'] ?? '');
                    $row['hardware'] = $this->formatGridHardware($runtimeRow['hardware_model'] ?? $row['hardware'] ?? '');
                }

                $row['policy_group']=$groups[$uuid] ?? '';
                unset($row['sync_status'],$row['sync_in_sync']);
            }
            unset($row);
        }

        return $result;
    }

    public function getRouterAction($uuid = null)
    {
        return $this->getBase('router', 'routers.router', $uuid);
    }

    private function reconcileLogging(array $result): array
    {
        $result = RuntimeConfig::afterSave($result);
        if (($result['result'] ?? null) === 'saved' || ($result['result'] ?? null) === 'deleted') {
            try {
                $reply = json_decode((string)(new Backend())->configdRun('openwrtadmin logging-reconcile'), true);
                $result['logging_reconcile'] = ($reply['status'] ?? null) === 'ok' ? 'ok' : 'needs_attention';
            } catch (\Throwable $error) {
                $result['logging_reconcile'] = 'needs_attention';
            }
        }
        return $result;
    }

    private function loggingEditGuard(string $uuid): ?array
    {
        try {
            $reply=json_decode((string)(new Backend())->configdRun('openwrtadmin logging-guard'),true);
            if (($reply['status'] ?? null) !== 'ok') {
                return ['result'=>'failed','message'=>'Logging status unavailable. Restore backend access before editing AP inventory.'];
            }
            if (in_array($uuid,$reply['managed'] ?? [],true)) {
                return ['result'=>'failed','message'=>'Restore this AP logging destination before editing or removing the AP.'];
            }
        } catch (\Throwable $error) {
            return ['result'=>'failed','message'=>'Logging status unavailable. Check backend installation.'];
        }
        return null;
    }

    public function addRouterAction()
    {
        $result = $this->addBase('router', 'routers.router');
        Logger::info('ui.router.add', [
            'result' => $result['result'] ?? null,
            'uuid' => $result['uuid'] ?? null,
        ]);
        return $this->reconcileLogging($result);
    }

    private function policyInventoryGuard(string $uuid, string $operation): ?array
    {
        try {
            $reply=(new BrokerClient())->policy('inventory_guard',['router_uuid'=>$uuid,'operation'=>$operation])['body'] ?? [];
            if (($reply['status'] ?? null)!=='ok') { return ['result'=>'failed','message'=>$reply['message'] ?? 'Configuration guard unavailable.']; }
        } catch (\Throwable $error) { return ['result'=>'failed','message'=>'Configuration guard unavailable.']; }
        return null;
    }

    public function setRouterAction($uuid)
    {
        if ($this->request->isPost()) {
            $posted=$this->request->getPost('router');
            $node=$this->getModel()->getNodeByReference('routers.router.' . $uuid);
            $identityChanged=false;
            if (is_array($posted) && $node!==null) {
                foreach (['address','ssh_username','ssh_key_ref'] as $field) {
                    if (array_key_exists($field,$posted) && (string)$posted[$field] !== (string)$node->$field) { $identityChanged=true; }
                }
            }
            if ($identityChanged) {
                if (($blocked=$this->policyInventoryGuard((string)$uuid,'edit'))!==null) { return $blocked; }
                if (($blocked=$this->loggingEditGuard((string)$uuid))!==null) { return $blocked; }
            }
        }
        $result=$this->setBase('router','routers.router',$uuid);
        return $this->reconcileLogging($result);
    }

    public function delRouterAction($uuid)
    {
        if ($this->request->isPost()) {
            if (($blocked=$this->policyInventoryGuard((string)$uuid,'delete'))!==null) { return $blocked; }
            if (($blocked=$this->loggingEditGuard((string)$uuid))!==null) { return $blocked; }
        }
        $result = $this->delBase('routers.router', $uuid);
        Logger::info('ui.router.delete', [
            'uuid' => (string)$uuid,
            'result' => $result['result'] ?? null,
        ]);
        return $this->reconcileLogging($result);
    }

    public function getSshPublicKeyAction()
    {
        $ref = (string)$this->request->get('ref');
        $key = SshKeyStore::fetch($ref);
        if ($key === null) {
            return [
                'status' => 'error',
                'message' => 'SSH public key not found.',
            ];
        }

        return [
            'status' => 'ok',
            'ref' => $key['ref'],
            'label' => $key['label'],
            'public_key' => $key['public_key'],
        ];
    }
}
