<div class="content-box" style="padding:18px">
<h3>{{ lang._('Fleet diagnostics') }}</h3>
<p>{{ lang._('Read-only observations. Collection does not restart radios or change AP settings.') }}</p>
<label for="diagGroup">{{ lang._('AP group') }}</label><select id="diagGroup" class="form-control"></select>
<label for="diagHours">{{ lang._('History window') }}</label><select id="diagHours" class="form-control"><option value="1">1 hour</option><option value="24" selected>24 hours</option><option value="168">7 days</option></select>
<p><button id="diagCollect" class="btn btn-primary" disabled>{{ lang._('Collect snapshot') }}</button>
<button id="diagLoad" class="btn btn-default" disabled>{{ lang._('Load history') }}</button>
<button id="diagDownload" class="btn btn-default" disabled>{{ lang._('Download private report') }}</button></p>
<p id="diagStatus" role="status" aria-live="polite"></p>
<p>{{ lang._('On-demand collection; gaps are unobserved. History is kept for up to 7 days / 120 batches. Downloads omit AP names, addresses, SSIDs, credentials and raw logs. Timing and firmware details are still private.') }}</p>
<h4>Fleet collection jobs</h4><p><button id="fleetStart" class="btn btn-primary" disabled>Start background collection</button> <button id="fleetRefresh" class="btn btn-default">Refresh jobs</button></p>
<p>Verified means an observation was saved—not that roaming or Internet health passed. Jobs continue after closing this page. Interrupted collections can be closed without claiming success. Queued work can be resumed. Cancel stops queued targets only.</p>
<label><input type="checkbox" id="fleetArchived"> Show archived jobs (latest 20)</label>
<div id="fleetStatus" role="status" aria-live="polite"></div><div id="fleetJobs"></div>
<div id="diagSummary"></div><details><summary>Report JSON</summary><pre id="diagReport" style="white-space:pre-wrap;overflow-wrap:anywhere;background:transparent;color:inherit"></pre></details>
</div>
<style>#diagGroup,#diagHours{max-width:760px;width:100%;color:#222;background-color:#fff;background-repeat:no-repeat;background-position:right 10px center;padding-right:32px;margin-bottom:16px}#diagGroup option,#diagHours option{color:#222;background-color:#fff}</style>
<script>
$(document).ready(function(){
 var report=null,busy=false,inventory=[];
 function call(action,data){return $.ajax({url:'/api/openwrtadmin/policy/request',type:'POST',contentType:'application/json',dataType:'json',data:JSON.stringify({action:action,data:data||{}}),timeout:110000}).then(function(r){return r&&r.status==='ok'?r:$.Deferred().reject().promise();});}
 function lock(v){busy=v;$('#diagCollect,#diagLoad,#diagGroup,#diagHours').prop('disabled',v||!$('#diagGroup').val());$('#diagDownload').prop('disabled',v||!report);$('#fleetStart').prop('disabled',v||!$('#diagGroup').val());}
 function clear(){report=null;$('#diagReport,#diagSummary').empty();lock(false);}
 function load(collect){if(busy)return;report=null;lock(true);$('#diagReport,#diagSummary').empty();$('#diagStatus').text(collect?'Collecting read-only observations…':'Loading history…');call(collect?'diagnostic_collect':'diagnostic_report',{group_id:$('#diagGroup').val(),hours:Number($('#diagHours').val())}).done(function(r){report=r.report;$('#diagReport').text(JSON.stringify(report,null,2));$('#diagSummary').empty();$('<p>').text(report.timeline.length+' observations. AP aliases are local to this report.').appendTo('#diagSummary');var latest={};report.timeline.forEach(function(row){latest[row.ap]=row;});Object.keys(latest).forEach(function(ap){var row=latest[ap];var mapping=(r.aliases||[]).find(function(m){return m.alias===ap;}),target=mapping&&inventory.find(function(i){return i.router_uuid===mapping.router_uuid;});$('<h4>').text((target?target.label+' ('+ap+')':ap)+' · '+new Date(row.observed_at*1000).toLocaleString()).appendTo('#diagSummary');$('<p>').text('Memory available: '+(row.available_memory_pct===null?'unknown':row.available_memory_pct+'%')+' · Uptime: '+Math.floor(row.uptime/3600)+'h · Radios up: '+row.radios.filter(function(r){return r.up===true;}).length+'/'+row.radios.length+' · Firmware: '+(row.firmware.release||'unknown')+' · Boot slot: '+(row.boot_slot||'unknown')).appendTo('#diagSummary');});$('<p>').text('Log correlation: '+report.log_events.status+(report.log_events.truncated?' (limited to latest 500 category buckets)':'')+'. Categories are evidence, not a crash diagnosis.').appendTo('#diagSummary');$('#diagStatus').text((r.results||[]).map(function(x,i){return 'Target '+(i+1)+': '+x.status;}).join(' · ')||'History loaded.');}).fail(function(){$('#diagStatus').text('Diagnostics unavailable or collection busy. No AP settings changed.');}).always(function(){lock(false);});}
 $('#diagCollect').click(function(){load(true);});$('#diagLoad').click(function(){load(false);});$('#diagGroup,#diagHours').change(clear);
 $('#diagDownload').click(function(){if(!report||busy)return;var url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='fleet-diagnostics-private.json';a.click();setTimeout(function(){URL.revokeObjectURL(url);},1000);});

 var fleetTimer=null,fleetLoading=false;
 function refreshJobs(){
  if(fleetLoading)return;fleetLoading=true;
  if(fleetTimer){clearTimeout(fleetTimer);fleetTimer=null;}
  call('fleet_list',{archived:$('#fleetArchived').prop('checked')}).done(function(r){
   $('#fleetJobs').empty();var running=false;
   r.jobs.forEach(function(job){
    var box=$('<div>').addClass('content-box').css('padding','12px').appendTo('#fleetJobs');
    $('<h5>').text('Collection '+job.id+' · '+new Date(job.created*1000).toLocaleString()).appendTo(box);
    job.targets.forEach(function(t){var ap=inventory.find(function(i){return i.router_uuid===t.ap;});$('<p>').text((ap?ap.label:t.ap)+' · '+t.state).appendTo(box);if(t.state==='running'||t.state==='queued')running=true;});
    if(!$('#fleetArchived').prop('checked')&&job.targets.length&&job.targets.every(function(t){return ['verified','failed','rolled_back','cancelled','abandoned'].indexOf(t.state)!==-1;})){
     $('<button>').addClass('btn btn-default').text('Archive').appendTo(box).click(function(){jobAction('fleet_archive',job.id);});
    }
    if(job.targets.some(function(t){return t.state==='interrupted';})){
     $('<button>').addClass('btn btn-default').text('Close interrupted collection').appendTo(box).click(function(){if(window.confirm('Abandon this interrupted read-only collection and cancel its queued targets? History stays visible. No success is claimed; start a new collection for fresh observations.'))jobAction('fleet_close_interrupted',job.id);});
    }
    if(job.targets.some(function(t){return t.state==='queued';})){
     $('<button>').addClass('btn btn-default').text('Resume queued').appendTo(box).click(function(){jobAction('fleet_resume',job.id);});
     $('<button>').addClass('btn btn-default').text('Cancel queued').appendTo(box).click(function(){if(window.confirm('Cancel queued targets? Running work will continue.'))jobAction('fleet_cancel',job.id);});
    }
   });
   $('#fleetStatus').text('Latest '+r.jobs.length+' jobs.');
   if(running)fleetTimer=setTimeout(refreshJobs,4000);
  }).fail(function(){$('#fleetStatus').text('Job status unavailable. Refresh before retrying; work may still be running.');}).always(function(){fleetLoading=false;});
 }
 function jobAction(action,id){call(action,{job_id:id}).done(refreshJobs).fail(function(){$('#fleetStatus').text('Request uncertain. Refresh job status before retrying.');});}
 $('#fleetRefresh').click(refreshJobs);
 $('#fleetArchived').change(refreshJobs);
 $('#fleetStart').click(function(){
  var group=$('#diagGroup').val(),key='owa-diagnostic-request-'+group,request;
  try{request=sessionStorage.getItem(key)||crypto.randomUUID();sessionStorage.setItem(key,request);}catch(e){$('#fleetStatus').text('Browser request storage unavailable; cannot safely start a job.');return;}
  lock(true);call('fleet_start',{group_id:group,request_id:request}).done(function(){sessionStorage.removeItem(key);refreshJobs();}).fail(function(){$('#fleetStatus').text('Start unconfirmed. Refresh jobs first; retry uses the same request ID.');}).always(function(){lock(false);});
 });
 $(window).on('pagehide',function(){if(fleetTimer)clearTimeout(fleetTimer);});
 call('catalog').done(function(r){inventory=r.inventory;$('#diagGroup').empty();r.groups.forEach(function(g){$('<option>').val(g.id).text(g.name).appendTo('#diagGroup');});lock(false);refreshJobs();}).fail(function(){$('#diagStatus').text('Cannot load groups.');});
});
</script>
