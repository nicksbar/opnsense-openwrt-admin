<?php
/* SPDX-License-Identifier: BSD-2-Clause */
namespace OPNsense\OpenWrtAdmin\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\Core\Backend;

class LoggingController extends ApiControllerBase
{
    public function previewAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required.'];
        }
        try {
            // Fixed read-only command, with no user-supplied shell parameters.
            $output = (string)(new Backend())->configdRun('openwrtadmin logging-preview');
            if (strlen($output) > 1048576) {
                throw new \RuntimeException('oversized preview');
            }
            $plan = json_decode($output, true, 32, JSON_THROW_ON_ERROR);
            if (!is_array($plan) || ($plan['schema_version'] ?? null) !== 1 ||
                ($plan['preview_only'] ?? null) !== true || !is_array($plan['routers'] ?? null)) {
                throw new \RuntimeException('invalid preview');
            }
            // Legacy offline preview never advertises operations. Managed status is separate.
            $plan['activation_available'] = false;
            $plan['forwarding_available'] = false;
            $plan['delivery_test_available'] = false;
            return ['status' => 'ok', 'plan' => $plan];
        } catch (\Throwable $error) {
            // Never return raw configd output/config.xml/errors: may contain keys.
            return ['status' => 'error', 'message' =>
                'Logging preview unavailable. Check component installation and static management addresses. No settings changed.'];
        }
    }
    private function runLogging(string $action, array $args = []): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'error', 'message' => 'POST required.'];
        }
        try {
            $output = (string)(new Backend())->configdpRun('openwrtadmin logging-' . $action, $args);
            if (strlen($output) > ($action === 'search' ? 4194304 : 1048576)) { throw new \RuntimeException('oversized result'); }
            $result = json_decode($output, true, 32, JSON_THROW_ON_ERROR);
            if (!is_array($result) || !isset($result['status'])) { throw new \RuntimeException('invalid result'); }
            return $result;
        } catch (\Throwable $error) {
            return ['status' => 'error', 'message' => 'Logging backend unavailable; check component installation.'];
        }
    }

    private function routerId(): ?string
    {
        $id = $this->request->getPost('router_uuid');
        return is_string($id) && preg_match('/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/D', $id) ? $id : null;
    }

    public function statusAction() { return $this->runLogging('status'); }
    public function disableAction() { return $this->runLogging('disable'); }

    public function enableAction()
    {
        $args = [];
        foreach (['port'=>[1024,65535], 'days'=>[1,31], 'mib'=>[8,128]] as $name=>$range) {
            $value = $this->request->getPost($name);
            if (!is_scalar($value) || !preg_match('/^[0-9]{1,5}$/D', (string)$value) ||
                (int)$value < $range[0] || (int)$value > $range[1]) {
                return ['status'=>'error', 'message'=>'Invalid collector policy.'];
            }
            $args[] = (string)(int)$value;
        }
        $udp=$this->request->getPost('allow_udp') ?? '1';
        if ($udp !== null) {
            if (!in_array($udp,['0','1'],true)) { return ['status'=>'error','message'=>'Invalid transport policy.']; }
            $args[]=$udp;
        }
        return $this->runLogging('enable', $args);
    }

    public function forwardAction()
    {
        $id=$this->routerId();
        $replace=$this->request->getPost('replace');
        if ($id === null || !in_array($replace, ['0','1'], true)) {
            return ['status'=>'error','message'=>'Invalid AP selection.'];
        }
        return $this->runLogging('forward', [$id,$replace]);
    }

    public function secureForwardAction()
    {
        $id=$this->routerId();$replace=$this->request->getPost('replace');
        if ($id === null || !in_array($replace,['0','1'],true)) { return ['status'=>'error','message'=>'Invalid AP selection.']; }
        return $this->runLogging('secure-forward',[$id,$replace]);
    }

    public function restoreAction()
    {
        $id=$this->routerId();
        return $id === null ? ['status'=>'error','message'=>'Invalid AP selection.'] : $this->runLogging('restore',[$id]);
    }

    public function testAction()
    {
        $id=$this->routerId();
        return $id === null ? ['status'=>'error','message'=>'Invalid AP selection.'] : $this->runLogging('test',[$id]);
    }

    public function queryAction()
    {
        $id=$this->request->getPost('router_uuid');
        $category=$this->request->getPost('category');
        $before=$this->request->getPost('before_id');
        $allowed=['all','wifi_driver','memory','dfs','uplink','authentication','boot','other'];
        if (($id !== 'all' && $this->routerId() === null) || !in_array($category,$allowed,true) ||
            !is_scalar($before) || !preg_match('/^[0-9]{1,15}$/D',(string)$before)) {
            return ['status'=>'error','message'=>'Invalid log filters.'];
        }
        return $this->runLogging('query',[$id,$category,(string)$before]);
    }

    public function searchAction()
    {
        if (!$this->request->isPost()) { return ['status'=>'error','message'=>'POST required.']; }
        $filters=[];
        foreach (['current'=>[1,100000,1], 'rowCount'=>[25,200,50],
                  'validFrom'=>[0,99999999999,0], 'validTo'=>[0,99999999999,0],
                  'snapshot'=>[0,9223372036854775807,0]] as $name=>$range) {
            $value=$this->request->getPost($name) ?? (string)$range[2];
            if ((!is_string($value) && !is_int($value)) || !preg_match('/^[0-9]{1,19}$/D',(string)$value) ||
                strlen(ltrim((string)$value,'0')) > strlen((string)$range[1]) ||
                (strlen(ltrim((string)$value,'0')) === strlen((string)$range[1]) && strcmp(ltrim((string)$value,'0'),(string)$range[1]) > 0) ||
                (int)$value < $range[0]) {
                return ['status'=>'error','message'=>'Invalid pagination or time range.'];
            }
            $filters[$name]=(int)$value;
        }
        if (!in_array($filters['rowCount'],[25,50,100,200],true) ||
            ($filters['validTo'] && $filters['validFrom'] > $filters['validTo'])) {
            return ['status'=>'error','message'=>'Invalid pagination or time range.'];
        }
        $id=$this->request->getPost('router_uuid') ?? 'all';
        $category=$this->request->getPost('category') ?? 'all';
        $severity=$this->request->getPost('severity') ?? 'all';
        $search=$this->request->getPost('searchPhrase') ?? '';
        if (($id!=='all' && $this->routerId()===null) ||
            !in_array($category,['all','wifi_driver','memory','dfs','uplink','authentication','boot','other'],true) ||
            !in_array($severity,['all','unknown','0','1','2','3','4','5','6','7'],true) ||
            !is_string($search) || strlen($search)>256) {
            return ['status'=>'error','message'=>'Invalid log filters.'];
        }
        $args=['current'=>$filters['current'], 'row_count'=>$filters['rowCount'],
               'valid_from'=>$filters['validFrom'], 'valid_to'=>$filters['validTo'],
               'snapshot'=>$filters['snapshot'], 'router_uuid'=>$id==='all'?null:$id,
               'category'=>$category==='all'?null:$category, 'severity'=>$severity, 'search_phrase'=>$search];
        return $this->runLogging('search',[bin2hex(json_encode($args, JSON_THROW_ON_ERROR))]);
    }

}
