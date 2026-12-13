<?php
namespace OPNsense\Base { class ApiControllerBase {public $request;public $response;public function __construct(){$this->response=new class {public function setHeader($a,$b){}};}public function getUserName(){return 'fixture-operator';}} }
namespace OPNsense\OpenWrtAdmin {
 class BrokerClient {
  public static array $calls=[];
  public function policy($action,$data){self::$calls[]=[$action,$data];return ['body'=>['status'=>'ok']];}
 }
}
namespace {
 require $argv[1];
 class Request {
  public $post=true; public $body;
  public function isPost(){return $this->post;}
  public function getRawBody(){return json_encode($this->body);}
 }
 function check($v){if(!$v)throw new \Exception('Policy API regression');}
 $c=new \OPNsense\OpenWrtAdmin\Api\PolicyController();$c->request=new Request();
 foreach(['trust_status','trust_scan','trust_commit','fleet_start','fleet_list','fleet_resume','fleet_cancel','fleet_close_interrupted','fleet_archive','diagnostic_collect','diagnostic_report','package_inspect','package_save','package_compare','catalog','inspect','save_profile','import_profile','save_group','delete','preview','start','job','compare','merge','export'] as $action){
  $c->request->body=json_decode(json_encode(['action'=>$action,'data'=>(object)[]]));
  $c->request->post=false;check($c->requestAction()['status']==='error');
  $c->request->post=true;check($c->requestAction()['status']==='ok');
 }
 foreach(['null','[]','{"action":";id","data":{}}','{"action":"catalog","data":[]}'] as $body){
  $c->request->body=json_decode($body);$before=count(\OPNsense\OpenWrtAdmin\BrokerClient::$calls);
  check($c->requestAction()['status']==='error');check($before===count(\OPNsense\OpenWrtAdmin\BrokerClient::$calls));
 }
 $c->request->body=json_decode('{"action":"save_group","data":{"group":{"members":[{"bindings":{},"overrides":[]}]}}}');
 check($c->requestAction()['status']==='ok');$last=end(\OPNsense\OpenWrtAdmin\BrokerClient::$calls);
 check(is_object($last[1]['group']->members[0]->bindings));check(is_array($last[1]['group']->members[0]->overrides));
 $c->request->body=json_decode('{"action":"trust_commit","data":{"actor":"forged-user"}}');
 check($c->requestAction()['status']==='ok');$last=end(\OPNsense\OpenWrtAdmin\BrokerClient::$calls);
 check($last[1]['actor']==='fixture-operator');
 echo "PASS: policy POST allowlist, JSON object/list preservation and invalid-input gates\n";
}
