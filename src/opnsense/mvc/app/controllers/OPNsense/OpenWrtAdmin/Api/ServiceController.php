<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\Core\Backend;
use OPNsense\Core\Config;
use OPNsense\OpenWrtAdmin\BrokerClient;
use OPNsense\OpenWrtAdmin\DhcpHelper;
use OPNsense\OpenWrtAdmin\Logger;

class ServiceController extends ApiControllerBase
{
    private ?array $dhcpHints = null;
    private array $identitySources = [];

    private function brokerFailure(array $result, string $defaultMessage, bool $includeBackups = false): array
    {
        if (!empty($result['timed_out'])) {
            $message = 'The broker request timed out before it returned a result.';
        } elseif (!empty($result['error'])) {
            $message = $defaultMessage . ' ' . trim((string)$result['error']);
        } else {
            $message = $defaultMessage;
            if (!empty($result['status'])) {
                $message .= ' HTTP status: ' . (int)$result['status'] . '.';
            }
        }

        $response = ['status' => 'error', 'message' => $message];
        if ($includeBackups) {
            $response['backups'] = [];
        }
        return $response;
    }

    private function parseDhcpLeaseHints(): array
    {
        $leasePath = '/var/dhcpd/var/db/dhcpd.leases';
        if (!is_file($leasePath) || !is_readable($leasePath)) {
            throw new \RuntimeException('ISC leases unavailable');
        }

        $contents = @file_get_contents($leasePath, false, null, 0, 4 * 1024 * 1024 + 1);
        if (!is_string($contents)) {
            throw new \RuntimeException('ISC leases unreadable');
        }
        return DhcpHelper::iscLeaseHints($contents);
    }

    private function getDhcpHints(): array
    {
        if ($this->dhcpHints !== null) {
            return $this->dhcpHints;
        }

        $maps = ['by_mac' => []];
        $checkedAt = time();
        try {
            $config = Config::getInstance()->object();
            if (!$config instanceof \SimpleXMLElement) {
                throw new \UnexpectedValueException('Invalid DHCP configuration');
            }
            $enabled = DhcpHelper::configuredSources($config);
        } catch (\Throwable $error) {
            $this->identitySources[] = ['source' => 'configuration', 'status' => 'error',
                'reason' => 'configuration_unavailable', 'checked_at' => $checkedAt];
            Logger::warning('ui.clients.identity_unavailable', ['source' => 'configuration',
                'reason' => 'configuration_unavailable']);
            return $this->dhcpHints = $maps;
        }
        $conflicts = [];
        foreach (['kea', 'isc', 'dnsmasq'] as $source) {
            if (!in_array($source, $enabled, true)) {
                $this->identitySources[] = ['source' => $source, 'status' => 'disabled',
                    'reason' => 'not_configured', 'checked_at' => $checkedAt];
                continue;
            }
            try {
                if ($source === 'isc') {
                    $hints = $this->parseDhcpLeaseHints();
                } elseif ($source === 'kea') {
                    $hints = DhcpHelper::keaLeaseHints((string)(new Backend())->configdpRun('kea list leases4'), $checkedAt);
                } else {
                    $hints = DhcpHelper::dnsmasqLeaseHints((string)(new Backend())->configdpRun('dnsmasq list leases'), $checkedAt);
                }
                $partial = $hints['rejected_records'] > 0;
                $this->identitySources[] = ['source' => $source, 'status' => $partial ? 'partial' : 'ok',
                    'reason' => $partial ? 'invalid_records' : 'lookup_complete', 'checked_at' => $checkedAt];
                if ($partial) {
                    Logger::warning('ui.clients.identity_partial', ['source' => $source, 'reason' => 'invalid_records']);
                }
                foreach ($hints['by_mac'] as $mac => $entry) {
                    if (isset($conflicts[$mac])) {
                        continue;
                    }
                    $prior = $maps['by_mac'][$mac] ?? null;
                    if ($prior !== null && ($prior['ip_address'] !== $entry['ip_address']
                        || ($prior['hostname'] !== '' && $entry['hostname'] !== ''
                            && $prior['hostname'] !== $entry['hostname']))) {
                        unset($maps['by_mac'][$mac]);
                        $conflicts[$mac] = true;
                        continue;
                    }
                    if ($prior === null || ($prior['hostname'] === '' && $entry['hostname'] !== '')) {
                        $maps['by_mac'][$mac] = $entry;
                    }
                }
            } catch (\Throwable $error) {
                $this->identitySources[] = ['source' => $source, 'status' => 'error',
                    'reason' => 'lease_lookup_failed', 'checked_at' => $checkedAt];
                Logger::warning('ui.clients.identity_unavailable', ['source' => $source, 'reason' => 'lease_lookup_failed']);
            }
        }
        try {
            $static = DhcpHelper::staticHints($config);
        } catch (\InvalidArgumentException $error) {
            $static = ['by_mac' => [], 'rejected_records' => 1];
            Logger::warning('ui.clients.identity_unavailable', ['source' => 'static_configuration',
                'reason' => 'configuration_limit']);
        }
        foreach ($maps['by_mac'] as &$entry) {
            $entry['hostname_source'] = $entry['hostname'] !== '' ? $entry['source'] : 'unknown';
            $entry['ip_address_source'] = $entry['source'];
            $entry['description_source'] = 'unknown';
        }
        unset($entry);
        foreach ($static['by_mac'] as $mac => $entry) {
            if (isset($conflicts[$mac])) {
                continue;
            }
            $prior = $maps['by_mac'][$mac] ?? null;
            if ($prior !== null && $entry['ip_address'] !== '' && $prior['ip_address'] !== $entry['ip_address']) {
                $static['rejected_records']++;
                continue;
            }
            $combined = $prior ?? $entry;
            foreach (['hostname', 'description', 'ip_address'] as $field) {
                if ($prior === null || ($combined[$field] === '' && $entry[$field] !== '')) {
                    $combined[$field] = $entry[$field];
                    $combined[$field . '_source'] = $entry[$field] !== '' ? $entry['source'] : 'unknown';
                }
            }
            $maps['by_mac'][$mac] = $combined;
        }
        $staticPartial = $static['rejected_records'] > 0;
        $this->identitySources[] = ['source' => 'static_configuration', 'status' => $staticPartial ? 'partial' : 'ok',
            'reason' => $staticPartial ? 'invalid_or_conflicting_records' : 'lookup_complete', 'checked_at' => $checkedAt];
        if ($staticPartial || $conflicts) {
            $this->identitySources[] = ['source' => 'identity_merge', 'status' => 'partial',
                'reason' => 'invalid_or_conflicting_records', 'checked_at' => $checkedAt];
            Logger::warning('ui.clients.identity_partial', ['source' => 'identity_merge',
                'reason' => 'invalid_or_conflicting_records']);
        }
        foreach ($maps['by_mac'] as &$entry) {
            $entry['source'] = $entry['hostname'] !== '' ? $entry['hostname_source']
                : ($entry['description'] !== '' ? $entry['description_source'] : $entry['ip_address_source']);
            $entry['checked_at'] = $checkedAt;
        }
        unset($entry);
        return $this->dhcpHints = $maps;
    }

    public function startAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required'];
        }
        $status = trim((new Backend())->configdRun('openwrtadmin start'));
        Logger::info('ui.service.start', ['status' => $status]);
        return ['status' => $status];
    }

    public function stopAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required'];
        }
        $status = trim((new Backend())->configdRun('openwrtadmin stop'));
        Logger::info('ui.service.stop', ['status' => $status]);
        return ['status' => $status];
    }

    public function restartAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required'];
        }
        $status = trim((new Backend())->configdRun('openwrtadmin restart'));
        Logger::info('ui.service.restart', ['status' => $status]);
        return ['status' => $status];
    }

    public function statusAction()
    {
        $result = trim((new Backend())->configdRun('openwrtadmin status'));
        $broker = (new BrokerClient())->status();
        return [
            'service' => $result,
            'broker' => $broker,
        ];
    }

    public function pollNowAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required'];
        }
        $result = (new BrokerClient())->pollNow();
        Logger::info('ui.poll_now', [
            'ok' => $result['ok'] ?? false,
            'status' => $result['status'] ?? 0,
            'timed_out' => $result['timed_out'] ?? false,
            'error' => $result['error'] ?? null,
        ]);
        return $result['body'] ?? ['status' => 'error'];
    }

    public function routersAction()
    {
        return (new BrokerClient())->routers()['body'] ?? ['status' => 'error', 'routers' => []];
    }

    public function clientsAction()
    {
        $result = (new BrokerClient())->clients();
        if (empty($result['body']) || !is_array($result['body'])
            || ($result['body']['status'] ?? 'ok') !== 'ok') {
            return $this->brokerFailure($result, 'Broker request failed.');
        }

        $dhcpMaps = $this->getDhcpHints();
        $clientsByMac = [];

        foreach (($result['body']['clients'] ?? []) as $row) {
            if (!is_array($row)) {
                continue;
            }

            $mac = DhcpHelper::normalizeMac((string)($row['client_mac'] ?? ''));
            if ($mac === '') {
                continue;
            }

            $ipAddress = trim((string)($row['ip_address'] ?? ''));
            $dhcpHint = $dhcpMaps['by_mac'][$mac] ?? null;


            if (!isset($clientsByMac[$mac])) {
                $hostnameGuess = trim((string)($dhcpHint['hostname'] ?? ''));
                if ($hostnameGuess === '') {
                    $hostnameGuess = trim((string)($dhcpHint['description'] ?? ''));
                }

                $clientsByMac[$mac] = [
                    'mac' => $mac,
                    'hostname' => $hostnameGuess,
                    'identity_source' => $dhcpHint['source'] ?? ($dhcpHint ? 'dhcp' : 'unknown'),
                    'hostname_source' => $dhcpHint['hostname_source'] ?? 'unknown',
                    'description_source' => $dhcpHint['description_source'] ?? 'unknown',
                    'ip_address_source' => $ipAddress !== '' ? 'ap_observation' : ($dhcpHint['ip_address_source'] ?? 'unknown'),
                    'identity_checked_at' => $dhcpHint['checked_at'] ?? null,
                    'lease_expires_at' => $dhcpHint['lease_expires_at'] ?? null,
                    'description_guess' => trim((string)($dhcpHint['description'] ?? '')),
                    'ip_address' => $ipAddress !== '' ? $ipAddress : trim((string)($dhcpHint['ip_address'] ?? '')),
                    'associations' => [],
                ];
            } elseif ($clientsByMac[$mac]['ip_address'] === '' && $ipAddress !== '') {
                $clientsByMac[$mac]['ip_address'] = $ipAddress;
            }

            $apHostname = trim((string)($row['detected_hostname'] ?? ''));
            if ($apHostname === '') {
                $apHostname = trim((string)($row['configured_hostname'] ?? ''));
            }
            if ($apHostname === '') {
                $apHostname = trim((string)($row['router_address'] ?? ''));
            }

            $clientsByMac[$mac]['associations'][] = [
                'router_uuid' => trim((string)($row['router_uuid'] ?? '')),
                'ap_hostname' => $apHostname,
                'ap_address' => trim((string)($row['router_address'] ?? '')),
                'network_name' => trim((string)($row['network_name'] ?? '')),
                'radio_name' => trim((string)($row['radio_name'] ?? '')),
                'signal_dbm' => isset($row['signal_dbm']) ? (int)$row['signal_dbm'] : null,
                'rx_bytes' => isset($row['rx_bytes']) ? (int)$row['rx_bytes'] : null,
                'tx_bytes' => isset($row['tx_bytes']) ? (int)$row['tx_bytes'] : null,
                'rx_bps' => isset($row['rx_bps']) ? (int)$row['rx_bps'] : null,
                'tx_bps' => isset($row['tx_bps']) ? (int)$row['tx_bps'] : null,
                'connected_seconds' => isset($row['connected_seconds']) ? (int)$row['connected_seconds'] : null,
            ];
        }

        foreach ($clientsByMac as &$client) {
            usort($client['associations'], static function (array $left, array $right): int {
                $leftSignal = $left['signal_dbm'] ?? -999;
                $rightSignal = $right['signal_dbm'] ?? -999;
                if ($leftSignal !== $rightSignal) {
                    return $rightSignal <=> $leftSignal;
                }

                return strcmp((string)$left['ap_hostname'], (string)$right['ap_hostname']);
            });
        }
        unset($client);

        $clients = array_values($clientsByMac);
        usort($clients, static function (array $left, array $right): int {
            $leftKey = strtolower(trim((string)($left['hostname'] ?: $left['mac'])));
            $rightKey = strtolower(trim((string)($right['hostname'] ?: $right['mac'])));
            return $leftKey <=> $rightKey;
        });

        return [
            'status' => 'ok',
            'clients' => $clients,
            'identity_sources' => $this->identitySources,
        ];
    }

    public function statsAction()
    {
        $routers = $this->request->getPost('routers');
        if (!is_array($routers)) {
            $routers = $this->request->getQuery('routers');
        }
        if (!is_array($routers)) {
            $routers = $routers !== null ? [$routers] : [];
        }

        $networks = $this->request->getPost('networks');
        if (!is_array($networks)) {
            $networks = $this->request->getQuery('networks');
        }
        if (!is_array($networks)) {
            $networks = $networks !== null ? [$networks] : [];
        }

        $filters = [
            'start_at' => trim((string)($this->request->getPost('start_at') ?? $this->request->getQuery('start_at') ?? '')),
            'end_at' => trim((string)($this->request->getPost('end_at') ?? $this->request->getQuery('end_at') ?? '')),
            'routers' => array_values(array_filter(array_map('strval', $routers), static function (string $value): bool {
                return trim($value) !== '';
            })),
            'networks' => array_values(array_filter(array_map('strval', $networks), static function (string $value): bool {
                return trim($value) !== '';
            })),
        ];

        $result = (new BrokerClient())->stats($filters);
        if (!empty($result['body']) && is_array($result['body'])) {
            return $result['body'];
        }

        Logger::warning('ui.stats.broker_failure', [
            'http_status' => $result['status'] ?? 0,
            'timed_out' => $result['timed_out'] ?? false,
            'error' => $result['error'] ?? null,
        ]);
        return $this->brokerFailure($result, 'Broker request failed.');
    }

    private const ALLOWED_BULK_ACTIONS = ['reboot', 'radios_on', 'radios_off'];

    public function bulkActionAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required.'];
        }

        $action = trim((string)$this->request->getPost('action'));
        $routers = $this->request->getPost('routers');
        if (!is_array($routers)) {
            $routers = $routers !== null ? [$routers] : [];
        }

        if ($action === '') {
            return ['status' => 'error', 'message' => 'No action selected.'];
        }

        if (!in_array($action, self::ALLOWED_BULK_ACTIONS, true)) {
            return ['status' => 'error', 'message' => 'Unknown action.'];
        }

        $routerIds = array_values(array_filter(array_map('strval', $routers)));
        Logger::info('ui.bulk_action.request', [
            'action' => $action,
            'router_count' => count($routerIds),
            'router_ids' => $routerIds,
        ]);
        $client = new BrokerClient();
        if ($action === 'sync_configs') {
            $result = $client->startSyncConfigs($routerIds);
        } else {
            $result = $client->routerActions($action, $routerIds);
        }

        if (!empty($result['body']) && is_array($result['body'])) {
            Logger::info('ui.bulk_action.result', [
                'action' => $action,
                'status' => $result['body']['status'] ?? null,
                'successful' => $result['body']['successful'] ?? null,
                'failed' => $result['body']['failed'] ?? null,
                'changed' => $result['body']['changed'] ?? null,
            ]);
            return $result['body'];
        }

        Logger::error('ui.bulk_action.broker_failure', [
            'action' => $action,
            'http_status' => $result['status'] ?? 0,
            'timed_out' => $result['timed_out'] ?? false,
            'error' => $result['error'] ?? null,
        ]);
        return $this->brokerFailure($result, 'Broker request failed.');
    }

    public function syncJobAction()
    {
        $jobId = trim((string)$this->request->get('job_id'));
        if ($jobId === '') {
            return ['status' => 'error', 'message' => 'No job selected.'];
        }

        $result = (new BrokerClient())->syncConfigJob($jobId);
        if (!empty($result['body']) && is_array($result['body'])) {
            return $result['body'];
        }

        Logger::warning('ui.sync_job.broker_failure', [
            'job_id' => $jobId,
            'http_status' => $result['status'] ?? 0,
            'timed_out' => $result['timed_out'] ?? false,
            'error' => $result['error'] ?? null,
        ]);
        return $this->brokerFailure($result, 'Broker request failed.');
    }

    public function configBackupsAction()
    {
        $routerUuid = trim((string)$this->request->get('router_uuid'));
        $configType = trim((string)$this->request->get('config_type'));
        if ($routerUuid === '' || $configType === '') {
            return ['status' => 'error', 'message' => 'No router selected.', 'backups' => []];
        }

        $result = (new BrokerClient())->configBackups($routerUuid, $configType);
        if (!empty($result['body']) && is_array($result['body'])) {
            return $result['body'];
        }

        Logger::warning('ui.config_backups.broker_failure', [
            'router_uuid' => $routerUuid,
            'config_type' => $configType,
            'http_status' => $result['status'] ?? 0,
            'timed_out' => $result['timed_out'] ?? false,
            'error' => $result['error'] ?? null,
        ]);
        return $this->brokerFailure($result, 'Broker request failed.', true);
    }

    public function restoreConfigBackupAction()
    {
        return ['status'=>'error','message'=>'Legacy whole-file restore was retired. Use Configuration profiles and reviewed native applies.'];
    }


}
