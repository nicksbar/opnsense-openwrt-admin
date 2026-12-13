<?php
/* SPDX-License-Identifier: BSD-2-Clause */
namespace OPNsense\OpenWrtAdmin\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\OpenWrtAdmin\BrokerClient;

class PolicyController extends ApiControllerBase
{
    public function requestAction()
    {
        if (!$this->request->isPost()) { return ['status'=>'error','message'=>'POST required.']; }
        // Preserve JSON objects (notably empty bindings/overrides maps) through PHP.
        $raw=$this->request->getRawBody();
        if (!is_string($raw) || strlen($raw)>524288) { return ['status'=>'error','message'=>'Invalid or oversized configuration request.']; }
        try { $body=json_decode($raw,false,32,JSON_THROW_ON_ERROR); }
        catch (\Throwable $error) { return ['status'=>'error','message'=>'Invalid configuration JSON.']; }
        $action=is_object($body) ? ($body->action ?? null) : null;
        $data=is_object($body) ? ($body->data ?? new \stdClass()) : null;
        $allowed=['trust_status','trust_scan','trust_commit','fleet_list','fleet_start','fleet_resume','fleet_cancel','fleet_close_interrupted','fleet_archive','diagnostic_collect','diagnostic_report','package_inspect','package_save','package_compare','catalog','inspect','save_profile','import_profile','save_group','delete','preview','start','job','compare','merge','export'];
        if (!is_string($action) || !in_array($action,$allowed,true) || !is_object($data) || strlen(json_encode($data))>524288) {
            return ['status'=>'error','message'=>'Invalid or oversized configuration request.'];
        }
        // Audit identity is server-owned, never accepted from the request body.
        if ($action === 'trust_commit') {
            $data->actor = (string)$this->getUserName();
        }
        $this->response->setHeader('Cache-Control', 'no-store');
        try {
            $result=(new BrokerClient())->policy($action,(array)$data);
            $body=$result['body'] ?? null;
            if (is_array($body) && isset($body['status'])) { return $body; }
        } catch (\Throwable $error) { /* Never echo payloads, keys or backend stderr. */ }
        return ['status'=>'error','message'=>'Configuration backend unavailable. Reconcile job status before retrying an apply; a disconnected request does not cancel it.'];
    }
}
