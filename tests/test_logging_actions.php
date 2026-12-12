<?php
namespace OPNsense\Base { class ApiControllerBase { public $request; } }
namespace OPNsense\Core {
 class Backend {
  public static array $calls=[];
  public function configdpRun($command,$args=[]) { self::$calls[]=[$command,$args];return '{"status":"ok"}'; }
 }
}
namespace {
 require $argv[1];
 class Request {
  public bool $post=true;public array $values=[];
  public function isPost(){return $this->post;}
  public function getPost($name){return $this->values[$name]??null;}
 }
 function check($ok){if(!$ok)throw new \Exception('logging actions regression');}
 $c=new \OPNsense\OpenWrtAdmin\Api\LoggingController();$c->request=new Request();
 $id='00000000-0000-0000-0000-000000000001';
 foreach(['statusAction','disableAction','enableAction','forwardAction','secureForwardAction','restoreAction','testAction','queryAction','searchAction'] as $action){
  $c->request->post=false;$c->request->values=['port'=>'5514','days'=>'7','mib'=>'32','router_uuid'=>$id,'replace'=>'0','category'=>'all','before_id'=>'0'];
  $before=count(\OPNsense\Core\Backend::$calls);check($c->$action()['status']==='error');check(count(\OPNsense\Core\Backend::$calls)===$before);
 }
 $c->request->post=true;
 foreach(['enableAction','forwardAction','secureForwardAction','restoreAction','testAction','queryAction','searchAction'] as $action){check($c->$action()['status']==='ok');}
 foreach([';reboot','$(id)','--help',[],null] as $bad){
  $c->request->values['router_uuid']=$bad;
  foreach(['forwardAction','secureForwardAction','restoreAction','testAction','queryAction','searchAction'] as $action){
   if($bad===null && $action==='searchAction') continue; // Missing optional filter means all APs.
   $before=count(\OPNsense\Core\Backend::$calls);check($c->$action()['status']==='error');check(count(\OPNsense\Core\Backend::$calls)===$before);
  }
 }
 foreach(['0','65536','1;id',[],true] as $bad){$c->request->values=['port'=>$bad,'days'=>'7','mib'=>'32'];check($c->enableAction()['status']==='error');}
 $c->request->values=['current'=>2,'rowCount'=>25,'router_uuid'=>$id,'category'=>'all','severity'=>'3','validFrom'=>0,'validTo'=>0,'snapshot'=>99,'searchPhrase'=>"literal % _ ' $(id)"];
 check($c->searchAction()['status']==='ok');
 $call=end(\OPNsense\Core\Backend::$calls);
 check($call[0]==='openwrtadmin logging-search' && count($call[1])===1 && ctype_xdigit($call[1][0]));
 $decoded=json_decode(hex2bin($call[1][0]),true);
 check($decoded['search_phrase']===$c->request->values['searchPhrase'] && $decoded['current']===2 && $decoded['row_count']===25);
 foreach (['current'=>[0,100001,true,[],'1;id'], 'rowCount'=>[-1,24,201,[]], 'severity'=>['8',[],true], 'searchPhrase'=>[[],str_repeat('x',257)], 'validFrom'=>[-1,'nan'], 'snapshot'=>['9223372036854775808']] as $field=>$badValues) {
  $good=$c->request->values;
  foreach($badValues as $bad) {
   $c->request->values=$good;$c->request->values[$field]=$bad;
   $before=count(\OPNsense\Core\Backend::$calls);check($c->searchAction()['status']==='error');check(count(\OPNsense\Core\Backend::$calls)===$before);
  }
  $c->request->values=$good;
 }
 $c->request->values=['port'=>'5514','days'=>'7','mib'=>'32','allow_udp'=>'0'];check($c->enableAction()['status']==='ok');
 $call=end(\OPNsense\Core\Backend::$calls);check($call[1]===['5514','7','32','0']);
 $c->request->values['allow_udp']=';id';check($c->enableAction()['status']==='error');
 echo "PASS: managed logging POST gates and command-argument injection checks\n";
}
