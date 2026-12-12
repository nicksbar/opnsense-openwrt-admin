<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin;

class Logger
{
    private const IDENT = 'openwrtadmin';

    /** Whether openlog() has already been called for this process. */
    private static bool $opened = false;

    public static function info(string $event, array $context = []): void
    {
        self::write(LOG_INFO, $event, $context);
    }

    public static function warning(string $event, array $context = []): void
    {
        self::write(LOG_WARNING, $event, $context);
    }

    public static function error(string $event, array $context = []): void
    {
        self::write(LOG_ERR, $event, $context);
    }

    private static function mask($value, string $name = '', int $depth = 0)
    {
        if ($depth > 8) { return '[omitted]'; }
        if (preg_match('/password|passwd|passphrase|psk|secret|private_key|public_key|fingerprint|token|authorization|cookie|sessionid|ubus_rpc_session/i', $name)) { return '[redacted]'; }
        if (is_array($value)) {
            $out=[];
            foreach (array_slice($value, 0, 64, true) as $key=>$item) { $out[$key]=self::mask($item, (string)$key, $depth+1); }
            return $out;
        }
        if (!is_string($value)) { return is_scalar($value) || $value === null ? $value : '[omitted]'; }
        if (preg_match('/-----\s*(?:BEGIN|END) [^-\r\n]*(?:KEY|CERTIFICATE)-----/i', $value)) { return '[key record omitted]'; }
        $value=preg_replace('/\b(?:ssh-(?:rsa|ed25519|dss)|ecdsa-sha2-nistp[0-9]+|sk-(?:ssh-ed25519|ecdsa-sha2-nistp[0-9]+)@openssh\.com)\s+[A-Za-z0-9+\/]{16,}={0,2}/i','[public key omitted]',$value);
        $value=preg_replace('/\bSHA256:[A-Za-z0-9+\/]{16,}={0,2}|\bMD5:(?:[a-f0-9]{2}:){15}[a-f0-9]{2}|(?<![a-f0-9:])(?:[a-f0-9]{2}:){15}[a-f0-9]{2}(?![a-f0-9:])/i','[key fingerprint omitted]',$value);
        $value=preg_replace('/((?:password|passwd|passphrase|psk|sae_password|wpa_passphrase|token|secret|private_key|public_key|key|auth_secret|authorization|cookie|sessionid|ubus_rpc_session)\b["\']?\s*[=:]\s*)(?:"[^"\r\n]*"|\'[^\'\r\n]*\'|[^\s,;}]+)/i','$1[redacted]',$value);
        $value=preg_replace('/(?<![A-Za-z0-9_+\/=-])[A-Za-z0-9_+\/-]{64,}={0,2}(?![A-Za-z0-9_+\/=-])/','[opaque key material omitted]',$value);
        return substr(str_replace(["\r","\n"], ' ', $value),0,4096);
    }

    private static function write(int $priority, string $event, array $context): void
    {
        $payload = ['event' => self::mask($event)];
        if (!empty($context)) {
            $payload['context'] = self::mask($context);
        }

        $message = json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
        if (!is_string($message) || $message === '') {
            $message = sprintf('{"event":"%s"}', addslashes($event));
        }

        if (!self::$opened) {
            openlog(self::IDENT, LOG_PID, LOG_USER);
            self::$opened = true;
        }

        syslog($priority, $message);
    }
}
