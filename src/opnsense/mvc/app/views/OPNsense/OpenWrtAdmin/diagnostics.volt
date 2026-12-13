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
<label><input type="checkbox" id="fleetArchived"> Show archived jobs</label>
<label for="fleetTerminal">Outcomes</label><select id="fleetTerminal"><option value="all">All</option><option value="terminal">Terminal only</option><option value="unresolved">Unresolved only</option></select>
<label for="fleetLimit">Page size</label><select id="fleetLimit"><option value="20">20</option><option value="50">50</option><option value="100">100</option></select>
<p><button id="fleetPrevious" class="btn btn-default" disabled>Previous page</button> <button id="fleetNext" class="btn btn-default" disabled>Next page</button> <button id="fleetDownload" class="btn btn-default" disabled>Download this page's evidence</button></p>
<p>Newest journal entries first. Pages exclude later appends until Refresh; outcomes and archive membership remain live. Evidence downloads use local ordinal AP aliases, not inventory identities. Timing remains private. Capacity: 1000 unarchived / 10,000 total retained jobs. Close and export do not free capacity; archive frees only unarchived capacity. No deletion or replay.</p>
<div id="fleetCapacity" role="status" aria-live="polite"></div>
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

 var fleetTimer=null,fleetGeneration=0,fleetCursor=null,fleetNext=null,fleetPrevious=[],fleetPage=null;
 function fleetQuery(){return {archived:$('#fleetArchived').prop('checked'),terminal:$('#fleetTerminal').val(),limit:Number($('#fleetLimit').val()),cursor:fleetCursor};}
 function fleetControls(ready){
  $('#fleetPrevious').prop('disabled',!ready||!fleetPrevious.length);
  $('#fleetNext').prop('disabled',!ready||!fleetNext);
  $('#fleetDownload').prop('disabled',!ready||!fleetPage);
 }
 function refreshJobs(reset){
  if(reset===true){fleetCursor=null;fleetPrevious=[];}
  var generation=++fleetGeneration,query=fleetQuery();fleetPage=null;fleetControls(false);
  $('#fleetJobs button').prop('disabled',true);
  if(fleetTimer){clearTimeout(fleetTimer);fleetTimer=null;}
  $('#fleetCapacity').text('Capacity not confirmed.');
  $('#fleetStatus').text('Loading jobs; displayed history is stale until confirmed.');
  call('fleet_list',query).done(function(r){
   if(generation!==fleetGeneration)return;
   fleetCursor=r.cursor;query.cursor=r.cursor;fleetNext=r.next_cursor;fleetPage=query;
   if(r.capacity){var c=r.capacity;
    $('#fleetCapacity').text('History: '+c.active+'/'+c.active_limit+' unarchived · '+c.total+'/'+c.total_limit+' retained · '+c.new_jobs_remaining+' new jobs available.'+(c.blocked_by==='total'?' Retained limit reached; archival/export cannot free capacity. Maintenance is not yet implemented.':c.blocked_by==='active'?' Archive finished jobs to free unarchived capacity.':c.near_limit?' History is at least 90% full; review capacity before further collections.':''));
   }
   $('#fleetJobs').empty();var running=false;
   r.jobs.forEach(function(job){
    var box=$('<div>').addClass('content-box').css('padding','12px').appendTo('#fleetJobs');
    $('<h5>').text('Collection '+job.id+' · '+new Date(job.created*1000).toLocaleString()).appendTo(box);
    if(job.archived!==null&&job.archived!==undefined)$('<p>').text('Archived · '+new Date(job.archived*1000).toLocaleString()).appendTo(box);
    if(job.resolved!==null&&job.resolved!==undefined)$('<p>').text('Resolution · '+job.reason+' · '+new Date(job.resolved*1000).toLocaleString()).appendTo(box);
    job.targets.forEach(function(t){var ap=inventory.find(function(i){return i.router_uuid===t.ap;});$('<p>').text((ap?ap.label:t.ap)+' · '+t.state+(t.deadline===null?'':' · Claim deadline '+new Date(t.deadline*1000).toLocaleString())).appendTo(box);if(t.state==='running'||t.state==='queued')running=true;});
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
   $('#fleetStatus').text(r.jobs.length+' jobs on this page.'+(fleetNext?' More history available.':' End of matching history.'));
   fleetControls(true);
   if(running)fleetTimer=setTimeout(function(){refreshJobs(false);},4000);
  }).fail(function(){if(generation!==fleetGeneration)return;$('#fleetStatus').text('Job history stale or unavailable (including invalid cursor). Refresh to restart browsing; work may still be running.');fleetControls(false);});
 }
 function jobAction(action,id){call(action,{job_id:id}).done(function(){refreshJobs(false);}).fail(function(){fleetPage=null;fleetControls(false);$('#fleetJobs button').prop('disabled',true);$('#fleetStatus').text('Request uncertain. Refresh job status before retrying.');});}
 $('#fleetRefresh').click(function(){refreshJobs(true);});
 $('#fleetArchived,#fleetTerminal,#fleetLimit').change(function(){refreshJobs(true);});
 $('#fleetNext').click(function(){if(!fleetPage||!fleetNext)return;fleetPrevious.push(fleetCursor);fleetCursor=fleetNext;refreshJobs(false);});
 $('#fleetPrevious').click(function(){if(!fleetPage||!fleetPrevious.length)return;fleetCursor=fleetPrevious.pop();refreshJobs(false);});
 $('#fleetDownload').click(function(){
  if(!fleetPage)return;
  var generation=fleetGeneration,query=$.extend({},fleetPage,{export:true});$('#fleetDownload').prop('disabled',true);
  call('fleet_list',query).done(function(r){
   if(generation!==fleetGeneration)return;
   var url=URL.createObjectURL(new Blob([JSON.stringify(r.report,null,2)],{type:'application/json'})),a=document.createElement('a');
   a.href=url;a.download='fleet-history-private.json';a.click();setTimeout(function(){URL.revokeObjectURL(url);},1000);
   $('#fleetStatus').text('Bounded page evidence downloaded. Aliases are local to each collection; timing is private. Export did not free capacity.');
  }).fail(function(){if(generation!==fleetGeneration)return;fleetPage=null;$('#fleetStatus').text('Evidence export failed or stale. No download produced. Refresh before retrying.');}).always(function(){if(generation===fleetGeneration)fleetControls(!!fleetPage);});
 });
 $('#fleetStart').click(function(){
  var group=$('#diagGroup').val(),key='owa-diagnostic-request-'+group,request;
  try{request=sessionStorage.getItem(key)||crypto.randomUUID();sessionStorage.setItem(key,request);}catch(e){$('#fleetStatus').text('Browser request storage unavailable; cannot safely start a job.');return;}
  lock(true);call('fleet_start',{group_id:group,request_id:request}).done(function(){sessionStorage.removeItem(key);refreshJobs(true);}).fail(function(){$('#fleetStatus').text('Start unconfirmed. Refresh jobs first; retry uses the same request ID.');}).always(function(){lock(false);});
 });
 $(window).on('pagehide',function(){if(fleetTimer)clearTimeout(fleetTimer);});
 call('catalog').done(function(r){inventory=r.inventory;$('#diagGroup').empty();r.groups.forEach(function(g){$('<option>').val(g.id).text(g.name).appendTo('#diagGroup');});lock(false);refreshJobs();}).fail(function(){$('#diagStatus').text('Cannot load groups.');});
});
</script>
