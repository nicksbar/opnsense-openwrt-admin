<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin;

/**
 * Shared helpers for reading DHCP configuration data from OPNsense's config.xml.
 */
class DhcpHelper
{
    /**
     * Parse OPNsense's supported "kea list leases4" configd result.
     * IPv4 hints only; leases NEVER create wireless associations.
     */
    public static function keaLeaseHints(string $json, ?int $now = null): array
    {
        $maps = ['by_mac' => [], 'by_address' => []];
        $payload = json_decode($json, true);
        if (!is_array($payload) || !is_array($payload['records'] ?? null)) {
            return $maps;
        }
        $now = $now ?? time();
        foreach ($payload['records'] as $row) {
            if (!is_array($row) || ($row['state'] ?? null) !== 0
                || !is_int($row['expire'] ?? null) || $row['expire'] <= $now) {
                continue;
            }
            $mac = self::normalizeMac((string)($row['hwaddr'] ?? ''));
            $ip = (string)($row['address'] ?? '');
            if ($mac === '' || !filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)) {
                continue;
            }
            $hostname = is_string($row['hostname'] ?? null) ? trim($row['hostname']) : '';
            // Strip controls and bound client-provided display strings; UI also uses .text().
            $hostname = substr(preg_replace('/[\x00-\x1f\x7f]/', '', $hostname), 0, 253);
            $entry = ['hostname' => $hostname, 'description' => '', 'ip_address' => $ip,
                      'source' => 'kea', 'lease_expires_at' => $row['expire']];
            // A MAC can have multiple leases. Prefer the newest expiration deterministically.
            if (!isset($maps['by_mac'][$mac]) ||
                $entry['lease_expires_at'] > $maps['by_mac'][$mac]['lease_expires_at']) {
                $maps['by_mac'][$mac] = $entry;
            }
            $maps['by_address'][$ip] = $entry;
        }
        return $maps;
    }

    public static function normalizeMac(string $mac): string
    {
        $mac = strtolower(str_replace('-', ':', trim($mac)));
        return preg_match('/^[0-9a-f]{2}(:[0-9a-f]{2}){5}$/D', $mac) ? $mac : '';
    }

    private const CONFIG_PATH = '/conf/config.xml';

    /**
     * Returns a map of lowercased IP address => description string, sourced from
     * DHCP static-map entries in config.xml.  Entries without both an address and
     * a description are skipped.  The first entry seen for a given address wins.
     *
     * @return array<string, string>
     */
    public static function descriptionsByAddress(): array
    {
        $descriptions = [];
        $config = self::loadDhcpConfig();
        if ($config === null) {
            return $descriptions;
        }

        foreach ($config->dhcpd->children() as $interfaceNode) {
            foreach ($interfaceNode->staticmap as $staticmap) {
                $address = trim((string)$staticmap->ipaddr);
                $description = trim((string)$staticmap->descr);
                if ($address !== '' && $description !== '') {
                    $key = strtolower($address);
                    if (!isset($descriptions[$key])) {
                        $descriptions[$key] = $description;
                    }
                }
            }
        }

        return $descriptions;
    }

    /**
     * Returns a map of lowercased MAC address => static-map metadata array.
     * Each entry contains 'hostname', 'description', and 'ip_address' keys.
     * This is used when a full static-map record is needed, not just the description.
     *
     * @return array<string, array{hostname: string, description: string, ip_address: string}>
     */
    public static function staticMapsByMac(): array
    {
        $maps = [];
        $config = self::loadDhcpConfig();
        if ($config === null) {
            return $maps;
        }

        foreach ($config->dhcpd->children() as $interfaceNode) {
            foreach ($interfaceNode->staticmap as $staticmap) {
                $mac = strtolower(trim((string)$staticmap->mac));
                if ($mac === '') {
                    continue;
                }
                if (!isset($maps[$mac])) {
                    $maps[$mac] = [
                        'hostname'    => trim((string)$staticmap->hostname),
                        'description' => trim((string)$staticmap->descr),
                        'ip_address'  => trim((string)$staticmap->ipaddr),
                    ];
                }
            }
        }

        return $maps;
    }

    /**
     * Loads and returns the <dhcpd> portion of config.xml as a SimpleXML object,
     * or null if the file is unavailable or does not contain a <dhcpd> node.
     */
    private static function loadDhcpConfig(): ?\SimpleXMLElement
    {
        if (!is_file(self::CONFIG_PATH) || !is_readable(self::CONFIG_PATH)) {
            return null;
        }

        libxml_use_internal_errors(true);
        $config = simplexml_load_file(self::CONFIG_PATH);
        if ($config === false || !isset($config->dhcpd)) {
            return null;
        }

        return $config;
    }
}
