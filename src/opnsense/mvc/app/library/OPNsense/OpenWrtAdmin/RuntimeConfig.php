<?php

namespace OPNsense\OpenWrtAdmin;

use OPNsense\Core\Backend;

/** Regenerate saved model projection before backend consumers see changes. */
class RuntimeConfig
{
    public static function afterSave(array $result): array
    {
        if (!in_array($result['result'] ?? null, ['saved', 'deleted'], true)) {
            return $result;
        }
        try {
            $reply = json_decode((string)(new Backend())->configdRun('openwrtadmin generate-config'), true);
            if (($reply['status'] ?? null) === 'ok') {
                $result['runtime_config'] = 'ok';
                return $result;
            }
        } catch (\Throwable $error) {
            // configd errors can contain private configuration. Never echo.
        }
        return array_replace($result, ['result' => 'failed', 'saved' => true,
            'runtime_config' => 'unavailable',
            'message' => 'Configuration saved, but backend configuration generation failed. Regenerate it before continuing.']);
    }
}
