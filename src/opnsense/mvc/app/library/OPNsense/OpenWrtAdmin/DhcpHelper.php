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
        return self::jsonLeaseHints($json, 'kea', $now ?? time());
    }

    public static function dnsmasqLeaseHints(string $json, ?int $now = null): array
    {
        return self::jsonLeaseHints($json, 'dnsmasq', $now ?? time());
    }

    private static function jsonLeaseHints(string $json, string $source, int $now): array
    {
        $maps = ['by_mac' => [], 'by_address' => []];
        if (strlen($json) > 4 * 1024 * 1024) {
            throw new \InvalidArgumentException('Lease response exceeds limit');
        }
        $payload = json_decode($json, true);
        if (!is_array($payload) || !is_array($payload['records'] ?? null)
            || !array_is_list($payload['records']) || count($payload['records']) > 10000) {
            throw new \InvalidArgumentException('Invalid lease response');
        }
        $maps['rejected_records'] = 0;
        foreach ($payload['records'] as $row) {
            if (!is_array($row) || !is_int($row['expire'] ?? null) || $row['expire'] < 0
                || ($source === 'kea' && !is_int($row['state'] ?? null))) {
                $maps['rejected_records']++;
                continue;
            }
            if (($source === 'kea' && $row['state'] !== 0)
                || ($row['expire'] <= $now && !($source === 'dnsmasq' && $row['expire'] === 0))) {
                continue;
            }
            $mac = is_string($row['hwaddr'] ?? null) ? self::normalizeMac($row['hwaddr']) : '';
            $ip = is_string($row['address'] ?? null) ? $row['address'] : '';
            if ($mac === '' || !filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)) {
                if (!filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV6)) {
                    $maps['rejected_records']++;
                }
                continue;
            }
            $entry = ['hostname' => self::displayText($row['hostname'] ?? ''),
                      'description' => '', 'ip_address' => $ip,
                      'source' => $source, 'lease_expires_at' => $row['expire'] ?: null];
            self::preferLease($maps['by_mac'], $mac, $entry);
            $maps['by_address'][$ip] = $entry;
        }
        return $maps;
    }

    private static function preferLease(array &$maps, string $mac, array $entry): void
    {
        $old = $maps[$mac] ?? null;
        $rank = fn($row) => [$row['lease_expires_at'] ?? PHP_INT_MAX, $row['ip_address'], $row['hostname']];
        if ($old === null || $rank($entry) > $rank($old)) {
            $maps[$mac] = $entry;
        }
    }

    public static function displayText($value): string
    {
        if (!is_string($value) || !preg_match('//u', $value)) {
            return '';
        }
        $text = trim(preg_replace('/[\x00-\x1f\x7f]/u', '', $value));
        preg_match('/\A.{0,253}/us', $text, $match);
        return $text === '*' ? '' : $match[0];
    }

    public static function configuredSources(\SimpleXMLElement $config): array
    {
        $sources = [];
        if (isset($config->OPNsense->Kea->dhcp4->general->enabled)
            && (string)$config->OPNsense->Kea->dhcp4->general->enabled === '1') {
            $sources[] = 'kea';
        }
        foreach (isset($config->dhcpd) ? $config->dhcpd->children() : [] as $interface) {
            if (isset($interface->enable) && !in_array((string)$interface->enable, ['0', 'false'], true)) {
                $sources[] = 'isc';
                break;
            }
        }
        if (isset($config->dnsmasq->enable) && (string)$config->dnsmasq->enable === '1') {
            foreach ($config->dnsmasq->dhcp_ranges as $range) {
                if (filter_var((string)$range->start_addr, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)) {
                    $sources[] = 'dnsmasq';
                    break;
                }
            }
        }
        return $sources;
    }

    public static function iscLeaseHints(string $contents, ?int $now = null): array
    {
        if (strlen($contents) > 4 * 1024 * 1024) {
            throw new \InvalidArgumentException('Lease file exceeds limit');
        }
        $maps = ['by_mac' => [], 'by_address' => [], 'rejected_records' => 0];
        $now = $now ?? time();
        preg_match_all('/lease\s+([^\s]+)\s*\{([^{}]*)\}/s', $contents, $matches, PREG_SET_ORDER);
        $remainder = preg_replace('/lease\s+([^\s]+)\s*\{([^{}]*)\}/s', '', $contents);
        $remainder = preg_replace('/^\s*#.*$/m', '', $remainder);
        $remainder = preg_replace('/server-duid\s+"(?:[^"\\\\]|\\\\.)*"\s*;|authoring-byte-order\s+(?:little|big)-endian\s*;/s', '', $remainder);
        if (count($matches) > 10000 || trim($remainder) !== '') {
            throw new \InvalidArgumentException('Invalid ISC lease file');
        }
        foreach ($matches as $match) {
            $ip = $match[1];
            unset($maps['by_address'][$ip]); // The final block for an address is authoritative.
            $body = $match[2];
            if (!filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)
                || !preg_match('/binding\s+state\s+(\w+)\s*;/', $body, $state)) {
                $maps['rejected_records']++;
                continue;
            }
            if ($state[1] !== 'active') {
                continue;
            }
            $expires = null;
            if (preg_match('/ends\s+epoch\s+([0-9]{1,10})\s*;/', $body, $epoch)) {
                $expires = (int)$epoch[1];
                if ($expires <= $now) {
                    continue;
                }
            } elseif (!preg_match('/ends\s+never\s*;/', $body)) {
                if (!preg_match('/ends\s+\d\s+(\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}:\d{2})\s*;/', $body, $end)) {
                    $maps['rejected_records']++;
                    continue;
                }
                $date = \DateTimeImmutable::createFromFormat('!Y/m/d H:i:s', $end[1], new \DateTimeZone('UTC'));
                if (!$date || $date->format('Y/m/d H:i:s') !== $end[1]) {
                    $maps['rejected_records']++;
                    continue;
                }
                $expires = $date->getTimestamp();
                if ($expires <= $now) {
                    continue;
                }
            }
            preg_match('/hardware\s+ethernet\s+([^;\s]+)\s*;/', $body, $hw);
            $mac = self::normalizeMac($hw[1] ?? '');
            if ($mac === '') {
                $maps['rejected_records']++;
                continue;
            }
            preg_match('/client-hostname\s+"([^"]*)"\s*;/', $body, $name);
            $maps['by_address'][$ip] = [
                'mac' => $mac, 'hostname' => self::displayText($name[1] ?? ''),
                'description' => '', 'ip_address' => $ip, 'source' => 'isc',
                'lease_expires_at' => $expires,
            ];
        }
        foreach ($maps['by_address'] as $entry) {
            self::preferLease($maps['by_mac'], $entry['mac'], $entry);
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
    public static function staticMapsByMac(?\SimpleXMLElement $config = null): array
    {
        $maps = [];
        $config = $config ?? self::loadDhcpConfig();
        if ($config === null || !isset($config->dhcpd)) {
            return $maps;
        }

        foreach ($config->dhcpd->children() as $interfaceNode) {
            foreach ($interfaceNode->staticmap as $staticmap) {
                $mac = self::normalizeMac((string)$staticmap->mac);
                if ($mac === '') {
                    continue;
                }
                if (!isset($maps[$mac])) {
                    $maps[$mac] = [
                        'hostname'    => self::displayText((string)$staticmap->hostname),
                        'description' => self::displayText((string)$staticmap->descr),
                        'ip_address'  => trim((string)$staticmap->ipaddr),
                    ];
                }
            }
        }

        return $maps;
    }

    public static function staticHints(\SimpleXMLElement $config): array
    {
        $entries = [];
        foreach (isset($config->dhcpd) ? $config->dhcpd->children() : [] as $interface) {
            foreach ($interface->staticmap as $entry) {
                $entries[] = [(string)$entry->mac, (string)$entry->hostname,
                    (string)$entry->descr, (string)$entry->ipaddr, 'static_map'];
            }
        }
        if (in_array('kea', self::configuredSources($config), true)
            && isset($config->OPNsense->Kea->dhcp4->reservations->reservation)) {
            foreach ($config->OPNsense->Kea->dhcp4->reservations->reservation as $entry) {
                $entries[] = [(string)$entry->hw_address, (string)$entry->hostname,
                    (string)$entry->description, (string)$entry->ip_address, 'kea_reservation'];
            }
        }
        if (isset($config->dnsmasq->enable) && (string)$config->dnsmasq->enable === '1') {
            foreach ($config->dnsmasq->hosts as $entry) {
                if ((string)$entry->ignore === '1') {
                    continue;
                }
                foreach (explode(',', (string)$entry->hwaddr) as $mac) {
                    $entries[] = [$mac, (string)$entry->host, (string)$entry->descr,
                        (string)$entry->ip, 'dnsmasq_reservation'];
                }
            }
        }
        $maps = ['by_mac' => [], 'rejected_records' => 0];
        if (count($entries) > 10000) {
            throw new \InvalidArgumentException('Static identity configuration exceeds limit');
        }
        $conflicts = [];
        foreach ($entries as [$mac, $hostname, $description, $ip, $source]) {
            $mac = self::normalizeMac($mac);
            $ip = trim($ip);
            if ($mac === '' || ($ip !== '' && !filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4))) {
                $maps['rejected_records']++;
                continue;
            }
            $entry = ['hostname' => self::displayText($hostname), 'description' => self::displayText($description),
                'ip_address' => $ip, 'source' => $source, 'lease_expires_at' => null];
            if (isset($conflicts[$mac])) {
                continue;
            }
            if (isset($maps['by_mac'][$mac]) && array_intersect_key($entry, array_flip(['hostname', 'ip_address']))
                !== array_intersect_key($maps['by_mac'][$mac], array_flip(['hostname', 'ip_address']))) {
                unset($maps['by_mac'][$mac]);
                $conflicts[$mac] = true;
                $maps['rejected_records']++;
                continue;
            }
            $maps['by_mac'][$mac] = $entry;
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
