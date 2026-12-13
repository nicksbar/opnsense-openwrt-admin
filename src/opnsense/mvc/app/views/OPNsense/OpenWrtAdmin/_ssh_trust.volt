<div class="content-box" style="padding:18px" id="sshTrustPanel">
 <h3>{{ lang._('SSH host identity') }}</h3>
 <p>{{ lang._('New APs must be explicitly enrolled. Existing trusted host keys are preserved. Discovery is not authentication: verify a SHA256 fingerprint using the AP console or another independently trusted channel before enrolling or rotating it.') }}</p>
 <p>{{ lang._('This changes only the firewall trust file, not AP keys or configuration. Rotation replaces all trusted key types for this address with the one verified key; unrelated addresses are preserved. Encrypted log tunnels reconnect after trust changes. Resolve outstanding fleet work first.') }}</p>
 <div class="form-group"><label for="sshTrustAP">{{ lang._('Inventory AP') }}</label><select class="form-control" id="sshTrustAP"></select></div>
 <button type="button" class="btn btn-default" id="sshTrustInspect">{{ lang._('Refresh saved trust') }}</button>
 <button type="button" class="btn btn-default" id="sshTrustScan">{{ lang._('Discover candidate keys (no enrollment)') }}</button>
 <p id="sshTrustStatus" role="status" aria-live="polite"></p>
 <pre id="sshTrustSaved" style="white-space:pre-wrap;overflow-wrap:anywhere"></pre>
 <pre id="sshTrustObserved" style="white-space:pre-wrap;overflow-wrap:anywhere"></pre>
 <div class="form-group"><label for="sshTrustFingerprint">{{ lang._('Independently verified fingerprint (SHA256:...)') }}</label><input class="form-control" id="sshTrustFingerprint" maxlength="50" autocomplete="off" spellcheck="false"></div>
 <label><input type="checkbox" id="sshTrustVerified"> {{ lang._('I verified this fingerprint independently, not merely from this discovery result.') }}</label>
 <p><button type="button" class="btn btn-primary" id="sshTrustCommit" disabled>{{ lang._('Enroll verified key') }}</button></p>
 <details><summary>{{ lang._('Recent trust changes') }}</summary><pre id="sshTrustHistory" style="white-space:pre-wrap;overflow-wrap:anywhere"></pre></details>
</div>
<style>
#sshTrustPanel .form-control{color:#222;background-color:#fff;max-width:760px;min-height:36px}#sshTrustPanel select.form-control{background-repeat:no-repeat;background-position:right 10px center;padding-right:32px}#sshTrustPanel option{color:#222;background-color:#fff}
</style>
<script>
$(document).ready(function(){
 var saved=null,busy=false,version=0;
 function notice(s){$('#sshTrustStatus').text(s);}
 function ready(){
  $('#sshTrustCommit').prop('disabled',busy||!saved||!saved.observed||!$('#sshTrustVerified').prop('checked')||!/^SHA256:[A-Za-z0-9+/]{43}$/.test($('#sshTrustFingerprint').val()));
  $('#sshTrustInspect,#sshTrustScan,#sshTrustAP').prop('disabled',busy);
 }
 function reset(){saved=null;version++;$('#sshTrustFingerprint').val('');$('#sshTrustVerified').prop('checked',false);$('#sshTrustObserved,#sshTrustSaved,#sshTrustHistory').text('');ready();}
 function call(action,data){return $.ajax({url:'/api/openwrtadmin/policy/request',type:'POST',contentType:'application/json',dataType:'json',data:JSON.stringify({action:action,data:data}),timeout:45000}).then(function(r){if(!r||r.status!=='ok')return $.Deferred().reject({responseJSON:r}).promise();return r;});}
 function show(r){
  saved=r.trust;
  $('#sshTrustSaved').text('Address: '+saved.address+'\nSaved trust: '+saved.state+'\n'+saved.trusted.map(function(k){return k.type+' '+k.fingerprint;}).join('\n'));
  $('#sshTrustObserved').text(saved.observed?'Unverified candidates ('+saved.comparison+'):\n'+saved.observed.map(function(k){return k.type+' '+k.fingerprint;}).join('\n'):'No discovery performed.');
  $('#sshTrustHistory').text(JSON.stringify(saved.events||[],null,2));
  $('#sshTrustCommit').text(saved.state==='enrolled'?'Rotate to independently verified key':'Enroll independently verified key');
 }
 function failure(r){notice((r&&r.responseJSON&&r.responseJSON.message)||'SSH trust request unavailable. Refresh saved trust before retrying; a timeout does not prove no change occurred.');}
 function inspect(scan){
  var id=$('#sshTrustAP').val();if(!id||busy)return;
  reset();var v=version;busy=true;ready();notice(scan?'Discovering candidates; no trust is being changed.':'Loading saved trust.');
  call(scan?'trust_scan':'trust_status',{router_uuid:id}).done(function(r){if(v!==version)return;show(r);notice(scan?'Compare against an independent fingerprint before confirming.':'Saved trust loaded. Discovery is optional and never enrolls keys.');}).fail(failure).always(function(){busy=false;ready();});
 }
 $('#sshTrustAP').on('change',function(){reset();inspect(false);});
 $('#sshTrustInspect').on('click',function(){inspect(false);});$('#sshTrustScan').on('click',function(){inspect(true);});
 $('#sshTrustFingerprint,#sshTrustVerified').on('input change',ready);
 $('#sshTrustCommit').on('click',function(){
  if(busy||!saved||!saved.observed||!$('#sshTrustVerified').prop('checked'))return;
  var fp=$('#sshTrustFingerprint').val();if(!saved.observed.some(function(k){return k.fingerprint===fp;})){notice('The independently verified fingerprint is not one of the discovered candidates. No change made.');return;}
  var mode=saved.state==='enrolled'?'rotate':'enroll';
  if(!window.confirm((mode==='rotate'?'Replace existing trust for ':'Enroll host identity for ')+saved.address+' with '+fp+'? Only proceed after independent verification.'))return;
  busy=true;ready();notice('Verifying candidate again and updating local trust.');
  call('trust_commit',{router_uuid:$('#sshTrustAP').val(),expected_address:saved.address,revision:saved.revision,verified_fingerprint:fp,operation:mode,confirmed:true}).done(function(r){show(r);$('#sshTrustVerified').prop('checked',false);$('#sshTrustFingerprint').val('');notice('Trust saved. Refresh AP status to verify SSH connectivity. No AP settings changed.');}).fail(function(r){reset();failure(r);}).always(function(){busy=false;ready();});
 });
 call('catalog',{}).done(function(r){$('#sshTrustAP').empty().append($('<option>').val('').text('Select an AP'));
  (r.inventory||[]).forEach(function(ap){$('#sshTrustAP').append($('<option>').val(ap.router_uuid).text(ap.label+' ('+ap.address+')'));});ready();}).fail(failure);
});
</script>
