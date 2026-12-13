<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin;

class BrokerClient
{
    private const DEFAULT_TIMEOUT = 2.0;
    private const ACTION_TIMEOUT = 15.0;
    private const SYNC_TIMEOUT = 45.0;
    private const UPDATE_TIMEOUT = 900.0;

    private function request(string $method, string $path, ?array $payload = null, ?float $timeout = null): array
    {
        $failure = ['ok' => false, 'status' => 0, 'body' => null,
            'timed_out' => false, 'error' => 'Worker unavailable; inspect job status before retrying.'];
        $file = null;
        try {
            $id = bin2hex(random_bytes(16));
            $file = '/var/run/openwrtadmin-requests/' . $id;
            $raw = json_encode(['version' => 1, 'method' => $method, 'path' => $path,
                'payload' => $method === 'POST' ? (object)($payload ?? []) : null], JSON_THROW_ON_ERROR);
            if (strlen($raw) > 1048576) {
                return $failure;
            }
            $oldMask = umask(0077);
            try {
                $stream = @fopen($file, 'x');
            } finally {
                umask($oldMask);
            }
            if ($stream === false) {
                return $failure;
            }
            try {
                if (fwrite($stream, $raw) !== strlen($raw) || !fflush($stream)) {
                    return $failure;
                }
            } finally {
                fclose($stream);
            }
            // Only an opaque random identifier enters configd argv/logging.
            $raw = (new \OPNsense\Core\Backend())->configdpRun(
                'openwrtadmin management', [$id], false, 190, 2
            );
            if (!is_string($raw) || strlen($raw) > 16777216) {
                return $failure;
            }
            $reply = json_decode($raw, true, 128, JSON_THROW_ON_ERROR);
            if (!is_array($reply) || !is_bool($reply['ok'] ?? null) ||
                !is_int($reply['status'] ?? null) || !array_key_exists('body', $reply) ||
                !is_bool($reply['timed_out'] ?? null)) {
                return $failure;
            }
            return $reply;
        } catch (\Throwable $exception) {
            return $failure;
        } finally {
            if ($file !== null && file_exists($file)) {
                @unlink($file);
            }
        }
    }

    public function status(): array
    {
        return $this->request('GET', '/v1/status');
    }

    public function routers(): array
    {
        return $this->request('GET', '/v1/routers');
    }

    public function clients(): array
    {
        return $this->request('GET', '/v1/clients');
    }

    public function stats(array $filters): array
    {
        return $this->request('POST', '/v1/stats', $filters, self::ACTION_TIMEOUT);
    }

    public function pollNow(): array
    {
        return $this->request('POST', '/v1/poll-now');
    }

    public function routerActions(string $action, array $routers): array
    {
        $timeout = $action === 'sys_update' ? self::UPDATE_TIMEOUT : self::ACTION_TIMEOUT;
        return $this->request('POST', '/v1/router-actions', [
            'action' => $action,
            'routers' => array_values($routers),
        ], $timeout);
    }

    public function syncConfigs(array $routers): array
    {
        return $this->request('POST', '/v1/config-sync', [
            'routers' => array_values($routers),
        ], self::SYNC_TIMEOUT);
    }

    public function startSyncConfigs(array $routers): array
    {
        return $this->request('POST', '/v1/config-sync', [
            'routers' => array_values($routers),
            'async' => true,
        ], self::ACTION_TIMEOUT);
    }

    public function syncConfigJob(string $jobId): array
    {
        return $this->request('GET', '/v1/config-sync-job?job_id=' . rawurlencode($jobId), null, self::ACTION_TIMEOUT);
    }

    public function configBackups(string $routerUuid, string $configType): array
    {
        return $this->request(
            'GET',
            '/v1/config-backups?router_uuid=' . rawurlencode($routerUuid) . '&config_type=' . rawurlencode($configType)
        );
    }

    public function restoreConfigBackup(string $routerUuid, string $configType, string $contentHash): array
    {
        return $this->request('POST', '/v1/config-restore', [
            'router_uuid' => $routerUuid,
            'config_type' => $configType,
            'content_hash' => $contentHash,
        ], self::SYNC_TIMEOUT);
    }

    public function policy(string $action, array $data = []): array
    {
        // Private request spool; never put policy payloads in argv or logs.
        return $this->request('POST', '/v1/policy', ['action'=>$action,'data'=>(object)$data], 180.0);
    }

}
