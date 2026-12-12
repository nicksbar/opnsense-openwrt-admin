<?php
namespace OPNsense\OpenWrtAdmin {
 function openlog(...$args){}
 function syslog($priority,$message){$GLOBALS['captured']=$message;}
}
namespace {
 require $argv[1];
 \OPNsense\OpenWrtAdmin\Logger::info('safe.event',['private_key'=>'raw-private','nested'=>['public_key'=>'ssh-ed25519 '.str_repeat('A',80),'fingerprint'=>'SHA256:'.str_repeat('B',43),'message'=>'password=do-not-store'],'status'=>'ok']);
 $message=$GLOBALS['captured'];
 foreach(['raw-private',str_repeat('A',80),str_repeat('B',43),'do-not-store'] as $raw){if(str_contains($message,$raw))throw new \Exception('Logger redaction failed');}
 $parsed=json_decode($message,true,32,JSON_THROW_ON_ERROR);
 if($parsed['event']!=='safe.event'||$parsed['context']['status']!=='ok')throw new \Exception('Useful event lost');
 echo "PASS: PHP plugin logger masks structured credentials, public keys and fingerprints before syslog\n";
}
