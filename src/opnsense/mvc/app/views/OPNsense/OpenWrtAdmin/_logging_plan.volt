<div class="panel panel-default" id="centralized-ap-logging">
 <div class="panel-heading"><strong>{{ lang._('Centralized AP logging') }}</strong></div>
 <div class="panel-body">
  <p>{{ lang._('APs send logs to this firewall using native syslog-ng. No outbound logging target is needed. Encrypted forwarding uses pinned SSH tunnels with loopback-only TCP sockets. Legacy UDP is unencrypted and source-IP filtering is not authentication. Logs are masked before storage and again on read; arbitrary secrets may still be unrecognizable.') }}</p>
  <div id="apLoggingGlobal" hidden>
   <div class="form-inline">
    <label for="apLoggingPort">{{ lang._('UDP port') }}</label> <input class="form-control" id="apLoggingPort" type="number" min="1024" max="65535" value="5514">
    <label><input id="apLoggingUDP" type="checkbox" checked> {{ lang._('Allow legacy unencrypted UDP') }}</label>
    <label for="apLoggingDays">{{ lang._('History days') }}</label> <input class="form-control" id="apLoggingDays" type="number" min="1" max="31" value="7">
    <label for="apLoggingMib">{{ lang._('Database cap (MiB)') }}</label> <input class="form-control" id="apLoggingMib" type="number" min="8" max="128" value="32">
    <button type="button" id="apLoggingEnable" class="btn btn-primary" disabled>{{ lang._('Enable / apply collector') }}</button>
    <button type="button" id="apLoggingDisable" class="btn btn-default" disabled>{{ lang._('Disable collector') }}</button>
   </div>
  </div>
  <p class="text-muted">{{ lang._('Only the configured management-LAN address is used. Searchable history has its own retention and size cap, not the system text-log rotation policy. No raw-log copy is created. SQLite rollback journaling can temporarily use up to another database-sized file. No global retention or firewall rules are changed.') }}</p>
  <p id="apLoggingHealth" role="status" aria-live="polite"></p>
  <p id="apLoggingOperation" role="status" aria-live="polite"></p>
  <button type="button" id="apLoggingRefresh" class="btn btn-default">{{ lang._('Refresh status') }}</button>
  <a href="/ui/openwrtadmin/general#centralized-ap-logging">{{ lang._('Collector settings') }}</a>
  {% if logging_mode == 'routers' %}
  <table class="table table-condensed"><thead><tr><th>{{ lang._('AP') }}</th><th>{{ lang._('Forwarding / receipt') }}</th><th>{{ lang._('Actions') }}</th></tr></thead><tbody id="apLoggingAPs"></tbody></table>
  <p class="text-muted">{{ lang._('Forwarding changes only system logging, not radios. Existing destinations require explicit replacement. Backups are retained; failed delivery triggers restoration. Restore forwarding before disabling the collector.') }}</p>
  {% endif %}
  <p><a href="/ui/openwrtadmin/logs">{{ lang._('View AP and plugin logs') }}</a></p>

 </div>
</div>
<script>
$(document).ready(function() {
 var busy=false;
 var isSettings=window.location.pathname.indexOf('/general')!==-1;
 $('#apLoggingGlobal').prop('hidden',!isSettings);
 function api(action,data) { return $.ajax({url:'/api/openwrtadmin/logging/'+action,type:'POST',dataType:'json',data:data||{},timeout:60000}); }
 function date(value) { return value ? new Date(value*1000).toLocaleString() : 'No logs received'; }
 function render(data) {
  var worker=data.worker||{}, receiver=data.receiver||{}, policy=data.policy||{};
  $('#apLoggingHealth').text((data.enabled ? (data.ready ? 'Collector ready' : 'Collector not ready — check listener, worker or inventory changes') : 'Collector disabled')+
   ' · '+(data.allow_udp?receiver.address+':'+receiver.port+'/UDP':'UDP disabled')+(data.secure_supported?' · encrypted TCP available':'')+' · '+(data.storage_bytes/1048576).toFixed(2)+' MiB / '+policy.mib+' MiB · '+policy.days+' days'+
   ' · worker drops: '+(worker.rate_dropped||0)+'; rejected: '+(worker.rejected||0)+'; storage errors: '+(worker.storage_errors||0));
  if (!$('#apLoggingGlobal input').is(':focus')) { $('#apLoggingPort').val(receiver.port); $('#apLoggingDays').val(policy.days); $('#apLoggingMib').val(policy.mib); $('#apLoggingUDP').prop('checked',data.allow_udp!==false); }
  $('#apLoggingEnable').prop('disabled',busy);
  $('#apLoggingDisable').prop('disabled',busy||!data.enabled||(data.routers||[]).some(function(r){return r.forwarded;}));
  $('#apLoggingAPs').empty();
  (data.routers||[]).forEach(function(router) {
   var row=$('<tr>'); $('<td>').text(router.label+' ('+router.peers.join(', ')+')').appendTo(row);
   $('<td>').text((router.forwarded?(router.secure?'Encrypted SSH ('+(router.tunnel_running?'running':'disconnected')+'): ':'Unencrypted UDP: ')+(router.phase||'unknown'):'Not managed')+' · '+date(router.last_received)+' · last test: '+(router.verified_at?date(router.verified_at):'not verified')).appendTo(row);
   var actions=$('<td>');
   function button(label,action,disabled,replace) {
    $('<button>',{type:'button',class:'btn btn-default btn-xs',text:label,disabled:busy||disabled}).on('click',function(){
     if ((action==='forward'||action==='secureForward') && !window.confirm(replace ? 'Replace this AP’s existing logging destination? It will be backed up and restored if delivery fails.' : 'Enable forwarding for this AP, back up its current logging settings and verify delivery?')) return;
     if (action==='restore' && !window.confirm('Restore this AP’s original logging destination?')) return;
     operate(action,{router_uuid:router.router_uuid,replace:replace?'1':'0'});
    }).appendTo(actions);
   }
   button('Encrypted forwarding…','secureForward',!data.ready||!data.secure_supported||router.secure,true);
   button('Enable UDP forwarding','forward',!data.ready||!data.allow_udp||router.forwarded,false);
   button('Replace with UDP…','forward',!data.ready||!data.allow_udp||router.forwarded,true);
   button('Test delivery','test',!data.ready||!router.forwarded,false);
   button('Restore','restore',!router.forwarded,false);
   $('<a>',{class:'btn btn-default btn-xs',text:'View logs',href:'/ui/openwrtadmin/logs?ap='+encodeURIComponent(router.router_uuid)}).appendTo(actions);
   actions.appendTo(row); row.appendTo('#apLoggingAPs');
  });
 }
 function refresh() {
  return api('status').done(function(data) {
   if (!data||data.status!=='ok') { $('#apLoggingHealth').text((data&&data.message)||'Collector status unavailable.'); $('#apLoggingEnable,#apLoggingDisable,#apLoggingAPs button').prop('disabled',true); return; }
   render(data);
  }).fail(function(){ $('#apLoggingHealth').text('Collector status request failed.'); $('#apLoggingEnable,#apLoggingDisable,#apLoggingAPs button').prop('disabled',true); });
 }
 function operate(action,data) {
  if(busy)return;busy=true;$('#centralized-ap-logging button').prop('disabled',true);
  $('#apLoggingOperation').text('Running '+action+' — waiting for verified result…');
  api(action,data).done(function(result){
   $('#apLoggingOperation').text(result&&result.status==='ok' ? (result.delivered?'Test message received from the correct AP.':'Operation verified.') : ((result&&result.message)||'Operation failed; inspect readiness and retained backups.'));
  }).fail(function(){ $('#apLoggingOperation').text('Request failed or timed out. Refresh status before retrying; do not assume the operation was cancelled.'); })
  .always(function(){busy=false;$('#apLoggingRefresh').prop('disabled',false);refresh();});
 }
 $('#apLoggingEnable').on('click',function(){ if(window.confirm('Enable or reconcile the management-LAN collector? This reloads syslog-ng only. AP forwarding remains a separate action.')) operate('enable',{port:$('#apLoggingPort').val(),days:$('#apLoggingDays').val(),mib:$('#apLoggingMib').val(),allow_udp:$('#apLoggingUDP').is(':checked')?'1':'0'}); });
 $('#apLoggingDisable').on('click',function(){if(window.confirm('Disable the collector? History is retained.'))operate('disable');});
 $('#apLoggingRefresh').on('click',refresh);
 refresh();
 window.setInterval(function(){if(!busy)refresh();},10000);
});
</script>
