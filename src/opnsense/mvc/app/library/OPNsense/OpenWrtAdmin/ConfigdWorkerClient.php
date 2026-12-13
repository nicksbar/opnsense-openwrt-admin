<?php

/*
 * Copyright (C) 2026 OpenWrt Admin contributors
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin;

use OPNsense\Core\Backend;

/** Status-only prototype; no production controller uses this adapter yet. */
class ConfigdWorkerClient
{
    private const MAX_RESPONSE = 4096;

    public function status(): array
    {
        $failure = ['ok' => false, 'status' => 0, 'body' => null,
            'timed_out' => false, 'error' => 'Worker status unavailable.'];
        try {
            // No caller-controlled action, arguments, path or fallback transport.
            $raw = (new Backend())->configdRun('openwrtadminipc status', false, 5, 2);
            if (!is_string($raw) || strlen($raw) > self::MAX_RESPONSE) {
                return $failure;
            }
            $reply = json_decode($raw, true, 8, JSON_THROW_ON_ERROR);
            if (!is_array($reply) || ($reply['version'] ?? null) !== 1 || ($reply['ok'] ?? null) !== true) {
                return $failure;
            }
            $keys = array_keys($reply);
            sort($keys);
            if ($keys !== ['data', 'ok', 'version']) {
                return $failure;
            }
            $data = $reply['data'];
            if (!is_array($data)) {
                return $failure;
            }
            $keys = array_keys($data);
            sort($keys);
            if ($keys !== ['poll_running', 'status'] || $data['status'] !== 'ok' || !is_bool($data['poll_running'])) {
                return $failure;
            }
            return ['ok' => true, 'status' => 200, 'body' => $data,
                'timed_out' => false, 'error' => null];
        } catch (\Throwable $exception) {
            // Native configd timeout/denial details must not become UI secrets.
            // Failure does not identify timeout versus unavailable; never retry.
            return $failure;
        }
    }
}
